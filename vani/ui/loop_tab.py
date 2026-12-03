"""Module 1.9: Loop Extender tab: clips, target length, crossfade, cover, export.

Builds the long track with vani.audio.loop_extender (CPU + FFmpeg, no GPU),
then tags the MP3 (title, cover) and optionally makes a still-image MP4.
"""

from __future__ import annotations

import logging
import os
import re
import uuid
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QSpinBox,
                               QVBoxLayout, QWidget)

from vani.core import paths
from vani.core.cancel import scaled
from vani.ui.widgets import JobPanel, button, card, label, show_error

log = logging.getLogger(__name__)

AUDIO_FILTER = "Audio (*.wav *.flac *.mp3 *.ogg *.m4a);;All files (*)"
IMAGE_FILTER = "Images (*.jpg *.jpeg *.png *.webp *.bmp);;All files (*)"
MIN_MINUTES, MAX_MINUTES, DEFAULT_MINUTES = 10, 120, 60


def safe_stem(text: str) -> str:
    stem = re.sub(r"[^\w\- ]+", "", text, flags=re.UNICODE).strip().replace(" ", "_")
    return stem[:60] or "soundscape"


def unique_path(path: Path) -> Path:
    """outputs/Rain_60min.mp3, then Rain_60min_2.mp3, ... never overwrite a finished track."""
    if not path.exists():
        return path
    for n in range(2, 1000):
        cand = path.with_name(f"{path.stem}_{n}{path.suffix}")
        if not cand.exists():
            return cand
    return path.with_name(f"{path.stem}_{uuid.uuid4().hex[:6]}{path.suffix}")


class LoopTab(QWidget):
    def __init__(self, runner, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("page")
        self.runner = runner
        self.job = None
        self.cover: Path | None = None
        self.last_output: Path | None = None
        self._build()

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 24, 28, 20)
        outer.setSpacing(14)
        outer.addWidget(label("Loop Extender", "heading"))
        outer.addWidget(label("Turn short clips into one long, seamless track (10 to 120 minutes), "
                              "levelled to -16 LUFS, with a cover image for YouTube or a music app.",
                              "muted", wrap=True))

        clips, lay = card()
        head = QHBoxLayout()
        head.addWidget(label("Clips", "subheading"))
        head.addStretch(1)
        self.add_btn = button("Add clips...", "secondary")
        self.add_btn.clicked.connect(self._pick_clips)
        self.remove_btn = button("Remove", "secondary")
        self.remove_btn.clicked.connect(self._remove_selected)
        self.clear_btn = button("Clear", "secondary")
        self.clear_btn.clicked.connect(self.clear_clips)
        for b in (self.add_btn, self.remove_btn, self.clear_btn):
            head.addWidget(b)
        lay.addLayout(head)
        self.clip_list = QListWidget()
        self.clip_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.clip_list.setMinimumHeight(96)
        self.clip_list.setMaximumHeight(150)
        lay.addWidget(self.clip_list)
        lay.addWidget(label("Several clips are mixed in turn, with smooth crossfades. "
                            "One clip is looped seamlessly.", "muted"))
        outer.addWidget(clips)

        opts, lay = card()
        row = QHBoxLayout()
        row.setSpacing(24)
        left = QFormLayout()
        self.minutes = QSpinBox()
        self.minutes.setRange(MIN_MINUTES, MAX_MINUTES)
        self.minutes.setValue(DEFAULT_MINUTES)
        self.minutes.setSuffix(" min")
        left.addRow("Length", self.minutes)
        self.crossfade = QDoubleSpinBox()
        self.crossfade.setRange(1.0, 10.0)
        self.crossfade.setSingleStep(0.5)
        self.crossfade.setValue(3.0)
        self.crossfade.setSuffix(" s")
        left.addRow("Crossfade", self.crossfade)
        self.shuffle = QCheckBox("Shuffle the clip order")
        self.shuffle.setChecked(True)
        left.addRow("", self.shuffle)
        self.fmt = QComboBox()
        for text, val in (("MP3 (320 kbps)", "mp3"), ("FLAC (lossless)", "flac"), ("WAV", "wav")):
            self.fmt.addItem(text, val)
        self.fmt.currentIndexChanged.connect(self._sync_options)
        left.addRow("Format", self.fmt)
        for w in (self.minutes, self.crossfade, self.fmt):
            w.setMaximumWidth(220)
        row.addLayout(left, 1)

        right = QFormLayout()
        self.title = QLineEdit()
        self.title.setPlaceholderText("e.g. Monsoon Rain for Sleep")
        right.addRow("Title", self.title)
        cover_row = QHBoxLayout()
        self.cover_btn = button("Choose cover...", "secondary")
        self.cover_btn.clicked.connect(self._pick_cover)
        self.cover_clear = button("No cover", "secondary")
        self.cover_clear.clicked.connect(lambda: self.set_cover(None))
        cover_row.addWidget(self.cover_btn)
        cover_row.addWidget(self.cover_clear)
        cover_row.addStretch(1)
        right.addRow("Cover", cover_row)
        self.cover_preview = label("No image", "muted")
        self.cover_preview.setFixedSize(96, 96)
        self.cover_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        right.addRow("", self.cover_preview)
        self.mp4 = QCheckBox("Also export an MP4 video (cover as a still image)")
        right.addRow("", self.mp4)
        row.addLayout(right, 1)
        lay.addLayout(row)

        actions = QHBoxLayout()
        self.build_btn = button("Build track", "primary")
        self.build_btn.clicked.connect(self.build)
        actions.addWidget(self.build_btn)
        actions.addStretch(1)
        self.open_btn = button("Open outputs folder", "secondary")
        self.open_btn.clicked.connect(self.open_outputs)
        actions.addWidget(self.open_btn)
        lay.addLayout(actions)
        self.panel = JobPanel()
        self.panel.pause_clicked.connect(self._toggle_pause)
        self.panel.cancel_clicked.connect(self.cancel)
        lay.addWidget(self.panel)
        self.result = label("", "muted", wrap=True)
        self.result.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.result)
        outer.addWidget(opts)
        outer.addStretch(1)
        self._sync_options()

    # ---------- inputs ----------
    def add_clips(self, files) -> None:
        have = set(self.clips())
        for f in files:
            p = Path(f)
            if p in have or not p.is_file():
                continue
            item = QListWidgetItem(p.name)
            item.setData(Qt.ItemDataRole.UserRole, str(p))
            item.setToolTip(str(p))
            self.clip_list.addItem(item)
            have.add(p)
        if not self.title.text() and self.clip_list.count():
            first = Path(self.clip_list.item(0).data(Qt.ItemDataRole.UserRole)).stem
            self.title.setPlaceholderText(first.replace("_", " ")[:60])
        self._sync_options()

    def clips(self) -> list[Path]:
        return [Path(self.clip_list.item(i).data(Qt.ItemDataRole.UserRole)) for i in range(self.clip_list.count())]

    def clear_clips(self) -> None:
        self.clip_list.clear()
        self._sync_options()

    def _pick_clips(self) -> None:
        start = paths.runtime_dir("soundscapes")
        files, _ = QFileDialog.getOpenFileNames(self, "Pick clips", str(start), AUDIO_FILTER)
        self.add_clips(files)

    def _remove_selected(self) -> None:
        for item in self.clip_list.selectedItems():
            self.clip_list.takeItem(self.clip_list.row(item))
        self._sync_options()

    def _pick_cover(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Pick a cover image", "", IMAGE_FILTER)
        if f:
            self.set_cover(Path(f))

    def set_cover(self, path: Path | None) -> None:
        self.cover = path
        if path is None:
            self.cover_preview.setPixmap(QPixmap())
            self.cover_preview.setText("No image")
        else:
            pm = QPixmap(str(path))
            if pm.isNull():
                self.cover = None
                show_error(self, "Cannot open the image", message=f"{path.name} is not an image Qt can read.")
            else:
                self.cover_preview.setPixmap(pm.scaled(96, 96, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                                       Qt.TransformationMode.SmoothTransformation))
        self._sync_options()

    def _sync_options(self) -> None:
        busy = self.job is not None
        has_cover = self.cover is not None
        self.mp4.setEnabled(has_cover and not busy)
        if not has_cover:
            self.mp4.setChecked(False)
        self.mp4.setToolTip("" if has_cover else "Choose a cover image first")
        self.build_btn.setEnabled(self.clip_list.count() > 0 and not busy)
        self.cover_clear.setEnabled(has_cover and not busy)
        for w in (self.add_btn, self.remove_btn, self.clear_btn, self.minutes, self.crossfade, self.shuffle,
                  self.fmt, self.title, self.cover_btn, self.clip_list):
            w.setEnabled(not busy)

    # ---------- job ----------
    def output_path(self) -> Path:
        title = self.title.text().strip() or self.title.placeholderText()
        if title.startswith("e.g."):
            title = "soundscape"
        ext = self.fmt.currentData()
        return unique_path(paths.runtime_dir("outputs") / f"{safe_stem(title)}_{self.minutes.value()}min.{ext}")

    def build(self) -> None:
        from vani.audio import loop_extender, packaging  # noqa: PLC0415 - numpy/soundfile only when needed

        sources = self.clips()
        missing = [p for p in sources if not p.is_file()]
        if missing:
            show_error(self, "A clip is missing", message=f"Not found: {missing[0]}")
            return
        spec = loop_extender.LoopSpec(sources=sources, target_minutes=float(self.minutes.value()),
                                      crossfade_s=float(self.crossfade.value()),
                                      shuffle=self.shuffle.isChecked(), out_format=self.fmt.currentData())
        dst = self.output_path()
        title = (self.title.text().strip() or self.title.placeholderText()).removeprefix("e.g. ")
        cover = self.cover
        want_mp4 = self.mp4.isChecked() and cover is not None
        job_tag = f"loop-{uuid.uuid4().hex[:8]}"

        def work(progress, cancel):
            audio_end = 80 if want_mp4 else 97
            progress.log(f"Building {spec.target_minutes:g} min from {len(spec.sources)} clip(s) -> {dst.name}")
            out = loop_extender.extend_loop(spec, dst, scaled(progress, 0, audio_end), cancel, job_id=job_tag)
            if spec.out_format == "mp3":
                progress(audio_end, "Adding title and cover")
                packaging.tag_mp3(out, title=title, cover=cover)
            files = [out]
            if want_mp4:
                cancel.check()
                files.append(packaging.export_still_mp4(out, cover, out.with_suffix(".mp4"),
                                                        scaled(progress, 80, 99), cancel))
            progress(100, "Done")
            return files

        self.job = self.runner.submit(work, name="Build long track", gpu=False)
        sig = self.job.signals
        sig.progress.connect(self.panel.update_progress)
        sig.log.connect(log.info)
        sig.finished.connect(self._on_finished)
        sig.failed.connect(self._on_failed)
        sig.cancelled.connect(self._on_cancelled)
        self.result.setText("")
        self.panel.set_running(True)
        self._sync_options()

    def _toggle_pause(self) -> None:
        if self.job is None:
            return
        if self.job.cancel_token.is_paused:
            self.runner.resume(self.job.id)
            self.panel.set_paused(False)
        else:
            self.runner.pause(self.job.id)
            self.panel.set_paused(True)

    def cancel(self) -> None:
        if self.job is not None:
            self.runner.resume(self.job.id)
            self.runner.cancel(self.job.id)
            self.panel.stage.setText("Cancelling...")

    def _on_finished(self, files) -> None:
        self.job = None
        self.last_output = Path(files[0])
        self.panel.finish("Done")
        self.result.setText("Saved: " + "   ".join(str(f) for f in files))
        log.info("Built %s", ", ".join(str(f) for f in files))
        self._sync_options()

    def _on_failed(self, _tb: str) -> None:
        job, self.job = self.job, None
        self.panel.finish("Failed", full=False)
        self._sync_options()
        show_error(self, "Building the track failed", job.error if job else None)

    def _on_cancelled(self) -> None:
        self.job = None
        self.panel.finish("Cancelled. No half-made file was kept.", full=False)
        self._sync_options()
        log.info("Loop build cancelled")

    def open_outputs(self) -> None:
        folder = paths.runtime_dir("outputs")
        folder.mkdir(parents=True, exist_ok=True)
        if os.name == "nt" and self.last_output is not None and self.last_output.exists():
            import subprocess  # noqa: PLC0415

            subprocess.Popen(["explorer", "/select,", str(self.last_output)])  # noqa: S603,S607
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
