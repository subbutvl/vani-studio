"""UI flows with a fake engine (no GPU, no model download). Needs FFmpeg for the loop test."""

import shutil
import sys
import time

import numpy as np
import pytest

from vani.core.cancel import CancelToken
from vani.engines import registry
from vani.engines.base_engine import BaseEngine, EngineMetadata, EngineSpec, GenerationResult

STEP_DELAY = {"s": 0.01}
PY = sys.executable  # before the fake_exe fixture pretends to be VaniStudio.exe


class FakeUiEngine(BaseEngine):
    """Writes real 44.1 kHz stereo WAVs into temp/<job>/, with cancel checks per step."""

    def get_metadata(self):
        return EngineMetadata(self.spec.id, "Fake UI engine", "soundscape", 44100, 30, 0.5, "test")

    def load(self, device="cuda", dtype="float16"):
        self._loaded = True

    def synthesize(self, req, progress, cancel: CancelToken, job_id=None):
        from vani.engines import _hf_common as hf

        self.validate(req)
        for step in range(20):
            cancel.check()
            time.sleep(STEP_DELAY["s"])
            progress(int((step + 1) / 20 * 95), f"Step {step + 1} of 20")
        rng = np.random.default_rng(req.seed or 1)
        clips = [rng.uniform(-0.2, 0.2, int(44100 * req.seconds)).astype(np.float32)
                 for _ in range(req.variations)]
        wavs = hf.write_wavs(clips, 44100, job_id or "gen-test", "fake")
        return GenerationResult(wavs, 44100, req.seconds, {"engine": self.spec.id, "seed": req.seed or 1,
                                                           "seconds_taken": 0.2})

    def unload(self):
        self._loaded = False


@pytest.fixture
def app_dir(fake_exe, monkeypatch):
    from vani.core import model_manager

    registry.register(EngineSpec("fake-ui", f"{__name__}:FakeUiEngine", display_name="Fake"))
    mm = model_manager.ModelManager()
    monkeypatch.setattr(model_manager, "_instance", mm)
    yield fake_exe
    mm.release_all()
    registry.unregister("fake-ui")


@pytest.fixture
def window(qtbot, app_dir):
    from vani.ui import theme
    from vani.ui.main_window import MainWindow

    from PySide6.QtWidgets import QApplication

    theme.apply_dark(QApplication.instance())
    win = MainWindow()
    qtbot.addWidget(win)
    win.show()
    yield win
    win.runner.cancel_all()
    for j in list(win.runner.running()):
        qtbot.waitUntil(lambda j=j: j.state not in ("queued", "running"), timeout=10000)


def _pick_fake(tab):
    i = tab.engine.findData("fake-ui")
    assert i >= 0, "fake engine should be listed"
    tab.engine.setCurrentIndex(i)


def test_theme_qss_uses_only_palette_colours():
    import re

    from vani.ui import theme

    qss = theme.build_qss()
    colours = set(re.findall(r"#[0-9A-Fa-f]{6}", qss))
    allowed = {v.upper() for v in vars(theme.PALETTE).values()}
    assert colours and {c.upper() for c in colours} <= allowed


def test_window_has_six_pages_and_status(window):
    from vani.ui.main_window import PAGES

    assert window.nav.count() == len(PAGES) == 6
    assert PAGES[3:] == ("Voices", "Models", "Settings")
    for i in range(6):
        window.nav.setCurrentRow(i)
        assert window.stack.currentWidget().widget() is window.page(i)
    assert window.vram_label.text()
    assert window.disk_label.text().startswith("Free disk")


def test_generate_disables_then_saves(window, qtbot, app_dir):
    STEP_DELAY["s"] = 0.01
    tab = window.soundscape
    _pick_fake(tab)
    tab.prompt.setPlainText("test rain")
    tab.seconds.setValue(5)
    tab.variations.setValue(2)
    tab.seed.setValue(7)
    tab.generate()
    assert not tab.generate_btn.isEnabled()
    assert tab.panel.cancel_btn.isEnabled()
    qtbot.waitUntil(lambda: tab.job is None, timeout=15000)
    assert tab.generate_btn.isEnabled() and not tab.panel.cancel_btn.isEnabled()
    assert len(tab.rows) == 2 and tab.save_all_btn.isEnabled()
    saved = tab.save_all()
    assert all(p.is_file() and p.parent == app_dir / "soundscapes" for p in saved)
    assert saved[0].name.startswith("fake-ui_7_")


def test_cancel_reenables_and_keeps_nothing(window, qtbot):
    STEP_DELAY["s"] = 0.2  # 4 s in all: plenty of time to cancel
    tab = window.soundscape
    _pick_fake(tab)
    tab.prompt.setPlainText("slow")
    tab.generate()
    job_dir = tab.last_job_dir
    qtbot.waitUntil(lambda: tab.panel.bar.value() > 0, timeout=5000)
    tab.cancel()
    qtbot.waitUntil(lambda: tab.job is None, timeout=5000)
    assert tab.generate_btn.isEnabled()
    assert tab.panel.stage.text() == "Cancelled"
    assert not tab.rows
    assert job_dir is None or not job_dir.exists()
    STEP_DELAY["s"] = 0.01


def test_send_to_loop_switches_page(window, qtbot):
    tab = window.soundscape
    _pick_fake(tab)
    tab.prompt.setPlainText("to loop")
    tab.seconds.setValue(5)
    tab.variations.setValue(1)
    tab.generate()
    qtbot.waitUntil(lambda: tab.job is None, timeout=15000)
    tab.to_loop_btn.click()
    assert window.nav.currentRow() == 1
    assert len(window.loop.clips()) == 1


@pytest.mark.skipif(shutil.which("ffmpeg") is None and sys.platform == "win32", reason="needs FFmpeg")
def test_loop_build_makes_mp3_and_mp4(window, qtbot, app_dir):
    from vani.tools.make_test_audio import make_clip, make_cover

    clip = make_clip(app_dir / "soundscapes" / "c1.wav", 12, seed=1, tone=False)
    cover = make_cover(app_dir / "cover.png", 300, "T")
    loop = window.loop
    loop.add_clips([clip])
    loop.minutes.setRange(1, 120)  # 1 minute keeps the test quick
    loop.minutes.setValue(1)
    loop.title.setText("Test Track")
    loop.set_cover(cover)
    loop.mp4.setChecked(True)
    loop.build()
    assert not loop.build_btn.isEnabled() and loop.panel.cancel_btn.isEnabled()
    qtbot.waitUntil(lambda: loop.job is None, timeout=120000)
    out = app_dir / "outputs" / "Test_Track_1min.mp3"
    assert out.is_file() and out.with_suffix(".mp4").is_file()
    assert loop.build_btn.isEnabled()
    from mutagen.id3 import ID3

    tags = ID3(out)
    assert str(tags["TIT2"]) == "Test Track" and tags.getall("APIC")
    assert loop.output_path().name == "Test_Track_1min_2.mp3"  # never overwrites


def test_settings_save_roundtrip(window, app_dir):
    from vani.core import config

    page = window.settings
    page.vram.setValue(4.0)
    page.auto_purge.setChecked(False)
    assert page.save()
    cfg = config.load_config()
    assert cfg.vram_limit_gb == 4.0 and cfg.auto_purge_temp is False
    page.models_dir.setText(str(app_dir / "elsewhere"))
    assert page.models_note.isVisibleTo(page)


def test_error_dialog_copy_details(qtbot):
    from PySide6.QtWidgets import QApplication

    from vani.ui.widgets import show_error

    try:
        raise FileNotFoundError(2, "No such file", "x.wav")
    except FileNotFoundError as exc:
        dlg = show_error(None, "Test", exc)
    qtbot.addWidget(dlg)
    assert "x.wav" in dlg.message_label.text()
    dlg.copy_details()
    assert "FileNotFoundError" in QApplication.clipboard().text()


# ---- Mantras page (fake voice helper: a tone instead of a voice) ------------------

@pytest.fixture
def mantras(window, monkeypatch):
    from pathlib import Path

    from vani.engines._tts_common import HelperTtsEngine
    from vani.voice.client import VoiceHelper

    fake = [PY, str(Path(__file__).with_name("fake_voice_helper.py"))]
    monkeypatch.setattr(HelperTtsEngine, "_new_helper", lambda self: VoiceHelper(fake))
    monkeypatch.setattr(HelperTtsEngine, "check_downloaded", lambda self: None)
    window.nav.setCurrentRow(2)
    tab = window.mantras
    monkeypatch.setattr(tab, "toggle_play", lambda: None)  # no sound in tests
    return tab


def _profile_ids(tab):
    return [tab.profile.itemData(i) for i in range(tab.profile.count())]


def test_mantras_voice_profiles_follow_the_language(mantras):
    tab = mantras
    assert tab.lang_code() == "sa" and tab.title.text() == "Gayatri mantra"
    assert tab.profile.currentData() == "parler-aryan-calm" and tab.engine_id() == "indic-parler-tts"
    assert "parler-jaya-calm" not in _profile_ids(tab)
    tab.apply_preset(next(v for v in __import__("vani.text.presets", fromlist=["x"]).PRESETS if v.lang == "ta"))
    assert tab.lang_code() == "ta"
    assert tab.text.font().families()[0] == "Noto Serif Tamil"
    ids = _profile_ids(tab)
    assert ids[0] == "parler-jaya-calm" and "indicf5-parler-kavitha" in ids and "parler-aryan-calm" not in ids
    tab.profile.setCurrentIndex(tab.profile.findData("indicf5-parler-jaya"))
    assert tab.engine_id() == "indicf5" and "new preview" in tab.speed.toolTip()
    assert "verse" in tab.summary.text()


def test_mantras_preview_then_build_reuses_the_round(mantras, qtbot, app_dir):
    tab = mantras
    tab.text.setPlainText("ॐ नमः शिवाय । ॐ नमः ॥")
    tab.title.setText("Test japa")
    tab.seed.setValue(5)
    tab.preview()
    assert not tab.build_btn.isEnabled() and tab.panel.cancel_btn.isEnabled()
    qtbot.waitUntil(lambda: tab.job is None, timeout=60000)
    assert tab.round is not None and tab.round.seed == 5 and tab.preview_wav.is_file()
    assert tab.play_btn.isEnabled() and tab.retake_btn.isEnabled()
    first_round = tab.round.wav

    tab.repeats.setValue(3)
    tab.gap.setValue(1.0)
    tab.mp4.setChecked(True)
    assert tab._round_reusable()
    tab.build()
    assert tab.job.gpu is False  # no new take: FFmpeg only
    qtbot.waitUntil(lambda: tab.job is None, timeout=120000)
    out = app_dir / "outputs" / "test_japa_3x.mp3"
    assert out.is_file() and out.with_suffix(".mp4").is_file(), tab.result.text()
    assert tab.round.wav == first_round
    from mutagen.id3 import ID3

    assert str(ID3(out)["TIT2"]) == "Test japa"

    tab.profile.setCurrentIndex(tab.profile.findData("parler-aryan-chant"))
    assert not tab._round_reusable()  # another voice needs a new take


def test_mantras_cancel_keeps_nothing(mantras, qtbot):
    tab = mantras
    tab.text.setPlainText("SLOW")  # the fake helper waits 60 s on this text
    tab.preview()
    qtbot.waitUntil(lambda: "Speaking" in tab.panel.stage.text() or "Take" in tab.panel.stage.text(),
                    timeout=30000)
    tab.cancel()
    qtbot.waitUntil(lambda: tab.job is None, timeout=15000)
    assert tab.preview_btn.isEnabled() and tab.round is None
    assert tab.panel.stage.text().startswith("Cancelled")


# ---- Models page --------------------------------------------------------------

def test_models_page_test_then_delete(window, qtbot, app_dir, monkeypatch):
    from vani.core import paths
    from vani.engines.base_engine import EngineSpec
    from vani.core import model_manager

    folder = paths.custom_models_dir() / "fake-model"
    folder.mkdir(parents=True)
    (folder / "w.safetensors").write_bytes(b"x" * 4096)
    registry.register(EngineSpec("fake-mine", f"{__name__}:FakeUiEngine", local_path=str(folder),
                                 display_name="Fake mine"))
    try:
        window.nav.setCurrentRow(4)
        tab = window.models
        monkeypatch.setattr(tab, "toggle_play", lambda: None)
        tab.refresh()
        names = [tab.tree.topLevelItem(i).text(0) for i in range(tab.tree.topLevelItemCount())]
        assert names[0].startswith("AudioLDM 2") and "Fake mine  (yours)" in names
        tab.select("audioldm2-base")
        assert not tab.test_btn.isEnabled() and tab.download_btn.isEnabled()  # nothing downloaded here
        tab.select("fake-mine")
        assert tab.test_btn.isEnabled() and not tab.download_btn.isEnabled()
        STEP_DELAY["s"] = 0.01
        tab.test_selected()
        qtbot.waitUntil(lambda: tab.job is None, timeout=15000)
        assert tab.test_wav is not None and tab.test_wav.is_file()
        assert tab.panel.stage.text().startswith("Test passed")
        assert model_manager._instance.current_engine_id is None  # a test unloads the model

        from PySide6.QtWidgets import QMessageBox

        monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
        tab.delete_selected()
        assert not folder.exists() and "freed" in tab.panel.stage.text()
    finally:
        registry.unregister("fake-mine")


def test_settings_has_no_models_card(window):
    assert not hasattr(window.settings, "models_tree")


# ---- Voices page ----------------------------------------------------------------

def _tone_wav(path, seconds, sr=44100):
    import soundfile as sf

    t = np.arange(int(seconds * sr)) / sr
    a = (0.3 * np.sin(2 * np.pi * 220 * t) * ((t % 0.55) < 0.4)).astype(np.float32)
    sf.write(path, a, sr, subtype="PCM_16")
    return path


def test_voices_parler_profile_try_save_and_use(mantras, window, qtbot, app_dir):
    from vani.voice import profiles as vp

    window.nav.setCurrentRow(3)
    tab = window.voices
    tab.toggle_play = lambda *a: None
    tab.select("parler-aryan-chant")
    assert not tab.name.isEnabled() and not tab.save_btn.isEnabled() and tab.try_btn.isEnabled()
    assert "temple" in tab.description.toPlainText()
    tab.new_profile("indic-parler-tts")
    tab.name.setText("Cave chant")
    tab.description.setPlainText("{speaker} chants very slowly in a deep voice, in a cave.")
    assert tab.style.currentData() is None  # own words
    tab.speed.setValue(80)
    tab.try_it()
    qtbot.waitUntil(lambda: tab.job is None, timeout=60000)
    assert tab.try_wav is not None and tab.try_wav.is_file(), tab.panel.stage.text()
    tab.save()
    p = vp.find("Cave chant", "sa")
    assert p.description.endswith("in a cave.") and p.speed == 0.8 and p.style is None
    assert tab.current.id == p.id and tab.delete_btn.isEnabled()

    window.nav.setCurrentRow(2)
    m = window.mantras
    m.profile.setCurrentIndex(m.profile.findData(p.id))
    assert m.speed.value() == 80 and "yours" in m.profile.currentText()

    from PySide6.QtWidgets import QMessageBox

    monkey = QMessageBox.question
    QMessageBox.question = lambda *a, **k: QMessageBox.StandardButton.Yes
    try:
        window.nav.setCurrentRow(3)
        tab.delete_profile()
    finally:
        QMessageBox.question = monkey
    assert m.profile.findData(p.id) == -1
    with pytest.raises(KeyError):
        vp.get(p.id)


def test_voices_copied_voice_checks_consent_and_saves(mantras, window, qtbot, app_dir, tmp_path):
    from vani.core import paths
    from vani.voice import profiles as vp

    window.nav.setCurrentRow(3)
    tab = window.voices
    tab.toggle_play = lambda *a: None
    tab.new_profile("indicf5")
    tab.name.setText("My voice")
    tab.use_clip(_tone_wav(tmp_path / "short.wav", 3))
    assert "Too short" in tab.clip_problems.text() and not tab.save_btn.isEnabled()
    tab.use_clip(_tone_wav(tmp_path / "good.wav", 8))
    assert tab.clip_info.text().startswith("Clip ready") and not tab.save_btn.isEnabled()
    tab.transcript.setPlainText("அகர முதல எழுத்தெல்லாம்")
    assert not tab.save_btn.isEnabled() and not tab.try_btn.isEnabled()  # no consent yet
    tab.consent.setChecked(True)
    assert tab.save_btn.isEnabled() and tab.try_btn.isEnabled()
    tab.try_it()
    qtbot.waitUntil(lambda: tab.job is None, timeout=60000)
    assert tab.try_wav is not None, tab.panel.stage.text()
    assert not (paths.voices_dir() / "my-my-voice.wav").exists()  # Try it saves nothing
    tab.save()
    p = vp.get("my-my-voice")
    assert p.consent and (paths.voices_dir() / "my-my-voice.wav").is_file()
    assert vp.transcript_of(p) == "அகர முதல எழுத்தெல்லாம்"
    m = window.mantras
    assert m.profile.findData("my-my-voice") >= 0  # a copied voice speaks every language


def test_recorder_converts_samples():
    from PySide6.QtMultimedia import QAudioFormat

    from vani.ui.voices_tab import Recorder

    fmt = QAudioFormat()
    fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
    fmt.setChannelCount(2)
    data = np.array([16384, -16384, 32767, 32767], "<i2").tobytes()
    a = Recorder.to_float(data, fmt)
    assert a.shape == (2,) and a[0] == pytest.approx(0.0) and a[1] == pytest.approx(1.0, abs=1e-3)


# ---- Bring your own model -------------------------------------------------------

def test_add_model_dialog_then_edit_turn_off_remove(window, qtbot, app_dir, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from vani.core import paths
    from vani.engines import registry as reg
    from vani.ui.add_model_dialog import AddModelDialog, EditModelDialog
    from tests.test_byom import musicgen_folder

    folder = musicgen_folder(paths.custom_models_dir() / "mg-variant")
    window.nav.setCurrentRow(4)
    tab = window.models
    tested = []
    monkeypatch.setattr(type(tab), "test_selected", lambda self: tested.append(self.selected_id()))

    dlg = AddModelDialog(window.runner, tab)
    qtbot.addWidget(dlg)
    dlg.source.setText(str(paths.custom_models_dir() / "nothing-here"))
    dlg.check()
    assert "Cannot add" in dlg.problems.text() and not dlg.add_btn.isEnabled()
    dlg.source.setText(str(folder))
    dlg.check()
    assert "Type: MusicGen" in dlg.info.text() and dlg.name.text() == "Mg variant"
    assert dlg.add_btn.isEnabled() and not dlg.lang_row.isVisibleTo(dlg)
    dlg.name.setText("Stereo rain")
    monkeypatch.setattr(AddModelDialog, "exec", lambda self: (self.add(), self.result())[1])
    import vani.ui.add_model_dialog as amd

    monkeypatch.setattr(amd, "AddModelDialog", lambda runner, parent: dlg)
    tab.add_model()
    assert tested == ["my-stereo-rain"] and tab.selected_id() == "my-stereo-rain"
    assert tab.edit_btn.isVisible() and tab.toggle_btn.text() == "Turn off"
    window.nav.setCurrentRow(0)
    sound = window.soundscape
    assert sound.engine.findData("my-stereo-rain") >= 0  # offered on the Soundscapes page at once

    window.nav.setCurrentRow(4)
    tab.select("my-stereo-rain")
    tab.toggle_selected()
    assert sound.engine.findData("my-stereo-rain") == -1 and tab.toggle_btn.text() == "Turn on"
    assert tab.selected().status == "Turned off" and not tab.test_btn.isEnabled()
    tab.toggle_selected()

    monkeypatch.setattr(EditModelDialog, "exec", lambda self: (self.name.setText("Stereo rain 2"), self.save(),
                                                               self.result())[2])
    tab.edit_selected()
    assert reg.get_spec("my-stereo-rain").display_name == "Stereo rain 2"

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    tab.remove_selected()
    assert sound.engine.findData("my-stereo-rain") == -1 and folder.is_dir()
