"""Module 1.1: AppConfig, load/save of config.json, cache environment variables.

config.json sits beside the app (repo root, or next to VaniStudio.exe). Every
key is optional; missing keys use the defaults below. Unknown keys are kept
when saving, so older and newer versions can share one file.
Contract: SPEC.md section 1.1.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from vani.core import paths


@dataclass
class AppConfig:
    models_dir: Path
    outputs_dir: Path
    temp_dir: Path
    vram_limit_gb: float = 5.5
    default_sample_rate: int = 44100
    auto_purge_temp: bool = True
    offline: bool = False


def _read_raw() -> dict:
    path = paths.config_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def load_config() -> AppConfig:
    """Read config.json (defaults for anything missing or invalid)."""
    raw = _read_raw()
    cfg = AppConfig(
        models_dir=paths.models_dir(),
        outputs_dir=paths.runtime_dir("outputs"),
        temp_dir=paths.runtime_dir("temp"),
    )
    for key, cast in (("vram_limit_gb", float), ("default_sample_rate", int)):
        if key in raw:
            try:
                setattr(cfg, key, cast(raw[key]))
            except (TypeError, ValueError):
                pass
    for key in ("auto_purge_temp", "offline"):
        if isinstance(raw.get(key), bool):
            setattr(cfg, key, raw[key])
    return cfg


def save_config(cfg: AppConfig) -> Path:
    """Write cfg to config.json, keeping keys this version does not know about."""
    raw = _read_raw()
    root = paths.app_root()

    def as_str(p: Path) -> str:
        p = Path(p)
        try:  # store folders inside the app folder as relative paths, so the folder can move
            return str(p.resolve().relative_to(root.resolve()))
        except ValueError:
            return str(p)

    raw.update(
        models_dir=as_str(cfg.models_dir),
        outputs_dir=as_str(cfg.outputs_dir),
        temp_dir=as_str(cfg.temp_dir),
        vram_limit_gb=cfg.vram_limit_gb,
        default_sample_rate=cfg.default_sample_rate,
        auto_purge_temp=cfg.auto_purge_temp,
        offline=cfg.offline,
    )
    path = paths.config_path()
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)  # atomic: a crash never leaves a half-written config
    return path


def apply_cache_env(offline: bool | None = None) -> dict[str, str]:
    """Point Hugging Face and PyTorch at the central models folder.

    Must run before anything imports huggingface_hub, diffusers, transformers or torch.
    offline=None reads the "offline" setting from config.json.
    Returns the variables it set, for logging.
    """
    if offline is None:
        offline = load_config().offline
    env = {
        "HF_HOME": str(paths.hf_home()),
        "HF_HUB_CACHE": str(paths.hf_home() / "hub"),
        "TORCH_HOME": str(paths.torch_home()),
    }
    if offline:
        env["HF_HUB_OFFLINE"] = "1"
    os.environ.update(env)
    return env
