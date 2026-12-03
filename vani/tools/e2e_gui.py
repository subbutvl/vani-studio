"""End-to-end check through the real window (GPU + downloaded models + FFmpeg).

    python -m vani.tools.e2e_gui [--minutes 60] [--engine audioldm2-base]
    VaniStudioCLI.exe --e2e            (the same check with the built app)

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


if __name__ == "__main__":
    sys.exit(main())
