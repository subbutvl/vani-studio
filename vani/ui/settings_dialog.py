"""Module 1.9: Settings: models folder, outputs folder, VRAM limit, offline mode.

(The model list, downloads and disk use moved to the Models page in Phase 3.)

Shown as the Settings page of the main window. Saves to config.json with
config.save_config (unknown keys are kept). A new models folder takes effect
after a restart, because the Hugging Face cache path is fixed at start-up.
"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QCheckBox, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit,
                               QVBoxLayout, QWidget)

from vani.core import config, paths
from vani.ui.widgets import button, card, label, show_error

log = logging.getLogger(__name__)


class SettingsPage(QWidget):
    saved = Signal()

    def __init__(self, runner, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("page")
        self.runner = runner
        self._loaded_models_dir = paths.models_dir()
        self._build()
        self.load()

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 24, 28, 20)
        outer.setSpacing(14)
        outer.addWidget(label("Settings", "heading"))

        box, lay = card()
        lay.addWidget(label("Folders", "subheading"))
        form = QFormLayout()
        self.models_dir = QLineEdit()
        form.addRow("Models folder", self._with_browse(self.models_dir, "Choose the models folder"))
        self.outputs_dir = QLineEdit()
        form.addRow("Outputs folder", self._with_browse(self.outputs_dir, "Choose where long tracks go"))
        lay.addLayout(form)
        self.models_note = label("", "warning", wrap=True)
        self.models_note.setVisible(False)
        lay.addWidget(self.models_note)
        self.models_dir.textChanged.connect(self._models_changed)
        outer.addWidget(box)

        box, lay = card()
        lay.addWidget(label("GPU and files", "subheading"))
        form = QFormLayout()
        self.vram = QDoubleSpinBox()
        self.vram.setRange(2.0, 48.0)
        self.vram.setSingleStep(0.5)
        self.vram.setSuffix(" GB")
        self.vram.setToolTip("Models needing more GPU memory than this are not loaded. "
                             "5.5 GB leaves room on a 6 GB laptop GPU.")
        self.vram.setMaximumWidth(160)
        form.addRow("GPU memory limit", self.vram)
        self.auto_purge = QCheckBox("Delete temporary files when a job is done")
        form.addRow("", self.auto_purge)
        self.offline = QCheckBox("Work offline (never use the network)")
        self.offline.setToolTip("Turned on automatically once all models are downloaded.")
        form.addRow("", self.offline)
        lay.addLayout(form)
        row = QHBoxLayout()
        self.save_btn = button("Save settings", "primary")
        self.save_btn.clicked.connect(self.save)
        self.save_note = label("", "muted")
        row.addWidget(self.save_btn)
        row.addWidget(self.save_note, 1)
        lay.addLayout(row)
        outer.addWidget(box)

        outer.addWidget(label("Models, downloads and disk use are on the Models page.", "muted"))
        outer.addStretch(1)

    def _with_browse(self, edit: QLineEdit, title: str) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(edit, 1)
        b = button("Browse...", "secondary")
        b.clicked.connect(lambda: self._browse(edit, title))
        h.addWidget(b)
        return w

    def _browse(self, edit: QLineEdit, title: str) -> None:
        d = QFileDialog.getExistingDirectory(self, title, edit.text() or str(paths.app_root()))
        if d:
            edit.setText(str(Path(d)))

    # ---------- config ----------
    def load(self) -> None:
        cfg = config.load_config()
        self.models_dir.setText(str(cfg.models_dir))
        self.outputs_dir.setText(str(cfg.outputs_dir))
        self.vram.setValue(cfg.vram_limit_gb)
        self.auto_purge.setChecked(cfg.auto_purge_temp)
        self.offline.setChecked(cfg.offline)

    def _models_changed(self, text: str) -> None:
        changed = text.strip() and Path(text.strip()) != self._loaded_models_dir
        self.models_note.setText(
            "Restart Vani Studio after saving for a new models folder to take effect. "
            "Models already downloaded are not moved: move the hf folder yourself, or download again.")
        self.models_note.setVisible(bool(changed))

    def save(self) -> bool:
        models = self.models_dir.text().strip()
        outputs = self.outputs_dir.text().strip()
        if not models or not outputs:
            show_error(self, "A folder is empty", message="Both the models and the outputs folder are needed.")
            return False
        cfg = config.load_config()
        cfg.models_dir = Path(models)
        cfg.outputs_dir = Path(outputs)
        cfg.vram_limit_gb = float(self.vram.value())
        cfg.auto_purge_temp = self.auto_purge.isChecked()
        cfg.offline = self.offline.isChecked()
        try:
            cfg.outputs_dir.mkdir(parents=True, exist_ok=True)
            config.save_config(cfg)
        except OSError as exc:
            show_error(self, "Could not save settings", exc)
            return False
        try:  # the VRAM limit applies right away to the next model load
            from vani.core.model_manager import get_model_manager  # noqa: PLC0415

            get_model_manager().vram_limit_gb = cfg.vram_limit_gb
        except Exception:  # noqa: BLE001
            pass
        restart = Path(models) != self._loaded_models_dir
        self.save_note.setText("Saved. Restart to use the new models folder." if restart else "Saved.")
        log.info("Settings saved to %s", paths.config_path())
        self.saved.emit()
        return True
