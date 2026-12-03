"""Module 1.1: rotating log file and plain-English error messages.

setup_logging() writes logs/vani.log (1 MB x 5 files). friendly_error() turns
an exception into a short message a beginner can act on, plus the full
technical details for a "Copy details" button.
"""

from __future__ import annotations

import logging
import traceback
from logging.handlers import RotatingFileHandler
from pathlib import Path

from vani.core import paths

LOG_FILENAME = "vani.log"
_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"


def setup_logging(level: int = logging.INFO, console: bool = True) -> Path:
    """Configure the root logger once. Returns the log file path."""
    log_dir = paths.runtime_dir("logs")
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / LOG_FILENAME
    root = logging.getLogger()
    if not any(getattr(h, "_vani", False) for h in root.handlers):
        fh = RotatingFileHandler(log_file, maxBytes=1_000_000, backupCount=5, encoding="utf-8")
        fh.setFormatter(logging.Formatter(_FORMAT))
        fh._vani = True  # type: ignore[attr-defined]
        root.addHandler(fh)
        if console:
            ch = logging.StreamHandler()
            ch.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
            ch._vani = True  # type: ignore[attr-defined]
            root.addHandler(ch)
    root.setLevel(level)
    return log_file


def friendly_error(exc: BaseException) -> tuple[str, str]:
    """(plain-English message, full details) for an exception."""
    details = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    name = type(exc).__name__
    text = str(exc)
    if isinstance(exc, paths.FfmpegMissingError):
        msg = "FFmpeg is missing. Put ffmpeg.exe and ffprobe.exe in the bin folder (see SETUP step 6)."
    elif name == "OutOfMemoryError" or "CUDA out of memory" in text:
        msg = "The GPU ran out of memory. Try a shorter clip or fewer variations, then try again."
    elif name == "InsufficientVramError":
        msg = f"Not enough free GPU memory to load this model. {text}"
    elif isinstance(exc, FileNotFoundError):
        msg = f"A file was not found: {exc.filename or text}"
    elif isinstance(exc, PermissionError):
        msg = f"Windows blocked access to a file. Close any program using it and try again. ({exc.filename or text})"
    elif name == "FfmpegError":
        msg = "FFmpeg could not process the audio. Copy the details into an issue or check TROUBLESHOOTING.md."
    elif name == "JobCancelled":
        msg = "The job was cancelled."
    elif name in ("VoiceHelperError", "ModelNotDownloaded") and text:
        msg = text  # already written for the user
    elif isinstance(exc, ValueError) and text:
        msg = text  # our own checks raise ValueError with a sentence meant for the user
    else:
        msg = f"Something went wrong: {text or name}"
    return msg, details
