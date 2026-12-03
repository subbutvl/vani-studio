"""Module 3.4 (part): Voices page: the voice profiles the Mantras page offers.

Parler profiles are a speaker plus a style or your own description. A cloned
(IndicF5) voice is a 6-15 s clip, imported or recorded here, plus exactly what
it says, and a consent tick. Try it speaks one test line in a GPU job and
unloads the model afterwards; nothing is saved until you press Save.
"""

from __future__ import annotations

import logging
import uuid
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView,
                               QLineEdit, QMessageBox, QPlainTextEdit, QProgressBar, QSlider, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from vani.core import paths
from vani.core.cancel import scaled
from vani.text import indic
from vani.ui import theme
from vani.ui.loop_tab import AUDIO_FILTER
from vani.ui.widgets import JobPanel, button, card, label, show_error

log = logging.getLogger(__name__)

COLUMNS = ("Voice", "Engine", "Language", "")
TRY_TEXT = {"sa": "ॐ नमः शिवाय । ॐ नमः शिवाय ॥",
            "hi": "ॐ जय जगदीश हरे, स्वामी जय जगदीश हरे ।",
            "ta": "அகர முதல எழுத்தெல்லாம் ஆதி பகவன் முதற்றே உலகு."}
RECORD_S = 15
COUNTDOWN_S = 3


def guess_lang(text: str) -> str:
    script = indic.detect_script(text)
    return "ta" if script == "taml" else "hi"


class Recorder(QObject):
    """The laptop microphone into a WAV, with a level for the meter. Stops at RECORD_S."""

    level = Signal(float)        # 0..1 peak of the last chunk
    finished = Signal(object)    # Path of the raw WAV
    failed = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.source = None
        self.io = None
        self.fmt = None
        self.chunks: list = []
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.stop)

    @staticmethod
    def has_microphone() -> bool:
        try:
            from PySide6.QtMultimedia import QMediaDevices  # noqa: PLC0415

            return not QMediaDevices.defaultAudioInput().isNull()
        except ImportError:
            return False

    def start(self) -> None:
        from PySide6.QtMultimedia import QAudioFormat, QAudioSource, QMediaDevices  # noqa: PLC0415

        dev = QMediaDevices.defaultAudioInput()
        if dev.isNull():
            self.failed.emit("No microphone found. Plug one in, or import a clip instead.")
            return
        fmt = QAudioFormat()
        fmt.setSampleRate(24000)
        fmt.setChannelCount(1)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        if not dev.isFormatSupported(fmt):
            fmt = dev.preferredFormat()
        self.fmt = fmt
        self.chunks = []
        self.source = QAudioSource(dev, fmt, self)
        self.io = self.source.start()
        if self.io is None:
            self.failed.emit("The microphone could not be opened. Check Windows' microphone privacy setting.")
            return
        self.io.readyRead.connect(self._read)
        self.timer.start(RECORD_S * 1000)

    @property
    def running(self) -> bool:
        return self.source is not None

    def _read(self) -> None:
        if self.io is None:
            return
        data = bytes(self.io.readAll().data())
        if not data:
            return
        a = self.to_float(data, self.fmt)
        self.chunks.append(a)
        if a.size:
            self.level.emit(float(min(1.0, abs(a).max())))

    @staticmethod
    def to_float(data: bytes, fmt):
        import numpy as np  # noqa: PLC0415
        from PySide6.QtMultimedia import QAudioFormat  # noqa: PLC0415

        sf_ = QAudioFormat.SampleFormat
        kind = fmt.sampleFormat()
        if kind == sf_.Int16:
            a = np.frombuffer(data, "<i2").astype(np.float32) / 32768
        elif kind == sf_.Int32:
            a = np.frombuffer(data, "<i4").astype(np.float32) / 2**31
        elif kind == sf_.Float:
            a = np.frombuffer(data, "<f4").astype(np.float32)
        else:  # UInt8
            a = (np.frombuffer(data, np.uint8).astype(np.float32) - 128) / 128
        ch = max(1, fmt.channelCount())
        a = a[: len(a) // ch * ch].reshape(-1, ch)
        return a.mean(axis=1)

    def stop(self) -> None:
        import numpy as np  # noqa: PLC0415
        import soundfile as sf  # noqa: PLC0415

        if self.source is None:
            return
        self.timer.stop()
        self._read()
        self.source.stop()
        self.source.deleteLater()
        self.source, self.io = None, None
        audio = np.concatenate(self.chunks) if self.chunks else np.zeros(0, np.float32)
        out = paths.job_temp_dir(f"rec-{uuid.uuid4().hex[:8]}") / "recording.wav"
        sf.write(out, audio, self.fmt.sampleRate(), subtype="PCM_16")
        self.finished.emit(out)


class VoicesTab(QWidget):
    profiles_changed = Signal()

    def __init__(self, runner, model_manager_factory=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("page")
        self.runner = runner
        self._mm_factory = model_manager_factory
        self.job = None
        self.profiles = []
        self.current = None           # the VoiceProfile shown in the editor (a new one has no saved copy)
        self.is_new = False
        self.clip: Path | None = None  # the prepared clip shown in the editor (saved or not)
        self.clip_check = None
        self.clip_changed = False
        self.try_wav: Path | None = None
        self.player = None
        self.recorder = Recorder(self)
        self.recorder.level.connect(lambda v: self.meter.setValue(int(v * 100)))
        self.recorder.finished.connect(self._recorded)
        self.recorder.failed.connect(self._record_failed)
        self._count = 0
        self.count_timer = QTimer(self)
        self.count_timer.setInterval(1000)
        self.count_timer.timeout.connect(self._tick)
        theme.load_script_fonts()
        self._build()
        self.refresh()

    # ---------- layout ----------
    def _build(self) -> None:
        from vani.engines.parler_engine import STYLES  # noqa: PLC0415

        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 24, 28, 20)
        outer.setSpacing(14)
        outer.addWidget(label("Voices", "heading"))
        outer.addWidget(label("Named voices for the Mantras page. Describe how a Parler speaker should sound, "
                              "or copy a voice from a short clip with IndicF5: yours, or one you have "
                              "permission to use.", "muted", wrap=True))

        box, lay = card()
        head = QHBoxLayout()
        head.addWidget(label("Voice profiles", "subheading"))
        head.addStretch(1)
        head.addWidget(label("Show", "muted"))
        self.filter = QComboBox()
        self.filter.addItem("All languages", None)
        for code, name in indic.LANGS.items():
            self.filter.addItem(name, code)
        self.filter.currentIndexChanged.connect(lambda *_: self.refresh())
        head.addWidget(self.filter)
        lay.addLayout(head)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(list(COLUMNS))
        self.tree.setRootIsDecorated(False)
        self.tree.setMinimumHeight(200)
        hdr = self.tree.header()
        hdr.setStretchLastSection(True)
        for i in range(len(COLUMNS) - 1):
            hdr.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.currentItemChanged.connect(lambda *_: self._selected())
        lay.addWidget(self.tree)
        row = QHBoxLayout()
        self.new_parler_btn = button("New Parler voice", "secondary",
                                     "A Parler speaker with your own description of the delivery")
        self.new_parler_btn.clicked.connect(lambda: self.new_profile("indic-parler-tts"))
        self.new_clone_btn = button("New copied voice", "secondary",
                                    "IndicF5 copies a voice from a 6-15 s clip: import one or record it")
        self.new_clone_btn.clicked.connect(lambda: self.new_profile("indicf5"))
        self.copy_btn = button("Make a copy", "secondary", "Start a new profile from this one")
        self.copy_btn.clicked.connect(self.copy_profile)
        self.delete_btn = button("Delete...", "secondary")
        self.delete_btn.clicked.connect(self.delete_profile)
        self.folder_btn = button("Open voices folder", "secondary")
        self.folder_btn.clicked.connect(self.open_folder)
        for b in (self.new_parler_btn, self.new_clone_btn, self.copy_btn, self.delete_btn):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(self.folder_btn)
        lay.addLayout(row)
        outer.addWidget(box)

        # Editor
        box, lay = card()
        self.editor_title = label("Voice", "subheading")
        lay.addWidget(self.editor_title)
        self.editor_note = label("", "muted", wrap=True)
        lay.addWidget(self.editor_note)
        form = QFormLayout()
        form.setHorizontalSpacing(18)
        self.name = QLineEdit()
        self.name.setMaximumWidth(420)
        self.name.setPlaceholderText("For example: Temple chant (Aryan)")
        form.addRow("Name", self.name)
        self.lang = QComboBox()
        self.lang.setMaximumWidth(220)
        self.lang.currentIndexChanged.connect(self._lang_changed)
        form.addRow("Language", self.lang)
        speed_row = QHBoxLayout()
        self.speed = QSlider(Qt.Orientation.Horizontal)
        self.speed.setRange(75, 100)
        self.speed.setSingleStep(5)
        self.speed.setPageStep(5)
        self.speed.setFixedWidth(260)
        self.speed_label = label("", "mono")
        self.speed.valueChanged.connect(self._speed_changed)
        speed_row.addWidget(self.speed)
        speed_row.addWidget(self.speed_label)
        speed_row.addStretch(1)
        form.addRow("Speed", speed_row)
        lay.addLayout(form)

        # Parler fields
        self.parler_box = QWidget()
        pf = QFormLayout(self.parler_box)
        pf.setContentsMargins(0, 0, 0, 0)
        pf.setHorizontalSpacing(18)
        self.speaker = QComboBox()
        self.speaker.setMaximumWidth(220)
        pf.addRow("Speaker", self.speaker)
        style_row = QHBoxLayout()
        self.style = QComboBox()
        self.style.addItem("Your own words (below)", None)
        for s in STYLES:
            self.style.addItem(s.capitalize(), s)
        self.style.setMaximumWidth(260)
        self.style.activated.connect(self._style_picked)
        style_row.addWidget(self.style)
        style_row.addStretch(1)
        pf.addRow("Style", style_row)
        self.description = QPlainTextEdit()
        self.description.setPlaceholderText("For example: {speaker} chants very slowly in a deep voice, like a "
                                            "priest in a temple hall. Very clear audio, no background noise.")
        self.description.setMaximumHeight(90)
        self.description.textChanged.connect(self._description_edited)
        pf.addRow("Description", self.description)
        pf.addRow("", label("Plain words about pace, pitch, tone and recording. {speaker} is replaced by the "
                            "speaker's name. Pace words such as \"very slowly\" matter most.", "muted", wrap=True))
        lay.addWidget(self.parler_box)

        # IndicF5 fields
        self.clone_box = QWidget()
        cf = QVBoxLayout(self.clone_box)
        cf.setContentsMargins(0, 0, 0, 0)
        clip_row = QHBoxLayout()
        self.import_btn = button("Import clip...", "secondary", "A WAV, MP3 or FLAC of one person, 6 to 15 s")
        self.import_btn.clicked.connect(self.import_clip)
        self.record_btn = button("Record", "secondary", f"Record up to {RECORD_S} s with the microphone")
        self.record_btn.clicked.connect(self.toggle_record)
        self.play_clip_btn = button("Play clip", "secondary")
        self.play_clip_btn.clicked.connect(lambda: self.toggle_play(self.clip, self.play_clip_btn))
        self.meter = QProgressBar()
        self.meter.setRange(0, 100)
        self.meter.setTextVisible(False)
        self.meter.setFixedWidth(160)
        self.meter.setFixedHeight(8)
        self.meter.setVisible(False)
        self.count_label = label("", "mono")
        for w in (self.import_btn, self.record_btn, self.play_clip_btn, self.meter, self.count_label):
            clip_row.addWidget(w)
        clip_row.addStretch(1)
        cf.addLayout(clip_row)
        self.clip_info = label("No clip yet. Read a verse aloud for 6 to 15 s in a quiet room, close to the "
                               "microphone.", "muted", wrap=True)
        cf.addWidget(self.clip_info)
        self.clip_problems = label("", "warning", wrap=True)
        cf.addWidget(self.clip_problems)
        cf.addWidget(label("What is said in the clip, exactly, in its own script", "muted"))
        self.transcript = QPlainTextEdit()
        self.transcript.setMaximumHeight(80)
        self.transcript.setPlaceholderText("IndicF5 copies the voice from the clip and these words together, so "
                                           "a wrong transcript gives a wrong voice.")
        self.transcript.textChanged.connect(self._transcript_edited)
        cf.addWidget(self.transcript)
        self.consent = QCheckBox("This is my voice, or I have the speaker's permission to copy it")
        self.consent.toggled.connect(lambda *_: self._sync())
        cf.addWidget(self.consent)
        lay.addWidget(self.clone_box)

        actions = QHBoxLayout()
        self.try_btn = button("Try it", "secondary", "Speak one test line in this voice (unsaved changes too)")
        self.try_btn.clicked.connect(self.try_it)
        self.play_btn = button("Play", "secondary")
        self.play_btn.clicked.connect(lambda: self.toggle_play(self.try_wav, self.play_btn))
        self.save_btn = button("Save", "primary")
        self.save_btn.clicked.connect(self.save)
        for b in (self.try_btn, self.play_btn):
            actions.addWidget(b)
        actions.addStretch(1)
        actions.addWidget(self.save_btn)
        lay.addLayout(actions)
        self.panel = JobPanel(pausable=False)
        self.panel.cancel_clicked.connect(self.cancel)
        lay.addWidget(self.panel)
        outer.addWidget(box)
        outer.addStretch(1)
        self._speed_changed()

    # ---------- list ----------
    def refresh(self, select: str | None = None) -> None:
        from vani.voice import profiles as vp  # noqa: PLC0415

        keep = select or (self.current.id if self.current is not None and not self.is_new else None)
        self.profiles = vp.list_profiles(self.filter.currentData())
        self.tree.blockSignals(True)
        self.tree.clear()
        target = None
        for p in self.profiles:
            item = QTreeWidgetItem([p.name, p.engine_name, indic.LANGS.get(p.lang, "Any"),
                                    "Built-in" if p.builtin else "Yours"])
            item.setData(0, Qt.ItemDataRole.UserRole, p.id)
            self.tree.addTopLevelItem(item)
            if p.id == keep:
                target = item
        self.tree.blockSignals(False)
        if target is None and self.tree.topLevelItemCount():
            own = [i for i in range(self.tree.topLevelItemCount()) if not self.profiles[i].builtin]
            target = self.tree.topLevelItem(own[0] if own else 0)
        if target is not None:
            self.tree.setCurrentItem(target)
            self._selected()
        else:
            self._sync()

    def select(self, profile_id: str) -> None:
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            if item.data(0, Qt.ItemDataRole.UserRole) == profile_id:
                self.tree.setCurrentItem(item)
                return
        raise KeyError(profile_id)

    def _selected(self) -> None:
        item = self.tree.currentItem()
        if item is None:
            return
        pid = item.data(0, Qt.ItemDataRole.UserRole)
        p = next((x for x in self.profiles if x.id == pid), None)
        if p is not None:
            self.show_profile(p, new=False)

    # ---------- editor ----------
    def show_profile(self, p, new: bool) -> None:
        from vani.voice import profiles as vp  # noqa: PLC0415

        self.stop_playback()
        self.current, self.is_new = p, new
        self.try_wav = None
        self._loading = True
        self.name.setText(p.name)
        self.lang.blockSignals(True)
        self.lang.clear()
        if p.engine == vp.INDICF5:
            self.lang.addItem("Any language", "")
            for code, name in indic.LANGS.items():
                self.lang.addItem(name, code)
        else:
            from vani.engines.parler_engine import SPEAKERS  # noqa: PLC0415

            for code in SPEAKERS:
                self.lang.addItem(indic.LANGS[code], code)
        self.lang.setCurrentIndex(max(0, self.lang.findData(p.lang)))
        self.lang.blockSignals(False)
        self._fill_speakers()
        self.speaker.setCurrentIndex(max(0, self.speaker.findData(p.speaker)))
        self.style.setCurrentIndex(max(0, self.style.findData(None if p.description else p.style)))
        self.description.setPlainText(self._shown_description(p))
        self.speed.setValue(int(round(p.speed * 100)))
        self.clip = vp.clip_of(p)
        self.clip_changed = False
        self.transcript.setPlainText(vp.transcript_of(p))
        self.consent.setChecked(p.consent)
        self._loading = False
        if p.builtin:  # a reference Parler made for IndicF5: shorter than 6 s is fine for it
            self.clip_check = None
            self.clip_problems.setVisible(False)
            self.clip_info.setText("Its reference clip was spoken by Parler-TTS" + (
                "." if self.clip else ", the first time this voice is used (Parler-TTS must be downloaded)."))
        else:
            self._show_clip_check(vp.check_clip(self.clip) if self.clip else None)
        parler = p.engine == vp.PARLER
        self.parler_box.setVisible(parler)
        self.clone_box.setVisible(not parler)
        kind = "Parler voice" if parler else "copied voice (IndicF5)"
        self.editor_title.setText(f"New {kind}" if new else p.name)
        if p.builtin:
            self.editor_note.setText("A built-in voice. Try it here, or press Make a copy to change it.")
        elif parler:
            self.editor_note.setText("Pick a speaker, then start from a style or write the delivery in your own "
                                     "words. Try it before saving.")
        else:
            self.editor_note.setText("Import or record 6 to 15 s of one person speaking clearly, type exactly what "
                                     "they say, and tick the permission box. Try it before saving.")
        self._sync()

    def _shown_description(self, p) -> str:
        from vani.engines.parler_engine import STYLES  # noqa: PLC0415

        if p.description:
            return p.description
        return STYLES.get(p.style or "", "") if p.engine == "indic-parler-tts" else ""

    def _fill_speakers(self) -> None:
        from vani.engines.parler_engine import SPEAKERS  # noqa: PLC0415

        current = self.speaker.currentData()
        self.speaker.clear()
        for s in SPEAKERS.get(self.lang.currentData() or "", ()):
            self.speaker.addItem(s, s)
        self.speaker.setCurrentIndex(max(0, self.speaker.findData(current)))

    def _lang_changed(self) -> None:
        self._fill_speakers()
        lang = self.lang.currentData() or ""
        font = theme.script_font(lang or "hi")
        self.transcript.setFont(font)
        self._sync()

    def _style_picked(self) -> None:
        from vani.engines.parler_engine import STYLES  # noqa: PLC0415

        style = self.style.currentData()
        if style:
            self._loading = True
            self.description.setPlainText(STYLES[style])
            self._loading = False

    def _description_edited(self) -> None:
        if getattr(self, "_loading", False):
            return
        from vani.engines.parler_engine import STYLES  # noqa: PLC0415

        style = self.style.currentData()
        if style and self.description.toPlainText().strip() != STYLES[style]:
            self.style.setCurrentIndex(0)  # edited: now it is your own words
        self._sync()

    def _transcript_edited(self) -> None:
        if not getattr(self, "_loading", False):
            self._sync()

    def _speed_changed(self) -> None:
        v = round(self.speed.value() / 5) * 5
        if v != self.speed.value():
            self.speed.setValue(v)
            return
        self.speed_label.setText(f"{v / 100:.2f}x")

    def editor_profile(self):
        """The profile as the editor shows it now (not saved)."""
        from dataclasses import replace  # noqa: PLC0415

        from vani.engines.parler_engine import STYLES  # noqa: PLC0415
        from vani.voice import profiles as vp  # noqa: PLC0415

        p = self.current
        if p is None:
            return None
        style = self.style.currentData()
        desc = self.description.toPlainText().strip()
        if p.engine == vp.PARLER:
            own_words = style is None or desc != STYLES.get(style, "")
            return replace(p, name=self.name.text().strip(), lang=self.lang.currentData() or "",
                           speaker=self.speaker.currentData(), style=None if own_words else style,
                           description=desc if own_words and desc else None, speed=self.speed.value() / 100)
        return replace(p, name=self.name.text().strip(), lang=self.lang.currentData() or "",
                       speed=self.speed.value() / 100, consent=self.consent.isChecked())

    def _sync(self) -> None:
        if not hasattr(self, "save_btn"):
            return
        busy = self.job is not None
        rec = self.recorder.running or self.count_timer.isActive()
        p = self.current
        editable = p is not None and not p.builtin and not busy and not rec
        for w in (self.name, self.lang, self.speed, self.speaker, self.style, self.description, self.transcript,
                  self.consent, self.import_btn):
            w.setEnabled(editable)
        self.record_btn.setEnabled(editable or rec)
        self.record_btn.setText("Stop" if rec else "Record")
        self.play_clip_btn.setEnabled(self.clip is not None and not busy and not rec)
        clone = p is not None and p.engine == "indicf5"
        clip_ok = self.clip is not None and (self.clip_check is None or self.clip_check.ok)
        ready = p is not None and (not clone or p.builtin or (clip_ok and self.consent.isChecked()
                                                              and bool(self.transcript.toPlainText().strip())))
        self.try_btn.setEnabled(ready and not busy and not rec)
        self.play_btn.setEnabled(self.try_wav is not None and not busy)
        self.save_btn.setEnabled(editable and ready)
        self.copy_btn.setEnabled(p is not None and not self.is_new and not busy and not rec)
        self.delete_btn.setEnabled(p is not None and not p.builtin and not self.is_new and not busy and not rec)
        for b in (self.new_parler_btn, self.new_clone_btn, self.filter):
            b.setEnabled(not busy and not rec)
        self.tree.setEnabled(not busy and not rec)

    # ---------- new / copy / save / delete ----------
    def new_profile(self, engine: str) -> None:
        from vani.engines.parler_engine import SPEAKERS  # noqa: PLC0415
        from vani.voice import profiles as vp  # noqa: PLC0415

        lang = self.filter.currentData() or "sa"
        if engine == vp.PARLER:
            p = vp.VoiceProfile("", "", vp.PARLER, lang, speaker=SPEAKERS[lang][0], style="chant")
        else:
            p = vp.VoiceProfile("", "", vp.INDICF5, self.filter.currentData() or "")
        self.tree.clearSelection()
        self.show_profile(p, new=True)
        self.name.setFocus()

    def copy_profile(self) -> None:
        from dataclasses import replace  # noqa: PLC0415

        p = self.editor_profile()
        if p is None:
            return
        clip, text = self.clip, self.transcript.toPlainText()
        copy = replace(p, id="", name=f"{p.name} (my copy)", builtin=False, created="",
                       voice=None if p.engine == "indicf5" else p.voice,
                       consent=False if p.builtin else p.consent)
        self.show_profile(copy, new=True)
        if p.engine == "indicf5" and clip is not None:  # the copy gets its own voice files on Save
            self.clip, self.clip_changed = clip, True
            self.transcript.setPlainText(text)
            from vani.voice import profiles as vp  # noqa: PLC0415

            self._show_clip_check(vp.check_clip(clip))
        self._sync()

    def save(self) -> None:
        from vani.voice import profiles as vp  # noqa: PLC0415

        p = self.editor_profile()
        if p is None:
            return
        if not p.name:
            show_error(self, "Give the voice a name", message="Type a name, for example \"My voice, slow\".")
            return
        if self.is_new or not p.id:
            p.id = vp.new_id(p.name)
        try:
            if p.engine == vp.INDICF5:
                vp.save(p, self.clip if self.clip_changed else None, self.transcript.toPlainText())
            else:
                vp.save(p)
        except (ValueError, OSError) as exc:
            show_error(self, "Cannot save the voice", exc)
            return
        log.info("Saved voice profile %s (%s)", p.id, p.name)
        self.is_new = False
        self.panel.finish(f"Saved \"{p.name}\". It is on the Mantras page now.", full=False)
        self.refresh(select=p.id)
        self.profiles_changed.emit()

    def delete_profile(self) -> None:
        from vani.voice import profiles as vp  # noqa: PLC0415

        p = self.current
        if p is None or p.builtin or self.is_new:
            return
        files = " Its clip and transcript go to the Recycle Bin." if p.engine == vp.INDICF5 else ""
        answer = QMessageBox.question(self, f"Delete {p.name}?", f"The voice profile will be removed.{files}")
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.stop_playback()
        try:
            vp.delete(p.id)
        except (ValueError, OSError, KeyError) as exc:
            show_error(self, "Could not delete the voice", exc)
            return
        log.info("Deleted voice profile %s", p.id)
        self.current = None
        self.panel.finish(f"Deleted \"{p.name}\"", full=False)
        self.refresh()
        self.profiles_changed.emit()

    # ---------- clips ----------
    def import_clip(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Pick a clip of the voice (6 to 15 s)", "", AUDIO_FILTER)
        if f:
            self.use_clip(Path(f))

    def use_clip(self, src: Path) -> None:
        """Trim and check a clip (imported or recorded) and show it in the editor."""
        from vani.voice import profiles as vp  # noqa: PLC0415

        self.stop_playback()
        dst = paths.job_temp_dir(f"clip-{uuid.uuid4().hex[:8]}") / "clip.wav"
        try:
            check = vp.prepare_clip(src, dst)
        except Exception as exc:  # noqa: BLE001 - a file FFmpeg cannot read
            show_error(self, "Cannot use this clip", exc)
            return
        self.clip, self.clip_changed = dst, True
        self._show_clip_check(check)
        self._sync()

    def _show_clip_check(self, check) -> None:
        self.clip_check = check
        if check is None:
            self.clip_info.setText("No clip yet. Read a verse aloud for 6 to 15 s in a quiet room, close to the "
                                   "microphone.")
            self.clip_problems.setText("")
            self.clip_problems.setVisible(False)
            return
        self.clip_info.setText(("Clip ready: " if check.ok else "Clip not usable: ") + check.summary()
                               + " (silence at both ends trimmed)")
        lines = check.problems + check.warnings
        self.clip_problems.setText("\n".join(lines))
        self.clip_problems.setVisible(bool(lines))

    def toggle_record(self) -> None:
        if self.recorder.running:
            self.recorder.stop()
            return
        if self.count_timer.isActive():
            self.count_timer.stop()
            self.count_label.setText("")
            self._sync()
            return
        if not Recorder.has_microphone():
            show_error(self, "No microphone", message="No microphone found. Plug one in, or import a clip.")
            return
        self.stop_playback()
        self._count = COUNTDOWN_S
        self.count_label.setText(f"Recording in {self._count}...")
        self.count_timer.start()
        self._sync()

    def _tick(self) -> None:
        self._count -= 1
        if self._count > 0:
            self.count_label.setText(f"Recording in {self._count}...")
            return
        self.count_timer.stop()
        self.count_label.setText(f"Recording: speak now (stops by itself at {RECORD_S} s)")
        self.meter.setVisible(True)
        self.recorder.start()
        self._sync()

    def _recorded(self, wav: Path) -> None:
        self.meter.setValue(0)
        self.meter.setVisible(False)
        self.count_label.setText("")
        self.use_clip(wav)

    def _record_failed(self, message: str) -> None:
        self.count_label.setText("")
        self.meter.setVisible(False)
        self._sync()
        show_error(self, "Cannot record", message=message)

    # ---------- try it ----------
    def _model_manager(self):
        if self._mm_factory is not None:
            return self._mm_factory()
        from vani.core.model_manager import get_model_manager  # noqa: PLC0415

        return get_model_manager()

    def try_lang(self, p) -> str:
        if p.lang:
            return p.lang
        return guess_lang(self.transcript.toPlainText())

    def try_it(self) -> None:
        from vani.voice import profiles as vp  # noqa: PLC0415

        p = self.editor_profile()
        if p is None:
            return
        self.stop_playback()
        job_tag = f"try-{uuid.uuid4().hex[:8]}"
        lang = self.try_lang(p)
        fields = p.tts_fields()
        if p.engine == vp.INDICF5 and not p.builtin:
            # An unsaved clip: hand IndicF5 the clip and its words from temp.
            folder = paths.job_temp_dir(job_tag)
            wav = folder / "voice.wav"
            import shutil  # noqa: PLC0415

            shutil.copyfile(self.clip, wav)
            wav.with_suffix(".txt").write_text(self.transcript.toPlainText().strip() + "\n", encoding="utf-8")
            fields["voice"] = str(wav)
        from vani.voice import recite as rc  # noqa: PLC0415

        opts = rc.ReciteOptions(TRY_TEXT[lang], lang, p.engine, fields["voice"], fields["style"], 108, 1,
                                speed=p.speed if p.engine == vp.INDICF5 else 1.0,
                                out_dir=paths.job_temp_dir(job_tag), name="try", description=fields["description"])
        mm_factory, eid = self._model_manager, p.engine
        speed = p.speed if p.engine == vp.PARLER else 1.0

        def work(progress, cancel):
            from vani.audio.recitation import RecitationSpec, build_recitation  # noqa: PLC0415

            mm = mm_factory()
            progress(1, "Loading the voice (first time takes up to a minute)")
            try:
                engine = mm.acquire(eid)
                cancel.check()
                res = rc.recite(opts, engine, scaled(progress, 10, 85), cancel)
            finally:
                mm.release_all()  # hand the GPU back at once
            progress(88, "Setting the speed")
            spec = RecitationSpec(res.wav_paths[0], speed=speed, repeats=1, gap_s=0.0, lead_in_s=0.0, tail_s=0.3,
                                  out_format="wav")
            out = build_recitation(spec, paths.job_temp_dir(job_tag) / "try_speed", scaled(progress, 88, 100),
                                   cancel, job_id=f"{job_tag}-pv")
            return Path(out), res.meta.get("peak_vram_gb")

        self.job = self.runner.submit(work, name=f"Try {p.name or 'the voice'}", gpu=True)
        sig = self.job.signals
        sig.progress.connect(self.panel.update_progress)
        sig.log.connect(log.info)
        sig.finished.connect(self._try_done)
        sig.failed.connect(self._on_failed)
        sig.cancelled.connect(self._on_cancelled)
        self.panel.set_running(True)
        self.panel.update_progress(0, "Waiting for the GPU (another job is using it)"
                                   if self.job.state == "queued" else "Starting")
        self._sync()

    def _try_done(self, result) -> None:
        wav, peak = result
        self.job = None
        self.try_wav = wav
        self.panel.finish("Spoken" + (f", peak GPU memory {peak:.2f} GB" if peak else ""))
        self._sync()
        self.toggle_play(self.try_wav, self.play_btn)

    def _on_failed(self, _tb: str) -> None:
        job, self.job = self.job, None
        self.panel.finish("Failed", full=False)
        self._sync()
        show_error(self, "Try it failed", job.error if job else None)

    def _on_cancelled(self) -> None:
        self.job = None
        self.panel.finish("Cancelled", full=False)
        self._sync()

    def cancel(self) -> None:
        if self.job is not None:
            self.runner.cancel(self.job.id)
            self.panel.stage.setText("Cancelling...")

    # ---------- playback ----------
    def toggle_play(self, wav: Path | None, btn) -> None:
        if self.player is not None and btn.text() == "Stop":
            self.stop_playback()
            return
        if wav is None or not Path(wav).is_file():
            return
        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer  # noqa: PLC0415
        except ImportError as exc:
            show_error(self, "Cannot play audio", exc)
            return
        self.stop_playback()
        if self.player is None:
            self.player = QMediaPlayer(self)
            self.audio_out = QAudioOutput(self)
            self.audio_out.setVolume(0.8)
            self.player.setAudioOutput(self.audio_out)
            self.player.playbackStateChanged.connect(self._on_play_state)
        self.player.setSource(QUrl.fromLocalFile(str(wav)))
        self.player.play()
        btn.setText("Stop")

    def stop_playback(self) -> None:
        if self.player is not None:
            self.player.stop()
            self.player.setSource(QUrl())
        if hasattr(self, "play_btn"):
            self.play_btn.setText("Play")
            self.play_clip_btn.setText("Play clip")

    def _on_play_state(self, state) -> None:
        from PySide6.QtMultimedia import QMediaPlayer  # noqa: PLC0415

        if state == QMediaPlayer.PlaybackState.StoppedState:
            QTimer.singleShot(0, lambda: (self.play_btn.setText("Play"), self.play_clip_btn.setText("Play clip")))

    def open_folder(self) -> None:
        folder = paths.voices_dir()
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def shutdown(self) -> None:
        self.stop_playback()
        if self.recorder.running:
            self.recorder.stop()
        self.count_timer.stop()


__all__ = ["VoicesTab", "Recorder", "TRY_TEXT"]
