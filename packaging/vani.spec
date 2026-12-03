# PyInstaller spec for VaniStudio (module 1.10). Build with: scripts\build_exe.ps1
# --onedir on purpose: onefile unpacks to %TEMP% on every launch and breaks the
# "folders beside the exe" rule. Model weights are NEVER bundled: they stay in models\.
# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

REPO = Path(SPECPATH).parent

EXCLUDES = [
    "tkinter", "matplotlib", "pytest", "_pytest", "pytestqt", "IPython", "jupyter",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.Qt3DExtras",
    "PySide6.QtQuick", "PySide6.QtQuick3D", "PySide6.QtQml",
    "torchvision", "torchaudio", "tensorflow", "jax", "flax", "onnxruntime",
    "torch.utils.tensorboard", "sklearn", "pandas",
]

# The AI engines are imported lazily (inside load()), so PyInstaller cannot see
# them from app.py. List them, and the model families they build, explicitly.
hidden = [
    "vani.engines.audioldm2_engine", "vani.engines.musicgen_engine", "vani.engines._hf_common",
    "scipy.signal",
]
for pkg in (
    "diffusers.pipelines.audioldm2",
    "diffusers.schedulers",
    "diffusers.models.unets",
    "diffusers.models.autoencoders",
    "transformers.models.musicgen",
    "transformers.models.encodec",
    "transformers.models.t5",
    "transformers.models.clap",
    "transformers.models.gpt2",
    "transformers.models.roberta",
    "transformers.models.speecht5",
    "transformers.models.auto",
    "transformers.generation",
):
    hidden += collect_submodules(pkg)

# Libraries that read their own version or data files at import time.
datas = []
for dist in ("torch", "transformers", "diffusers", "tokenizers", "huggingface_hub", "safetensors",
             "accelerate", "numpy", "regex", "requests", "tqdm", "filelock", "pyyaml", "packaging",
             "sentencepiece", "scipy", "kernels", "hf-xet", "safetensors", "PyYAML"):
    try:
        datas += copy_metadata(dist)
    except Exception:  # not installed: fine
        pass
datas += collect_data_files("transformers", includes=["**/*.json", "**/*.txt"])
datas += collect_data_files("diffusers", includes=["**/*.json"])
datas += collect_data_files("kernels")  # python_depends.json, read when diffusers imports it

a = Analysis(
    [str(REPO / "packaging" / "launcher.py")],
    pathex=[str(REPO)],
    binaries=[],
    datas=datas,  # never models/
    hiddenimports=hidden,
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
    console=True,  # command-line modes for now (--selftest, --generate). PR 3 switches to windowed.
    upx=False,
)

coll = COLLECT(exe, a.binaries, a.datas, name="VaniStudio", upx=False)
