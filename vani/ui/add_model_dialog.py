"""Module 3.4 (part): Add model dialog (bring your own model) and its small Edit dialog.

Pick a folder or type a Hugging Face repo id, press Check: the app works out
the model type, reads its licence, estimates its GPU memory and refuses what
it cannot run safely (see vani/models/byom.py). Add writes the registry entry.
"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit,
                               QVBoxLayout, QWidget)

from vani.text import indic
from vani.ui.widgets import JobPanel, button, label, show_error

log = logging.getLogger(__name__)


def _lang_boxes(layout, checked=()) -> dict[str, QCheckBox]:
    boxes = {}
    for code, name in indic.LANGS.items():
        b = QCheckBox(name)
        b.setChecked(code in checked)
        layout.addWidget(b)
        boxes[code] = b
    layout.addStretch(1)
    return boxes


class AddModelDialog(QDialog):
    def __init__(self, runner, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add a model")
        self.setMinimumWidth(640)
        self.runner = runner
        self.job = None
        self.detected = None
        self.spec = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(10)
        lay.addWidget(label("Add a model", "subheading"))
        lay.addWidget(label("Fine-tunes and variants of AudioLDM 2, MusicGen and Parler-TTS. Pick the model's folder, "
                            "or type a Hugging Face repo id to download it. Only .safetensors weights are loaded, "
                            "and never code from the model itself.", "muted", wrap=True))
        row = QHBoxLayout()
        self.source = QLineEdit()
        self.source.setPlaceholderText("D:\\models\\my-musicgen   or   facebook/musicgen-stereo-small")
        self.source.textChanged.connect(self._source_changed)
        self.source.returnPressed.connect(self.check)
        self.browse_btn = button("Folder...", "secondary")
        self.browse_btn.clicked.connect(self.browse)
        self.check_btn = button("Check", "secondary", "Look at the model; a repo id is downloaded first")
        self.check_btn.clicked.connect(self.check)
        row.addWidget(self.source, 1)
        row.addWidget(self.browse_btn)
        row.addWidget(self.check_btn)
        lay.addLayout(row)
        self.panel = JobPanel(pausable=False)
        self.panel.cancel_clicked.connect(self.cancel)
        self.panel.setVisible(False)
        lay.addWidget(self.panel)
        self.info = label("", "mono", wrap=True)
        self.info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.info)
        self.problems = label("", "warning", wrap=True)
        lay.addWidget(self.problems)
        form = QFormLayout()
        self.form = form
        form.setHorizontalSpacing(18)
        self.name = QLineEdit()
        self.name.setMaximumWidth(380)
        self.name.textChanged.connect(lambda *_: self._sync())
        form.addRow("Name", self.name)
        self.lang_row = QWidget()
        lr = QHBoxLayout(self.lang_row)
        lr.setContentsMargins(0, 0, 0, 0)
        self.langs = _lang_boxes(lr)
        for b in self.langs.values():
            b.toggled.connect(lambda *_: self._sync())
        form.addRow("Speaks", self.lang_row)
        lay.addLayout(form)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.close_btn = button("Cancel", "secondary")
        self.close_btn.clicked.connect(self.reject)
        self.add_btn = button("Add and test", "primary", "Add it to the app, then test it on the Models page")
        self.add_btn.clicked.connect(self.add)
        buttons.addWidget(self.close_btn)
        buttons.addWidget(self.add_btn)
        lay.addLayout(buttons)
        self._show(None)

    # ---------- steps ----------
    def browse(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Pick the model's folder (the one with config.json)")
        if d:
            self.source.setText(d)
            self.check()

    def _source_changed(self) -> None:
        self.detected = None
        self._show(None)

    def check(self) -> None:
        from vani.models import byom  # noqa: PLC0415

        src = self.source.text().strip().strip('"')
        if not src or self.job is not None:
            return
        if Path(src).is_dir() or not byom.REPO_RE.match(src):
            self._show(byom.detect(src))
            return

        def work(progress, cancel):
            progress(0, f"Looking up {src}")
            d = byom.detect(src, progress, cancel, log=progress.log)
            progress(100, "Checked")
            return d

        self.job = self.runner.submit(work, name=f"Download {src}", gpu=False)
        sig = self.job.signals
        sig.progress.connect(self.panel.update_progress)
        sig.log.connect(log.info)
        sig.finished.connect(self._checked)
        sig.failed.connect(self._failed)
        sig.cancelled.connect(self._cancelled)
        self.panel.setVisible(True)
        self.panel.set_running(True)
        self.panel.update_progress(0, "Starting the download")
        self._sync()

    def _checked(self, d) -> None:
        self.job = None
        self.panel.finish("Downloaded and checked")
        self._show(d)

    def _failed(self, _tb: str) -> None:
        job, self.job = self.job, None
        self.panel.finish("Failed", full=False)
        self._sync()
        show_error(self, "Could not get the model", job.error if job else None)

    def _cancelled(self) -> None:
        self.job = None
        self.panel.finish("Cancelled. Pressing Check again resumes the download.", full=False)
        self._sync()

    def cancel(self) -> None:
        if self.job is not None:
            self.runner.cancel(self.job.id)
            self.panel.stage.setText("Stopping after the current file...")

    def _show(self, d) -> None:
        self.detected = d
        if d is None:
            self.info.setText("")
            self.problems.setText("")
            self.problems.setVisible(False)
            self.form.setRowVisible(self.lang_row, False)
            self._sync()
            return
        size = f"{d.weights_bytes / 2**30:.2f} GB" if d.weights_bytes else "?"
        params = f", {d.params / 1e6:,.0f} M parameters" if d.params else ""
        vram = f"about {d.est_vram_gb:.1f} GB" if d.est_vram_gb else "?"
        self.info.setText(f"Type: {d.kind_name}    Weights: {size}{params}\n"
                          f"GPU memory: {vram}    Licence: {d.licence or 'not stated'}"
                          + (f"\nFiles: {d.folder}" if d.folder else ""))
        lines = [f"Cannot add: {p}" for p in d.problems] + d.warnings
        self.problems.setText("\n".join(lines))
        self.problems.setVisible(bool(lines))
        self.form.setRowVisible(self.lang_row, d.domain == "tts")
        if not self.name.text().strip() or self.name.text() == getattr(self, "_auto_name", None):
            stem = (d.repo or str(d.folder or d.source)).replace("\\", "/").rstrip("/").split("/")[-1]
            self._auto_name = stem.replace("-", " ").replace("_", " ").strip().capitalize()
            self.name.setText(self._auto_name)  # until you type your own
        self._sync()

    def languages(self) -> tuple[str, ...]:
        return tuple(c for c, b in self.langs.items() if b.isChecked())

    def _sync(self) -> None:
        busy = self.job is not None
        d = self.detected
        need_lang = d is not None and d.domain == "tts"
        self.add_btn.setEnabled(not busy and d is not None and d.ok and bool(self.name.text().strip())
                                and (not need_lang or bool(self.languages())))
        for w in (self.source, self.browse_btn, self.check_btn, self.close_btn):
            w.setEnabled(not busy)

    def add(self) -> None:
        from vani.models import byom  # noqa: PLC0415

        try:
            self.spec = byom.add(self.detected, self.name.text(), self.languages())
        except (ValueError, OSError) as exc:
            show_error(self, "Cannot add the model", exc)
            return
        log.info("Added model %s (%s) from %s", self.spec.id, self.detected.kind_name, self.detected.source)
        self.accept()

    def reject(self) -> None:  # noqa: D102 - no closing while a download runs
        if self.job is None:
            super().reject()


class EditModelDialog(QDialog):
    """Rename one of your models, or change the languages a voice model speaks."""

    def __init__(self, row, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.row = row
        self.setWindowTitle(f"Edit {row.name}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        form = QFormLayout()
        self.name = QLineEdit(row.name)
        self.name.setMinimumWidth(320)
        form.addRow("Name", self.name)
        self.langs = {}
        if row.kind == "tts":
            w = QWidget()
            lr = QHBoxLayout(w)
            lr.setContentsMargins(0, 0, 0, 0)
            self.langs = _lang_boxes(lr, row.languages)
            form.addRow("Speaks", w)
        lay.addLayout(form)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = button("Cancel", "secondary")
        cancel.clicked.connect(self.reject)
        save = button("Save", "primary")
        save.clicked.connect(self.save)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        lay.addLayout(buttons)

    def save(self) -> None:
        from vani.models import byom  # noqa: PLC0415

        langs = tuple(c for c, b in self.langs.items() if b.isChecked()) if self.langs else None
        try:
            byom.edit(self.row.engine_id, self.name.text(), langs)
        except (ValueError, KeyError, OSError) as exc:
            show_error(self, "Cannot save", exc)
            return
        self.accept()


__all__ = ["AddModelDialog", "EditModelDialog"]
