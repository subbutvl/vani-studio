"""Shared helpers for the Hugging Face based engines (AudioLDM 2, MusicGen).

Everything here imports torch lazily. Engines call prepare_hf() before their
first diffusers/transformers import so the cache points at models/hf.
"""

from __future__ import annotations

import gc
import random
from pathlib import Path

import numpy as np
import soundfile as sf

from vani.core import config, paths

OUTPUT_SR = 44100


class ModelNotDownloaded(RuntimeError):
    pass


def prepare_hf() -> dict:
    """Set cache env vars (before HF imports) and return from_pretrained kwargs."""
    cfg = config.load_config()
    config.apply_cache_env(offline=cfg.offline)
    return {"cache_dir": str(paths.hf_home() / "hub"), "local_files_only": cfg.offline}


def model_source(spec) -> str:
    """Local folder for BYOM entries, else the Hugging Face repo id."""
    if spec.local_path:
        p = Path(spec.local_path)
        return str(p if p.is_absolute() else paths.models_dir() / p)
    return spec.source


def pick_seed(seed: int | None) -> int:
    return seed if seed is not None else random.randrange(0, 2**31 - 1)


def torch_dtype(name: str, device: str):
    import torch  # noqa: PLC0415

    if device == "cpu":
        return torch.float32  # half precision on CPU is slow or unsupported
    return {"float16": torch.float16, "bfloat16": torch.bfloat16}.get(name, torch.float32)


def to_44k_stereo(audio: np.ndarray, sr: int) -> np.ndarray:
    """(samples,) or (samples, channels) float -> (samples, 2) float32 at 44.1 kHz."""
    from math import gcd  # noqa: PLC0415

    from scipy.signal import resample_poly  # noqa: PLC0415

    audio = np.asarray(audio, dtype=np.float32)
    if audio.ndim == 2 and audio.shape[0] < audio.shape[1] and audio.shape[0] <= 2:
        audio = audio.T  # (channels, samples) -> (samples, channels)
    if audio.ndim == 1:
        audio = audio[:, None]
    if sr != OUTPUT_SR:
        g = gcd(OUTPUT_SR, sr)
        audio = resample_poly(audio, OUTPUT_SR // g, sr // g, axis=0).astype(np.float32)
    if audio.shape[1] == 1:
        audio = np.repeat(audio, 2, axis=1)
    audio = np.nan_to_num(audio)
    peak = float(np.abs(audio).max()) if audio.size else 0.0
    if peak > 0.98:
        audio *= 0.98 / peak
    return audio


def write_wavs(clips: list[np.ndarray], sr: int, job_id: str, stem: str) -> list[Path]:
    out_dir = paths.job_temp_dir(job_id)
    paths_out = []
    for i, clip in enumerate(clips, 1):
        p = out_dir / f"{stem}_v{i}.wav"
        sf.write(p, to_44k_stereo(clip, sr), OUTPUT_SR, subtype="PCM_16")
        paths_out.append(p)
    return paths_out


def free_cuda() -> None:
    gc.collect()
    try:
        import torch  # noqa: PLC0415
    except ImportError:
        return
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
        torch.cuda.ipc_collect()


def peak_vram_gb() -> float:
    import torch  # noqa: PLC0415

    return torch.cuda.max_memory_allocated() / 2**30 if torch.cuda.is_available() else 0.0


def safe_name(prompt: str) -> str:
    keep = "".join(c if c.isalnum() else "_" for c in prompt.lower())[:40].strip("_")
    return keep or "clip"
