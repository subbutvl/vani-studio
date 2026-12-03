"""Module 1.1: AppConfig, load/save of config.json, cache environment variables.

PR 0 ships apply_cache_env() because --selftest needs it; the full AppConfig
(load_config / save_config) lands in PR 1. Contract: SPEC.md section 1.1.
"""

from __future__ import annotations

import os

from vani.core import paths


def apply_cache_env(offline: bool | None = None) -> dict[str, str]:
    """Point Hugging Face and PyTorch at the central models folder.

    Must run before anything imports huggingface_hub, diffusers, transformers or torch.
    Returns the variables it set, for logging.
    """
    env = {
        "HF_HOME": str(paths.hf_home()),
        "HF_HUB_CACHE": str(paths.hf_home() / "hub"),
        "TORCH_HOME": str(paths.torch_home()),
    }
    if offline:
        env["HF_HUB_OFFLINE"] = "1"
    os.environ.update(env)
    return env
