# PyInstaller spec for VaniStudio (module 1.10). Build with: scripts\build_exe.ps1
# --onedir on purpose: onefile unpacks to %TEMP% on every launch and breaks the
# "folders beside the exe" rule. Model weights are NEVER bundled: they stay in models\.
# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules, copy_metadata

REPO = Path(SPECPATH).parent

EXCLUDES = [
    "tkinter", "matplotlib", "pytest", "_pytest", "pytestqt", "IPython", "jupyter",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.Qt3DExtras",
    "PySide6.QtQuick", "PySide6.QtQuick3D", "PySide6.QtQml", "PySide6.QtPdf", "PySide6.QtCharts",
    "PySide6.QtDataVisualization", "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtDesigner",
    "torchvision", "torchaudio", "tensorflow", "jax", "flax", "onnxruntime",
    "sklearn", "pandas",
    # (torch.utils.tensorboard stays: the voice packages import it.)
]

# The AI engines are imported lazily (inside load()), so PyInstaller cannot see
# them from app.py. List them, and the model families they build, explicitly.
hidden = [
    "vani.engines.audioldm2_engine", "vani.engines.musicgen_engine", "vani.engines._hf_common",
    "vani.tools.e2e_gui", "vani.tools.make_test_audio", "vani.tools.download_models",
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

# Phase 2 voices. The voice packages themselves live in voice_libs\ beside the exe
# (not in it); here go our own voice modules plus every standard-library and app
# module the voice helper was seen importing (packaging/voice_modules.txt, made by
# scripts/trace_voice_modules.py), since PyInstaller cannot see imports from voice_libs.
hidden += [
    "vani.voice.helper", "vani.voice.client", "vani.voice.recite", "vani.text.pronounce",
    "vani.engines.parler_engine", "vani.engines.indicf5_engine", "vani.engines._tts_common",
]
_voice_modules = REPO / "packaging" / "voice_modules.txt"
hidden += [ln.strip() for ln in _voice_modules.read_text(encoding="utf-8").splitlines()
           if ln.strip() and not ln.startswith("#")]

# Libraries that read their own version or data files at import time.
datas = []
for dist in ("torch", "transformers", "diffusers", "tokenizers", "huggingface_hub", "safetensors",
             "accelerate", "numpy", "regex", "requests", "tqdm", "filelock", "pyyaml", "packaging",
             "sentencepiece", "scipy", "kernels", "hf-xet", "safetensors", "PyYAML"):
    try:
        datas += copy_metadata(dist)
    except Exception:  # not installed: fine
        pass
# ...and those the voice helper checks (packaging/voice_dists.txt, from the same trace).
_seen = {d["dest"] if isinstance(d, dict) else d[1] for d in datas}
for dist in (REPO / "packaging" / "voice_dists.txt").read_text(encoding="utf-8").splitlines():
    dist = dist.strip()
    if dist and not dist.startswith("#"):
        try:
            datas += [m for m in copy_metadata(dist) if m[1] not in _seen]
        except Exception:  # noqa: BLE001
            pass
datas += collect_data_files("transformers", includes=["**/*.json", "**/*.txt"])
datas += collect_data_files("diffusers", includes=["**/*.json"])
datas += collect_data_files("kernels")  # python_depends.json, read when diffusers imports it
# Phase 4 books: pdfium.dll and the version.json files pypdfium2 reads at import time.
datas += collect_data_files("pypdfium2_raw") + collect_data_files("pypdfium2")
binaries = collect_dynamic_libs("pypdfium2_raw")
hidden += ["vani.books.extract", "vani.books.project", "vani.books.review"]
# P4-2 cleaner and scanner: indic-numtowords reads its word lists (tam/, hin/, san/... data) at
# import; open-tamil's old-font converters live in tamil.txt2unicode.
datas += collect_data_files("indic_numtowords")
hidden += collect_submodules("indic_numtowords") + collect_submodules("tamil.txt2unicode")
hidden += collect_submodules("num2words")
hidden += ["vani.text.numbers", "vani.text.legacy_tamil", "vani.text.clean", "vani.text.scan", "vani.text.ai_prompt"]

a = Analysis(
    [str(REPO / "packaging" / "launcher.py")],
    pathex=[str(REPO)],
    binaries=binaries,
    datas=datas,  # never models/
    hiddenimports=hidden,
    excludes=EXCLUDES,
    noarchive=False,
    # The big AI libraries go in _internal\ as plain files, not inside the PYZ archive:
    # the archive's index is read at start-up, and with torch in it the window used
    # ~18 MB more RAM before any AI work. (torch also prefers real source files.)
    module_collection_mode={
        pkg: "py" for pkg in ("torch", "transformers", "diffusers", "scipy", "sympy", "networkx",
                              "accelerate", "huggingface_hub", "safetensors", "tokenizers", "kernels",
                              "numpy", "regex", "jinja2", "mpmath", "PIL", "yaml", "tqdm",
                              "requests", "urllib3", "fsspec", "filelock", "sentencepiece")
    },
)
pyz = PYZ(a.pure)

# Two launchers share one _internal folder (no extra disk):
#   VaniStudio.exe     windowed: the app people double-click
#   VaniStudioCLI.exe  console:  --selftest, --generate, --smoke with visible output
icon = REPO / "assets" / "icons" / "vani.ico"
icon = str(icon) if icon.is_file() else None
exe_gui = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="VaniStudio",
    console=False,
    icon=icon,
    upx=False,
)
exe_cli = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="VaniStudioCLI",
    console=True,
    icon=icon,
    upx=False,
)

coll = COLLECT(exe_gui, exe_cli, a.binaries, a.datas, name="VaniStudio", upx=False)
