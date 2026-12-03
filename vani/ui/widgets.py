"""Small widgets shared by the tabs: error dialog, job progress panel, log bridge.

Colours come from the style sheet in theme.build_qss(); widgets only set a
'role' property or an objectName, never a colour.
"""

from __future__ import annotations

import logging
import time

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QPlainTextEdit,
                               QProgressBar, QPushButton, QVBoxLayout, QWidget)

from vani.ui import theme


def set_role(widget: QWidget, role: str) -> QWidget:
    """Pick a style-sheet variant (see theme.build_qss) and re-apply the style."""
    widget.setProperty("role", role)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    return widget


def label(text: str = "", role: str | None = None, wrap: bool = False) -> QLabel:
    lab = QLabel(text)
    if role:
        set_role(lab, role)
    lab.setWordWrap(wrap)
    return lab


def button(text: str, role: str | None = None, tooltip: str = "") -> QPushButton:
    btn = QPushButton(text)
    if role:
        set_role(btn, role)
    if tooltip:
        btn.setToolTip(tooltip)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    return btn


def card() -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    set_role(frame, "card")
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(14, 12, 14, 12)
    lay.setSpacing(8)
    return frame, lay


class ErrorDialog(QDialog):
    """Plain-English message first; the technical details are one click away."""

    def __init__(self, title: str, message: str, details: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(460)
        self.details = details
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(12)
        lay.addWidget(label(title, "subheading"))
        msg = label(message, wrap=True)
        msg.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(msg)
        self.message_label = msg
        self.details_box = QPlainTextEdit(details)
        self.details_box.setObjectName("log")
        self.details_box.setReadOnly(True)
        self.details_box.setMinimumHeight(180)
        self.details_box.setVisible(False)
        lay.addWidget(self.details_box)
        row = QHBoxLayout()
        self.show_btn = button("Show details", "secondary")
        self.show_btn.clicked.connect(self._toggle)
        self.copy_btn = button("Copy details", "secondary",
                               "Copies the full error text, to paste into a message or an issue")
        self.copy_btn.clicked.connect(self.copy_details)
        ok = button("OK", "primary")
        ok.clicked.connect(self.accept)
        ok.setDefault(True)
        for w in (self.show_btn, self.copy_btn):
            w.setVisible(bool(details))
            row.addWidget(w)
        row.addStretch(1)
        row.addWidget(ok)
        lay.addLayout(row)
        theme.add_shadow(self)

    def _toggle(self) -> None:
        on = not self.details_box.isVisible()
        self.details_box.setVisible(on)
        self.show_btn.setText("Hide details" if on else "Show details")
        self.adjustSize()

    def copy_details(self) -> None:
        QApplication.clipboard().setText(self.details)
        self.copy_btn.setText("Copied")


def show_error(parent: QWidget | None, title: str, exc: BaseException | None = None,
               message: str = "", details: str = "") -> ErrorDialog:
    from vani.core.logging_setup import friendly_error  # noqa: PLC0415

    if exc is not None:
        message, details = friendly_error(exc)
    logging.getLogger("vani.ui").error("%s: %s", title, message)
    dlg = ErrorDialog(title, message, details, parent)
    dlg.open()  # not exec(): never blocks the event loop (tests, running jobs)
    return dlg


class JobPanel(QWidget):
    """Progress bar, stage label, elapsed time and Pause / Cancel buttons for one job."""

    pause_clicked = Signal()
    cancel_clicked = Signal()

    def __init__(self, parent: QWidget | None = None, pausable: bool = True) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        top = QHBoxLayout()
        self.stage = label("Ready", "muted")
        self.elapsed = label("", "mono")
        top.addWidget(self.stage, 1)
        top.addWidget(self.elapsed)
        lay.addLayout(top)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setTextVisible(False)
        lay.addWidget(self.bar)
        row = QHBoxLayout()
        row.addStretch(1)
        self.pause_btn = button("Pause", "secondary", "Pause at the next safe point")
        self.cancel_btn = button("Cancel", "danger", "Stop this job; nothing half-made is kept")
        self.pause_btn.setVisible(pausable)
        self.pause_btn.clicked.connect(self.pause_clicked)
        self.cancel_btn.clicked.connect(self.cancel_clicked)
        row.addWidget(self.pause_btn)
        row.addWidget(self.cancel_btn)
        lay.addLayout(row)
        self._start = 0.0
        self.set_running(False)

    def set_running(self, running: bool) -> None:
        self.pause_btn.setEnabled(running)
        self.cancel_btn.setEnabled(running)
        if running:
            self._start = time.monotonic()
            self.bar.setValue(0)
            self.pause_btn.setText("Pause")

    def update_progress(self, percent: int, stage: str) -> None:
        self.bar.setValue(percent)
        if stage:
            self.stage.setText(stage)
        if self._start:
            s = int(time.monotonic() - self._start)
            self.elapsed.setText(f"{s // 60:02d}:{s % 60:02d}")

    def finish(self, text: str, full: bool = True) -> None:
        self.set_running(False)
        self.stage.setText(text)
        if full:
            self.bar.setValue(100)
        self._start = 0.0

    def set_paused(self, paused: bool) -> None:
        self.pause_btn.setText("Resume" if paused else "Pause")
        if paused:
            self.stage.setText("Paused (waits at the next safe point)")


class _LogSignal(QObject):
    message = Signal(str)


class QtLogBridge(logging.Handler):
    """Logging handler that hands records to the UI thread through a Qt signal
    (records may come from worker threads). Connect to bridge.signal.message."""

    def __init__(self) -> None:
        super().__init__(logging.INFO)
        self.signal = _LogSignal()
        self.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%H:%M:%S"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.signal.message.emit(self.format(record))
        except RuntimeError:  # the window is already gone
            pass
