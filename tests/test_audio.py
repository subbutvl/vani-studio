"""Loop extender, FFmpeg tools, packaging and storage (needs FFmpeg, no GPU)."""

import random
import threading

import numpy as np
import pytest
import soundfile as sf
from mutagen.id3 import ID3

from vani.audio import ffmpeg_tools, loop_extender, packaging, storage
from vani.audio.loop_extender import LoopSpec
from vani.core import paths
from vani.core.cancel import CancelToken, JobCancelled
from vani.tools import make_test_audio


@pytest.fixture
def clip(fake_exe, tmp_path):
    return make_test_audio.make_clip(tmp_path / "rain.wav", seconds=12)


@pytest.fixture
def cover(tmp_path):
    return make_test_audio.make_cover(tmp_path / "cover.png", size=600)


def rms_db(x):
    return 20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-12)


# ---- pure numpy ---------------------------------------------------------------

def test_seamless_tile_has_no_jump():
    sr = 44100
    rng = np.random.default_rng(1)
    audio = np.cumsum(rng.standard_normal((sr * 6, 2)).astype(np.float32), axis=0)
    audio /= np.abs(audio).max()  # a smooth, slowly wandering signal
    tile = loop_extender.make_seamless_tile(audio, sr, 1.0)
    assert tile.shape[0] == sr * 5
    looped = np.concatenate([tile, tile])
    jumps = np.abs(np.diff(looped, axis=0)).max(axis=1)
    seam = jumps[tile.shape[0] - 1]
    assert seam <= np.percentile(jumps, 99.9) + 1e-6  # the seam is no bigger than a normal step


def test_equal_power_keeps_level_on_noise():
    sr = 44100
    rng = np.random.default_rng(2)
    a, b = (rng.standard_normal((sr * 4, 2)).astype(np.float32) * 0.2 for _ in range(2))
    joined = loop_extender.crossfade_join(a, b, sr, 2.0)
    window = sr // 4
    levels = [rms_db(joined[i:i + window]) for i in range(0, joined.shape[0] - window, window)]
    assert max(levels) - min(levels) < 1.0


def test_tile_order_never_repeats_back_to_back():
    order = loop_extender.tile_order(3, 200, True, random.Random(5))
    assert all(x != y for x, y in zip(order, order[1:]))
    assert order[0] != order[-1]
    assert loop_extender.tile_order(1, 4, True, random.Random(1)) == [0, 0, 0, 0]


def test_spec_validation(clip):
    with pytest.raises(ValueError):
        LoopSpec([clip], target_minutes=121).validate()
    with pytest.raises(ValueError):
        LoopSpec([clip], target_minutes=1, crossfade_s=0.5).validate()
    with pytest.raises(FileNotFoundError):
        LoopSpec([clip.with_name("nope.wav")], target_minutes=1).validate()


# ---- FFmpeg -------------------------------------------------------------------

def test_extend_two_minutes_meets_quality_bar(clip, tmp_path):
    out = tmp_path / "long.wav"
    spec = LoopSpec([clip], target_minutes=2, crossfade_s=3, out_format="wav", seed=1)
    out = loop_extender.extend_loop(spec, out, job_id="t-long")
    assert abs(ffmpeg_tools.probe_duration(out) - 120) <= 0.5
    data, sr = sf.read(out, dtype="float32", always_2d=True)
    assert 20 * np.log10(np.abs(data).max()) <= -1.0  # no sample above -1 dBFS
    body = data[6 * sr: -11 * sr]  # skip fade in / out
    window = sr // 2
    levels = np.array([rms_db(body[i:i + window]) for i in range(0, body.shape[0] - window, window)])
    assert np.median(levels) - levels.min() <= 1.5  # no dip at any seam
    assert not (paths.runtime_dir("temp") / "t-long").exists()  # temp cleaned up


def test_loudness_target(clip, tmp_path):
    out = loop_extender.extend_loop(LoopSpec([clip], 0.5, out_format="wav"), tmp_path / "ln.wav")
    measured = ffmpeg_tools.loudnorm_measure(out)
    assert abs(float(measured["input_i"]) - -16) <= 1.5


def test_multiple_clips_and_mp3(clip, tmp_path):
    other = make_test_audio.make_clip(tmp_path / "other.wav", seconds=10, seed=3)
    out = loop_extender.extend_loop(LoopSpec([clip, other], 1, seed=4), tmp_path / "mix.mp3")
    assert out.suffix == ".mp3"
    assert abs(ffmpeg_tools.probe_duration(out) - 60) <= 0.5


def test_cancel_leaves_no_partial_file(clip, tmp_path):
    token = CancelToken()
    out = tmp_path / "cancelled.mp3"

    def progress(pct, label=""):
        if pct >= 36:
            token.cancel()

    with pytest.raises(JobCancelled):
        loop_extender.extend_loop(LoopSpec([clip], 30), out, progress=progress, cancel=token, job_id="t-cancel")
    assert not out.exists()
    assert not list(tmp_path.glob("*.partial*"))
    assert not (paths.runtime_dir("temp") / "t-cancel").exists()


def test_ffmpeg_error_is_readable(tmp_path):
    with pytest.raises(ffmpeg_tools.FfmpegError, match="FFmpeg failed"):
        ffmpeg_tools.run_ffmpeg(["-i", tmp_path / "missing.wav", tmp_path / "x.wav"])


# ---- packaging ----------------------------------------------------------------

def test_tag_mp3_with_cover(clip, cover, tmp_path):
    mp3 = tmp_path / "tagged.mp3"
    ffmpeg_tools.run_ffmpeg(["-i", clip, "-t", "5", *ffmpeg_tools.codec_args(mp3), mp3])
    packaging.tag_mp3(mp3, "Gentle Rain", cover=cover)
    tags = ID3(mp3)
    assert str(tags["TIT2"]) == "Gentle Rain"
    apic = tags.getall("APIC")[0]
    assert apic.type == 3 and apic.mime == "image/jpeg" and len(apic.data) > 1000
    assert not list(tmp_path.glob("*.cover.jpg"))


def test_prepare_cover_is_square(tmp_path):
    wide = make_test_audio.make_cover(tmp_path / "w.png", size=300)
    from PIL import Image

    Image.open(wide).resize((900, 300)).save(wide)
    out = packaging.prepare_cover(wide, tmp_path / "sq.jpg", size=256)
    assert Image.open(out).size == (256, 256)


def test_still_mp4(clip, cover, tmp_path):
    audio = tmp_path / "five.mp3"
    ffmpeg_tools.run_ffmpeg(["-i", clip, "-t", "5", *ffmpeg_tools.codec_args(audio), audio])
    mp4 = packaging.export_still_mp4(audio, cover, tmp_path / "five.mp4")
    info = ffmpeg_tools.probe(mp4)
    kinds = sorted(s["codec_type"] for s in info["streams"])
    assert kinds == ["audio", "video"]
    video = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert (video["width"], video["height"]) == (1920, 1080)
    assert abs(float(info["format"]["duration"]) - 5) <= 1.0


# ---- storage ------------------------------------------------------------------

def test_storage_scan_and_delete(fake_exe):
    hub = paths.hf_home() / "hub" / "models--cvssp--audioldm2" / "blobs"
    hub.mkdir(parents=True)
    (hub / "w1").write_bytes(b"x" * 1000)
    custom = paths.custom_models_dir() / "my-model"
    custom.mkdir(parents=True)
    (custom / "model.onnx").write_bytes(b"y" * 500)
    entries = {e.repo_id: e.size_bytes for e in storage.scan_models()}
    assert entries == {"cvssp/audioldm2": 1000, "custom/my-model": 500}
    assert storage.delete_model("cvssp/audioldm2") == 1000
    assert storage.delete_model("cvssp/audioldm2") == 0
    with pytest.raises(ValueError):
        storage.delete_model("custom/../../outside")
    assert "custom/my-model" in storage.report()


def test_purge_refuses_without_good_output(fake_exe, tmp_path):
    work = paths.job_temp_dir("job-x")
    (work / "a.wav").write_bytes(b"z" * 2000)
    empty = tmp_path / "empty.mp3"
    empty.write_bytes(b"")
    with pytest.raises(RuntimeError):
        storage.purge_job_temp("job-x", empty)
    with pytest.raises(RuntimeError):
        storage.purge_job_temp("job-x", tmp_path / "missing.mp3")
    assert work.exists()
    good = tmp_path / "good.mp3"
    good.write_bytes(b"data")
    assert storage.purge_job_temp("job-x", good, verify=lambda p: True) == 2000
    assert not work.exists()
    assert storage.disk_free() > 0


def test_job_temp_dir_rejects_bad_ids(fake_exe):
    for bad in ("", "..", "a/b", "c:\\x"):
        with pytest.raises(ValueError):
            paths.job_temp_dir(bad)
