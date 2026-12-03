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
from pathlib import Path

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
    parser.add_argument("--engine",
                        help="with --generate: audioldm2-base (default) | audioldm2-music | musicgen-small; "
                             "with --recite: indic-parler-tts (default) | indicf5")
    parser.add_argument("--recite", metavar="TEXT",
                        help='speak a verse: a preset name ("Gayatri mantra"), a .txt file, or the text')
    parser.add_argument("--lang", choices=["sa", "hi", "ta"], help="language of --recite (sa, hi or ta)")
    parser.add_argument("--voice", help="with --recite: a Parler speaker (Aryan, Jaya, Divya, ...) or an "
                                        "IndicF5 voice (parler-jaya, or your own in models/custom/voices)")
    parser.add_argument("--profile", help="with --recite: a voice profile from the Voices page, by name or id "
                                          "(sets the engine, voice, style and speed; see python -m vani.voice.profiles)")
    parser.add_argument("--style", default="calm", help="with --recite (Parler): calm | chant | expressive | clear")
    parser.add_argument("--takes", type=int, default=1, help="with --recite: 1-5 versions to choose from")
    parser.add_argument("--whole-verse", action="store_true",
                        help="with --recite: speak each verse in one go instead of half-line by half-line")
    parser.add_argument("--speed", type=float, default=None,
                        help="with --recite: 0.75-1.0 (0.85 = a little slower; pitch is kept)")
    parser.add_argument("--repeats", type=int, default=1, help="with --recite: japa rounds, 1-108")
    parser.add_argument("--gap", type=float, default=2.0, help="with --recite: seconds of silence between rounds")
    parser.add_argument("--bed", type=Path, help="with --recite: a soundscape clip to play under the voice")
    parser.add_argument("--bed-db", type=float, default=-22.0,
                        help="with --recite --bed: soundscape level under the voice, in dB (default -22)")
    parser.add_argument("--cover", type=Path, help="with --recite: cover image (default: a plain ॐ cover)")
    parser.add_argument("--title", help="with --recite: track title (default: the preset name or first line); with --extract: the book title")
    parser.add_argument("--mp4", action="store_true", help="with --recite: also a still-image MP4 for YouTube")
    parser.add_argument("--format", choices=["mp3", "wav", "flac"], default="mp3",
                        help="with --recite: the track's format (default mp3, 320 kbps)")
    parser.add_argument("--extract", metavar="BOOK", type=Path,
                        help="make a book folder (books\\) from an EPUB or PDF and list its chapters")
    parser.add_argument("--pages", help="with --extract (PDF): page range, such as 12-80")
    parser.add_argument("--chapters", help="with --extract (EPUB): chapters by number, such as 3-5 or 1,4")
    parser.add_argument("--book-lang", choices=["en", "ta", "hi", "sa"],
                        help="with --extract: the book's language (default: from the book)")
    parser.add_argument("--scan", metavar="BOOK_FOLDER", type=Path,
                        help="list a book's warnings (numbers, symbols, other scripts...) by line")
    parser.add_argument("--chapter", help="with --scan: one chapter, by number or id")
    parser.add_argument("--clean", action="store_true",
                        help="with --scan: clean chapters that are still as extracted first")
    parser.add_argument("--voice-helper", action="store_true", help=argparse.SUPPRESS)  # internal
    parser.add_argument("--seconds", type=float, default=20, help="clip length, 5-30 (with --generate)")
    parser.add_argument("--variations", type=int, default=1, help="1-3 (with --generate)")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--steps", type=int, help="AudioLDM 2 steps (default 100, 200 = high quality)")
    parser.add_argument("--smoke", action="store_true",
                        help="open the window for 3 seconds, print RAM use, close (start-up check)")
    parser.add_argument("--e2e", action="store_true", help=argparse.SUPPRESS)  # developer check, see BUILD.md
    parser.add_argument("--e2e-mantra", action="store_true", help=argparse.SUPPRESS)  # developer check
    parser.add_argument("--e2e-models", action="store_true", help=argparse.SUPPRESS)  # developer check
    parser.add_argument("--e2e-voices", action="store_true", help=argparse.SUPPRESS)  # developer check
    parser.add_argument("--e2e-byom", action="store_true", help=argparse.SUPPRESS)  # developer check
    parser.add_argument("--hf-login", action="store_true",
                        help="sign in to Hugging Face once, for the gated voice models")
    parser.add_argument("--minutes", type=int, default=60, help=argparse.SUPPRESS)
    parser.add_argument("--version", action="version", version=f"Vani Studio {__version__}")
    raw = sys.argv[1:] if argv is None else argv
    if raw == ["--voice-helper"]:
        # The voice helper process (see vani/voice/helper.py). Handled before anything
        # else is imported, so its own packages win on sys.path.
        from vani.voice import helper  # noqa: PLC0415

        return helper.main()
    _fix_std_streams(want_console=bool(raw))
    for stream in (sys.stdout, sys.stderr):
        # A Windows console's code page cannot show Devanagari or Tamil (file names,
        # verses): print a ? instead of crashing.
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    args = parser.parse_args(argv)

    from vani.core import config, paths  # noqa: PLC0415
    from vani.core.logging_setup import setup_logging  # noqa: PLC0415

    if args.selftest:
        from vani.core import selftest  # noqa: PLC0415

        return selftest.run()

    if args.generate:
        from vani.engines.audioldm2_engine import generate_cli  # noqa: PLC0415

        return generate_cli(args.engine or "audioldm2-base", args.generate, args.seconds, args.variations,
                            args.seed, args.steps)

    if args.recite:
        if not args.lang:
            parser.error("--recite needs --lang (sa, hi or ta)")
        from vani.voice.recite import recite_cli  # noqa: PLC0415

        return recite_cli(args.recite, args.lang, args.engine, args.voice, args.style, args.seed,
                          args.takes, args.whole_verse, args.speed, args.repeats, args.gap, args.bed,
                          args.bed_db, args.cover, args.title, args.mp4, args.format, args.profile)

    if args.extract:
        from vani.books.project import extract_cli  # noqa: PLC0415

        return extract_cli(str(args.extract), args.pages, args.chapters, args.book_lang, args.title)

    if args.scan:
        from vani.books.review import scan_cli  # noqa: PLC0415

        return scan_cli(args.scan, args.chapter, args.clean)

    if args.hf_login:
        from vani.models.catalog import hf_login_main  # noqa: PLC0415

        return hf_login_main()

    if args.e2e_models:
        from vani.tools import e2e_gui  # noqa: PLC0415

        return e2e_gui.main(["--models"])

    if args.e2e_voices:
        from vani.tools import e2e_gui  # noqa: PLC0415

        return e2e_gui.main(["--voices"])

    if args.e2e_byom:
        from vani.tools import e2e_gui  # noqa: PLC0415

        return e2e_gui.main(["--byom"])

    if args.e2e_mantra:
        from vani.tools import e2e_gui  # noqa: PLC0415

        return e2e_gui.main(["--mantra"])

    if args.e2e:
        from vani.tools import e2e_gui  # noqa: PLC0415

        return e2e_gui.main(["--minutes", str(args.minutes), "--engine", args.engine or "audioldm2-base"])

    paths.ensure_dirs()
    setup_logging(console=not getattr(sys, "frozen", False))
    config.apply_cache_env()  # before any Hugging Face import, in any thread

    from vani.ui.main_window import run_app  # noqa: PLC0415

    return run_app(sys.argv[:1], smoke_seconds=3.0 if args.smoke else None)


if __name__ == "__main__":
    sys.exit(main())
