"""AI engines. CPU-only tests always run; @pytest.mark.gpu tests run with:  python -m pytest -m gpu"""

import json

import numpy as np
import pytest
import soundfile as sf

from vani.core.cancel import CancelToken, JobCancelled, no_progress
from vani.engines import _hf_common as hf
from vani.engines import registry
from vani.engines.base_engine import GenerationRequest
from vani.tools import download_models


# ---- CPU ----------------------------------------------------------------------

@pytest.mark.parametrize("engine_id", ["audioldm2-base", "audioldm2-music", "musicgen-small"])
def test_builtin_engines_create_without_loading(engine_id):
    eng = registry.create_engine(engine_id)
    meta = eng.get_metadata()
    assert meta.max_seconds == 30 and meta.est_vram_gb < 5.5
    assert not eng.is_loaded
    with pytest.raises(ValueError, match="up to 30"):
        eng.validate(GenerationRequest("rain", 31))


def test_resample_to_44k_stereo():
    mono16k = np.sin(np.linspace(0, 2 * np.pi * 440, 16000)).astype(np.float32)
    out = hf.to_44k_stereo(mono16k, 16000)
    assert out.shape == (44100, 2)
    chan_first = np.stack([mono16k, mono16k])  # (2, samples)
    assert hf.to_44k_stereo(chan_first, 16000).shape == (44100, 2)
    loud = np.full(32000, 3.0, dtype=np.float32)
    assert np.abs(hf.to_44k_stereo(loud, 32000)).max() <= 0.98 + 1e-6
    assert not np.isnan(hf.to_44k_stereo(np.array([np.nan] * 1000), 32000)).any()


def test_byom_local_path(fake_exe):
    spec = registry.EngineSpec("mine", "x:Y", local_path="custom/mine")
    assert hf.model_source(spec) == str(fake_exe / "models" / "custom" / "mine")
    assert hf.model_source(registry.get_spec("musicgen-small")) == "facebook/musicgen-small"


def test_prepare_hf_uses_models_folder(fake_exe, monkeypatch):
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    (fake_exe / "config.json").write_text(json.dumps({"offline": True}), encoding="utf-8")
    kwargs = hf.prepare_hf()
    assert kwargs == {"cache_dir": str(fake_exe / "models" / "hf" / "hub"), "local_files_only": True}


def test_download_marker_needs_finished_download(fake_exe):
    m = download_models.by_id("musicgen-small")
    assert not download_models.is_downloaded(m)
    snap = fake_exe / "models" / "hf" / "hub" / "models--facebook--musicgen-small" / "snapshots" / "abc"
    snap.mkdir(parents=True)
    assert not download_models.is_downloaded(m)  # files there, but download never finished
    download_models._mark_complete(m.repo_id)
    assert download_models.is_downloaded(m)
    with pytest.raises(KeyError):
        download_models.by_id("nope")


def test_adopt_default_cache(fake_exe, tmp_path, monkeypatch):
    from vani.audio import storage
    from vani.core import paths

    home_cache = tmp_path / "home" / ".cache" / "huggingface"
    (home_cache / "hub" / "models--org--a" / "blobs").mkdir(parents=True)
    (home_cache / "hub" / "models--org--b").mkdir(parents=True)
    (paths.hf_home() / "hub" / "models--org--b").mkdir(parents=True)  # already present: left alone
    monkeypatch.setattr(paths, "default_hf_cache", lambda: home_cache)
    assert storage.adopt_default_cache() == ["org/a"]
    assert (paths.hf_home() / "hub" / "models--org--a" / "blobs").is_dir()
    assert (home_cache / "hub" / "models--org--b").is_dir()


# ---- GPU (needs the RTX card and downloaded models) ----------------------------

def _gpu_ready(engine_id: str) -> bool:
    try:
        import torch
    except ImportError:
        return False
    return torch.cuda.is_available() and download_models.is_downloaded(download_models.by_id(engine_id))


@pytest.mark.gpu
@pytest.mark.parametrize("engine_id,prompt", [
    ("audioldm2-base", "gentle rain on leaves"),
    ("audioldm2-music", "calm flute melody"),
    ("musicgen-small", "soft tanpura drone"),
])
def test_engine_generates_within_vram(engine_id, prompt):
    if not _gpu_ready(engine_id):
        pytest.skip(f"needs CUDA and a downloaded {engine_id}")
    from vani.core.model_manager import ModelManager, read_vram

    baseline = read_vram(import_torch=True).used_gb
    mm = ModelManager(vram_limit_gb=5.5)
    engine = mm.acquire(engine_id)
    res = engine.synthesize(GenerationRequest(prompt, seconds=5, variations=2, seed=1, steps=25),
                            no_progress, CancelToken())
    assert len(res.wav_paths) == 2
    for p in res.wav_paths:
        data, sr = sf.read(p)
        assert sr == 44100 and data.shape[1] == 2
        assert abs(data.shape[0] / sr - 5) < 0.5
        assert np.abs(data).max() > 0.01  # not silent
    assert res.meta["peak_vram_gb"] < 5.5
    mm.release_all()
    assert read_vram().used_gb - baseline < 0.1 + 0.05  # back to baseline (within ~100 MB)


@pytest.mark.gpu
def test_cancel_stops_generation():
    if not _gpu_ready("musicgen-small"):
        pytest.skip("needs CUDA and musicgen-small")
    from vani.core.model_manager import ModelManager

    mm = ModelManager()
    engine = mm.acquire("musicgen-small")
    token = CancelToken()

    def progress(pct, label=""):
        if pct >= 20:
            token.cancel()

    with pytest.raises(JobCancelled):
        engine.synthesize(GenerationRequest("drums", 20), progress, token)
    mm.release_all()
