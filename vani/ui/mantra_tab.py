"""Module 2.5: Mantras page: verse, voice, preview one round, build the japa track.

Preview speaks the verse once (a GPU job: the voice helper) and plays it at the
chosen speed. Build reuses that round when the voice settings have not changed,
so after a preview the track is FFmpeg work only. Speed for Parler is a time
stretch of the take; IndicF5 speaks slower itself, so its speed needs a new take.
"""

from __future__ import annotations

import logging
import os
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGridLayout,
                               QHBoxLayout, QLineEdit, QPlainTextEdit, QSlider, QSpinBox, QVBoxLayout,
                               QWidget)

from vani.core import paths
from vani.core.cancel import scaled
from vani.text import indic, presets
from vani.ui import theme
from vani.ui.loop_tab import AUDIO_FILTER, IMAGE_FILTER, unique_path
from vani.ui.widgets import JobPanel, button, card, label, show_error

log = logging.getLogger(__name__)

TTS_ENGINES = {  # engine id -> (name, languages, downloads)
    "indic-parler-tts": ("Indic Parler-TTS", ("sa", "ta", "hi"), ("indic-parler-tts", "flan-t5-tokenizer")),
    "indicf5": ("IndicF5", ("ta", "hi", "sa"), ("indicf5", "vocos-24khz")),
}
REPEAT_PRESETS = (1, 11, 21, 27, 54, 108)
SPEED_MIN, SPEED_MAX, SPEED_STEP = 75, 100, 5   # percent


def _downloaded(engine_id: str) -> bool:
    try:
        from vani.tools import download_models as dm  # noqa: PLC0415

        if engine_id not in TTS_ENGINES:  # your own model: ready when its files are there
            from vani.models import catalog  # noqa: PLC0415

            return catalog.row(engine_id).ready
        return all(dm.is_downloaded(dm.by_id(i)) for i in TTS_ENGINES[engine_id][2])
    except Exception:  # noqa: BLE001
        return False


@dataclass
class Round:
    """A spoken round kept for Build, and the settings it was spoken with."""
    wav: Path
    seed: int
    key: tuple
    seconds: float
    meta: dict = field(default_factory=dict)


class MantraTab(QWidget):
    manage_voices = Signal()

    def __init__(self, runner, model_manager_factory=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("page")
        self.runner = runner
        self._mm_factory = model_manager_factory
        self.job = None
        self.round: Round | None = None
        self.preview_wav: Path | None = None
        self.cover: Path | None = None
        self.last_output: Path | None = None
        self.player = None
        theme.load_script_fonts()
        self._build()
        self.apply_preset(presets.PRESETS[0])

    # ---------- layout ----------
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 24, 28, 20)
        outer.setSpacing(14)
        outer.addWidget(label("Mantras", "heading"))
        outer.addWidget(label("Paste a mantra or shloka in Sanskrit, Tamil or Hindi. The voice recites it once "
                              "with a breath at each danda, then the round is repeated up to 108 times, "
                              "optionally over a soundscape.", "muted", wrap=True))

        # Verse
        verse, lay = card()
        lay.addWidget(label("Verse", "subheading"))
        head = QHBoxLayout()
        head.setSpacing(6)
        head.addWidget(label("Presets", "muted"))
        self.preset_buttons = []
        for v in presets.PRESETS:
            b = button(v.name, "preset", v.text)
            b.clicked.connect(lambda _=False, v=v: self.apply_preset(v))
            head.addWidget(b)
            self.preset_buttons.append(b)
        head.addStretch(1)
        lay.addLayout(head)
        self.text = QPlainTextEdit()
        self.text.setPlaceholderText("Paste or type the verse. End half-lines with । and verses with ॥.")
        self.text.setMinimumHeight(110)
        self.text.setMaximumHeight(160)
        self.text.textChanged.connect(self._text_changed)
        lay.addWidget(self.text)
        self.summary = label("", "muted", wrap=True)
        lay.addWidget(self.summary)
        outer.addWidget(verse)

        # Voice
        voice, lay = card()
        lay.addWidget(label("Voice", "subheading"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(4)
        self.lang = QComboBox()
        for code, name in indic.LANGS.items():
            self.lang.addItem(name, code)
        self.profile = QComboBox()
        self.profile.setMinimumWidth(320)
        self.profile.setToolTip("Voices are made and changed on the Voices page")
        self.profiles = []
        self.voices_btn = button("Voices...", "secondary", "Make your own voice, or change one, on the Voices page")
        self.voices_btn.clicked.connect(self.manage_voices.emit)
        self.seed = QSpinBox()
        self.seed.setRange(-1, 2**31 - 2)
        self.seed.setValue(-1)
        self.seed.setSpecialValueText("Random")
        self.seed.setToolTip("Same verse, voice and seed = the same recitation again")
        for col, (name, w) in enumerate((("Language", self.lang), ("Voice profile", self.profile), ("", self.voices_btn),
                                         ("Seed", self.seed))):
            grid.addWidget(label(name, "muted"), 0, col)
            grid.addWidget(w, 1, col)
        grid.setColumnStretch(4, 1)
        lay.addLayout(grid)
        row = QHBoxLayout()
        self.whole_verse = QCheckBox("Speak each verse in one go (a more natural melody)")
        row.addWidget(self.whole_verse)
        row.addSpacing(18)
        row.addWidget(label("Pause at a danda", "muted"))
        self.pause_danda = self._seconds_box(0.0, 3.0, 0.6)
        row.addWidget(self.pause_danda)
        row.addWidget(label("at a double danda", "muted"))
        self.pause_double = self._seconds_box(0.0, 5.0, 1.2)
        row.addWidget(self.pause_double)
        row.addStretch(1)
        lay.addLayout(row)
        outer.addWidget(voice)

        # Track
        track, lay = card()
        lay.addWidget(label("Japa track", "subheading"))
        left = QFormLayout()
        left.setHorizontalSpacing(18)
        speed_row = QHBoxLayout()
        self.speed = QSlider(Qt.Orientation.Horizontal)
        self.speed.setRange(SPEED_MIN, SPEED_MAX)
        self.speed.setSingleStep(SPEED_STEP)
        self.speed.setPageStep(SPEED_STEP)
        self.speed.setTickInterval(SPEED_STEP)
        self.speed.setValue(85)
        self.speed_label = label("", "mono")
        self.speed.valueChanged.connect(self._speed_changed)
        self.speed.setFixedWidth(260)
        speed_row.addWidget(self.speed)
        speed_row.addWidget(self.speed_label)
        speed_row.addStretch(1)
        left.addRow("Speed", speed_row)
        rep_row = QHBoxLayout()
        self.repeats = QSpinBox()
        self.repeats.setRange(1, 108)
        self.repeats.setValue(108)
        self.repeats.setSuffix(" x")
        rep_row.addWidget(self.repeats)
        self.repeat_buttons = []
        for n in REPEAT_PRESETS:
            b = button(str(n), "preset")
            b.clicked.connect(lambda _=False, n=n: self.repeats.setValue(n))
            rep_row.addWidget(b)
            self.repeat_buttons.append(b)
        rep_row.addStretch(1)
        left.addRow("Repeats", rep_row)
        self.gap = self._seconds_box(0.0, 30.0, 2.0)
        self.gap.setMaximumWidth(140)
        left.addRow("Gap between rounds", self.gap)
        self.bed = QComboBox()
        self.bed.setMinimumWidth(240)
        self.bed.setMaximumWidth(420)
        self._fill_beds()
        left.addRow("Soundscape", self.bed)
        self.bed_db = QDoubleSpinBox()
        self.bed_db.setRange(-40.0, -6.0)
        self.bed_db.setSingleStep(1.0)
        self.bed_db.setDecimals(0)
        self.bed_db.setValue(-22.0)
        self.bed_db.setSuffix(" dB under the voice")
        self.bed_db.setMaximumWidth(220)
        left.addRow("Soundscape level", self.bed_db)
        right = left
        self.title = QLineEdit()
        self.title.setMaximumWidth(420)
        right.addRow("Title", self.title)
        cover_row = QHBoxLayout()
        self.cover_btn = button("Choose cover...", "secondary")
        self.cover_btn.clicked.connect(self._pick_cover)
        self.cover_clear = button("Plain cover", "secondary", "Use the plain cover with ॐ and the title")
        self.cover_clear.clicked.connect(lambda: self.set_cover(None))
        self.cover_preview = label("ॐ", "muted")
        self.cover_preview.setStyleSheet(f"font-family: '{theme.FONT_DEVANAGARI[0]}'; font-size: 40px; "
                                         f"color: {theme.PALETTE.accent_primary};")
        self.cover_preview.setFixedSize(72, 72)
        self.cover_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cover_row.addWidget(self.cover_preview)
        cover_row.addWidget(self.cover_btn)
        cover_row.addWidget(self.cover_clear)
        cover_row.addStretch(1)
        right.addRow("Cover", cover_row)
        self.fmt = QComboBox()
        self.fmt.setMaximumWidth(220)
        for text, val in (("MP3 (320 kbps)", "mp3"), ("FLAC (lossless)", "flac"), ("WAV", "wav")):
            self.fmt.addItem(text, val)
        right.addRow("Format", self.fmt)
        self.mp4 = QCheckBox("Also export an MP4 video (cover as a still image)")
        right.addRow("", self.mp4)
        lay.addLayout(left)

        actions = QHBoxLayout()
        self.preview_btn = button("Preview one round", "secondary",
                                  "Speak the verse once and play it, before the long build")
        self.preview_btn.clicked.connect(lambda: self.preview())
        self.retake_btn = button("Another take", "secondary", "Speak it again with a new seed")
        self.retake_btn.clicked.connect(lambda: self.preview(new_take=True))
        self.play_btn = button("Play", "secondary")
        self.play_btn.clicked.connect(self.toggle_play)
        self.build_btn = button("Build track", "primary")
        self.build_btn.clicked.connect(self.build)
        for b in (self.preview_btn, self.retake_btn, self.play_btn):
            actions.addWidget(b)
        actions.addStretch(1)
        actions.addWidget(self.build_btn)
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
        outer.addWidget(track)
        outer.addStretch(1)

        self.lang.currentIndexChanged.connect(self._lang_changed)
        self.profile.currentIndexChanged.connect(self._profile_changed)
        self._lang_changed()
        self._speed_changed()
        self._sync()

    @staticmethod
    def _seconds_box(lo: float, hi: float, value: float) -> QDoubleSpinBox:
        box = QDoubleSpinBox()
        box.setRange(lo, hi)
        box.setSingleStep(0.1)
        box.setDecimals(1)
        box.setValue(value)
        box.setSuffix(" s")
        return box

    def _fill_beds(self) -> None:
        self.bed.clear()
        self.bed.addItem("None", None)
        folder = paths.runtime_dir("soundscapes")
        if folder.is_dir():
            for f in sorted(folder.iterdir()):
                if f.suffix.lower() in (".wav", ".flac", ".mp3", ".ogg", ".m4a"):
                    self.bed.addItem(f.name, str(f))
        self.bed.addItem("Choose a file...", "pick")
        self.bed.activated.connect(self._bed_activated)

    def _bed_activated(self, index: int) -> None:
        if self.bed.itemData(index) != "pick":
            return
        f, _ = QFileDialog.getOpenFileName(self, "Pick a soundscape", str(paths.runtime_dir("soundscapes")),
                                           AUDIO_FILTER)
        if not f:
            self.bed.setCurrentIndex(0)
            return
        self.bed.insertItem(index, Path(f).name, f)
        self.bed.setCurrentIndex(index)

    # ---------- inputs ----------
    def apply_preset(self, verse) -> None:
        i = self.lang.findData(verse.lang)
        if i >= 0:
            self.lang.setCurrentIndex(i)
        self.text.setPlainText(verse.text)
        self.title.setText(verse.name)
        theme.set_line_height(self.text)

    def lang_code(self) -> str:
        return self.lang.currentData()

    def _lang_changed(self) -> None:
        lang = self.lang_code()
        self.text.setFont(theme.script_font(lang))
        theme.set_line_height(self.text)
        self.refresh_profiles()
        self._text_changed()

    def refresh_profiles(self, select: str | None = None) -> None:
        """Fill the Voice profile box for the language: built-in voices, then yours."""
        from vani.voice import profiles as vp  # noqa: PLC0415

        lang = self.lang_code()
        current = select or self.profile.currentData()
        every = vp.list_profiles(lang)
        downloaded = {eid: _downloaded(eid) for eid in {p.engine for p in every}}
        self.profiles = [p for p in every if not p.builtin] + [p for p in every if p.builtin]
        self.profile.blockSignals(True)
        self.profile.clear()
        for p in self.profiles:
            text = p.label
            if p.engine == "indicf5" and lang == "sa":
                text += ", experimental for Sanskrit"
            if not downloaded.get(p.engine, False):
                text += "  (not downloaded)"
            self.profile.addItem(text, p.id)
        default = next((p.id for p in self.profiles if p.builtin), None)
        i = self.profile.findData(current)
        self.profile.setCurrentIndex(i if i >= 0 else max(0, self.profile.findData(default)))
        self.profile.blockSignals(False)
        self._profile_changed(keep_speed=i >= 0)

    def current_profile(self):
        pid = self.profile.currentData()
        return next((p for p in self.profiles if p.id == pid), None)

    def engine_id(self) -> str | None:
        p = self.current_profile()
        return p.engine if p is not None else None

    def _profile_changed(self, *_, keep_speed: bool = False) -> None:
        p = self.current_profile()
        if p is not None and not keep_speed:
            self.speed.setValue(int(round(p.speed * 100)))
        self._speed_changed()
        self._sync()

    def _text_changed(self) -> None:
        text = self.text.toPlainText()
        segs = indic.split_segments(text, self.lang_code()) if text.strip() else []
        note = indic.summary(segs) if segs else "No text yet."
        warning = indic.check_language(text, self.lang_code()) if text.strip() else None
        self.summary.setText(note + (f"   {warning}" if warning else ""))
        self._sync()

    def _speed_changed(self) -> None:
        v = round(self.speed.value() / SPEED_STEP) * SPEED_STEP
        if v != self.speed.value():
            self.speed.setValue(v)
            return
        self.speed_label.setText(f"{v / 100:.2f}x")
        how = ("IndicF5 speaks slower itself, so a new speed needs a new preview."
               if self.engine_id() == "indicf5" else "Slowed after speaking; the pitch stays the same.")
        self.speed.setToolTip(how)

    def _pick_cover(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Pick a cover image", "", IMAGE_FILTER)
        if f:
            self.set_cover(Path(f))

    def set_cover(self, path: Path | None) -> None:
        self.cover = path
        if path is None:
            self.cover_preview.setPixmap(QPixmap())
            self.cover_preview.setText("ॐ")
        else:
            pm = QPixmap(str(path))
            if pm.isNull():
                self.cover = None
                show_error(self, "Cannot open the image", message=f"{path.name} is not an image Qt can read.")
            else:
                self.cover_preview.setPixmap(pm.scaled(96, 96, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                                       Qt.TransformationMode.SmoothTransformation))
        self._sync()

    def _sync(self) -> None:
        if not hasattr(self, "build_btn"):
            return
        busy = self.job is not None
        has_text = bool(self.text.toPlainText().strip())
        for w in (self.text, self.lang, self.profile, self.voices_btn, self.seed, self.whole_verse, self.pause_danda,
                  self.pause_double, self.speed, self.repeats, self.gap, self.bed, self.bed_db, self.title,
                  self.cover_btn, self.fmt, self.mp4, *self.preset_buttons, *self.repeat_buttons):
            w.setEnabled(not busy)
        self.cover_clear.setEnabled(not busy and self.cover is not None)
        has_voice = self.current_profile() is not None
        self.preview_btn.setEnabled(not busy and has_text and has_voice)
        self.retake_btn.setEnabled(not busy and has_text and self.round is not None)
        self.play_btn.setEnabled(not busy and self.preview_wav is not None)
        self.build_btn.setEnabled(not busy and has_text and has_voice)

    # ---------- settings ----------
    def speed_value(self) -> float:
        return self.speed.value() / 100

    def voice_key(self) -> tuple:
        """Everything that changes the spoken round (not the track around it)."""
        p = self.current_profile()
        eid = p.engine if p is not None else None
        return (self.text.toPlainText().strip(), self.lang_code(), p.id if p else None, p.key()[:5] if p else None,
                self.whole_verse.isChecked(), self.pause_danda.value(), self.pause_double.value(),
                self.speed_value() if eid == "indicf5" else None)

    def _round_reusable(self) -> bool:
        if self.round is None or self.round.key != self.voice_key() or not self.round.wav.is_file():
            return False
        return self.seed.value() < 0 or self.seed.value() == self.round.seed

    def _reciter(self, seed: int | None, job_tag: str):
        """The worker function that speaks one round (runs in the job thread)."""
        from vani.voice import recite as rc  # noqa: PLC0415

        p = self.current_profile()
        eid, f = p.engine, p.tts_fields()
        opts = rc.ReciteOptions(self.text.toPlainText(), self.lang_code(), eid, f["voice"], f["style"], seed, 1,
                                self.whole_verse.isChecked(), self.speed_value() if eid == "indicf5" else 1.0,
                                self.pause_danda.value(), self.pause_double.value(),
                                out_dir=paths.job_temp_dir(job_tag), name=self.title.text().strip() or None,
                                description=f["description"], profile=p.id)
        key = self.voice_key()
        mm_factory = self._model_manager

        def speak(progress, cancel) -> Round:
            progress(1, "Loading the voice (first time takes up to a minute)")
            log.info("Loading %s", eid)
            engine = mm_factory().acquire(eid)
            cancel.check()
            res = rc.recite(opts, engine, scaled(progress, 10, 100), cancel)
            if res.warning:
                log.warning("%s", res.warning)
            return Round(res.wav_paths[0], res.seeds[0], key, res.seconds[0], res.meta)

        return speak

    def _model_manager(self):
        if self._mm_factory is not None:
            return self._mm_factory()
        from vani.core.model_manager import get_model_manager  # noqa: PLC0415

        return get_model_manager()

    def _spec(self, round_wav: Path, repeats: int | None = None, preview: bool = False):
        from vani.audio.recitation import RecitationSpec  # noqa: PLC0415

        eid = self.engine_id()
        bed = self.bed.currentData()
        return RecitationSpec(
            round_wav, speed=1.0 if eid == "indicf5" else self.speed_value(),
            repeats=repeats or self.repeats.value(), gap_s=self.gap.value(),
            bed=None if preview or bed in (None, "pick") else Path(bed), bed_db=self.bed_db.value(),
            lead_in_s=0.0 if preview else 3.0, tail_s=0.3 if preview else 6.0,
            out_format="wav" if preview else self.fmt.currentData())

    # ---------- jobs ----------
    def preview(self, new_take: bool = False) -> None:
        if not self.text.toPlainText().strip():
            return
        from vani.audio.recitation import build_recitation  # noqa: PLC0415

        self.stop_playback()
        reuse = not new_take and self._round_reusable()
        seed = None if new_take or self.seed.value() < 0 else self.seed.value()
        job_tag = f"mantra-{uuid.uuid4().hex[:8]}"
        speak = None if reuse else self._reciter(seed, job_tag)
        old = self.round
        make_spec = self._spec

        def work(progress, cancel):
            rnd = old if reuse else speak(scaled(progress, 0, 85), cancel)
            progress(88, "Setting the speed")
            wav = build_recitation(make_spec(rnd.wav, repeats=1, preview=True),
                                   paths.job_temp_dir(job_tag) / "preview", scaled(progress, 88, 100), cancel,
                                   job_id=f"{job_tag}-pv")
            return rnd, wav

        self._submit(work, "Preview one round", gpu=not reuse, done=self._preview_done)

    def build(self) -> None:
        if not self.text.toPlainText().strip():
            return
        from vani.audio.recitation import make_track  # noqa: PLC0415
        from vani.voice.recite import file_stem  # noqa: PLC0415

        self.stop_playback()
        reuse = self._round_reusable()
        seed = None if self.seed.value() < 0 else self.seed.value()
        job_tag = f"mantra-{uuid.uuid4().hex[:8]}"
        speak = None if reuse else self._reciter(seed, job_tag)
        old = self.round
        repeats = self.repeats.value()
        title = self.title.text().strip() or indic.split_segments(self.text.toPlainText(), self.lang_code())[0].text
        subtitle = (f"{repeats}× · " if repeats > 1 else "") + indic.LANGS[self.lang_code()]
        dst = unique_path(paths.runtime_dir("outputs") / f"{file_stem(title)}_{repeats}x.{self.fmt.currentData()}")
        dst = dst.with_suffix("")  # make_track adds the format's suffix
        make_spec, cover, mp4 = self._spec, self.cover, self.mp4.isChecked()

        def work(progress, cancel):
            rnd = old if reuse else speak(scaled(progress, 0, 30), cancel)
            if not reuse:
                self._model_manager().release_all()  # hand the GPU back for the FFmpeg work
            progress.log(f"Building {repeats} round(s) -> {dst.name}")
            done = make_track(make_spec(rnd.wav), dst, title, cover, subtitle, mp4,
                              scaled(progress, 0 if reuse else 30, 100), cancel)
            return rnd, done

        self._submit(work, "Build japa track", gpu=not reuse, done=self._build_done)

    def _submit(self, work, name: str, gpu: bool, done) -> None:
        self.job = self.runner.submit(work, name=name, gpu=gpu)
        sig = self.job.signals
        sig.progress.connect(self.panel.update_progress)
        sig.log.connect(log.info)
        sig.finished.connect(done)
        sig.failed.connect(self._on_failed)
        sig.cancelled.connect(self._on_cancelled)
        self.result.setText("")
        self.panel.set_running(True)
        self.panel.update_progress(0, "Waiting for the GPU (another job is using it)"
                                   if self.job.state == "queued" else "Starting")
        self._sync()

    def _keep_round(self, rnd: Round) -> None:
        self.round = rnd
        if self.seed.value() < 0:
            self.seed.setToolTip(f"Last take: seed {rnd.seed}. Type it here to keep this take for good.")

    def _preview_done(self, result) -> None:
        rnd, wav = result
        self.job = None
        self._keep_round(rnd)
        self.preview_wav = Path(wav)
        self.panel.finish(f"Round ready: {rnd.seconds:.1f} s spoken, seed {rnd.seed}")
        self._sync()
        self.toggle_play()

    def _build_done(self, result) -> None:
        rnd, done = result
        self.job = None
        self._keep_round(rnd)
        self.last_output = done.audio
        self.panel.finish(f"Done: {done.seconds / 60:.1f} min")
        files = [done.audio] + ([done.mp4] if done.mp4 else [])
        self.result.setText("Saved: " + "   ".join(str(f) for f in files) + f"   (seed {rnd.seed})")
        log.info("Built %s", ", ".join(str(f) for f in files))
        self._sync()

    def _on_failed(self, _tb: str) -> None:
        job, self.job = self.job, None
        self.panel.finish("Failed", full=False)
        self._sync()
        show_error(self, "The recitation failed", job.error if job else None)

    def _on_cancelled(self) -> None:
        self.job = None
        self.panel.finish("Cancelled. No half-made file was kept.", full=False)
        self._sync()
        log.info("Mantra job cancelled")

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

    # ---------- playback ----------
    def toggle_play(self) -> None:
        if self.player is not None and self.play_btn.text() == "Stop":
            self.stop_playback()
            return
        if self.preview_wav is None or not self.preview_wav.is_file():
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
        self.player.stop()
        self.player.setSource(QUrl.fromLocalFile(str(self.preview_wav)))
        self.player.play()
        self.play_btn.setText("Stop")

    def stop_playback(self) -> None:
        if self.player is not None:
            self.player.stop()
            self.player.setSource(QUrl())
        self.play_btn.setText("Play")

    def _on_play_state(self, state) -> None:
        from PySide6.QtMultimedia import QMediaPlayer  # noqa: PLC0415

        if state == QMediaPlayer.PlaybackState.StoppedState:
            QTimer.singleShot(0, lambda: self.play_btn.setText("Play"))

    def open_outputs(self) -> None:
        folder = paths.runtime_dir("outputs")
        folder.mkdir(parents=True, exist_ok=True)
        if os.name == "nt" and self.last_output is not None and self.last_output.exists():
            import subprocess  # noqa: PLC0415

            subprocess.Popen(["explorer", "/select,", str(self.last_output)])  # noqa: S603,S607
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def shutdown(self) -> None:
        self.stop_playback()


__all__ = ["MantraTab", "REPEAT_PRESETS", "TTS_ENGINES"]
