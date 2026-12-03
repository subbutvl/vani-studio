"""Module 3.4 (part): Models page: every engine, what is on disk, download, test, delete.

Replaces Settings' "Models and disk use" card. Reading the list needs no torch
and no network; Download uses the network for that job only, Test loads the
model in a GPU job and unloads it afterwards.
"""

from __future__ import annotations

import logging
import os
import shutil
import uuid
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QHeaderView, QMessageBox, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from vani.core import paths
from vani.core.cancel import scaled
from vani.ui.widgets import JobPanel, button, card, label, show_error

log = logging.getLogger(__name__)

COLUMNS = ("Model", "For", "Status", "On disk", "GPU memory", "Licence", "Source")
TEST_TEXT = {"sa": "ॐ नमः शिवाय ॥", "hi": "ॐ जय जगदीश हरे ।", "ta": "அகர முதல எழுத்தெல்லாம்."}
TEST_PROMPT = "gentle rain on leaves, calm"


class ModelsTab(QWidget):
    models_changed = Signal()  # added, removed, turned on or off, downloaded or deleted

    def __init__(self, runner, model_manager_factory=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("page")
        self.runner = runner
        self._mm_factory = model_manager_factory
        self.job = None
        self.rows = []
        self.test_wav: Path | None = None
        self.player = None
        self._build()
        self.refresh()

    # ---------- layout ----------
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 24, 28, 20)
        outer.setSpacing(14)
        outer.addWidget(label("Models", "heading"))
        outer.addWidget(label("Every AI model the app can use, what it takes on disk and on the GPU, and its "
                              "licence. Download, test or delete each one here.", "muted", wrap=True))

        box, lay = card()
        head = QHBoxLayout()
        head.addWidget(label("Models", "subheading"))
        head.addStretch(1)
        self.refresh_btn = button("Refresh", "secondary")
        self.refresh_btn.clicked.connect(self.refresh)
        self.add_btn = button("Add model...", "secondary",
                              "Your own AudioLDM 2, MusicGen or Parler-TTS model: a folder or a Hugging Face repo")
        self.add_btn.clicked.connect(self.add_model)
        head.addWidget(self.add_btn)
        head.addWidget(self.refresh_btn)
        lay.addLayout(head)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(list(COLUMNS))
        self.tree.setRootIsDecorated(False)
        self.tree.setMinimumHeight(190)
        self.tree.setAlternatingRowColors(False)
        hdr = self.tree.header()
        hdr.setStretchLastSection(True)
        for i in range(len(COLUMNS) - 1):
            hdr.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.currentItemChanged.connect(lambda *_: self._sync())
        lay.addWidget(self.tree)
        self.detail = label("", "muted", wrap=True)
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.detail)

        actions = QHBoxLayout()
        self.download_btn = button("Download", "primary")
        self.download_btn.clicked.connect(self.download_selected)
        self.test_btn = button("Test", "secondary", "Load the model, make a short clip, then unload it")
        self.test_btn.clicked.connect(self.test_selected)
        self.play_btn = button("Play test", "secondary")
        self.play_btn.clicked.connect(self.toggle_play)
        self.delete_btn = button("Delete...", "secondary")
        self.delete_btn.clicked.connect(self.delete_selected)
        self.folder_btn = button("Open folder", "secondary")
        self.folder_btn.clicked.connect(self.open_selected_folder)
        self.terms_btn = button("Accept terms...", "secondary",
                                "Open the model's Hugging Face page, where its terms are accepted once")
        self.terms_btn.clicked.connect(self.open_terms)
        for b in (self.download_btn, self.test_btn, self.play_btn, self.delete_btn, self.folder_btn,
                  self.terms_btn):
            actions.addWidget(b)
        actions.addStretch(1)
        self.edit_btn = button("Edit...", "secondary", "Rename it, or change the languages a voice model speaks")
        self.edit_btn.clicked.connect(self.edit_selected)
        self.toggle_btn = button("Turn off", "secondary", "Hide it from the other pages without removing it")
        self.toggle_btn.clicked.connect(self.toggle_selected)
        self.remove_btn = button("Remove", "secondary", "Take it out of the app; its files stay (Delete removes them)")
        self.remove_btn.clicked.connect(self.remove_selected)
        for b in (self.edit_btn, self.toggle_btn, self.remove_btn):
            actions.addWidget(b)
        lay.addLayout(actions)
        self.panel = JobPanel(pausable=False)
        self.panel.cancel_clicked.connect(self.cancel)
        lay.addWidget(self.panel)
        outer.addWidget(box)

        box, lay = card()
        lay.addWidget(label("Hugging Face sign-in", "subheading"))
        lay.addWidget(label("The two voice models are gated: download them once after signing in and "
                            "accepting their terms. The sign-in opens Hugging Face's own prompt in a separate "
                            "window; Vani Studio never sees or stores the token.", "muted", wrap=True))
        row = QHBoxLayout()
        self.signin_state = label("", "mono")
        self.signin_btn = button("Sign in to Hugging Face...", "secondary")
        self.signin_btn.clicked.connect(self.sign_in)
        row.addWidget(self.signin_state)
        row.addSpacing(12)
        row.addWidget(self.signin_btn)
        row.addStretch(1)
        lay.addLayout(row)
        outer.addWidget(box)

        box, lay = card()
        lay.addWidget(label("Disk use", "subheading"))
        self.storage_note = label("", "mono", wrap=True)
        lay.addWidget(self.storage_note)
        self.dup_note = label("", "warning", wrap=True)
        lay.addWidget(self.dup_note)
        row = QHBoxLayout()
        self.adopt_btn = button("Move into the models folder", "secondary",
                                "Move models from the default Hugging Face cache, so nothing is downloaded twice")
        self.adopt_btn.clicked.connect(self.adopt_cache)
        self.clear_temp_btn = button("Clear temporary files", "secondary")
        self.clear_temp_btn.clicked.connect(self.clear_temp)
        self.open_models_btn = button("Open models folder", "secondary")
        self.open_models_btn.clicked.connect(lambda: self._open(paths.models_dir()))
        for b in (self.adopt_btn, self.clear_temp_btn, self.open_models_btn):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(label("The sound models (AudioLDM 2, MusicGen) are for non-commercial use only. "
                            "The voice models allow commercial use; IndicF5 only with voices you have "
                            "permission to copy. See docs/MODELS.md.", "muted", wrap=True))
        outer.addWidget(box)
        outer.addStretch(1)

    # ---------- list ----------
    def refresh(self) -> None:
        from vani.audio import storage  # noqa: PLC0415
        from vani.models import catalog  # noqa: PLC0415

        keep = self.selected_id()
        self.rows = catalog.catalog()
        self.tree.clear()
        for r in self.rows:
            size = storage.human(r.size_bytes) if r.size_bytes else (f"~{r.download_gb:.1f} GB to download"
                                                                     if r.download_gb else "")
            vram = f"{r.est_vram_gb:.1f} GB" if r.est_vram_gb else "?"
            item = QTreeWidgetItem([r.name + ("" if r.builtin else "  (yours)"), r.kind_name, r.status, size,
                                    vram, r.licence.split(" (")[0], r.source])
            item.setData(0, Qt.ItemDataRole.UserRole, r.engine_id)
            item.setToolTip(5, r.licence)
            item.setToolTip(2, r.problem or r.status)
            for col in (3, 4):
                item.setTextAlignment(col, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.tree.addTopLevelItem(item)
            if r.engine_id == keep:
                self.tree.setCurrentItem(item)
        if self.tree.currentItem() is None and self.tree.topLevelItemCount():
            self.tree.setCurrentItem(self.tree.topLevelItem(0))

        signed = catalog.hf_signed_in()
        self.signin_state.setText("Signed in" if signed else "Not signed in")
        self.signin_btn.setText("Sign in again..." if signed else "Sign in to Hugging Face...")
        total = sum(r.size_bytes for r in self.rows)
        self.storage_note.setText(
            f"Models: {storage.human(total)} in {paths.models_dir()}\n"
            f"Temp files: {storage.human(storage.temp_usage())}    "
            f"Free disk: {storage.human(storage.disk_free(paths.models_dir()))}")
        dup = catalog.duplicate_cache()
        self.dup_note.setText(f"{len(dup)} model(s) sit in the default Hugging Face cache "
                              f"({paths.default_hf_cache()}), unused: {', '.join(dup)}." if dup else "")
        self.dup_note.setVisible(bool(dup))
        self.adopt_btn.setVisible(bool(dup))
        self._sync()

    def selected_id(self) -> str | None:
        item = self.tree.currentItem()
        return item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None

    def selected(self):
        eid = self.selected_id()
        return next((r for r in self.rows if r.engine_id == eid), None)

    def select(self, engine_id: str) -> None:
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            if item.data(0, Qt.ItemDataRole.UserRole) == engine_id:
                self.tree.setCurrentItem(item)
                return
        raise KeyError(engine_id)

    def _sync(self) -> None:
        from vani.models import catalog  # noqa: PLC0415

        r = self.selected()
        busy = self.job is not None
        others_busy = bool(self.runner.running()) and not busy
        can_download = r is not None and r.builtin and not r.ready and r.status != catalog.BROKEN
        self.download_btn.setEnabled(can_download and not busy)
        self.download_btn.setText("Resume download" if r is not None and r.status == catalog.PARTLY else "Download")
        self.test_btn.setEnabled(r is not None and r.ready and not busy)
        self.play_btn.setEnabled(self.test_wav is not None and not busy)
        self.delete_btn.setEnabled(r is not None and r.size_bytes > 0 and not busy and not others_busy)
        self.delete_btn.setToolTip("Wait for the running job to finish" if others_busy else "")
        self.folder_btn.setEnabled(r is not None and any(f.is_dir() for f in r.folders))
        self.terms_btn.setVisible(r is not None and r.gated)
        own = r is not None and not r.builtin
        for b in (self.edit_btn, self.toggle_btn, self.remove_btn):
            b.setVisible(own)
            b.setEnabled(own and not busy and not others_busy)
        self.toggle_btn.setText("Turn on" if own and not r.enabled else "Turn off")
        for b in (self.refresh_btn, self.adopt_btn, self.clear_temp_btn, self.signin_btn, self.add_btn):
            b.setEnabled(not busy)
        if r is None:
            self.detail.setText("")
            return
        lines = [f"{r.name}: {r.status}."]
        if r.problem:
            lines.append(r.problem)
        if r.status == catalog.NEEDS_SIGN_IN:
            lines.append("Sign in to Hugging Face below and accept the model's terms on its page "
                         "(Accept terms...), then press Download.")
        if r.ready and r.est_vram_gb:
            lines.append(f"Needs about {r.est_vram_gb:.1f} GB of GPU memory while in use.")
        if r.status == catalog.TURNED_OFF:
            lines.append("Turned off: the other pages do not offer it. Press Turn on to use it again.")
        if not r.builtin and r.languages:
            from vani.text import indic  # noqa: PLC0415

            lines.append("Speaks " + ", ".join(indic.LANGS.get(x, x) for x in r.languages) + ".")
        self.detail.setText(" ".join(lines))

    # ---------- actions ----------
    def _model_manager(self):
        if self._mm_factory is not None:
            return self._mm_factory()
        from vani.core.model_manager import get_model_manager  # noqa: PLC0415

        return get_model_manager()

    def download_selected(self) -> None:
        from vani.models import catalog  # noqa: PLC0415

        r = self.selected()
        if r is None:
            return
        eid = r.engine_id

        def work(progress, cancel):
            catalog.download(eid, progress, cancel, log=progress.log)
            return eid

        self._submit(work, f"Download {r.name}", gpu=False, done=self._download_done,
                     cancel_note="Stopping after the current file...")

    def test_selected(self) -> None:
        r = self.selected()
        if r is None:
            return
        self.stop_playback()
        eid, kind = r.engine_id, r.kind
        mm_factory = self._model_manager
        job_tag = f"test-{uuid.uuid4().hex[:8]}"

        def work(progress, cancel):
            from vani.engines.base_engine import GenerationRequest, TtsRequest  # noqa: PLC0415

            mm = mm_factory()
            progress(2, "Loading the model")
            try:
                engine = mm.acquire(eid)
                cancel.check()
                if kind == "tts":
                    langs = getattr(engine, "speaks", getattr(engine, "languages", ()))
                    lang = next((x for x in langs if x in TEST_TEXT), "hi")
                    res = engine.synthesize(TtsRequest(TEST_TEXT[lang], lang, seed=1), scaled(progress, 30, 95),
                                            cancel, job_id=job_tag)
                    wav = res.wav_path
                else:
                    res = engine.synthesize(GenerationRequest(TEST_PROMPT, 5.0, 1, seed=1),
                                            scaled(progress, 30, 95), cancel)
                    wav = res.wav_paths[0]
                peak = res.meta.get("peak_vram_gb")
            finally:
                mm.release_all()  # a test hands the GPU back at once
            progress(100, "Done")
            return Path(wav), peak

        self._submit(work, f"Test {r.name}", gpu=True, done=self._test_done)

    def _submit(self, work, name: str, gpu: bool, done, cancel_note: str = "Cancelling...") -> None:
        self._cancel_note = cancel_note
        self.job = self.runner.submit(work, name=name, gpu=gpu)
        sig = self.job.signals
        sig.progress.connect(self.panel.update_progress)
        sig.log.connect(log.info)
        sig.finished.connect(done)
        sig.failed.connect(self._on_failed)
        sig.cancelled.connect(self._on_cancelled)
        self.panel.set_running(True)
        self.panel.update_progress(0, "Waiting for the GPU (another job is using it)"
                                   if self.job.state == "queued" else "Starting")
        self._sync()

    def _download_done(self, eid) -> None:
        self.job = None
        self.panel.finish("Downloaded")
        log.info("Downloaded %s", eid)
        self.refresh()
        self.models_changed.emit()

    # ---------- your own models ----------
    def add_model(self) -> None:
        from vani.ui.add_model_dialog import AddModelDialog  # noqa: PLC0415

        dlg = AddModelDialog(self.runner, self)
        if dlg.exec() != QDialog.DialogCode.Accepted or dlg.spec is None:
            return
        self.refresh()
        self.select(dlg.spec.id)
        self.models_changed.emit()
        self.test_selected()  # load it once now, so a model that does not run is found at once

    def edit_selected(self) -> None:
        from vani.ui.add_model_dialog import EditModelDialog  # noqa: PLC0415

        r = self.selected()
        if r is None or r.builtin:
            return
        if EditModelDialog(r, self).exec() == QDialog.DialogCode.Accepted:
            self.refresh()
            self.models_changed.emit()

    def toggle_selected(self) -> None:
        from vani.models import byom  # noqa: PLC0415

        r = self.selected()
        if r is None or r.builtin:
            return
        mm = self._model_manager()
        if r.enabled and mm.current_engine_id == r.engine_id:
            mm.release_all()
        byom.set_enabled(r.engine_id, not r.enabled)
        log.info("%s %s", "Turned off" if r.enabled else "Turned on", r.engine_id)
        self.refresh()
        self.models_changed.emit()

    def remove_selected(self) -> None:
        from vani.models import byom  # noqa: PLC0415

        r = self.selected()
        if r is None or r.builtin:
            return
        answer = QMessageBox.question(self, f"Remove {r.name}?",
                                      "It will no longer be offered in the app. Its files stay where they are; "
                                      "press Delete... first if you also want them gone.")
        if answer != QMessageBox.StandardButton.Yes:
            return
        mm = self._model_manager()
        if mm.current_engine_id == r.engine_id:
            mm.release_all()
        try:
            byom.remove(r.engine_id)
        except (KeyError, OSError) as exc:
            show_error(self, "Could not remove the model", exc)
            return
        log.info("Removed %s from the registry", r.engine_id)
        self.panel.finish(f"Removed {r.name}", full=False)
        self.refresh()
        self.models_changed.emit()

    def _test_done(self, result) -> None:
        wav, peak = result
        self.job = None
        self.test_wav = wav
        self.panel.finish("Test passed" + (f", peak GPU memory {peak:.2f} GB" if peak else ""))
        self._sync()
        self.toggle_play()

    def _on_failed(self, _tb: str) -> None:
        job, self.job = self.job, None
        self.panel.finish("Failed", full=False)
        self.refresh()
        show_error(self, f"{job.name if job else 'The job'} failed", job.error if job else None)

    def _on_cancelled(self) -> None:
        self.job = None
        self.panel.finish("Cancelled. A download resumes where it stopped.", full=False)
        self.refresh()

    def cancel(self) -> None:
        if self.job is not None:
            self.runner.cancel(self.job.id)
            self.panel.stage.setText(self._cancel_note)

    def delete_selected(self) -> None:
        from vani.audio.storage import human  # noqa: PLC0415
        from vani.models import catalog  # noqa: PLC0415

        r = self.selected()
        if r is None or not r.size_bytes:
            return
        if self.runner.running():
            show_error(self, "A job is running", message="Wait for it to finish, then delete the model.")
            return
        what = "Its files" if r.builtin else "Its folder"
        again = " You can download it again here any time." if r.builtin else ""
        answer = QMessageBox.question(self, f"Delete {r.name}?",
                                      f"{what} ({human(r.size_bytes)}) will be deleted for good.{again}")
        if answer != QMessageBox.StandardButton.Yes:
            return
        mm = self._model_manager()
        try:
            if mm.current_engine_id == r.engine_id:
                mm.release_all()
            freed = catalog.delete(r.engine_id, mm.current_engine_id)
        except Exception as exc:  # noqa: BLE001
            show_error(self, "Could not delete the model", exc)
            return
        log.info("Deleted %s (%s freed)", r.engine_id, human(freed))
        self.panel.finish(f"Deleted {r.name}: {human(freed)} freed", full=False)
        self.refresh()
        self.models_changed.emit()

    def open_selected_folder(self) -> None:
        r = self.selected()
        if r is not None:
            folder = next((f for f in r.folders if f.is_dir()), None)
            if folder is not None:
                self._open(folder)

    def open_terms(self) -> None:
        from vani.models import catalog  # noqa: PLC0415

        r = self.selected()
        if r is not None and r.gated:
            QDesktopServices.openUrl(QUrl(catalog.model_page(r.engine_id)))

    def sign_in(self) -> None:
        from vani.models import catalog  # noqa: PLC0415

        try:
            catalog.open_hf_login()
        except OSError as exc:
            show_error(self, "Could not open the sign-in window", exc)
            return
        self.signin_state.setText("Finish signing in in the new window, then press Refresh")

    def adopt_cache(self) -> None:
        from vani.audio import storage  # noqa: PLC0415

        if self.runner.running():
            show_error(self, "A job is running", message="Wait for it to finish first.")
            return
        try:
            moved = storage.adopt_default_cache()
        except OSError as exc:
            show_error(self, "Could not move the models", exc)
            return
        log.info("Moved into the models folder: %s", ", ".join(moved) or "nothing")
        self.refresh()

    def clear_temp(self) -> None:
        if self.runner.running():
            show_error(self, "A job is running", message="Wait for it to finish, then clear the temporary files.")
            return
        self.stop_playback()
        self.test_wav = None
        temp = paths.runtime_dir("temp")
        if temp.is_dir():
            for child in temp.iterdir():
                if child.is_dir():
                    shutil.rmtree(child, ignore_errors=True)
                else:
                    child.unlink(missing_ok=True)
        log.info("Temporary files cleared")
        self.refresh()

    def _open(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            os.startfile(str(folder))  # noqa: S606
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    # ---------- playback ----------
    def toggle_play(self) -> None:
        if self.player is not None and self.play_btn.text() == "Stop":
            self.stop_playback()
            return
        if self.test_wav is None or not self.test_wav.is_file():
            return
        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer  # noqa: PLC0415
        except ImportError as exc:
            show_error(self, "Cannot play audio", exc)
            return
        if self.player is None:
            self.player = QMediaPlayer(self)
            self.audio_out = QAudioOutput(self)
            self.audio_out.setVolume(0.8)
            self.player.setAudioOutput(self.audio_out)
            self.player.playbackStateChanged.connect(self._on_play_state)
        self.player.setSource(QUrl.fromLocalFile(str(self.test_wav)))
        self.player.play()
        self.play_btn.setText("Stop")

    def stop_playback(self) -> None:
        if self.player is not None:
            self.player.stop()
            self.player.setSource(QUrl())
        self.play_btn.setText("Play test")

    def _on_play_state(self, state) -> None:
        from PySide6.QtMultimedia import QMediaPlayer  # noqa: PLC0415

        if state == QMediaPlayer.PlaybackState.StoppedState:
            self.play_btn.setText("Play test")

    def shutdown(self) -> None:
        self.stop_playback()


__all__ = ["ModelsTab"]
