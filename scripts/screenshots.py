"""Save screenshots of every page for docs/USER_GUIDE.md.

    python scripts\\screenshots.py              # -> docs\\images\\*.png
    python scripts\\screenshots.py OUT_DIR

Uses the real window and theme, with example inputs filled in. No GPU work runs.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / "docs" / "images"
    out.mkdir(parents=True, exist_ok=True)
    from PySide6.QtWidgets import QApplication

    from vani.core import config
    from vani.ui import theme
    from vani.ui.main_window import MainWindow
    from vani.ui.soundscape_tab import PRESETS

    config.apply_cache_env()
    app = QApplication(sys.argv[:1])
    theme.apply_dark(app)
    win = MainWindow()
    win.resize(1180, 880)
    win.show()

    def snap(name: str) -> None:
        for _ in range(10):
            app.processEvents()
        path = out / f"{name}.png"
        win.grab().save(str(path))
        print(path)

    tab = win.soundscape
    tab.apply_preset(PRESETS[0])
    rain = sorted((REPO / "soundscapes").glob("audioldm2-base_*rain*.wav"))[:2]
    if rain:  # show what finished results look like, using clips made earlier
        from vani.engines.base_engine import GenerationResult

        tab._on_finished(GenerationResult(rain, 44100, 20.0, {
            "engine": "audioldm2-base", "seed": 1115872355, "seconds_taken": 16.2, "peak_vram_gb": 2.79}))
    snap("soundscapes")
    win.nav.setCurrentRow(1)
    loop = win.loop
    clips = sorted((REPO / "soundscapes").glob("*.wav"))[:2]
    loop.add_clips(clips)
    loop.title.setText("Monsoon Rain for Sleep")
    cover = REPO / "temp" / "screenshot_cover.png"
    if not cover.exists():
        from vani.tools.make_test_audio import make_cover

        cover.parent.mkdir(exist_ok=True)
        make_cover(cover, 600, "Rain")
    loop.set_cover(cover)
    loop.mp4.setChecked(True)
    snap("loop_extender")
    win.nav.setCurrentRow(2)
    m = win.mantras
    tanpura = sorted((REPO / "soundscapes").glob("*tanpura*.wav"))
    if tanpura:
        m.bed.setCurrentIndex(max(0, m.bed.findData(str(tanpura[0]))))
    m.mp4.setChecked(True)
    snap("mantras")
    bar = win._scrolls[2].verticalScrollBar()
    bar.setValue(bar.maximum())
    snap("mantras_track")
    win.nav.setCurrentRow(3)
    v = win.voices
    v.new_profile("indic-parler-tts")
    v.name.setText("Temple chant (Aryan)")
    v.description.setPlainText("{speaker} chants very slowly in a deep, steady voice with a slight echo, like a "
                               "priest in a stone temple hall. Very clear audio, no background noise.")
    v.speed.setValue(80)
    snap("voices")
    v.filter.setCurrentIndex(v.filter.findData("ta"))
    v.select("indicf5-parler-jaya")
    bar = win._scrolls[3].verticalScrollBar()
    bar.setValue(bar.maximum())
    snap("voices_copied")
    win.nav.setCurrentRow(4)
    win.models.select("indic-parler-tts")
    snap("models")
    snaps = sorted((REPO / "models" / "hf" / "hub" / "models--facebook--musicgen-stereo-small" / "snapshots").glob("*"))
    if snaps:  # the Add model dialog, checked (python -m vani.models.byom facebook/musicgen-stereo-small)
        from vani.ui.add_model_dialog import AddModelDialog

        dlg = AddModelDialog(win.runner, win)
        dlg.source.setText("facebook/musicgen-stereo-small")
        from vani.models import byom

        dlg._show(byom.inspect(snaps[-1], "facebook/musicgen-stereo-small", "facebook/musicgen-stereo-small"))
        dlg.name.setText("MusicGen Stereo Small")
        dlg.show()
        for _ in range(10):
            app.processEvents()
        dlg.grab().save(str(out / "add_model.png"))
        print(out / "add_model.png")
        dlg.close()
    win.nav.setCurrentRow(5)
    snap("settings")
    win.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
