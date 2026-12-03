"""Module 3.3: voice profiles and clip checks (no GPU; FFmpeg for prepare_clip)."""

import json
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from vani.core import paths
from vani.engines._tts_common import HelperTtsEngine
from vani.engines.base_engine import EngineSpec, TtsRequest
from vani.voice import profiles as vp
from vani.voice.client import VoiceHelper

PY = sys.executable
FAKE = [PY, str(Path(__file__).with_name("fake_voice_helper.py"))]


@pytest.fixture
def app(fake_exe, monkeypatch):
    paths.ensure_dirs()
    gone = []
    monkeypatch.setattr(vp, "recycle", lambda files: [gone.append(Path(f)) or Path(f).unlink() for f in files])
    return gone


def tone(path: Path, seconds: float, amp: float = 0.3, sr: int = 24000, noise: float = 0.0,
         lead_silence: float = 0.0) -> Path:
    t = np.arange(int(seconds * sr)) / sr
    words = (t % 0.55) < 0.4  # like speech: a word, then a short pause
    a = amp * np.sin(2 * np.pi * 220 * t) * words
    a = a + noise * np.random.default_rng(1).standard_normal(a.size)
    pad = np.zeros(int(lead_silence * sr))
    sf.write(path, np.concatenate([pad, a, pad]).astype(np.float32), sr, subtype="PCM_16")
    return path


def test_builtin_profiles_cover_every_speaker_and_style(app):
    sa = vp.list_profiles("sa")
    assert sa[0].id == "parler-aryan-calm" and sa[0].builtin and sa[0].speaker == "Aryan"
    assert {p.style for p in sa if p.engine == vp.PARLER} == {"calm", "chant", "expressive", "clear"}
    ta = {p.id for p in vp.list_profiles("ta")}
    assert {"parler-jaya-chant", "indicf5-parler-jaya", "indicf5-parler-kavitha"} <= ta
    assert "parler-aryan-calm" not in ta
    assert any(p.engine == vp.INDICF5 for p in sa)  # IndicF5 Sanskrit, experimental
    assert vp.get("parler-jaya-chant").tts_fields() == {"voice": "Jaya", "style": "chant", "description": None}


def test_parler_profile_with_own_words(app):
    p = vp.VoiceProfile(vp.new_id("Temple chant"), "Temple chant", vp.PARLER, "sa", speaker="Aryan",
                        description="{speaker} chants very slowly, like a temple hall.", speed=0.8)
    vp.save(p)
    assert p.id == "my-temple-chant"
    got = vp.find("temple chant", "sa")
    assert not got.builtin and got.speed == 0.8 and got.tts_fields()["description"].startswith("{speaker}")
    assert got not in vp.list_profiles("ta")
    assert vp.new_id("Temple chant") == "my-temple-chant-2"
    data = json.loads(vp.profiles_path().read_text(encoding="utf-8"))
    assert data["profiles"][0]["name"] == "Temple chant" and "builtin" not in data["profiles"][0]
    with pytest.raises(ValueError, match="Built-in"):
        vp.save(vp.get("parler-aryan-calm"))
    with pytest.raises(ValueError, match="speaker"):
        vp.save(vp.VoiceProfile("x", "X", vp.PARLER, "ta", speaker="Aryan", style="calm"))
    with pytest.raises(ValueError, match="Speed"):
        vp.save(vp.VoiceProfile("x", "X", vp.PARLER, "sa", speaker="Aryan", style="calm", speed=1.3))


def test_parler_engine_uses_the_description():
    from vani.engines.parler_engine import ParlerTtsEngine

    eng = ParlerTtsEngine(EngineSpec("indic-parler-tts", "x"))
    req = TtsRequest("नमः", "sa", "Aryan", description="{speaker} chants in a cave.")
    eng.validate_tts(req)
    assert eng.build_request(req)["description"] == "Aryan chants in a cave."
    assert "temple" in eng.build_request(TtsRequest("नमः", "sa", "Aryan", style="chant"))["description"]


def test_check_clip_gives_a_reason(tmp_path):
    good = vp.check_clip(tone(tmp_path / "good.wav", 8))
    assert good.ok and not good.warnings, good.problems + good.warnings
    short = vp.check_clip(tone(tmp_path / "short.wav", 3))
    assert not short.ok and "Too short" in short.problems[0]
    long = vp.check_clip(tone(tmp_path / "long.wav", 18))
    assert "Too long" in long.problems[0]
    quiet = vp.check_clip(tone(tmp_path / "quiet.wav", 8, amp=0.02))
    assert "Too quiet" in quiet.problems[0]
    silent = vp.check_clip(tone(tmp_path / "silent.wav", 8, amp=0.0))
    assert "Silent" in silent.problems[0]
    loud = vp.check_clip(tone(tmp_path / "loud.wav", 8, amp=3.0))  # clipped in the 16-bit file
    assert any("Clipped" in x for x in loud.problems)
    noisy = vp.check_clip(tone(tmp_path / "noisy.wav", 8, noise=0.03))
    assert noisy.ok and "Background noise" in noisy.warnings[0]


def test_prepare_clip_trims_silence(tmp_path):
    src = tone(tmp_path / "rec.wav", 7, sr=44100, lead_silence=2.0)
    c = vp.prepare_clip(src, tmp_path / "clip.wav")
    info = sf.info(tmp_path / "clip.wav")
    assert info.samplerate == vp.CLIP_SR and info.channels == 1
    assert 7.0 <= c.seconds <= 7.5 and c.ok  # 11 s file, 2 s silence trimmed at each end


def test_copied_voice_needs_clip_words_and_consent(app, tmp_path):
    clip = tone(tmp_path / "clip.wav", 8)
    p = vp.VoiceProfile(vp.new_id("My voice"), "My voice", vp.INDICF5, "ta", speed=0.9)
    with pytest.raises(ValueError, match="permission"):
        vp.save(p, clip, "அகர முதல")
    p.consent = True
    with pytest.raises(ValueError, match="clip"):
        vp.save(p, None, "அகர முதல")
    with pytest.raises(ValueError, match="Type exactly"):
        vp.save(p, clip, "  ")
    with pytest.raises(ValueError, match="Too short"):
        vp.save(p, tone(tmp_path / "s.wav", 2), "அகர")
    vp.save(p, clip, "அகர முதல எழுத்தெல்லாம்")
    wav = paths.voices_dir() / "my-my-voice.wav"
    assert wav.is_file() and vp.transcript_of(vp.get(p.id)) == "அகர முதல எழுத்தெல்லாம்"
    assert vp.get(p.id).tts_fields()["voice"] == "my-my-voice"
    # it is not listed a second time as a hand-made voice
    assert [x.id for x in vp.list_profiles() if x.voice == "my-my-voice"] == [p.id]
    vp.delete(p.id)
    assert not wav.exists() and wav in app
    with pytest.raises(KeyError):
        vp.get(p.id)


def test_hand_made_voice_files_are_listed(app, tmp_path):
    d = paths.voices_dir()
    d.mkdir(parents=True, exist_ok=True)
    tone(d / "grandma.wav", 8)
    (d / "grandma.txt").write_text("ॐ", encoding="utf-8")
    p = vp.get("indicf5-grandma")
    assert p.lang == "" and p.speaks("ta") and p.speaks("sa") and not p.builtin


def test_recite_cli_with_a_profile(app, monkeypatch, capsys):
    monkeypatch.setattr(HelperTtsEngine, "_new_helper", lambda self: VoiceHelper(FAKE))
    monkeypatch.setattr(HelperTtsEngine, "check_downloaded", lambda self: None)
    from vani.voice.recite import recite_cli

    vp.save(vp.VoiceProfile("my-cave", "Cave", vp.PARLER, "sa", speaker="Aryan",
                            description="{speaker} in a cave.", speed=0.8))
    assert recite_cli("ॐ नमः शिवाय ॥", "sa", seed=2, profile="Cave", out_format="wav") == 0
    out = capsys.readouterr().out
    assert "profile my-cave" in out and "_my_cave_s2" in out and "speed 0.8x" in out
    assert recite_cli("ॐ", "sa", profile="nobody") == 2
