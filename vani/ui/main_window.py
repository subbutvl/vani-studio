"""Module 1.8: Main window: left nav, log dock, status bar (VRAM, disk, engine).

The window never imports torch. The VRAM readout uses torch only once a worker
has loaded it for a generation (model_manager.read_vram without import_torch).
"""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QDockWidget, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMainWindow,
                               QMessageBox, QPlainTextEdit, QScrollArea, QStackedWidget, QVBoxLayout, QWidget)

from vani import __version__
from vani.core.workers import JobRunner
from vani.ui import theme
from vani.ui.loop_tab import LoopTab
from vani.ui.settings_dialog import SettingsPage
from vani.ui.soundscape_tab import SoundscapeTab
from vani.ui.widgets import QtLogBridge, label

log = logging.getLogger(__name__)

PAGES = ("Soundscapes", "Loop Extender", "Mantras", "Voices", "Models", "Settings")
VOICES, MODELS = PAGES.index("Voices"), PAGES.index("Models")
SETTINGS = PAGES.index("Settings")
STATUS_INTERVAL_MS = 2000
LOG_MAX_LINES = 2000
SMOKE_RAM_LIMIT_MB = 120  # idle, before any AI work (PRD)


class MainWindow(QMainWindow):
    def __init__(self, runner: JobRunner | None = None, model_manager_factory=None) -> None:
        super().__init__()
        self.setWindowTitle(f"Vani Studio {__version__}")
        self.resize(1180, 880)
        self.setMinimumSize(960, 640)
        self.runner = runner or JobRunner(self)
        self.runner.job_started.connect(self._job_changed)
        self.runner.job_done.connect(self._job_changed)

        central = QWidget()
        central.setObjectName("page")
        h = QHBoxLayout(central)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)

        side = QWidget()
        side.setFixedWidth(208)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(0, 0, 0, 0)
        sv.setSpacing(0)
        brand = QLabel("Vani Studio")
        brand.setObjectName("brand")
        sub = QLabel("Offline AI audio")
        sub.setObjectName("brandSub")
        sv.addWidget(brand)
        sv.addWidget(sub)
        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        for name in PAGES:
            self.nav.addItem(QListWidgetItem(name))
        sv.addWidget(self.nav, 1)
        h.addWidget(side)

        # Pages are built the first time they are shown (keeps start-up RAM low).
        self.stack = QStackedWidget()
        self._pages: dict[int, QWidget] = {}
        self._scrolls: dict[int, QWidget] = {}
        self._placeholders = []
        for _ in PAGES:
            ph = QWidget()
            ph.setObjectName("page")
            self._placeholders.append(ph)
            self.stack.addWidget(ph)
        h.addWidget(self.stack, 1)
        self.setCentralWidget(central)
        self._mm_factory = model_manager_factory
        self.nav.currentRowChanged.connect(self.show_page)

        self._build_log_dock()
        self._build_status_bar()
        self.nav.setCurrentRow(0)
        self._build_shortcuts()
        self.timer = QTimer(self)
        self.timer.setInterval(STATUS_INTERVAL_MS)
        self.timer.timeout.connect(self.refresh_status)
        self.timer.start()
        self.refresh_status()

    # ---------- pages ----------
    def page(self, index: int) -> QWidget:
        """The page widget, building it on first use."""
        if index not in self._pages:
            if index == 0:
                w = SoundscapeTab(self.runner, self._mm_factory)
                w.send_to_loop.connect(self._open_in_loop)
                w.engine_in_use.connect(lambda eid: self.engine_label.setText(f"Engine: {eid}"))
            elif index == 1:
                w = LoopTab(self.runner)
            elif index == 2:
                from vani.ui.mantra_tab import MantraTab  # noqa: PLC0415 - built on first visit

                w = MantraTab(self.runner, self._mm_factory)
                w.manage_voices.connect(lambda: self.nav.setCurrentRow(VOICES))
            elif index == VOICES:
                from vani.ui.voices_tab import VoicesTab  # noqa: PLC0415

                w = VoicesTab(self.runner, self._mm_factory)
                w.profiles_changed.connect(self._profiles_changed)
            elif index == MODELS:
                from vani.ui.models_tab import ModelsTab  # noqa: PLC0415

                w = ModelsTab(self.runner, self._mm_factory)
                w.models_changed.connect(self._models_changed)
            else:
                w = SettingsPage(self.runner)
                w.saved.connect(self.refresh_status)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            scroll.setWidget(w)
            ph = self._placeholders[index]
            self.stack.insertWidget(index, scroll)
            self.stack.removeWidget(ph)
            ph.deleteLater()
            self._pages[index] = w
            self._scrolls[index] = scroll
        return self._pages[index]

    def show_page(self, index: int) -> None:
        if index < 0:
            return
        built = index in self._pages
        self.page(index)
        if built and index == 2:
            self._pages[2].refresh_profiles()  # a model downloaded or a voice made meanwhile
        self.stack.setCurrentWidget(self._scrolls[index])

    @property
    def soundscape(self) -> SoundscapeTab:
        return self.page(0)

    @property
    def loop(self) -> LoopTab:
        return self.page(1)

    @property
    def mantras(self):
        return self.page(2)

    @property
    def voices(self):
        return self.page(VOICES)

    @property
    def models(self):
        return self.page(MODELS)

    def _models_changed(self) -> None:
        """Your own models came or went: the engine lists and voices follow."""
        if 0 in self._pages:
            self._pages[0].refresh_engines()
        self._profiles_changed()
        if VOICES in self._pages:
            self._pages[VOICES].refresh()

    def _profiles_changed(self) -> None:
        if 2 in self._pages:
            self._pages[2].refresh_profiles()

    @property
    def settings(self) -> SettingsPage:
        return self.page(SETTINGS)

    # ---------- log dock ----------
    def _build_log_dock(self) -> None:
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("log")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(LOG_MAX_LINES)
        dock = QDockWidget("Log", self)
        dock.setObjectName("logDock")
        dock.setWidget(self.log_view)
        dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable
                         | QDockWidget.DockWidgetFeature.DockWidgetMovable)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, dock)
        self.log_dock = dock
        self.log_bridge = QtLogBridge()
        self.log_bridge.signal.message.connect(self.log_view.appendPlainText)
        logging.getLogger().addHandler(self.log_bridge)
        log.info("Vani Studio %s started", __version__)

    # ---------- status bar ----------
    def _build_status_bar(self) -> None:
        bar = self.statusBar()
        bar.setSizeGripEnabled(False)
        self.job_label = QLabel("Idle")
        self.engine_label = QLabel("Engine: none loaded")
        self.vram_label = QLabel("GPU: idle")
        self.disk_label = QLabel("")
        bar.addWidget(self.job_label, 1)
        for w in (self.engine_label, self.vram_label, self.disk_label):
            bar.addPermanentWidget(w)

    def refresh_status(self) -> None:
        from vani.audio.storage import disk_free, human  # noqa: PLC0415
        from vani.core import paths  # noqa: PLC0415
        from vani.core.model_manager import read_vram  # noqa: PLC0415

        v = read_vram()  # never imports torch; real numbers once a model has been loaded
        if v.available:
            self.vram_label.setText(f"VRAM {v.used_gb:.1f}/{v.total_gb:.1f} GB")
            self.vram_label.setToolTip(v.summary())
        else:
            self.vram_label.setText("GPU: idle")
            self.vram_label.setToolTip("GPU memory is shown once a model has been loaded.")
        try:
            self.disk_label.setText(f"Free disk {human(disk_free(paths.runtime_dir('outputs')))}")
        except OSError:
            self.disk_label.setText("Free disk ?")
        mm = self._mm()
        if mm is not None:
            eid = mm.current_engine_id
            self.engine_label.setText(f"Engine: {eid}" if eid else "Engine: none loaded")

    def _mm(self):
        import vani.core.model_manager as mmod  # noqa: PLC0415

        return mmod._instance  # only report; never create it here

    def _job_changed(self, _job_id: str) -> None:
        running = self.runner.running()
        self.job_label.setText(", ".join(f"{j.name}" for j in running) + " running" if running else "Idle")
        self.refresh_status()

    # ---------- misc ----------
    def _build_shortcuts(self) -> None:
        for i in range(len(PAGES)):
            act = QAction(self)
            act.setShortcut(QKeySequence(f"Ctrl+{i + 1}"))
            act.triggered.connect(lambda _=False, i=i: self.nav.setCurrentRow(i))
            self.addAction(act)
        toggle = self.log_dock.toggleViewAction()
        toggle.setShortcut(QKeySequence("Ctrl+L"))
        self.addAction(toggle)

    def _open_in_loop(self, files: list) -> None:
        self.loop.add_clips(files)
        self.nav.setCurrentRow(PAGES.index("Loop Extender"))

    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        if not getattr(self, "_docks_sized", False):
            self._docks_sized = True
            QTimer.singleShot(0, lambda: self.resizeDocks([self.log_dock], [110], Qt.Orientation.Vertical))

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        running = self.runner.running()
        if running:
            names = ", ".join(j.name for j in running)
            answer = QMessageBox.question(
                self, "A job is still running",
                f"{names} is still running. Stop it and close Vani Studio?\n"
                "Nothing half-made is kept.")
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.runner.cancel_all()
            for j in running:
                if j._thread is not None:
                    j._thread.wait(15000)
        self.timer.stop()
        for i in (0, 2, VOICES, MODELS):
            if i in self._pages:
                self._pages[i].shutdown()
        logging.getLogger().removeHandler(self.log_bridge)
        mm = self._mm()
        if mm is not None:
            mm.release_all()
        event.accept()


def run_app(argv: list[str], smoke_seconds: float | None = None) -> int:
    """Create the QApplication, show the window, run the event loop."""
    import sys  # noqa: PLC0415

    from PySide6.QtWidgets import QApplication  # noqa: PLC0415

    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName("Vani Studio")
    app.setOrganizationName("Vani Studio")
    from PySide6.QtGui import QIcon  # noqa: PLC0415

    from vani.core import paths  # noqa: PLC0415

    icon = paths.app_root() / "assets" / "icons" / "vani.png"
    if icon.is_file():
        app.setWindowIcon(QIcon(str(icon)))
    missing = theme.apply_dark(app)
    if missing:
        log.warning("%d font file(s) missing; using Windows fonts instead (see assets/fonts/README.md)",
                    len(missing))
    win = MainWindow()
    win.show()
    if smoke_seconds is None:
        return app.exec()

    result: dict = {}

    def measure() -> None:
        import psutil  # noqa: PLC0415

        # private = memory only this app uses (Task Manager's "Memory" column). The working
        # set (rss) also counts Qt and Python DLL pages shared with other programs, and
        # swings by about 10 MB from one launch to the next, so it is shown but not judged.
        info = psutil.Process().memory_full_info()
        result["private_mb"] = getattr(info, "private", getattr(info, "uss", info.rss)) / 2**20
        result["rss_mb"] = info.rss / 2**20
        result["torch"] = "torch" in sys.modules
        win.close()
        app.quit()

    QTimer.singleShot(int(smoke_seconds * 1000), measure)
    app.exec()
    ok = result.get("private_mb", 1e9) < SMOKE_RAM_LIMIT_MB and not result.get("torch", True)
    print(f"Smoke test: window opened and closed. RAM {result.get('private_mb', 0):.0f} MB "
          f"(target under {SMOKE_RAM_LIMIT_MB} MB; working set incl. shared DLLs "
          f"{result.get('rss_mb', 0):.0f} MB), torch imported: {result.get('torch')}. "
          f"{'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


__all__ = ["MainWindow", "PAGES", "run_app", "label"]
