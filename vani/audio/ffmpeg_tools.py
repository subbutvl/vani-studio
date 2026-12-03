"""Module 1.4: thin, cancellable wrappers around ffmpeg.exe and ffprobe.exe.

Every call runs FFmpeg as a subprocess (never on the UI thread), parses
`-progress pipe:1` for the progress bar, and kills the process at once when
the job is cancelled.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Sequence

from vani.core import paths
from vani.core.cancel import CancelToken, JobCancelled, ProgressFn, no_progress

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


class FfmpegError(RuntimeError):
    def __init__(self, message: str, stderr_tail: str = "") -> None:
        super().__init__(message + (f"\n--- ffmpeg said ---\n{stderr_tail}" if stderr_tail else ""))
        self.stderr_tail = stderr_tail


def run_ffmpeg(args: Sequence[str | Path], progress: ProgressFn = no_progress,
               cancel: CancelToken | None = None, duration_s: float | None = None,
               label: str = "FFmpeg") -> str:
    """Run ffmpeg with args (inputs, filters, output). Returns its stderr text.

    duration_s (the expected output length) turns FFmpeg's out_time into a percent.
    """
    cmd = [str(paths.ffmpeg_exe()), "-hide_banner", "-nostdin", "-y",
           "-progress", "pipe:1", "-nostats", *map(str, args)]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8", errors="replace",
                            creationflags=_NO_WINDOW)
    stderr_lines: list[str] = []
    err_reader = threading.Thread(target=lambda: stderr_lines.extend(proc.stderr), daemon=True)
    err_reader.start()

    killed = threading.Event()

    def watch_cancel() -> None:
        while proc.poll() is None:
            if cancel is not None and cancel.is_cancelled:
                killed.set()
                proc.kill()
                return
            time.sleep(0.05)

    threading.Thread(target=watch_cancel, daemon=True).start()

    last_pct = -1
    assert proc.stdout is not None
    for line in proc.stdout:
        key, _, value = line.strip().partition("=")
        if key in ("out_time_us", "out_time_ms") and duration_s and value.isdigit():
            # Both keys are in microseconds (out_time_ms is misnamed in FFmpeg).
            pct = min(99, int(int(value) / 1e6 / duration_s * 100))
            if pct != last_pct:
                last_pct = pct
                progress(pct, label)
        elif key == "progress" and value == "end":
            progress(100, label)
    proc.wait()
    err_reader.join(timeout=5)
    stderr = "".join(stderr_lines)
    if killed.is_set():
        raise JobCancelled()
    if proc.returncode != 0:
        tail = "\n".join(stderr.strip().splitlines()[-15:])
        raise FfmpegError(f"FFmpeg failed (exit code {proc.returncode}).", tail)
    return stderr


def probe(path: Path) -> dict:
    """ffprobe JSON (format + streams)."""
    cmd = [str(paths.ffprobe_exe()), "-v", "error", "-print_format", "json",
           "-show_format", "-show_streams", str(path)]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                         errors="replace", creationflags=_NO_WINDOW)
    if res.returncode != 0:
        raise FfmpegError(f"ffprobe could not read {path}.", res.stderr.strip()[-2000:])
    return json.loads(res.stdout)


def probe_duration(path: Path) -> float:
    info = probe(path)
    try:
        return float(info["format"]["duration"])
    except (KeyError, ValueError) as exc:
        raise FfmpegError(f"No duration found in {path}.") from exc


def resample(src: Path, dst: Path, sr: int = 44100, channels: int = 2,
             cancel: CancelToken | None = None) -> Path:
    """Convert any audio file to a WAV (PCM 16-bit unless dst says otherwise)."""
    run_ffmpeg(["-i", src, "-vn", "-ar", str(sr), "-ac", str(channels), "-c:a", "pcm_s16le", dst],
               cancel=cancel)
    return Path(dst)


_JSON_BLOCK = re.compile(r"\{[^{}]*\"input_i\"[^{}]*\}", re.S)


def loudnorm_measure(src: Path, I: float = -16, TP: float = -1.5, LRA: float = 11,
                     cancel: CancelToken | None = None, input_args: Sequence[str] = ()) -> dict:
    """First loudnorm pass: measure only. Returns FFmpeg's JSON values."""
    stderr = run_ffmpeg([*input_args, "-i", src, "-af",
                         f"loudnorm=I={I}:TP={TP}:LRA={LRA}:print_format=json", "-f", "null", "-"],
                        cancel=cancel)
    match = _JSON_BLOCK.search(stderr)
    if not match:
        raise FfmpegError("Could not read the loudness measurement.", stderr[-2000:])
    return json.loads(match.group(0))


def loudnorm_filter(measured: dict, I: float = -16, TP: float = -1.5, LRA: float = 11) -> str:
    """Second-pass loudnorm filter string using pass-one measurements."""
    return (f"loudnorm=I={I}:TP={TP}:LRA={LRA}"
            f":measured_I={measured['input_i']}:measured_TP={measured['input_tp']}"
            f":measured_LRA={measured['input_lra']}:measured_thresh={measured['input_thresh']}"
            f":offset={measured['target_offset']}:linear=true")


def codec_args(dst: Path, mp3_kbps: int = 192) -> list[str]:
    ext = Path(dst).suffix.lower()
    if ext == ".mp3":
        return ["-c:a", "libmp3lame", "-b:a", f"{mp3_kbps}k"]
    if ext == ".flac":
        return ["-c:a", "flac"]
    if ext == ".wav":
        return ["-c:a", "pcm_s16le"]
    if ext in (".m4a", ".aac"):
        return ["-c:a", "aac", "-b:a", f"{mp3_kbps}k"]
    raise ValueError(f"Unsupported output format: {ext}")


def loudnorm_two_pass(src: Path, dst: Path, I: float = -16, TP: float = -1.5, LRA: float = 11,
                      progress: ProgressFn = no_progress, cancel: CancelToken | None = None) -> dict:
    """Normalise src to I LUFS / TP dBTP into dst. Returns the pass-one measurement."""
    measured = loudnorm_measure(src, I, TP, LRA, cancel=cancel)
    duration = probe_duration(src)
    run_ffmpeg(["-i", src, "-af", loudnorm_filter(measured, I, TP, LRA), "-ar", "44100",
                *codec_args(dst), dst], progress=progress, cancel=cancel, duration_s=duration,
               label="Normalising loudness")
    return measured
