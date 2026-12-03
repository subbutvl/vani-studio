"""Entry point: python -m vani.app  (or VaniStudio.exe).

PR 0 supports --selftest and --version. The window (--smoke and the normal
launch) arrives in PR 3. Never import torch here.
"""

from __future__ import annotations

import argparse
import sys

from vani import __version__


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="VaniStudio", description="Vani Studio")
    parser.add_argument("--selftest", action="store_true",
                        help="check Python, folders, FFmpeg and CUDA, then exit")
    parser.add_argument("--version", action="version", version=f"Vani Studio {__version__}")
    args = parser.parse_args(argv)

    if args.selftest:
        from vani.core import selftest

        return selftest.run()

    print("Vani Studio: the app window arrives in PR 3. For now run:  python -m vani.app --selftest")
    return 0


if __name__ == "__main__":
    sys.exit(main())
