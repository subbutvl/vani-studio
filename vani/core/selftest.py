"""--selftest: check Python, folders, FFmpeg, CUDA and duplicate model caches.

Never loads a model. Safe to run in the built .exe with no Python installed.
Exit code 0 means every required check passed (warnings do not fail it).
"""

from __future__ import annotations

import importlib.util
import platform
import sys
from typing import Callable

from vani import __version__
from vani.core import config, paths

OK, WARN, FAIL = "OK  ", "WARN", "FAIL"


def _cuda_report() -> tuple[str, str]:
    if importlib.util.find_spec("torch") is None:
        return WARN, "PyTorch not installed (needed for AI clips; see docs/SETUP.md step 5)"
    try:
        import torch  # noqa: PLC0415  (imported only here, never at app start)
    except Exception as exc:  # pragma: no cover - depends on the machine
        return FAIL, f"PyTorch failed to import: {exc}"
    if not torch.cuda.is_available():
        return WARN, f"PyTorch {torch.__version__} found, but CUDA is not available"
    name = torch.cuda.get_device_name(0)
    free, total = torch.cuda.mem_get_info(0)
    return OK, f"{name}, {free / 2**30:.1f} of {total / 2**30:.1f} GB VRAM free"


def run(out: Callable[[str], None] = print) -> int:
    failures = 0

    def line(status: str, label: str, detail: str) -> None:
        nonlocal failures
        if status == FAIL:
            failures += 1
        out(f"[{status}] {label:<16} {detail}")

    out(f"Vani Studio {__version__} self-test")
    out("-" * 60)

    py = platform.python_version()
    line(OK if sys.version_info[:2] == (3, 12) else WARN, "Python",
         f"{py} ({'built .exe' if paths.is_frozen() else sys.executable})")
    line(OK, "App folder", str(paths.app_root()))
    cfg = paths.config_path()
    line(OK, "config.json", f"{cfg}" + ("" if cfg.is_file() else " (not created yet, using defaults)"))

    try:
        paths.ensure_dirs()
    except OSError as exc:
        line(FAIL, "Folders", f"could not create folders: {exc}")
    for label, path in paths.all_dirs().items():
        line(OK if path.is_dir() else FAIL, label, str(path))

    try:
        line(OK, "FFmpeg", str(paths.ffmpeg_exe()))
        line(OK, "ffprobe", str(paths.ffprobe_exe()))
    except paths.FfmpegMissingError as exc:
        line(FAIL, "FFmpeg", str(exc))  # required: the loop extender and exports need it

    from vani.ui.theme import FONT_FILES  # noqa: PLC0415  (pure data, no Qt)

    fonts = paths.fonts_dir()
    missing = [f for f in FONT_FILES if not (fonts / f).is_file()]
    line(WARN if missing else OK, "Fonts",
         f"{len(FONT_FILES) - len(missing)} of {len(FONT_FILES)} found in {fonts}"
         + (f" (missing e.g. {missing[0]})" if missing else ""))

    env = config.apply_cache_env()
    line(OK, "HF_HOME", env["HF_HOME"])

    status, detail = _cuda_report()
    line(status, "CUDA", detail)

    # Phase 2 voices: optional, so WARN (never FAIL) when something is missing.
    libs = paths.voice_libs_dir()
    line(OK if libs.is_dir() else WARN, "Voice packages",
         str(libs) if libs.is_dir() else f"{libs} missing: mantra voices will not work "
         r"(build it with scripts\build_voice_libs.ps1)")
    from vani.tools import download_models as dm  # noqa: PLC0415  (no network, no AI imports)

    missing_voices = [m.engine_id for m in dm.PHASE2_MODELS if not dm.is_downloaded(m)]
    line(WARN if missing_voices else OK, "Voice models",
         "Indic Parler-TTS and IndicF5 downloaded" if not missing_voices else
         f"not downloaded: {', '.join(missing_voices)} (python -m vani.tools.download_models phase2)")

    dup = paths.default_hf_cache()
    if dup.exists() and dup.resolve() != paths.hf_home().resolve():
        models_there = list((dup / "hub").glob("models--*")) if (dup / "hub").is_dir() else []
        if models_there:
            line(WARN, "Duplicate cache",
                 f"{dup} holds {len(models_there)} model(s) the app does not use. Move them into the "
                 "models folder with:  python -m vani.audio.storage --adopt-default-cache")
        else:
            line(OK, "Duplicate cache", f"none ({dup} exists but holds no models)")
    else:
        line(OK, "Duplicate cache", "none found")

    out("-" * 60)
    out("Self-test passed." if failures == 0 else f"Self-test found {failures} problem(s).")
    return 0 if failures == 0 else 1
