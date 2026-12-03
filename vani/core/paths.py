"""Module 1.1 (partial, PR 0): every folder the app uses, resolved in one place.

Rules (see SPEC.md section 1.1 and docs/FOLDERS.md):
- app_root() is the folder beside VaniStudio.exe when frozen, else the repo root.
- Model weights live only under models_dir(). No other code builds a model path.
- models_dir comes from config.json ("models_dir"); default <app_root>/models.

Stdlib only, so it is safe to import before anything heavy.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Literal

CONFIG_FILENAME = "config.json"

RuntimeDirName = Literal["soundscapes", "outputs", "books", "temp", "logs", "bin"]
RUNTIME_DIRS: tuple[RuntimeDirName, ...] = ("soundscapes", "outputs", "books", "temp", "logs", "bin")

# Sub-folders of the central models folder.
MODEL_SUBDIRS = ("hf", "torch", "custom")
REGISTRY_FILENAME = "models_registry.json"
REGISTRY_EXAMPLE_FILENAME = "models_registry.example.json"


class FfmpegMissingError(RuntimeError):
    """FFmpeg was not found in bin/ or on PATH."""


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_root() -> Path:
    """Folder that holds config.json and the runtime folders."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    # vani/core/paths.py -> repo root is two levels above vani/
    return Path(__file__).resolve().parents[2]


def config_path() -> Path:
    return app_root() / CONFIG_FILENAME


def _read_config_value(key: str) -> str | None:
    path = config_path()
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    value = data.get(key) if isinstance(data, dict) else None
    return value if isinstance(value, str) and value.strip() else None


def _resolve(value: str | None, default: Path) -> Path:
    if value is None:
        return default
    p = Path(os.path.expandvars(os.path.expanduser(value)))
    return p if p.is_absolute() else (app_root() / p)


def models_dir() -> Path:
    """The one and only models folder (config.json "models_dir", default <app_root>/models)."""
    return _resolve(_read_config_value("models_dir"), app_root() / "models")


def hf_home() -> Path:
    return models_dir() / "hf"


def torch_home() -> Path:
    return models_dir() / "torch"


def custom_models_dir() -> Path:
    return models_dir() / "custom"


def registry_path() -> Path:
    return models_dir() / REGISTRY_FILENAME


def runtime_dir(name: RuntimeDirName) -> Path:
    if name not in RUNTIME_DIRS:
        raise ValueError(f"Unknown runtime folder: {name!r}")
    if name in ("outputs", "temp"):
        override = _read_config_value(f"{name}_dir")
        return _resolve(override, app_root() / name)
    return app_root() / name


def all_dirs() -> dict[str, Path]:
    """Every folder the app relies on, in display order."""
    dirs: dict[str, Path] = {"models": models_dir()}
    for sub in MODEL_SUBDIRS:
        dirs[f"models/{sub}"] = models_dir() / sub
    for name in RUNTIME_DIRS:
        dirs[name] = runtime_dir(name)
    return dirs


def ensure_dirs() -> None:
    """Create every folder that is missing. Never deletes anything."""
    for path in all_dirs().values():
        path.mkdir(parents=True, exist_ok=True)


def ffmpeg_exe() -> Path:
    """bin/ffmpeg.exe beside the app, else ffmpeg on PATH, else FfmpegMissingError."""
    local = runtime_dir("bin") / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
    if local.is_file():
        return local
    found = shutil.which("ffmpeg")
    if found:
        return Path(found)
    raise FfmpegMissingError(
        "FFmpeg not found. Put ffmpeg.exe in the bin folder (see docs/SETUP.md, step 6)."
    )


def ffprobe_exe() -> Path:
    """ffprobe beside the ffmpeg that ffmpeg_exe() found, else on PATH."""
    name = "ffprobe.exe" if os.name == "nt" else "ffprobe"
    sibling = ffmpeg_exe().with_name(name)
    if sibling.is_file():
        return sibling
    found = shutil.which("ffprobe")
    if found:
        return Path(found)
    raise FfmpegMissingError(
        "ffprobe not found. Put ffprobe.exe next to ffmpeg.exe in the bin folder (docs/SETUP.md, step 6)."
    )


def voice_libs_dir() -> Path:
    """The voice engines' own Python packages (transformers 4.46 and friends), used only
    by the voice helper process. Built by scripts/build_voice_libs.ps1; not in Git."""
    return app_root() / "voice_libs"


def voices_dir() -> Path:
    """IndicF5 reference voices: <id>.wav plus <id>.txt (what the clip says)."""
    return custom_models_dir() / "voices"


def books_dir() -> Path:
    """books/<book>/: book.json plus each chapter as plain text (Phase 4, see vani/books)."""
    return runtime_dir("books")


def fonts_dir() -> Path:
    """assets/fonts beside the app (the build script copies the fonts next to the .exe)."""
    return app_root() / "assets" / "fonts"


def job_temp_dir(job_id: str) -> Path:
    """temp/<job_id>/, created if missing. Deleted by storage.purge_job_temp()."""
    if not job_id or any(c in job_id for c in "\\/:") or job_id in (".", ".."):
        raise ValueError(f"Bad job id: {job_id!r}")
    path = runtime_dir("temp") / job_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def default_hf_cache() -> Path:
    """Where Hugging Face would put models if HF_HOME were not set (a duplicate to warn about)."""
    return Path.home() / ".cache" / "huggingface"
