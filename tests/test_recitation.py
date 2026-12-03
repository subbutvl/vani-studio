"""Module 2.4: japa tracks from one round (FFmpeg only, no AI, no GPU)."""

from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from vani.audio import ffmpeg_tools
from vani.audio.recitation import SR, RecitationSpec, build_recitation

def _tone(seconds: float, freq: float = 330.0, amp: float = 0.3) -> np.ndarray:
    t = np.arange(int(seconds * SR)) / SR
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def _round(path: Path, bursts=(0.5, 0.5, 0.5), pause=0.3, edge=0.25) -> Path:
    """A fake spoken round: tone 'words' with pauses, a little silence at both ends."""
    parts = [np.zeros(int(edge * SR), np.float32)]
    for i, b in enumerate(bursts):
        if i:
            parts.append(np.zeros(int(pause * SR), np.float32))
        parts.append(_tone(b))
    parts.append(np.zeros(int(edge * SR), np.float32))
    mono = np.concatenate(parts)
    sf.write(path, np.stack([mono, mono], 1), SR, subtype="PCM_16")
    return path


def _noise(path: Path, seconds: float = 20.0) -> Path:
    rng = np.random.default_rng(7)
    n = rng.standard_normal(int(seconds * SR)).astype(np.float32) * 0.1
    sf.write(path, np.stack([n, n], 1), SR, subtype="PCM_16")
    return path


def _onsets(audio: np.ndarray, threshold: float = 0.05, min_gap_s: float = 0.15) -> list[int]:
    loud = np.abs(audio).max(axis=1) > threshold
    idx = np.flatnonzero(loud)
    if idx.size == 0:
        return []
    starts = [int(idx[0])]
    for a, b in zip(idx[:-1], idx[1:]):
        if b - a > min_gap_s * SR:
            starts.append(int(b))
    return starts


def _lufs(audio: np.ndarray, tmp: Path, name: str) -> float:
    p = tmp / f"{name}.wav"
    sf.write(p, audio, SR, subtype="FLOAT")
    return float(ffmpeg_tools.loudnorm_measure(p)["input_i"])


def _spoken_length(audio: np.ndarray, threshold: float = 0.02) -> float:
    idx = np.flatnonzero(np.abs(audio).max(axis=1) > threshold)
    return (idx[-1] - idx[0]) / SR


def test_speed_stretches_the_round_and_keeps_pitch(tmp_path):
    src = _round(tmp_path / "r.wav")
    one = build_recitation(RecitationSpec(src, speed=1.0, out_format="wav", lead_in_s=0, tail_s=0),
                           tmp_path / "one")
    slow = build_recitation(RecitationSpec(src, speed=0.75, out_format="wav", lead_in_s=0, tail_s=0),
                            tmp_path / "slow")
    a, _ = sf.read(one, always_2d=True)
    b, _ = sf.read(slow, always_2d=True)
    ratio = _spoken_length(b) / _spoken_length(a)
    assert ratio == pytest.approx(1 / 0.75, rel=0.01)
    # Pitch kept: the strongest frequency of the first 'word' is still 330 Hz.
    word = b[_onsets(b)[0]: _onsets(b)[0] + SR // 4, 0]
    peak = np.argmax(np.abs(np.fft.rfft(word))) * SR / len(word)
    assert peak == pytest.approx(330, abs=8)


def test_pauses_inside_the_round_are_kept(tmp_path):
    src = _round(tmp_path / "r.wav", pause=0.6)
    out = build_recitation(RecitationSpec(src, speed=1.0, out_format="wav", lead_in_s=0, tail_s=0),
                           tmp_path / "p")
    a, _ = sf.read(out, always_2d=True)
    on = _onsets(a)
    assert len(on) == 3
    # word 0.5 s + pause 0.6 s between onsets
    assert (on[1] - on[0]) / SR == pytest.approx(1.1, abs=0.02)


def test_repeats_gap_and_total_length(tmp_path):
    src = _round(tmp_path / "r.wav", bursts=(0.4,), edge=0.3)
    spec = RecitationSpec(src, speed=1.0, repeats=5, gap_s=1.5, out_format="wav", lead_in_s=2, tail_s=3)
    out = build_recitation(spec, tmp_path / "rep")
    a, sr = sf.read(out, always_2d=True)
    on = _onsets(a)
    assert len(on) == 5
    spoken = 0.4 + 2 * 0.02  # the round is trimmed to the voice plus a 20 ms margin each side
    assert all((b - x) / SR == pytest.approx(spoken + 1.5, abs=0.01) for x, b in zip(on, on[1:]))
    assert on[0] / SR == pytest.approx(2.0 + 0.02, abs=0.01)
    assert a.shape[0] / sr == pytest.approx(2 + 5 * spoken + 4 * 1.5 + 3, abs=0.02)


def test_108_rounds_do_not_drift(tmp_path):
    src = _round(tmp_path / "r.wav", bursts=(0.2,), edge=0.1)
    spec = RecitationSpec(src, speed=0.85, repeats=108, gap_s=0.3, out_format="wav", lead_in_s=0, tail_s=0.5)
    out = build_recitation(spec, tmp_path / "japa")
    a, _ = sf.read(out, always_2d=True)
    on = _onsets(a)
    assert len(on) == 108
    step = np.diff(on)
    # Every round starts the same number of samples after the one before (within 1 ms).
    assert step.max() - step.min() <= SR // 1000
    expected_last = on[0] + 107 * step[0]
    assert abs(on[-1] - expected_last) <= SR // 1000


def test_loudness_target_mp3_with_bed(tmp_path):
    src = _round(tmp_path / "r.wav", bursts=(3.0,), edge=0.2)
    bed = _noise(tmp_path / "rain.wav")
    spec = RecitationSpec(src, speed=1.0, repeats=3, gap_s=4.0, bed=bed, bed_db=-22, lead_in_s=3, tail_s=6)
    out = build_recitation(spec, tmp_path / "track")
    assert out.suffix == ".mp3"
    measured = ffmpeg_tools.loudnorm_measure(out)
    assert float(measured["input_i"]) == pytest.approx(-16, abs=1)
    assert float(measured["input_tp"]) <= -1.0


def test_bed_sits_22_db_under_the_voice(tmp_path):
    src = _round(tmp_path / "r.wav", bursts=(3.0,), edge=0.2)
    bed = _noise(tmp_path / "rain.wav")
    spec = RecitationSpec(src, speed=1.0, repeats=3, gap_s=4.0, bed=bed, bed_db=-22, lead_in_s=3, tail_s=6,
                          out_format="wav")
    out = build_recitation(spec, tmp_path / "track")
    a, _ = sf.read(out, dtype="float32", always_2d=True)
    on = _onsets(a, threshold=0.15)
    assert len(on) == 3
    voice = a[on[1] + SR // 4: on[1] + int(2.5 * SR)]
    gap = a[on[1] + int(3.5 * SR): on[1] + int(6.5 * SR)]        # only the bed plays here
    diff = _lufs(voice, tmp_path, "v") - _lufs(gap, tmp_path, "g")
    assert diff == pytest.approx(22, abs=1)
    # The bed fades in from silence and out to silence.
    assert np.abs(a[:SR // 20]).max() < 0.01
    assert np.abs(a[-SR // 20:]).max() < 0.01


@pytest.mark.parametrize("field,value", [("speed", 0.7), ("speed", 1.1), ("repeats", 0), ("repeats", 109),
                                         ("gap_s", -1), ("bed_db", 0)])
def test_rejects_out_of_range(tmp_path, field, value):
    spec = RecitationSpec(_round(tmp_path / "r.wav"))
    setattr(spec, field, value)
    with pytest.raises(ValueError):
        spec.validate()


def test_silent_round_is_an_error(tmp_path):
    p = tmp_path / "s.wav"
    sf.write(p, np.zeros((SR, 2), np.float32), SR)
    with pytest.raises(ValueError, match="silent"):
        build_recitation(RecitationSpec(p, speed=1.0, out_format="wav"), tmp_path / "x")


def test_default_cover_draws_indic_titles(tmp_path):
    pytest.importorskip("PySide6")
    from PIL import Image

    from vani.audio.recitation import default_cover

    out = default_cover("गायत्री मन्त्र", tmp_path / "cover", subtitle="108 rounds")
    img = Image.open(out)
    assert img.size == (1400, 1400)
    # Something was drawn in the title area (not only the background colour).
    band = np.asarray(img.convert("L").crop((100, 800, 1300, 1100)))
    assert band.std() > 5


def test_settings_check_before_the_round_exists(tmp_path):
    # --recite checks the track settings before speaking, when there is no round yet
    # (in the exe there is no source file to stand in for it).
    spec = RecitationSpec(tmp_path / "not-spoken-yet.wav", speed=0.85, repeats=108)
    spec.validate(need_round=False)
    with pytest.raises(FileNotFoundError):
        spec.validate()
