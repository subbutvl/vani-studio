# PyInstaller spec for VaniStudio (module 1.10). Build with: scripts\build_exe.ps1
# --onedir on purpose: onefile unpacks to %TEMP% on every launch and breaks the
# "folders beside the exe" rule. Model weights are NEVER bundled.
# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

REPO = Path(SPECPATH).parent

EXCLUDES = [
    "tkinter", "matplotlib", "pytest", "_pytest", "pytestqt",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.Qt3DExtras",
    "PySide6.QtQuick", "PySide6.QtQuick3D", "PySide6.QtQml",
]

a = Analysis(
    [str(REPO / "packaging" / "launcher.py")],
    pathex=[str(REPO)],
    binaries=[],
    datas=[],  # PR 3 adds the theme QSS, icons and assets/fonts. Never models/.
    hiddenimports=[],
    excludes=EXCLUDES,
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="VaniStudio",
    console=True,  # PR 0 is command-line only (--selftest). PR 3 switches to a windowed app.
    upx=False,
)

coll = COLLECT(exe, a.binaries, a.datas, name="VaniStudio", upx=False)
