"""Shared fixtures: run every test against a throwaway app folder, never the real one."""

import sys
from pathlib import Path

import pytest


@pytest.fixture
def fake_exe(tmp_path, monkeypatch) -> Path:
    """Pretend we are VaniStudio.exe living in tmp_path/VaniStudio/."""
    exe_dir = tmp_path / "VaniStudio"
    exe_dir.mkdir()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe_dir / "VaniStudio.exe"))
    return exe_dir


def pytest_collection_modifyitems(config, items):
    """GPU tests run only when asked for (python -m pytest -m gpu)."""
    if "gpu" in (config.getoption("-m") or ""):
        return
    skip = pytest.mark.skip(reason="GPU test: run with  python -m pytest -m gpu")
    for item in items:
        if "gpu" in item.keywords:
            item.add_marker(skip)
