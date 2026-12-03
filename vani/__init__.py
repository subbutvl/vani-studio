"""Vani Studio: offline AI soundscapes, mantra recitation and audiobooks."""

__version__ = "0.2.0"


def _check_environment() -> None:
    """Running from source with the wrong Python (venv not turned on) gives a clear
    message instead of a ModuleNotFoundError traceback."""
    import importlib.util
    import sys

    if getattr(sys, "frozen", False):
        return
    missing = [m for m in ("numpy", "soundfile", "PIL", "mutagen") if importlib.util.find_spec(m) is None]
    if missing:
        raise SystemExit(
            f"Vani Studio: this Python ({sys.executable}) does not have the app's packages "
            f"(missing: {', '.join(missing)}).\n"
            "Turn on the project's environment first, then run your command again:\n"
            r"    .\.venv\Scripts\Activate.ps1" "\n"
            "(See docs/SETUP.md, step 5.)")


_check_environment()
