"""Module 1.9: Soundscape tab: prompt, presets, length, variations, generate.

Generation runs as a GPU job on the shared JobRunner; the model loads inside
the worker (ModelManager.acquire), so the window never imports torch. Clips land
in temp/<job>/ first; "Save" copies the ones you keep into soundscapes/.
"""

from __future__ import annotations

import logging
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QUrl, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QGridLayout, QHBoxLayout,
                               QPlainTextEdit, QSpinBox, QVBoxLayout, QWidget)

from vani.core import config, paths
from vani.core.cancel import scaled
from vani.engines import registry
from vani.engines.base_engine import GenerationRequest
from vani.ui.widgets import JobPanel, button, card, label, show_error

log = logging.getLogger(__name__)

MIN_SECONDS, MAX_SECONDS, DEFAULT_SECONDS = 5, 30, 20


@dataclass(frozen=True)
class Preset:
    name: str
    prompt: str
    engine: str


PRESETS: tuple[Preset, ...] = (
    Preset("Rain", "Gentle steady rain falling on leaves and a tin roof, calm, no thunder", "audioldm2-base"),
    Preset("Flowing stream", "A clear mountain stream flowing over smooth stones, soft water babbling",
           "audioldm2-base"),
    Preset("Forest wind", "Soft wind moving through tall forest trees, rustling leaves, distant birds",
           "audioldm2-base"),
    Preset("Tanpura", "Indian classical tanpura drone in C, slow and meditative, rich overtones, no percussion",
           "musicgen-small"),
    Preset("Flute", "Slow meditative bamboo flute melody, Indian bansuri, soft reverb, peaceful, no drums",
           "musicgen-small"),
    Preset("Singing bowl", "Tibetan singing bowl struck gently, long resonant ringing tone, calm meditation",
           "audioldm2-base"),
)


def _downloaded_ids() -> set[str]:
    try:
        from vani.tools import download_models  # noqa: PLC0415 - light: huggingface_hub loads lazily

        return {m.engine_id for m in download_models.PHASE1_MODELS if download_models.is_downloaded(m)}
    except Exception:  # noqa: BLE001
        return set()


class ClipRow(QWidget):
    """One generated variation: name, Play/Stop, Save."""

    play_clicked = Signal(object)   # Path
    save_clicked = Signal(object)

    def __init__(self, index: int, path: Path, seed: int) -> None:
        super().__init__()
        self.path = path
        self.saved_to: Path | None = None
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        self.name = label(f"Variation {index}", None)
        self.info = label(f"seed {seed}", "mono")
        self.play_btn = button("Play", "secondary")
        self.save_btn = button("Save", "secondary", "Copy this clip into the soundscapes folder")
        self.play_btn.clicked.connect(lambda: self.play_clicked.emit(self.path))
        self.save_btn.clicked.connect(lambda: self.save_clicked.emit(self))
        lay.addWidget(self.name)
        lay.addWidget(self.info)
        lay.addStretch(1)
        lay.addWidget(self.play_btn)
        lay.addWidget(self.save_btn)

    def mark_saved(self, dst: Path) -> None:
        self.saved_to = dst
        self.save_btn.setText("Saved")
        self.save_btn.setEnabled(False)
        self.save_btn.setToolTip(str(dst))


class SoundscapeTab(QWidget):
    """Text to soundscape clips. Emits send_to_loop(list[Path]) for the Loop Extender."""

    send_to_loop = Signal(list)
    engine_in_use = Signal(str)

    def __init__(self, runner, model_manager_factory=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("page")
        self.runner = runner
        self._mm_factory = model_manager_factory
        self.job = None
        self.last_job_dir: Path | None = None
        self.rows: list[ClipRow] = []
        self.player = None
        self._playing: Path | None = None
        self._build()

    # ---------- layout ----------
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 24, 28, 20)
        outer.setSpacing(14)
        outer.addWidget(label("Soundscapes", "heading"))
        outer.addWidget(label("Describe a sound and the AI makes short clips (5 to 30 seconds). "
                              "Keep the ones you like, then turn them into long tracks in the Loop Extender.",
                              "muted", wrap=True))

        box, lay = card()
        lay.addWidget(label("Presets", "muted"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        self.preset_buttons = []
        for i, p in enumerate(PRESETS):
            b = button(p.name, "preset", p.prompt)
            b.clicked.connect(lambda _=False, p=p: self.apply_preset(p))
            grid.addWidget(b, 0, i)
            self.preset_buttons.append(b)
        grid.setColumnStretch(len(PRESETS), 1)
        lay.addLayout(grid)
        lay.addWidget(label("Prompt", "muted"))
        self.prompt = QPlainTextEdit()
        self.prompt.setPlaceholderText("e.g. gentle rain on leaves, calm, no thunder")
        self.prompt.setFixedHeight(76)
        lay.addWidget(self.prompt)

        form = QGridLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(4)
        self.engine = QComboBox()
        self._fill_engines()
        self.engine.setToolTip("Sounds and ambience: AudioLDM 2 (sounds). Melodic drones and instruments: "
                               "MusicGen Small or AudioLDM 2 (music).")
        self.seconds = QSpinBox()
        self.seconds.setRange(MIN_SECONDS, MAX_SECONDS)
        self.seconds.setValue(DEFAULT_SECONDS)
        self.seconds.setSuffix(" s")
        self.variations = QSpinBox()
        self.variations.setRange(1, 3)
        self.variations.setValue(2)
        self.variations.setToolTip("How many different takes to make from the same prompt")
        self.seed = QSpinBox()
        self.seed.setRange(-1, 2**31 - 2)
        self.seed.setValue(-1)
        self.seed.setSpecialValueText("Random")
        self.seed.setToolTip("Same prompt + same seed = the same clip again. Leave on Random to explore.")
        self.high_quality = QCheckBox("High quality (AudioLDM 2 only, about twice as slow)")
        self.engine.setMinimumWidth(240)
        for w in (self.seconds, self.variations, self.seed):
            w.setMinimumWidth(110)
        form.addWidget(label("Engine", "muted"), 0, 0)
        form.addWidget(self.engine, 1, 0)
        form.addWidget(label("Length", "muted"), 0, 1)
        form.addWidget(self.seconds, 1, 1)
        form.addWidget(label("Variations", "muted"), 0, 2)
        form.addWidget(self.variations, 1, 2)
        form.addWidget(label("Seed", "muted"), 0, 3)
        form.addWidget(self.seed, 1, 3)
        form.setColumnStretch(4, 1)
        lay.addLayout(form)

        actions = QHBoxLayout()
        self.generate_btn = button("Generate", "primary")
        self.generate_btn.clicked.connect(self.generate)
        actions.addWidget(self.generate_btn)
        actions.addSpacing(12)
        actions.addWidget(self.high_quality)
        actions.addStretch(1)
        lay.addLayout(actions)
        self.panel = JobPanel()
        self.panel.pause_clicked.connect(self._toggle_pause)
        self.panel.cancel_clicked.connect(self.cancel)
        lay.addWidget(self.panel)
        outer.addWidget(box)

        res, self.results_lay = card()
        head = QHBoxLayout()
        head.addWidget(label("Results", "subheading"))
        head.addStretch(1)
        self.save_all_btn = button("Save all", "secondary")
        self.save_all_btn.clicked.connect(self.save_all)
        self.to_loop_btn = button("Use in Loop Extender", "secondary",
                                  "Save these clips and open them in the Loop Extender")
        self.to_loop_btn.clicked.connect(self._send_to_loop)
        head.addWidget(self.save_all_btn)
        head.addWidget(self.to_loop_btn)
        self.results_lay.addLayout(head)
        self.empty_note = label("Nothing yet. Pick a preset or write a prompt, then press Generate.", "muted")
        self.results_lay.addWidget(self.empty_note)
        self.rows_lay = QVBoxLayout()
        self.results_lay.addLayout(self.rows_lay)
        outer.addWidget(res)
        outer.addStretch(1)
        self._set_busy(False)

    def refresh_engines(self) -> None:
        """Fill the engine list again (a model was added, removed or downloaded); keeps the pick."""
        current = self.engine.currentData()
        self._fill_engines()
        i = self.engine.findData(current)
        if i >= 0:
            self.engine.setCurrentIndex(i)

    def _fill_engines(self) -> None:
        have = _downloaded_ids()
        self.engine.clear()
        for spec in registry.list_specs():
            if spec.domain != "soundscape":
                continue
            name = spec.display_name or spec.id
            builtin = spec.id in {s.id for s in registry.BUILTIN_SPECS}
            if builtin and spec.id not in have:
                name += "  (not downloaded)"
            self.engine.addItem(name, spec.id)

    # ---------- actions ----------
    def apply_preset(self, preset: Preset) -> None:
        self.prompt.setPlainText(preset.prompt)
        i = self.engine.findData(preset.engine)
        if i >= 0:
            self.engine.setCurrentIndex(i)

    def _set_busy(self, busy: bool) -> None:
        for w in (self.generate_btn, self.prompt, self.engine, self.seconds, self.variations, self.seed,
                  self.high_quality, *self.preset_buttons):
            w.setEnabled(not busy)
        has_rows = bool(self.rows)
        self.save_all_btn.setEnabled(has_rows and not busy)
        self.to_loop_btn.setEnabled(has_rows and not busy)
        self.panel.set_running(busy)

    def _model_manager(self):
        if self._mm_factory is not None:
            return self._mm_factory()
        from vani.core.model_manager import get_model_manager  # noqa: PLC0415

        return get_model_manager()

    def generate(self) -> None:
        prompt = self.prompt.toPlainText().strip()
        if not prompt:
            show_error(self, "Write a prompt first", message="Describe the sound you want, or pick a preset.")
            return
        engine_id = self.engine.currentData()
        req = GenerationRequest(
            prompt=prompt, seconds=float(self.seconds.value()), variations=self.variations.value(),
            seed=None if self.seed.value() < 0 else self.seed.value(),
            steps=200 if self.high_quality.isChecked() and engine_id.startswith("audioldm2") else None)
        self._clear_results()
        mm_factory = self._model_manager
        job_tag = f"gen-{uuid.uuid4().hex[:8]}"

        def work(progress, cancel):
            progress(1, "Loading the model (first time takes a while)")
            progress.log(f"Loading {engine_id}")
            engine = mm_factory().acquire(engine_id)
            cancel.check()
            progress.log(f"Generating {req.variations} x {req.seconds:g} s: {req.prompt}")
            return engine.synthesize(req, scaled(progress, 8, 100), cancel, job_id=job_tag)

        self.job = self.runner.submit(work, name=f"Generate ({engine_id})", gpu=True)
        self.last_job_dir = paths.runtime_dir("temp") / job_tag
        sig = self.job.signals
        sig.progress.connect(self.panel.update_progress)
        sig.log.connect(log.info)
        sig.finished.connect(self._on_finished)
        sig.failed.connect(self._on_failed)
        sig.cancelled.connect(self._on_cancelled)
        self._set_busy(True)
        self.panel.update_progress(0, "Waiting for the GPU (another job is using it)" if self.job.state == "queued" else "Starting")
        self.engine_in_use.emit(engine_id)
        log.info("Generate: %s, %s s, %s variation(s)", engine_id, req.seconds, req.variations)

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
            self.panel.stage.setText("Cancelling at the next step...")

    def _on_finished(self, result) -> None:
        self.job = None
        meta = result.meta
        took = meta.get("seconds_taken")
        peak = meta.get("peak_vram_gb")
        extra = f" in {took} s" if took is not None else ""
        if peak:
            extra += f", peak GPU memory {peak} GB"
        self.panel.finish(f"Done{extra}")
        log.info("Generated %d clip(s)%s", len(result.wav_paths), extra)
        seed = meta.get("seed", 0)
        self.empty_note.setVisible(not result.wav_paths)
        for i, p in enumerate(result.wav_paths, 1):
            row = ClipRow(i, Path(p), seed)
            row.play_clicked.connect(self.toggle_play)
            row.save_clicked.connect(self.save_row)
            self.rows_lay.addWidget(row)
            self.rows.append(row)
        self._meta = meta
        self._set_busy(False)

    def _on_failed(self, _tb: str) -> None:
        job, self.job = self.job, None
        self.panel.finish("Failed", full=False)
        self._set_busy(False)
        show_error(self, "Generation failed", job.error if job else None)

    def _on_cancelled(self) -> None:
        self.job = None
        self.panel.finish("Cancelled", full=False)
        self._set_busy(False)
        self._purge_last()
        log.info("Generation cancelled")

    # ---------- results ----------
    def _clear_results(self) -> None:
        self.stop_playback()
        for row in self.rows:
            row.setParent(None)
            row.deleteLater()
        self.rows.clear()
        self.empty_note.setVisible(True)
        self._purge_last()

    def _purge_last(self) -> None:
        """Unsaved clips of the previous run live only in temp/; drop them."""
        if self.last_job_dir is not None and config.load_config().auto_purge_temp:
            shutil.rmtree(self.last_job_dir, ignore_errors=True)
        self.last_job_dir = None

    def save_row(self, row: ClipRow) -> Path:
        if row.saved_to is not None:
            return row.saved_to
        keep = paths.runtime_dir("soundscapes")
        keep.mkdir(parents=True, exist_ok=True)
        meta = getattr(self, "_meta", {})
        dst = keep / f"{meta.get('engine', 'clip')}_{meta.get('seed', 0)}_{row.path.name}"
        shutil.copy2(row.path, dst)
        row.mark_saved(dst)
        log.info("Saved %s", dst)
        return dst

    def save_all(self) -> list[Path]:
        return [self.save_row(r) for r in self.rows]

    def _send_to_loop(self) -> None:
        self.send_to_loop.emit(self.save_all())

    # ---------- playback (QtMultimedia is loaded on first use only) ----------
    def toggle_play(self, path: Path) -> None:
        if self._playing == path:
            self.stop_playback()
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
        self.player.setSource(QUrl.fromLocalFile(str(path)))
        self._playing = path
        self.player.play()
        self._refresh_play_buttons()

    def stop_playback(self) -> None:
        if self.player is not None:
            self.player.stop()
            self.player.setSource(QUrl())  # release the file so temp/ can be cleaned
        self._playing = None
        self._refresh_play_buttons()

    def _on_play_state(self, state) -> None:
        from PySide6.QtMultimedia import QMediaPlayer  # noqa: PLC0415

        if state == QMediaPlayer.PlaybackState.StoppedState and self._playing is not None:
            self._playing = None
            self._refresh_play_buttons()

    def _refresh_play_buttons(self) -> None:
        for row in self.rows:
            row.play_btn.setText("Stop" if row.path == self._playing else "Play")

    def shutdown(self) -> None:
        """Called when the window closes."""
        self.stop_playback()
        self._purge_last()


__all__ = ["PRESETS", "Preset", "SoundscapeTab"]
