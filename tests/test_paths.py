import json
import os
from pathlib import Path

import pytest

from vani.core import config, paths

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_source_mode_root_is_repo():
    assert paths.app_root() == REPO_ROOT


def test_frozen_root_is_exe_folder(fake_exe):
    assert paths.app_root() == fake_exe
    assert paths.models_dir() == fake_exe / "models"
    for name in paths.RUNTIME_DIRS:
        assert paths.runtime_dir(name) == fake_exe / name


def test_models_dir_from_config_absolute(fake_exe, tmp_path):
    shared = tmp_path / "shared-models"
    (fake_exe / "config.json").write_text(json.dumps({"models_dir": str(shared)}), encoding="utf-8")
    assert paths.models_dir() == shared
    assert paths.hf_home() == shared / "hf"
    assert paths.torch_home() == shared / "torch"
    assert paths.custom_models_dir() == shared / "custom"
    assert paths.registry_path() == shared / "models_registry.json"


def test_models_dir_from_config_relative(fake_exe):
    (fake_exe / "config.json").write_text(json.dumps({"models_dir": "../models"}), encoding="utf-8")
    assert paths.models_dir().resolve() == (fake_exe.parent / "models").resolve()


def test_broken_config_falls_back_to_default(fake_exe):
    (fake_exe / "config.json").write_text("{not json", encoding="utf-8")
    assert paths.models_dir() == fake_exe / "models"


def test_ensure_dirs_creates_everything(fake_exe):
    paths.ensure_dirs()
    for path in paths.all_dirs().values():
        assert path.is_dir(), path
    assert (fake_exe / "models" / "hf").is_dir()


def test_unknown_runtime_dir_rejected():
    with pytest.raises(ValueError):
        paths.runtime_dir("models_cache")  # type: ignore[arg-type]


def test_ffmpeg_prefers_bin_folder(fake_exe):
    exe = fake_exe / "bin" / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
    exe.parent.mkdir()
    exe.write_bytes(b"")
    assert paths.ffmpeg_exe() == exe


def test_ffmpeg_missing_raises(fake_exe, monkeypatch):
    monkeypatch.setattr(paths.shutil, "which", lambda _name: None)
    with pytest.raises(paths.FfmpegMissingError):
        paths.ffmpeg_exe()


def test_apply_cache_env_sets_all_vars(fake_exe, monkeypatch):
    for var in ("HF_HOME", "HF_HUB_CACHE", "TORCH_HOME", "HF_HUB_OFFLINE"):
        monkeypatch.delenv(var, raising=False)
    config.apply_cache_env(offline=True)
    assert os.environ["HF_HOME"] == str(fake_exe / "models" / "hf")
    assert os.environ["HF_HUB_CACHE"] == str(fake_exe / "models" / "hf" / "hub")
    assert os.environ["TORCH_HOME"] == str(fake_exe / "models" / "torch")
    assert os.environ["HF_HUB_OFFLINE"] == "1"
