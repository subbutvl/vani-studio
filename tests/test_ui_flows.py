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


def test_window_has_three_pages_and_status(window):
    from vani.ui.main_window import PAGES

    assert window.nav.count() == len(PAGES) == 3
    for i in range(3):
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
