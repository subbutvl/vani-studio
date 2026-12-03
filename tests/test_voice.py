"""Phase 2 voices: helper protocol, engines, --recite, pronunciation fixes.

CPU tests use tests/fake_voice_helper.py (a tone instead of a voice). The real
models run only with:  python -m pytest -m gpu tests/test_voice.py
"""

import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from vani.core import paths
from vani.core.cancel import CancelToken, JobCancelled
from vani.core.model_manager import ModelManager
from vani.engines import registry
from vani.engines._tts_common import HelperTtsEngine
from vani.engines.base_engine import TtsRequest
from vani.text import indic, pronounce
from vani.voice import recite as rc
from vani.voice.client import VoiceHelper, VoiceHelperError

PY = sys.executable  # before any fixture pretends to be the exe
FAKE = [PY, str(Path(__file__).with_name("fake_voice_helper.py"))]


@pytest.fixture
def fake_helper(fake_exe, monkeypatch):
    """Engines talk to the fake helper; downloads count as present."""
    monkeypatch.setattr(HelperTtsEngine, "_new_helper", lambda self: VoiceHelper(FAKE))
    monkeypatch.setattr(HelperTtsEngine, "check_downloaded", lambda self: None)
    import vani.engines.indicf5_engine as f5

    monkeypatch.setattr(f5, "_check_parler_downloaded", lambda: None)
    paths.ensure_dirs()
    return fake_exe


# ---- helper client -------------------------------------------------------------

def test_client_round_trip_and_stop(tmp_path):
    h = VoiceHelper(FAKE)
    assert h.start()["ready"]
    h.request({"cmd": "load", "engine": "parler"})
    out = tmp_path / "a.wav"
    r = h.request({"cmd": "speak", "text": "नमः", "seed": 1, "out": str(out)})
    assert out.is_file() and r["seconds"] == pytest.approx(0.15)
    proc = h.proc
    h.stop()
    assert proc.poll() == 0 and not h.alive


def test_client_error_reply_and_crash(tmp_path):
    h = VoiceHelper(FAKE)
    h.start()
    h.request({"cmd": "load", "engine": "parler"})
    with pytest.raises(VoiceHelperError, match="silence") as e:
        h.request({"cmd": "speak", "text": "SILENT", "out": str(tmp_path / "x.wav")})
    assert e.value.kind == "silent"
    assert h.alive  # an error reply does not end the helper
    with pytest.raises(VoiceHelperError, match="stopped") as e:
        h.request({"cmd": "speak", "text": "CRASH", "out": str(tmp_path / "y.wav")})
    assert e.value.kind == "dead" and "crashing on purpose" in str(e.value)


def test_cancel_kills_a_long_request(tmp_path):
    h = VoiceHelper(FAKE)
    h.start()
    h.request({"cmd": "load", "engine": "parler"})
    token = CancelToken()
    threading.Timer(0.5, token.cancel).start()
    t0 = time.monotonic()
    with pytest.raises(JobCancelled):
        h.request({"cmd": "speak", "text": "SLOW", "out": str(tmp_path / "z.wav")}, cancel=token)
    assert time.monotonic() - t0 < 5 and not h.alive


def test_missing_voice_libs_is_a_clear_error(fake_exe):
    """The real helper refuses to start without voice_libs, with a sentence, not a traceback."""
    env = {**__import__("os").environ, "PYTHONPATH": str(Path(__file__).parents[1])}
    code = ("import sys; sys.frozen=True; sys.executable=r'%s'; from vani.voice import helper; "
            "sys.exit(helper.main())" % (fake_exe / "VaniStudio.exe"))
    h = VoiceHelper([PY, "-c", code], env=env)
    with pytest.raises(VoiceHelperError, match="voice packages are missing") as e:
        h.start()
    assert e.value.kind == "missing_libs"


# ---- engines -------------------------------------------------------------------

def test_tts_engines_are_registered():
    for eid, cls in (("indic-parler-tts", "ParlerTtsEngine"), ("indicf5", "IndicF5Engine")):
        spec = registry.get_spec(eid)
        assert spec.domain == "tts" and spec.class_path.endswith(cls)
        eng = registry.create_engine(eid)
        assert eng.out_of_process and not eng.is_loaded and eng.get_metadata().est_vram_gb < 3


def test_parler_through_model_manager(fake_helper):
    mm = ModelManager()
    eng = mm.acquire("indic-parler-tts")
    res = eng.synthesize(TtsRequest("ॐ नमः शिवाय", "sa", None, "chant", seed=7))
    assert res.wav_path.is_file() and res.meta["seed"] == 7
    helper = eng._helper
    mm.release_all()
    assert not helper.alive and not eng.is_loaded


def test_parler_checks(fake_helper):
    eng = registry.create_engine("indic-parler-tts")
    eng.load()
    try:
        with pytest.raises(ValueError, match="Unknown Parler voice"):
            eng.synthesize(TtsRequest("x", "sa", voice="Nobody"))
        with pytest.raises(ValueError, match="Unknown style"):
            eng.synthesize(TtsRequest("x", "sa", style="shouting"))
        with pytest.raises(ValueError, match="not French|speaks"):
            eng.synthesize(TtsRequest("x", "fr"))
        req = eng.build_request(TtsRequest("x", "ta", style="calm"))
        assert req["voice"] == "Jaya" and "slowly" in req["description"]
    finally:
        eng.unload()


def test_a_take_that_stops_early_is_spoken_again(fake_helper):
    eng = registry.create_engine("indic-parler-tts")
    eng.load()
    try:
        res = eng.synthesize(TtsRequest("STOPS-EARLY " + "नमः शिवाय " * 5, "sa", seed=1))
        assert res.meta["retries"] == 1 and res.meta["seed"] == 1 + 7919 and res.seconds > 1
    finally:
        eng.unload()


def test_indicf5_makes_builtin_voice_once_and_switches_back(fake_helper):
    eng = registry.create_engine("indicf5")
    eng.load()
    try:
        res = eng.synthesize(TtsRequest("அகர முதல", "ta", speed=0.85, seed=3))
        assert res.wav_path.is_file()
        wav, txt = paths.voices_dir() / "parler-jaya.wav", paths.voices_dir() / "parler-jaya.txt"
        assert wav.is_file() and "அகர" in txt.read_text(encoding="utf-8")
        eng.synthesize(TtsRequest("உலகு", "ta"))  # second time: no new Parler run
        assert eng._helper.request({"cmd": "ping"})["loads"] == ["indicf5", "parler", "indicf5"]
        with pytest.raises(ValueError, match="No voice called"):
            eng.synthesize(TtsRequest("x", "ta", voice="someone"))
        with pytest.raises(ValueError, match="speed"):
            eng.synthesize(TtsRequest("x", "ta", speed=2.0))
    finally:
        eng.unload()


def test_indicf5_own_voice(fake_helper):
    from vani.engines.indicf5_engine import list_voices

    d = paths.voices_dir()
    d.mkdir(parents=True, exist_ok=True)
    sf.write(d / "my_voice.wav", np.zeros((44100, 2), np.float32), 44100)
    (d / "my_voice.txt").write_text("என் குரல்", encoding="utf-8")
    assert list_voices()[0] == "my_voice"
    eng = registry.create_engine("indicf5")
    eng.load()
    try:
        assert eng.build_request(TtsRequest("x", "ta", voice="my_voice"))["ref_text"] == "என் குரல்"
    finally:
        eng.unload()


def test_model_manager_does_not_import_torch_for_voices(fake_exe):
    """Loading a voice engine must not pull torch (RAM, a CUDA context) into the app."""
    code = (
        "import sys; sys.path.insert(0, r'%s')\n"
        "from vani.engines._tts_common import HelperTtsEngine\n"
        "from vani.voice.client import VoiceHelper\n"
        "HelperTtsEngine._new_helper = lambda self: VoiceHelper(%r)\n"
        "HelperTtsEngine.check_downloaded = lambda self: None\n"
        "from vani.core.model_manager import ModelManager\n"
        "mm = ModelManager(); mm.acquire('indic-parler-tts'); mm.release_all()\n"
        "print('torch' in sys.modules)\n" % (Path(__file__).parents[1], FAKE))
    out = subprocess.run([PY, "-c", code], capture_output=True, text=True, timeout=60)
    assert out.stdout.strip().splitlines()[-1] == "False", out.stderr


# ---- recite --------------------------------------------------------------------

def test_join_pauses():
    one = np.ones((44100, 2), np.float32) * 0.1
    wav = rc.join([(one, "danda"), (one, "double"), (one, "double")], 0.6, 1.2)
    assert len(wav) == 3 * 44100 + int(0.6 * 44100) + int(1.2 * 44100)
    assert abs(wav[0, 0]) < 0.01 and abs(wav[44100 // 2, 0] - 0.1) < 1e-6  # faded in, then untouched


def test_recite_takes_and_whole_verse(fake_helper, tmp_path):
    eng = registry.create_engine("indic-parler-tts")
    eng.load()
    try:
        opts = rc.ReciteOptions(rc.resolve_text("Gayatri mantra")[0], "sa", takes=2, seed=10,
                                out_dir=tmp_path, name="Gayatri mantra")
        res = rc.recite(opts, eng)
        assert len(res.wav_paths) == 2 and res.seeds == [10, 1010] and res.meta["units"] == 3
        assert all(p.is_file() and "take" in p.name for p in res.wav_paths)
        whole = rc.recite(rc.ReciteOptions(opts.text, "sa", whole_verse=True, out_dir=tmp_path), eng)
        assert whole.meta["units"] == 1
    finally:
        eng.unload()


def test_resolve_text(tmp_path):
    assert rc.resolve_text("gayatri MANTRA")[1] == "Gayatri mantra"
    f = tmp_path / "my verse.txt"
    f.write_text("ॐ ॥", encoding="utf-8")
    assert rc.resolve_text(str(f)) == ("ॐ ॥", "my verse")
    assert rc.resolve_text("ॐ नमः शिवाय") == ("ॐ नमः शिवाय", None)


def test_file_stem_keeps_vowel_signs():
    assert rc.file_stem("ॐ जय जगदीश हरे, स्वामी") == "ॐ_जय_जगदीश_हरे_स्वामी"
    assert rc.file_stem("பகவன் உலகு.") == "பகவன்_உலகு"
    assert rc.file_stem("॥ १ ॥") == "१" and rc.file_stem("।।") == "recitation"


def test_take_names_carry_style_or_voice():
    calm = rc.take_name("x", rc.ReciteOptions("t", "sa", style="calm"), 5)
    chant = rc.take_name("x", rc.ReciteOptions("t", "sa", style="chant"), 5)
    f5 = rc.take_name("x", rc.ReciteOptions("t", "ta", engine="indicf5", voice="parler-jaya"), 5)
    assert calm != chant and "chant" in chant and "parler_jaya" in f5


def test_recite_cli_builds_a_japa_track(fake_helper, tmp_path, capsys):
    import soundfile as sf_

    from vani.audio import ffmpeg_tools
    from vani.voice.recite import recite_cli

    t = np.arange(20 * 44100) / 44100
    rain = (0.05 * np.random.default_rng(1).standard_normal(t.size)).astype(np.float32)
    bed = tmp_path / "rain.wav"
    sf_.write(bed, np.stack([rain, rain], 1), 44100)
    rc_code = recite_cli("Gayatri mantra", "sa", style="chant", seed=3, speed=0.85, repeats=3, gap=1.0,
                         bed=bed, mp4=True)
    out = capsys.readouterr().out
    assert rc_code == 0, out
    track = Path(next(line.split("  ")[0][7:] for line in out.splitlines() if line.startswith("Track: ")))
    assert track.suffix == ".mp3" and "_chant_" in track.name and track.name.endswith("_3x.mp3")
    assert track.with_suffix(".mp4").is_file() and track.with_suffix(".cover.png").is_file()
    from mutagen.id3 import ID3

    tags = ID3(track)
    assert str(tags["TIT2"]) == "Gayatri mantra" and tags.getall("APIC")
    assert float(ffmpeg_tools.loudnorm_measure(track)["input_i"]) == pytest.approx(-16, abs=1)


def test_recite_cli_rejects_bad_track_settings(capsys):
    from vani.voice.recite import recite_cli

    assert recite_cli("Gayatri mantra", "sa", speed=0.5) == 2
    assert recite_cli("Gayatri mantra", "sa", repeats=200) == 2
    assert "Repeats" in capsys.readouterr().out


def test_recite_cli_needs_lang():
    from vani import app

    with pytest.raises(SystemExit):
        app.main(["--recite", "Gayatri mantra"])


# ---- text ----------------------------------------------------------------------

def test_verses_join_half_lines():
    segs = indic.split_segments("अ ब ।\nक ख ॥\nग घ ॥", "sa")
    assert [(v.text, v.end) for v in indic.verses(segs)] == [("अ ब, क ख", "double"), ("ग घ", "double")]
    tamil = indic.verses(indic.split_segments("அகர முதல\nபகவன் உலகு.", "ta"))
    assert tamil[0].text == "அகர முதல, பகவன் உலகு."


def test_pronunciation_whole_words_only():
    table = {"sa": {"नमः": "नमह"}, "all": {"ॐ": "ओम्"}}
    assert pronounce.apply("ॐ नमः शिवाय", "sa", table) == "ओम् नमह शिवाय"
    assert pronounce.apply("नमःस्ते", "sa", table) == "नमःस्ते"  # part of a longer word: untouched
    assert pronounce.apply("नमः", "hi", table) == "नमः"  # other language
    assert pronounce.apply("x", "sa", {}) == "x"


def test_pronunciation_file(fake_exe):
    path = pronounce.write_example()
    assert path == paths.app_root() / "pronunciations.json" and pronounce.load_table() == {
        "sa": {}, "ta": {}, "hi": {}, "all": {}}
    path.write_text('{"ta": {"உலகு": "உலகூ"}}', encoding="utf-8")
    assert pronounce.apply("பகவன் உலகு.", "ta") == "பகவன் உலகூ."
    path.write_text("not json", encoding="utf-8")
    assert pronounce.load_table() == {}


# ---- GPU (real models) -------------------------------------------------------------

def _gpu_used_mb() -> int:
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True, timeout=30)
    return int(out.stdout.split()[0])


def _voices_ready() -> bool:
    from vani.tools import download_models as dm

    return paths.voice_libs_dir().is_dir() and all(dm.is_downloaded(m) for m in dm.PHASE2_MODELS)


@pytest.mark.gpu
@pytest.mark.parametrize("engine_id,lang,text", [
    ("indic-parler-tts", "sa", "ॐ नमः शिवाय"),
    ("indicf5", "ta", "அகர முதல எழுத்தெல்லாம் ஆதி"),
])
def test_real_voice_speaks_and_gives_memory_back(engine_id, lang, text):
    if not _voices_ready():
        pytest.skip("voice models or voice_libs not present")
    before = _gpu_used_mb()
    mm = ModelManager()
    eng = mm.acquire(engine_id)
    try:
        res = eng.synthesize(TtsRequest(text, lang, seed=1, speed=0.9))
        audio, sr = sf.read(res.wav_path)
        assert sr == 44100 and 0.5 < len(audio) / sr < 15 and np.abs(audio).max() > 0.05
        assert res.meta["peak_vram_gb"] < 3.0
    finally:
        mm.release_all()
    time.sleep(2)
    assert _gpu_used_mb() - before < 150, "GPU memory did not go back to where it started"
