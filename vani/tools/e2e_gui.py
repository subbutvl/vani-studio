"""End-to-end check through the real window (GPU + downloaded models + FFmpeg).

    python -m vani.tools.e2e_gui [--minutes 60] [--engine audioldm2-base]
    VaniStudioCLI.exe --e2e            (the same check with the built app)
    VaniStudioCLI.exe --e2e-mantra     (Mantras page: Gayatri 108x at 0.85x over rain, MP3 + MP4)
    VaniStudioCLI.exe --e2e-models     (Models page: delete IndicF5, download it again, Test it)
    VaniStudioCLI.exe --e2e-byom       (Models page: add MusicGen Stereo Small from Hugging Face, Test it,
                                        use it on the Soundscapes page; a .bin-only model is refused)
    VaniStudioCLI.exe --e2e-voices     (Voices page: a Parler voice in own words, a short recording that
                                        is refused, a copied IndicF5 voice; each used on the Mantras page)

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
    ap.add_argument("--voices", action="store_true", help="check the Voices page instead")
    ap.add_argument("--byom", action="store_true", help="check Add model instead")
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
    if a.voices:
        return _voices(win, wait_until)
    if a.byom:
        return _byom(win, wait_until)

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


def _byom(win, wait_until, repo: str = "facebook/musicgen-stereo-small") -> int:
    """Add a MusicGen variant from Hugging Face on the Models page, Test it, use it on the
    Soundscapes page; check that a .bin-only and an unknown model are refused."""
    import json

    import numpy as np
    import soundfile as sf

    from vani.core import paths
    from vani.core.model_manager import read_vram
    from vani.engines import registry
    from vani.models import byom
    from vani.ui import add_model_dialog as amd
    from vani.ui.main_window import MODELS

    ok = True
    for spec in registry.list_specs(include_disabled=True):  # a run before left one behind
        if spec.source == repo and not registry.is_builtin(spec.id):
            byom.remove(spec.id)
    win.nav.setCurrentRow(MODELS)
    tab = win.models
    tab.toggle_play = lambda: None
    vram0 = read_vram(import_torch=True)

    # refused: pickled weights only, and a model type the app has no engine for
    bad = paths.job_temp_dir("e2e-byom")
    for name, cfg, weights in (("pickled", {"model_type": "musicgen"}, "pytorch_model.bin"),
                               ("unknown", {"model_type": "whisper"}, "model.safetensors")):
        (bad / name).mkdir(exist_ok=True)
        (bad / name / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        (bad / name / weights).write_bytes(b"\0" * 64)
        dlg = amd.AddModelDialog(win.runner, tab)
        dlg.source.setText(str(bad / name))
        dlg.check()
        print(f"Refused ({name}):", dlg.problems.text().split("\n")[0], "| Add enabled:", dlg.add_btn.isEnabled())
        ok &= not dlg.add_btn.isEnabled()
        dlg.deleteLater()

    # added from its Hugging Face repo id: downloaded, checked, added, tested
    dlg = amd.AddModelDialog(win.runner, tab)
    dlg.source.setText(repo)
    t0 = time.monotonic()
    dlg.check()
    wait_until(lambda: dlg.job is None, 3600)
    print(f"Check: {time.monotonic() - t0:.0f} s |", dlg.info.text().replace("\n", " | "))
    print("Notes:", dlg.problems.text().replace("\n", " | "))
    if not dlg.add_btn.isEnabled():
        print("FAIL: the model cannot be added")
        win.close()
        return 1
    dlg.name.setText("MusicGen Stereo Small")
    dlg.exec = lambda: (dlg.add(), dlg.result())[1]
    amd.AddModelDialog = lambda runner, parent: dlg
    t1 = time.monotonic()
    tab.add_btn.click()  # Add, then the Models page tests it at once
    wait_until(lambda: tab.job is None, 900)
    eid = tab.selected_id()
    print(f"Added as {eid}; Test: {time.monotonic() - t1:.0f} s ({tab.panel.stage.text()})")
    ok &= tab.panel.stage.text().startswith("Test passed")
    vram1 = read_vram(import_torch=True)
    print(f"GPU memory before {vram0.used_gb:.2f} GB, after the test {vram1.used_gb:.2f} GB")
    ok &= vram1.used_gb <= vram0.used_gb + 0.15

    # used on the Soundscapes page
    win.nav.setCurrentRow(0)
    s = win.soundscape
    s.engine.setCurrentIndex(s.engine.findData(eid))
    ok &= s.engine.currentData() == eid
    s.prompt.setPlainText("soft tanpura drone with gentle rain, calm and meditative")
    s.seconds.setValue(15)
    s.variations.setValue(1)
    t2 = time.monotonic()
    s.generate_btn.click()
    wait_until(lambda: s.job is None, 900)
    if not s.rows:
        print("FAIL: generation produced no clips:", s.panel.stage.text())
        win.close()
        return 1
    clip = s.rows[0].path if hasattr(s.rows[0], "path") else s.rows[0]
    a, sr = sf.read(str(clip))
    stereo = float(np.sqrt(np.mean((a[:, 0] - a[:, 1]) ** 2))) if a.ndim == 2 else 0.0
    print(f"Generate: {time.monotonic() - t2:.0f} s ({s.panel.stage.text()}) -> {clip}, "
          f"{len(a) / sr:.1f} s, left-right difference {stereo:.3f} (0 = mono)")
    ok &= stereo > 0.01
    print("The model stays added; remove it on the Models page if you do not want it.")
    win.close()
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


def _models(win, wait_until, engine_id: str = "indicf5") -> int:
    from PySide6.QtWidgets import QMessageBox

    from vani.audio.storage import human
    from vani.models import catalog

    from vani.ui.main_window import MODELS

    win.nav.setCurrentRow(MODELS)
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


def _voices(win, wait_until) -> int:
    from PySide6.QtWidgets import QMessageBox

    from vani.text import presets
    from vani.ui.main_window import VOICES
    from vani.voice import profiles as vp

    QMessageBox.question = lambda *a, **k: QMessageBox.StandardButton.Yes
    ok = True
    win.nav.setCurrentRow(VOICES)
    v = win.voices
    v.toggle_play = lambda *a: None
    m = win.mantras
    m.toggle_play = lambda: None
    made = []
    import shutil

    from vani.core import paths

    keep = paths.runtime_dir("outputs") / "voices-check"  # to listen to afterwards
    keep.mkdir(parents=True, exist_ok=True)

    def kept(wav, name: str) -> None:
        if wav is not None and wav.is_file():
            shutil.copyfile(wav, keep / name)

    def preview(profile_id: str, label: str):
        win.nav.setCurrentRow(2)
        m.profile.setCurrentIndex(m.profile.findData(profile_id))
        m.seed.setValue(108)
        t0 = time.monotonic()
        m.preview_btn.click()
        wait_until(lambda: m.job is None, 900)
        good = m.preview_wav is not None and m.round is not None and m.round.key[2] == profile_id
        print(f"{label}: Mantras preview {time.monotonic() - t0:.0f} s, speed {m.speed_value():.2f}x "
              f"({m.panel.stage.text()})")
        kept(m.preview_wav, f"{label.lower().replace(' ', '_')}_mantras_preview.wav")
        return good

    # 1. A Parler voice in your own words
    v.filter.setCurrentIndex(v.filter.findData("sa"))
    v.new_profile("indic-parler-tts")
    v.name.setText("E2E temple chant")
    v.description.setPlainText("{speaker} chants very slowly in a deep, steady voice with a slight echo, like a "
                               "priest in a stone temple hall. Very clear audio, no background noise.")
    v.speed.setValue(80)
    t0 = time.monotonic()
    v.try_btn.click()
    wait_until(lambda: v.job is None, 900)
    print(f"Parler voice: Try it {time.monotonic() - t0:.0f} s ({v.panel.stage.text()})")
    ok &= v.try_wav is not None
    kept(v.try_wav, "parler_voice_try_it.wav")
    v.save_btn.click()
    parler = vp.find("E2E temple chant", "sa")
    made.append(parler.id)
    m.apply_preset(presets.PRESETS[0])
    ok &= preview(parler.id, "Parler voice") and m.speed_value() == 0.8

    # 2. A recording of a quiet room is refused with a reason
    win.nav.setCurrentRow(VOICES)
    v.new_profile("indicf5")
    v.record_btn.click()
    wait_until(lambda: v.recorder.running, 10)
    wait_until(lambda: False if v.recorder.running and len(v.recorder.chunks) < 20 else True, 10)
    v.record_btn.click()  # stop
    wait_until(lambda: v.clip is not None, 30)
    print("Short recording:", v.clip_info.text(), "|", v.clip_problems.text().replace("\n", " | "))
    ok &= v.clip_check is not None and not v.clip_check.ok and not v.save_btn.isEnabled()

    # 3. A copied voice from a clip (Parler's Jaya reading Thirukkural 1 and 2 stands in for you)
    ta = next(p for p in presets.PRESETS if p.lang == "ta")
    kurals = ta.text + " ।\nகற்றதனால் ஆய பயனென்கொல் வாலறிவன்\nநற்றாள் தொழாஅர் எனின் ॥"
    win.nav.setCurrentRow(2)
    m.apply_preset(ta)
    m.text.setPlainText(kurals)
    m.whole_verse.setChecked(False)
    m.profile.setCurrentIndex(m.profile.findData("parler-jaya-calm"))
    m.seed.setValue(108)
    m.preview_btn.click()
    wait_until(lambda: m.job is None, 900)
    src = m.round.wav if m.round else None
    print("Clip to copy:", src, f"{m.round.seconds:.1f} s" if m.round else "")
    win.nav.setCurrentRow(VOICES)
    v.new_profile("indicf5")
    v.name.setText("E2E copied voice")
    v.use_clip(src)
    v.transcript.setPlainText(" ".join(kurals.replace("।", " ").replace("॥", " ").split()))
    v.lang.setCurrentIndex(v.lang.findData("ta"))
    print("Clip check:", v.clip_info.text(), "|", v.clip_problems.text().replace("\n", " | "))
    ok &= not v.try_btn.isEnabled()  # no consent yet
    v.consent.setChecked(True)
    if not v.try_btn.isEnabled():
        print("FAIL: the clip cannot be used")
        win.close()
        return 1
    t0 = time.monotonic()
    v.try_btn.click()
    wait_until(lambda: v.job is None, 900)
    print(f"Copied voice: Try it {time.monotonic() - t0:.0f} s ({v.panel.stage.text()})")
    ok &= v.try_wav is not None
    kept(src, "copied_voice_source_clip.wav")
    kept(v.try_wav, "copied_voice_try_it.wav")
    v.save_btn.click()
    copied = vp.find("E2E copied voice")
    made.append(copied.id)
    m.apply_preset(ta)  # Thirukkural 1 in the copied voice
    ok &= preview(copied.id, "Copied voice")
    print("Samples to listen to:", keep)

    win.nav.setCurrentRow(VOICES)
    for pid in made:  # leave no test voices behind
        v.filter.setCurrentIndex(0)
        v.select(pid)
        v.delete_profile()
    left = [p.id for p in vp.list_profiles() if p.id in made]
    print("Test voices removed:", not left)
    ok &= not left
    from vani.core.model_manager import read_vram

    print("Engine loaded after:", win._mm().current_engine_id if win._mm() else None,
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
