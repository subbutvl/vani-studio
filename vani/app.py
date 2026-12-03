"""Entry point: python -m vani.app  (or VaniStudio.exe).

Command-line modes until the window arrives in PR 3:
    --selftest                       check Python, folders, FFmpeg, fonts, CUDA
    --generate "prompt" [options]    make AI clips (needs downloaded models + GPU)
    --version
Never import torch at module level here.
"""

from __future__ import annotations

import argparse
import sys

from vani import __version__


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="VaniStudio", description="Vani Studio")
    parser.add_argument("--selftest", action="store_true",
                        help="check Python, folders, FFmpeg and CUDA, then exit")
    parser.add_argument("--generate", metavar="PROMPT", help="generate AI clips from a text prompt")
    parser.add_argument("--engine", default="audioldm2-base",
                        help="audioldm2-base | audioldm2-music | musicgen-small (with --generate)")
    parser.add_argument("--seconds", type=float, default=20, help="clip length, 5-30 (with --generate)")
    parser.add_argument("--variations", type=int, default=1, help="1-3 (with --generate)")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--steps", type=int, help="AudioLDM 2 steps (default 100, 200 = high quality)")
    parser.add_argument("--version", action="version", version=f"Vani Studio {__version__}")
    args = parser.parse_args(argv)

    if args.selftest:
        from vani.core import selftest

        return selftest.run()

    if args.generate:
        from vani.engines.audioldm2_engine import generate_cli

        return generate_cli(args.engine, args.generate, args.seconds, args.variations, args.seed, args.steps)

    print("Vani Studio: the app window arrives in PR 3. For now use --selftest or --generate (see --help).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
