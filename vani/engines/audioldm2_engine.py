"""Module 1.6: AudioLDM 2 soundscape engine (diffusers AudioLDM2Pipeline).

Ids: audioldm2-base (cvssp/audioldm2, sound effects and ambience) and
audioldm2-music (cvssp/audioldm2-music). Native output 16 kHz mono, resampled
to 44.1 kHz stereo. Clips 5-30 s (default 20 s). Variations use
num_waveforms_per_prompt (ranked by CLAP score). Pause and cancel happen
between diffusion steps.

CLI (GPU):  python -m vani.engines.audioldm2_engine "gentle rain on leaves" --seconds 10 --variations 2
"""

from __future__ import annotations

import time
import uuid

from vani.core.cancel import CancelToken, ProgressFn
from vani.engines import _hf_common as hf
from vani.engines.base_engine import BaseEngine, EngineMetadata, GenerationRequest, GenerationResult

DEFAULT_STEPS = 100
HIGH_QUALITY_STEPS = 200
NATIVE_SR = 16000


def _patch_language_model(lm) -> None:
    """diffusers' AudioLDM2Pipeline calls GPT2Model._update_model_kwargs_for_generation,
    which transformers 5 moved to GenerationMixin (GPT2Model no longer has it).
    Bind the GenerationMixin method onto this one model instance so the pipeline runs.
    Harmless with transformers 4, where the method already exists."""
    if hasattr(lm, "_update_model_kwargs_for_generation"):
        return
    import types  # noqa: PLC0415

    from transformers.generation.utils import GenerationMixin  # noqa: PLC0415

    lm._update_model_kwargs_for_generation = types.MethodType(
        GenerationMixin._update_model_kwargs_for_generation, lm)


class AudioLDM2Engine(BaseEngine):
    def get_metadata(self) -> EngineMetadata:
        music = "music" in (self.spec.source or self.spec.id)
        return EngineMetadata(
            id=self.spec.id,
            display_name=self.spec.display_name or ("AudioLDM 2 (music)" if music else "AudioLDM 2 (sounds)"),
            domain="soundscape", sample_rate=hf.OUTPUT_SR, max_seconds=30.0,
            est_vram_gb=self.spec.est_vram_gb or 3.5, license=self.spec.license or "CC-BY-NC-SA 4.0")

    def load(self, device: str = "cuda", dtype: str = "float16") -> None:
        kwargs = hf.prepare_hf()
        from diffusers import AudioLDM2Pipeline  # noqa: PLC0415

        self.device = device
        self.pipe = AudioLDM2Pipeline.from_pretrained(
            hf.model_source(self.spec), torch_dtype=hf.torch_dtype(dtype, device),
            use_safetensors=True, **kwargs)
        self.pipe = self.pipe.to(device)
        self.pipe.set_progress_bar_config(disable=True)
        _patch_language_model(self.pipe.language_model)
        self._loaded = True

    def synthesize(self, req: GenerationRequest, progress: ProgressFn, cancel: CancelToken,
                   job_id: str | None = None) -> GenerationResult:
        import torch  # noqa: PLC0415

        self.validate(req)
        if not self._loaded:
            raise RuntimeError("Engine not loaded.")
        steps = req.steps or DEFAULT_STEPS
        seed = hf.pick_seed(req.seed)
        generator = torch.Generator(device=self.device).manual_seed(seed)
        job_id = job_id or f"gen-{uuid.uuid4().hex[:8]}"

        def on_step(step: int, _t, _latents) -> None:
            cancel.check()  # pause waits here; cancel raises JobCancelled and stops the pipeline
            progress(int((step + 1) / steps * 95), f"Step {step + 1} of {steps}")

        if torch.cuda.is_available():
            torch.cuda.reset_peak_memory_stats()
        start = time.monotonic()
        progress(0, "Generating")
        with torch.inference_mode():
            out = self.pipe(prompt=req.prompt, negative_prompt=req.negative_prompt or None,
                            audio_length_in_s=float(req.seconds), num_inference_steps=steps,
                            guidance_scale=3.5, num_waveforms_per_prompt=req.variations,
                            generator=generator, callback=on_step, callback_steps=1)
        cancel.check()
        progress(97, "Saving clips")
        clips = [a for a in out.audios]
        wavs = hf.write_wavs(clips, NATIVE_SR, job_id, hf.safe_name(req.prompt))
        progress(100, "Done")
        return GenerationResult(wavs, hf.OUTPUT_SR, req.seconds, {
            "engine": self.spec.id, "prompt": req.prompt, "seed": seed, "steps": steps,
            "seconds_taken": round(time.monotonic() - start, 1), "peak_vram_gb": round(hf.peak_vram_gb(), 2),
            "job_id": job_id})

    def unload(self) -> None:
        pipe = getattr(self, "pipe", None)
        self.pipe = None
        del pipe
        self._loaded = False
        hf.free_cuda()


def generate_cli(engine_id: str, prompt: str, seconds: float = 10, variations: int = 1,
                 seed: int | None = None, steps: int | None = None) -> int:
    """Generate clips, copy them to soundscapes/, print time and peak VRAM."""
    import shutil  # noqa: PLC0415

    from vani.core import paths  # noqa: PLC0415
    from vani.core.model_manager import get_model_manager, read_vram  # noqa: PLC0415

    mm = get_model_manager()
    t0 = time.monotonic()
    print(f"Loading {engine_id} ...")
    engine = mm.acquire(engine_id)
    print(f"Loaded in {time.monotonic() - t0:.1f} s. {read_vram().summary()}")

    def show(pct: int, label: str = "") -> None:
        print(f"\r{pct:3d}%  {label:<30}", end="", flush=True)

    res = engine.synthesize(GenerationRequest(prompt, seconds, variations, seed, steps=steps), show, CancelToken())
    print()
    keep = paths.runtime_dir("soundscapes")
    keep.mkdir(parents=True, exist_ok=True)
    for p in res.wav_paths:
        dst = keep / f"{engine_id}_{res.meta['seed']}_{p.name}"
        shutil.copy2(p, dst)
        print(f"Clip: {dst}")
    shutil.rmtree(paths.runtime_dir("temp") / res.meta["job_id"], ignore_errors=True)
    print(f"Generated in {res.meta['seconds_taken']} s, peak VRAM {res.meta['peak_vram_gb']} GB, "
          f"seed {res.meta['seed']}")
    loaded = read_vram().used_gb
    mm.release_all()
    print(f"GPU memory in use: {loaded:.2f} GB with the model loaded -> {read_vram().used_gb:.2f} GB after unloading")
    return 0


def _cli(default_id: str, argv=None) -> int:
    import argparse  # noqa: PLC0415

    parser = argparse.ArgumentParser()
    parser.add_argument("prompt")
    parser.add_argument("--engine", default=default_id)
    parser.add_argument("--seconds", type=float, default=10)
    parser.add_argument("--variations", type=int, default=1)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--steps", type=int)
    a = parser.parse_args(argv)
    return generate_cli(a.engine, a.prompt, a.seconds, a.variations, a.seed, a.steps)


if __name__ == "__main__":
    import sys

    sys.exit(_cli("audioldm2-base"))
