"""PyInstaller entry script for VaniStudio.exe."""

import sys

from vani.app import main

if __name__ == "__main__":
    sys.exit(main())
