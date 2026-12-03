"""End-to-end check through the real window (GPU + downloaded models + FFmpeg).

    python -m vani.tools.e2e_gui [--minutes 60] [--engine audioldm2-base]
    VaniStudioCLI.exe --e2e            (the same check with the built app)
    VaniStudioCLI.exe --e2e-mantra     (Mantras page: Gayatri 108x at 0.85x over rain, MP3 + MP4)
    VaniStudioCLI.exe --e2e-models     (Models page: delete IndicF5, download it again, Test it)

Presses the same buttons a person would: Rain preset -> Generate (20 s) ->
Use in Loop Extender -> cover + MP4 -> Build track. Prints timings, peak GPU
memory and the files made. Writes into the normal soundscapes/ and outputs/.
"""

from __future__ import annotations

import argparse
import sys
import time



def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=int, default=60)
    ap.add_argument("--engine", default="audioldm2-base")
    ap.add_argument("--mantra", action="store_true", help="check the Mantras page instead")
    ap.add_argument("--models", action="store_true", help="check the Models page instead")
    a = ap.parse_args(argv)

    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication

    from vani.core import config, paths
    from vani.core.logging_setup import setup_logging
    from vani.ui import theme
    from vani.ui.main_window import MainWindow
    from vani.ui.soundscape_tab import PRESETS

    paths.ensure_dirs()
    setup_logging()
    config.apply_cache_env()
    app = QApplication.instance() or QApplication(sys.argv[:1])
    theme.apply_dark(app)
    win = MainWindow()
    win.show()

    def wait_until(cond, timeout_s: float) -> None:
        end = time.monotonic() + timeout_s
        while not cond():
            if time.monotonic() > end:
                raise TimeoutError("timed out")
            loop = QEventLoop()
            QTimer.singleShot(100, loop.quit)
            loop.exec()

    if a.mantra:
        return _mantra(win, wait_until)
    if a.models:
        return _models(win, wait_until)

    tab = win.soundscape
    tab.apply_preset(PRESETS[0])
    tab.engine.setCurrentIndex(tab.engine.findData(a.engine))
    tab.seconds.setValue(20)
    tab.variations.setValue(1)
    t0 = time.monotonic()
    tab.generate_btn.click()
    wait_until(lambda: tab.job is None, 900)
    if not tab.rows:
        print("FAIL: generation produced no clips:", tab.panel.stage.text())
        return 1
    print(f"Generate: {time.monotonic() - t0:.1f} s ({tab.panel.stage.text()})")
    print("Status bar:", win.vram_label.text(), "|", win.engine_label.text())
    tab.to_loop_btn.click()

    loop = win.loop
    from vani.tools.make_test_audio import make_cover

    cover = make_cover(paths.runtime_dir("temp") / "e2e_cover.png", 1400, "Rain")
    loop.title.setText("E2E Rain")
    loop.minutes.setValue(a.minutes)
    loop.set_cover(cover)
    loop.mp4.setChecked(True)
    t1 = time.monotonic()
    loop.build_btn.click()
    wait_until(lambda: loop.job is None, 1800)
    print(f"Loop + MP4: {time.monotonic() - t1:.1f} s ({loop.panel.stage.text()})")
    print(loop.result.text())
    ok = loop.last_output is not None and loop.last_output.is_file()
    win.close()
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


def _models(win, wait_until, engine_id: str = "indicf5") -> int:
    from PySide6.QtWidgets import QMessageBox

    from vani.audio.storage import human
    from vani.models import catalog

    win.nav.setCurrentRow(3)
    tab = win.models
    tab.toggle_play = lambda: None
    tab.select(engine_id)
    before = tab.selected()
    print(f"{before.name}: {before.status}, {human(before.size_bytes)}")
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)  # the confirm
    if before.size_bytes:
        tab.delete_btn.click()
        print("After delete:", catalog.row(engine_id).status, "|", tab.panel.stage.text())
    tab.select(engine_id)
    t0 = time.monotonic()
    tab.download_btn.click()
    wait_until(lambda: tab.job is None, 3600)
    after = catalog.row(engine_id)
    print(f"Download: {time.monotonic() - t0:.0f} s -> {after.status}, {human(after.size_bytes)} "
          f"(was {human(before.size_bytes)})")
    tab.select(engine_id)
    t1 = time.monotonic()
    tab.test_btn.click()
    wait_until(lambda: tab.job is None, 900)
    print(f"Test: {time.monotonic() - t1:.0f} s ({tab.panel.stage.text()}), clip {tab.test_wav}")
    from vani.core.model_manager import read_vram

    ok = after.ready and tab.test_wav is not None and tab.panel.stage.text().startswith("Test passed")
    print("Engine loaded after the test:", win._mm().current_engine_id if win._mm() else None,
          "| GPU:", read_vram().summary())
    win.close()
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


def _mantra(win, wait_until) -> int:
    from vani.audio import ffmpeg_tools
    from vani.core import paths

    win.nav.setCurrentRow(2)
    tab = win.mantras
    tab.toggle_play = lambda: None  # no sound during the check
    tab.seed.setValue(108)
    tab.speed.setValue(85)
    tab.repeats.setValue(108)
    beds = sorted(paths.runtime_dir("soundscapes").glob("*rain*.wav"))
    if beds:
        tab.bed.setCurrentIndex(tab.bed.findData(str(beds[0])))
    tab.mp4.setChecked(True)
    t0 = time.monotonic()
    tab.preview_btn.click()
    wait_until(lambda: tab.job is None, 900)
    if tab.preview_wav is None:
        print("FAIL: preview made nothing:", tab.panel.stage.text())
        return 1
    print(f"Preview: {time.monotonic() - t0:.1f} s ({tab.panel.stage.text()})")
    t1 = time.monotonic()
    tab.build_btn.click()
    reused = tab.job is not None and not tab.job.gpu
    wait_until(lambda: tab.job is None, 1800)
    print(f"Build: {time.monotonic() - t1:.1f} s, round reused: {reused} ({tab.panel.stage.text()})")
    print(tab.result.text())
    out = tab.last_output
    ok = out is not None and out.is_file() and out.with_suffix(".mp4").is_file()
    if ok:
        m = ffmpeg_tools.loudnorm_measure(out)
        print(f"Loudness {m['input_i']} LUFS, true peak {m['input_tp']} dBTP, "
              f"bed: {beds[0].name if beds else 'none'}")
    win.close()
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
