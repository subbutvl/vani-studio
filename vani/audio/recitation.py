"""Module 2.4: turn one spoken round of a mantra into a finished japa track.

The voice speaks the verse once (vani/voice/recite.py). Everything here is
audio work on that one take, so 108 rounds cost one AI run, not 108:

1. Speed: a pitch-preserving time stretch (FFmpeg atempo) to 0.75-1.0x.
2. Japa loop: the round plus a gap of silence, repeated 1-108 times. FFmpeg
   repeats one WAV sample for sample, so round 108 is identical to round 1.
3. Bed (optional): a soundscape clip made seamless to the full length by the
   Phase 1 loop extender, mixed about 22 dB under the voice. It fades in
   during a short lead-in before the first round and out after the last.
4. Loudness: two-pass to -16 LUFS / -1.5 dBTP, then MP3 320 kbps (or WAV/FLAC)
   with title and cover, and an optional 1080p still-image MP4.

CLI (from a round made with --recite):
    python -m vani.audio.recitation round.wav --repeats 108 --speed 0.85 --bed soundscapes\\rain.wav
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import numpy as np
import soundfile as sf

from vani.audio import ffmpeg_tools
from vani.core import paths
from vani.core.cancel import CancelToken, ProgressFn, no_progress, scaled

SR = 44100
REPEAT_PRESETS = (1, 11, 21, 27, 54, 108)
MAX_REPEATS = 108


@dataclass
class RecitationSpec:
    round_wav: Path                 # one spoken round, pauses included (from --recite)
    speed: float = 0.85             # 0.75-1.0; 1.0 = as spoken
    repeats: int = 1                # 1-108
    gap_s: float = 2.0              # silence between rounds
    bed: Path | None = None         # a soundscape clip, or None
    bed_db: float = -22.0           # bed loudness relative to the voice, in dB (LU)
    lead_in_s: float = 3.0          # before the first round (the bed fades in here)
    tail_s: float = 6.0             # after the last round (the bed fades out here)
    out_format: Literal["mp3", "wav", "flac"] = "mp3"
    loudness_lufs: float = -16.0
    true_peak_db: float = -1.5
    mp3_kbps: int = 320

    def validate(self, need_round: bool = True) -> None:
        """need_round=False checks only the settings (before the round is spoken)."""
        if need_round and not Path(self.round_wav).is_file():
            raise FileNotFoundError(2, "Recitation round not found", str(self.round_wav))
        if not 0.75 <= self.speed <= 1.0:
            raise ValueError("Speed must be 0.75x to 1.0x.")
        if not 1 <= self.repeats <= MAX_REPEATS:
            raise ValueError(f"Repeats must be 1 to {MAX_REPEATS}.")
        if not 0 <= self.gap_s <= 30:
            raise ValueError("The gap between rounds must be 0 to 30 seconds.")
        if self.bed is not None and not Path(self.bed).is_file():
            raise FileNotFoundError(2, "Soundscape clip not found", str(self.bed))
        if not -40 <= self.bed_db <= -6:
            raise ValueError("The soundscape level must be -40 to -6 dB under the voice.")
        if self.lead_in_s < 0 or self.tail_s < 0:
            raise ValueError("Lead-in and tail cannot be negative.")

    def round_seconds(self, spoken_s: float) -> float:
        return spoken_s / self.speed

    def total_seconds(self, spoken_s: float) -> float:
        """Track length: lead-in, the rounds with gaps between them (none after the last), tail."""
        return (self.lead_in_s + self.repeats * self.round_seconds(spoken_s)
                + (self.repeats - 1) * self.gap_s + self.tail_s)


def _atempo_chain(speed: float) -> str:
    """atempo takes 0.5-100 per instance; 0.75-1.0 needs one."""
    return f"atempo={speed:.6f}"


def build_round(spec: RecitationSpec, work: Path, cancel: CancelToken | None = None) -> Path:
    """The round at the chosen speed, 44.1 kHz stereo float WAV, with the gap after it."""
    stretched = work / "round_speed.wav"
    if abs(spec.speed - 1.0) < 1e-6:
        ffmpeg_tools.run_ffmpeg(["-i", spec.round_wav, "-ar", str(SR), "-ac", "2", "-c:a", "pcm_f32le",
                                 stretched], cancel=cancel)
    else:
        ffmpeg_tools.run_ffmpeg(["-i", spec.round_wav, "-af", _atempo_chain(spec.speed), "-ar", str(SR),
                                 "-ac", "2", "-c:a", "pcm_f32le", stretched], cancel=cancel)
    audio, sr = sf.read(stretched, dtype="float32", always_2d=True)
    assert sr == SR
    audio = _trim_silence(audio)
    gap = np.zeros((int(round(spec.gap_s * SR)), 2), np.float32)
    out = work / "round_gap.wav"
    sf.write(out, np.concatenate([audio, gap]), SR, subtype="FLOAT")
    (work / "round.json").write_text(json.dumps({"round_samples": int(audio.shape[0]),
                                                 "gap_samples": int(gap.shape[0])}), encoding="utf-8")
    return out


def _trim_silence(audio: np.ndarray, threshold: float = 10 ** (-60 / 20)) -> np.ndarray:
    """Drop near-silent samples at the very start and end (keeps the pauses inside),
    with a 20 ms margin, so the gap between rounds is exactly what was asked."""
    loud = np.flatnonzero(np.abs(audio).max(axis=1) > threshold)
    if loud.size == 0:
        raise ValueError("The recitation round is silent.")
    margin = int(0.02 * SR)
    return audio[max(0, loud[0] - margin): loud[-1] + margin + 1]


def _voice_graph(round_samples: int, gap_samples: int, spec: RecitationSpec, total_s: float) -> str:
    """Filter for input 0 (round+gap, looped): drop the last gap, add lead-in and tail."""
    last = spec.repeats * (round_samples + gap_samples) - gap_samples
    lead = int(round(spec.lead_in_s * SR))
    return (f"[0:a]atrim=end_sample={last},asetpts=N/SR/TB,"
            f"adelay={lead}S|{lead}S,apad=whole_len={int(round(total_s * SR))}[voice]")


def build_recitation(spec: RecitationSpec, dst: Path, progress: ProgressFn = no_progress,
                     cancel: CancelToken | None = None, job_id: str | None = None,
                     keep_temp: bool = False) -> Path:
    """Write the finished track to dst (suffix from spec.out_format). Returns its path."""
    from vani.audio import loop_extender  # noqa: PLC0415

    spec.validate()
    dst = Path(dst).with_suffix("." + spec.out_format)
    dst.parent.mkdir(parents=True, exist_ok=True)
    job_id = job_id or f"japa-{uuid.uuid4().hex[:8]}"
    work = paths.job_temp_dir(job_id)
    partial = dst.with_name(dst.stem + ".partial" + dst.suffix)
    try:
        progress(0, "Setting the speed")
        round_gap = build_round(spec, work, cancel)
        info = json.loads((work / "round.json").read_text(encoding="utf-8"))
        round_n, gap_n = info["round_samples"], info["gap_samples"]
        total_s = (spec.lead_in_s + (spec.repeats * (round_n + gap_n) - gap_n) / SR + spec.tail_s)

        inputs = ["-stream_loop", str(spec.repeats - 1), "-i", round_gap]
        graph = _voice_graph(round_n, gap_n, spec, total_s)
        if spec.bed is not None:
            progress(5, "Preparing the soundscape")
            bed_wav = work / "bed.wav"
            loop_extender.extend_loop(
                loop_extender.LoopSpec(sources=[Path(spec.bed)], target_minutes=total_s / 60,
                                       fade_in_s=max(spec.lead_in_s, 0.5), fade_out_s=max(spec.tail_s, 0.5),
                                       out_format="wav", loudness_lufs=spec.loudness_lufs),
                bed_wav, progress=scaled(progress, 5, 35), cancel=cancel, job_id=f"{job_id}-bed")
            voice_lufs = _integrated(round_gap, cancel)
            bed_lufs = _integrated(bed_wav, cancel)
            gain = (voice_lufs + spec.bed_db) - bed_lufs
            inputs += ["-i", bed_wav]
            graph += (f";[1:a]atrim=end={total_s:.6f},volume={gain:.3f}dB[bed]"
                      ";[voice][bed]amix=inputs=2:normalize=0:duration=first[mix]")
        else:
            graph += ";[voice]anull[mix]"

        progress(40, "Measuring loudness")
        measured = _measure(inputs, graph, spec, cancel)
        # A plain gain, not loudnorm's second pass: loudnorm switches to dynamic mode
        # when the loudness range is wide (a quiet bed between rounds), which would
        # squeeze the bed up towards the voice. The limiter catches the peaks.
        gain_db = spec.loudness_lufs - float(measured["input_i"])
        # The limiter sees samples, not the true peak between them (and MP3 adds a
        # little), so it sits 0.5 dB lower to keep the true peak under the target.
        limit = 10 ** ((spec.true_peak_db - 0.5) / 20)
        final = graph + f";[mix]volume={gain_db:.3f}dB,alimiter=limit={limit:.4f}:level=false[out]"
        ffmpeg_tools.run_ffmpeg(
            [*inputs, "-filter_complex", final, "-map", "[out]", "-t", f"{total_s:.6f}",
             "-ar", str(SR), "-ac", "2", *ffmpeg_tools.codec_args(partial, spec.mp3_kbps), partial],
            progress=scaled(progress, 50, 100), cancel=cancel, duration_s=total_s,
            label="Building the japa track")
        partial.replace(dst)
        progress(100, "Done")
        return dst
    finally:
        partial.unlink(missing_ok=True)
        if not keep_temp:
            shutil.rmtree(work, ignore_errors=True)


def _integrated(path: Path, cancel: CancelToken | None) -> float:
    """Integrated loudness in LUFS (gated, so the pauses between words do not count)."""
    return float(ffmpeg_tools.loudnorm_measure(path, cancel=cancel)["input_i"])


def _measure(inputs: list, graph: str, spec: RecitationSpec, cancel: CancelToken | None) -> dict:
    stderr = ffmpeg_tools.run_ffmpeg(
        [*inputs, "-filter_complex",
         graph + f";[mix]loudnorm=I={spec.loudness_lufs}:TP={spec.true_peak_db}:LRA=11:print_format=json[m]",
         "-map", "[m]", "-f", "null", "-"], cancel=cancel)
    match = ffmpeg_tools._JSON_BLOCK.search(stderr)
    if not match:
        raise ffmpeg_tools.FfmpegError("Could not read the loudness measurement.", stderr[-2000:])
    return json.loads(match.group(0))


@dataclass
class TrackResult:
    audio: Path
    cover: Path | None
    mp4: Path | None
    seconds: float


def make_track(spec: RecitationSpec, dst: Path, title: str, cover: Path | None = None,
               subtitle: str = "", mp4: bool = False, progress: ProgressFn = no_progress,
               cancel: CancelToken | None = None) -> TrackResult:
    """The whole finished product: japa track, MP3 title and cover, and an optional MP4.
    With no cover given, a plain one is drawn (ॐ and the title) next to the track."""
    from vani.audio import packaging  # noqa: PLC0415

    audio = build_recitation(spec, dst, progress=scaled(progress, 0, 85 if mp4 else 95), cancel=cancel)
    if cover is None:
        cover = default_cover(title, audio.with_suffix(".cover.png"), subtitle)
    if audio.suffix == ".mp3":
        packaging.tag_mp3(audio, title, album="Vani Studio Mantras", cover=cover)
    video = None
    if mp4:
        video = audio.with_suffix(".mp4")
        packaging.export_still_mp4(audio, cover, video, progress=scaled(progress, 85, 100), cancel=cancel)
    progress(100, "Done")
    return TrackResult(audio, cover, video, ffmpeg_tools.probe_duration(audio))


# --------------------------------------------------------------------- cover

def default_cover(title: str, dst: Path, subtitle: str = "", size: int = 1400) -> Path:
    """A plain cover in the app's colours: ॐ, the title (any script) and a subtitle.
    Drawn with Qt, which shapes Devanagari and Tamil correctly."""
    import os  # noqa: PLC0415

    if not _qt_app_exists():
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QRectF, Qt  # noqa: PLC0415
    from PySide6.QtGui import QColor, QFont, QImage, QPainter  # noqa: PLC0415
    from PySide6.QtWidgets import QApplication  # noqa: PLC0415

    from vani.ui.theme import FONT_DEVANAGARI, PALETTE, load_script_fonts  # noqa: PLC0415

    # A full QApplication (not QGuiApplication), so the window can still open later
    # in the same process. Painting on a QImage is safe in a worker thread.
    app = QApplication.instance() or QApplication([])  # noqa: F841 - keeps Qt alive
    load_script_fonts()
    img = QImage(size, size, QImage.Format.Format_RGB32)
    img.fill(QColor(PALETTE.bg_window))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    p.setPen(QColor(PALETTE.accent_primary))
    p.setFont(QFont(FONT_DEVANAGARI[0], int(size * 0.22)))
    p.drawText(QRectF(0, size * 0.12, size, size * 0.42), Qt.AlignmentFlag.AlignCenter, "ॐ")
    families = [FONT_DEVANAGARI[0], "Noto Serif Tamil", "Fraunces", "Nirmala UI"]
    f = QFont(families[0], int(size * 0.05))
    f.setFamilies(families)
    p.setFont(f)
    p.setPen(QColor(PALETTE.text_primary))
    flags = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap
    p.drawText(QRectF(size * 0.08, size * 0.58, size * 0.84, size * 0.22), flags, title)
    if subtitle:
        f2 = QFont(f)
        f2.setPointSize(int(size * 0.025))
        p.setFont(f2)
        p.setPen(QColor(PALETTE.accent_secondary))
        p.drawText(QRectF(size * 0.08, size * 0.84, size * 0.84, size * 0.08), flags, subtitle)
    p.end()
    dst = Path(dst).with_suffix(".png")
    dst.parent.mkdir(parents=True, exist_ok=True)
    if not img.save(str(dst)):
        raise OSError(f"Could not save the cover to {dst}")
    return dst


def _qt_app_exists() -> bool:
    try:
        from PySide6.QtGui import QGuiApplication  # noqa: PLC0415
    except ImportError:
        return False
    return QGuiApplication.instance() is not None


# ----------------------------------------------------------------------- CLI

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m vani.audio.recitation",
                                     description="Make a japa track from one recited round.")
    parser.add_argument("round", type=Path, help="one round of the verse (a WAV from --recite)")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--speed", type=float, default=1.0)
    parser.add_argument("--gap", type=float, default=2.0)
    parser.add_argument("--bed", type=Path)
    parser.add_argument("--bed-db", type=float, default=-22.0)
    parser.add_argument("--format", choices=["mp3", "wav", "flac"], default="mp3")
    parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args(argv)
    spec = RecitationSpec(args.round, args.speed, args.repeats, args.gap, args.bed, args.bed_db,
                          out_format=args.format)
    out = args.output or paths.runtime_dir("outputs") / f"{args.round.stem}_{args.repeats}x"
    done = build_recitation(spec, out, progress=lambda p, label="": print(f"\r{p:3d}%  {label:<36}", end=""))
    print(f"\nDone: {done}  ({ffmpeg_tools.probe_duration(done) / 60:.1f} min)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
