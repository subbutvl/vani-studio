"""Entry point: python -m vani.app  (or VaniStudio.exe / VaniStudioCLI.exe).

No flags opens the app window. Command-line modes:
    --selftest                       check Python, folders, FFmpeg, fonts, CUDA
    --generate "prompt" [options]    make AI clips (needs downloaded models + GPU)
    --smoke                          open the window for 3 s, report RAM, close
    --version
Never import torch at module level here: the window must start without it.
"""

from __future__ import annotations

import argparse
import os
import sys

from vani import __version__


def _fix_std_streams(want_console: bool) -> None:
    """The windowed exe (VaniStudio.exe) starts with no stdout/stderr. For command-line
    modes, borrow the console it was started from; otherwise write to nowhere, so
    libraries that print (progress bars) cannot crash the app."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    if want_console and os.name == "nt":
        try:
            import ctypes  # noqa: PLC0415

            if ctypes.windll.kernel32.AttachConsole(-1):  # ATTACH_PARENT_PROCESS
                sys.stdout = open("CONOUT$", "w", encoding="utf-8", errors="replace")  # noqa: SIM115
                sys.stderr = sys.stdout
                print()
                return
        except Exception:  # noqa: BLE001
            pass
    devnull = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    sys.stdout = sys.stdout or devnull
    sys.stderr = sys.stderr or devnull


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="VaniStudio", description="Vani Studio. No options opens the window.")
    parser.add_argument("--selftest", action="store_true",
                        help="check Python, folders, FFmpeg and CUDA, then exit")
    parser.add_argument("--generate", metavar="PROMPT", help="generate AI clips from a text prompt")
    parser.add_argument("--engine", default="audioldm2-base",
                        help="audioldm2-base | audioldm2-music | musicgen-small (with --generate)")
    parser.add_argument("--seconds", type=float, default=20, help="clip length, 5-30 (with --generate)")
    parser.add_argument("--variations", type=int, default=1, help="1-3 (with --generate)")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--steps", type=int, help="AudioLDM 2 steps (default 100, 200 = high quality)")
    parser.add_argument("--smoke", action="store_true",
                        help="open the window for 3 seconds, print RAM use, close (start-up check)")
    parser.add_argument("--e2e", action="store_true", help=argparse.SUPPRESS)  # developer check, see BUILD.md
    parser.add_argument("--minutes", type=int, default=60, help=argparse.SUPPRESS)
    parser.add_argument("--version", action="version", version=f"Vani Studio {__version__}")
    raw = sys.argv[1:] if argv is None else argv
    _fix_std_streams(want_console=bool(raw))
    args = parser.parse_args(argv)

    from vani.core import config, paths  # noqa: PLC0415
    from vani.core.logging_setup import setup_logging  # noqa: PLC0415

    if args.selftest:
        from vani.core import selftest  # noqa: PLC0415

        return selftest.run()

    if args.generate:
        from vani.engines.audioldm2_engine import generate_cli  # noqa: PLC0415

        return generate_cli(args.engine, args.generate, args.seconds, args.variations, args.seed, args.steps)

    if args.e2e:
        from vani.tools import e2e_gui  # noqa: PLC0415

        return e2e_gui.main(["--minutes", str(args.minutes), "--engine", args.engine])

    paths.ensure_dirs()
    setup_logging(console=not getattr(sys, "frozen", False))
    config.apply_cache_env()  # before any Hugging Face import, in any thread

    from vani.ui.main_window import run_app  # noqa: PLC0415

    return run_app(sys.argv[:1], smoke_seconds=3.0 if args.smoke else None)


if __name__ == "__main__":
    sys.exit(main())
