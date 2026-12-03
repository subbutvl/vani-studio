"""Module 1.9: Settings: models folder, outputs folder, VRAM limit, cache summary.

Shown as the Settings page of the main window. Saves to config.json with
config.save_config (unknown keys are kept). A new models folder takes effect
after a restart, because the Hugging Face cache path is fixed at start-up.
"""

from __future__ import annotations

import contextlib
import io
import logging
import shutil
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QHeaderView, QLineEdit, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from vani.core import config, paths
from vani.ui.widgets import JobPanel, button, card, label, show_error

log = logging.getLogger(__name__)


class _LineWriter(io.TextIOBase):
    """stdout replacement that turns printed lines into job log lines."""

    def __init__(self, emit) -> None:
        self._emit = emit
        self._buf = ""

    def write(self, s: str) -> int:
        self._buf += s
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            if line.strip():
                self._emit(line.strip())
        return len(s)


class SettingsPage(QWidget):
    saved = Signal()

    def __init__(self, runner, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("page")
        self.runner = runner
        self.job = None
        self._loaded_models_dir = paths.models_dir()
        self._build()
        self.load()
        self.refresh_storage()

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

        box, lay = card()
        head = QHBoxLayout()
        head.addWidget(label("Models and disk use", "subheading"))
        head.addStretch(1)
        self.refresh_btn = button("Refresh", "secondary")
        self.refresh_btn.clicked.connect(self.refresh_storage)
        head.addWidget(self.refresh_btn)
        lay.addLayout(head)
        self.models_tree = QTreeWidget()
        self.models_tree.setHeaderLabels(["Model", "Engine", "Licence", "Status", "Size"])
        self.models_tree.setRootIsDecorated(False)
        self.models_tree.setMinimumHeight(130)
        hdr = self.models_tree.header()
        hdr.setStretchLastSection(False)
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for i in range(1, 5):
            hdr.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        lay.addWidget(self.models_tree)
        self.storage_note = label("", "mono", wrap=True)
        lay.addWidget(self.storage_note)
        row = QHBoxLayout()
        self.download_btn = button("Download missing models", "secondary",
                                   "One-time download into the models folder (about 10.7 GB for all three)")
        self.download_btn.clicked.connect(self.download_missing)
        self.clear_temp_btn = button("Clear temporary files", "secondary")
        self.clear_temp_btn.clicked.connect(self.clear_temp)
        row.addWidget(self.download_btn)
        row.addWidget(self.clear_temp_btn)
        row.addStretch(1)
        lay.addLayout(row)
        self.panel = JobPanel(pausable=False)
        self.panel.cancel_clicked.connect(self.cancel_download)
        self.panel.setVisible(False)
        lay.addWidget(self.panel)
        lay.addWidget(label("All three models are for non-commercial use only (CC BY-NC). "
                            "See docs/MODELS.md before publishing anything you make.", "muted", wrap=True))
        outer.addWidget(box)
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

    # ---------- storage ----------
    def refresh_storage(self) -> None:
        from vani.audio import storage  # noqa: PLC0415
        from vani.tools import download_models as dm  # noqa: PLC0415

        sizes = {e.repo_id: e.size_bytes for e in storage.scan_models()}
        self.models_tree.clear()
        self._missing = []
        for m in dm.PHASE1_MODELS:
            have = dm.is_downloaded(m)
            if not have:
                self._missing.append(m)
            item = QTreeWidgetItem([m.repo_id, m.engine_id, m.license,
                                    "Downloaded" if have else "Not downloaded",
                                    storage.human(sizes.get(m.repo_id, 0)) if have else f"~{m.size_gb:.1f} GB"])
            item.setTextAlignment(4, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.models_tree.addTopLevelItem(item)
        known = {m.repo_id for m in dm.PHASE1_MODELS}
        for repo, size in sizes.items():
            if repo not in known:
                self.models_tree.addTopLevelItem(QTreeWidgetItem([repo, "", "", "Your model", storage.human(size)]))
        total = sum(sizes.values())
        self.storage_note.setText(
            f"Models: {storage.human(total)} in {paths.models_dir()}\n"
            f"Temp files: {storage.human(storage.temp_usage())}    Free disk: {storage.human(storage.disk_free())}")
        busy = self.job is not None
        self.download_btn.setEnabled(bool(self._missing) and not busy)
        self.download_btn.setText("Download missing models" if self._missing else "All models downloaded")

    def clear_temp(self) -> None:
        if self.runner.running():
            show_error(self, "A job is running", message="Wait for it to finish, then clear the temporary files.")
            return
        temp = paths.runtime_dir("temp")
        if temp.is_dir():
            for child in temp.iterdir():
                if child.is_dir():
                    shutil.rmtree(child, ignore_errors=True)
                else:
                    child.unlink(missing_ok=True)
        log.info("Temporary files cleared")
        self.refresh_storage()

    def download_missing(self) -> None:
        from vani.tools import download_models as dm  # noqa: PLC0415

        missing = list(self._missing)
        if not missing:
            return

        def work(progress, cancel):
            dm.prepare_network_env()
            writer = _LineWriter(progress.log)
            for i, m in enumerate(missing):
                progress(int(i / len(missing) * 100), f"Downloading {m.engine_id} (~{m.size_gb:.1f} GB)")
                progress.log(f"Downloading {m.repo_id}")
                with contextlib.redirect_stdout(writer), contextlib.redirect_stderr(writer):
                    dm.download(m, cancel=cancel, out=progress.log)
            switched = dm.mark_offline_if_complete()
            config.apply_cache_env()  # back to the saved offline setting
            progress(100, "Done")
            return switched

        self.job = self.runner.submit(work, name="Download models", gpu=False)
        sig = self.job.signals
        sig.progress.connect(self.panel.update_progress)
        sig.log.connect(log.info)
        sig.finished.connect(self._download_done)
        sig.failed.connect(self._download_failed)
        sig.cancelled.connect(self._download_cancelled)
        self.panel.setVisible(True)
        self.panel.set_running(True)
        self.download_btn.setEnabled(False)

    def cancel_download(self) -> None:
        if self.job is not None:
            self.runner.cancel(self.job.id)
            self.panel.stage.setText("Stopping after the current file...")

    def _download_done(self, switched) -> None:
        self.job = None
        self.panel.finish("Models downloaded")
        if switched:
            self.offline.setChecked(True)
        self.refresh_storage()

    def _download_failed(self, _tb: str) -> None:
        job, self.job = self.job, None
        self.panel.finish("Download stopped", full=False)
        self.refresh_storage()
        show_error(self, "Download failed",
                   job.error if job else None)

    def _download_cancelled(self) -> None:
        self.job = None
        self.panel.finish("Download cancelled. Press Download again to resume.", full=False)
        config.apply_cache_env()
        self.refresh_storage()
