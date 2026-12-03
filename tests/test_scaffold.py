"""PR 0 checks: every module imports, the app never pulls in torch, --selftest works."""

import importlib
import pkgutil
import subprocess
import sys
from pathlib import Path

import vani
from vani import app
from vani.core import selftest

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_every_module_imports():
    names = [m.name for m in pkgutil.walk_packages(vani.__path__, "vani.")]
    assert "vani.engines.base_engine" in names
    for name in names:
        importlib.import_module(name)


def test_app_import_does_not_load_torch():
    code = "import sys, vani.app; sys.exit('torch' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], cwd=REPO_ROOT).returncode == 0


def test_selftest_lists_all_folders(fake_exe):
    lines: list[str] = []
    code = selftest.run(out=lines.append)
    text = "\n".join(lines)
    assert code == 0, text
    for label in ("models", "models/hf", "models/torch", "models/custom",
                  "soundscapes", "outputs", "books", "temp", "logs", "bin"):
        assert f" {label} " in text
    assert "Self-test passed." in text


def test_cli_selftest_exit_code(fake_exe):
    assert app.main(["--selftest"]) == 0


def test_example_registry_is_valid_json():
    import json

    data = json.loads((REPO_ROOT / "models" / "models_registry.example.json").read_text(encoding="utf-8"))
    assert isinstance(data["engines"], list)


def test_font_files_are_in_repo():
    from vani.ui.theme import FONT_FILES

    missing = [f for f in FONT_FILES if not (REPO_ROOT / "assets" / "fonts" / f).is_file()]
    assert not missing
