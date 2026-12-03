"""Module 1.6: MusicGen-Small engine (transformers MusicgenForConditionalGeneration).

Id: musicgen-small (facebook/musicgen-small). 32 kHz mono, 50 tokens per
second, hard limit 30 s. Resampled to 44.1 kHz stereo. Variations run as one
batch. Pause and cancel happen between generated tokens.

CLI (GPU):  python -m vani.engines.musicgen_engine "soft tanpura drone" --seconds 10 --variations 2
"""

from __future__ import annotations

import time
import uuid

from vani.core.cancel import CancelToken, ProgressFn
from vani.engines import _hf_common as hf
from vani.engines.base_engine import BaseEngine, EngineMetadata, GenerationRequest, GenerationResult

TOKENS_PER_SECOND = 50


class MusicGenEngine(BaseEngine):
    def get_metadata(self) -> EngineMetadata:
        return EngineMetadata(id=self.spec.id, display_name=self.spec.display_name or "MusicGen Small",
                              domain="soundscape", sample_rate=hf.OUTPUT_SR, max_seconds=30.0,
                              est_vram_gb=self.spec.est_vram_gb or 2.5, license=self.spec.license or "CC-BY-NC 4.0")

    def load(self, device: str = "cuda", dtype: str = "float16") -> None:
        kwargs = hf.prepare_hf()
        from transformers import AutoProcessor, MusicgenForConditionalGeneration  # noqa: PLC0415

        src = hf.model_source(self.spec)
        self.device = device
        self.processor = AutoProcessor.from_pretrained(src, **kwargs)
        self.model = MusicgenForConditionalGeneration.from_pretrained(
            src, dtype=hf.torch_dtype(dtype, device), use_safetensors=True, **kwargs).to(device)
        self.model.eval()
        self.native_sr = int(self.model.config.audio_encoder.sampling_rate)
        self._loaded = True

    def synthesize(self, req: GenerationRequest, progress: ProgressFn, cancel: CancelToken,
                   job_id: str | None = None) -> GenerationResult:
        import torch  # noqa: PLC0415
        from transformers import StoppingCriteria, StoppingCriteriaList  # noqa: PLC0415

        self.validate(req)
        if not self._loaded:
            raise RuntimeError("Engine not loaded.")
        seed = hf.pick_seed(req.seed)
        torch.manual_seed(seed)
        max_tokens = int(req.seconds * TOKENS_PER_SECOND)
        job_id = job_id or f"gen-{uuid.uuid4().hex[:8]}"

        class Watch(StoppingCriteria):
            """Called once per generated token: report progress, honour pause/cancel."""

            def __init__(self) -> None:
                self.n = 0

            def __call__(self, input_ids, scores, **kwargs):
                self.n += 1
                cancel.check()
                if self.n % 10 == 0:
                    progress(min(95, int(self.n / max_tokens * 95)), f"Token {self.n} of {max_tokens}")
                return torch.zeros(input_ids.shape[0], dtype=torch.bool, device=input_ids.device)

        inputs = self.processor(text=[req.prompt] * req.variations, padding=True, return_tensors="pt").to(self.device)
        if torch.cuda.is_available():
            torch.cuda.reset_peak_memory_stats()
        start = time.monotonic()
        progress(0, "Generating")
        with torch.inference_mode():
            audio = self.model.generate(**inputs, do_sample=True, guidance_scale=3.0,
                                        max_new_tokens=max_tokens,
                                        stopping_criteria=StoppingCriteriaList([Watch()]))
        cancel.check()
        progress(97, "Saving clips")
        clips = [a.float().cpu().numpy() for a in audio]  # (batch, channels, samples); stereo variants keep both
        wavs = hf.write_wavs(clips, self.native_sr, job_id, hf.safe_name(req.prompt))
        progress(100, "Done")
        return GenerationResult(wavs, hf.OUTPUT_SR, req.seconds, {
            "engine": self.spec.id, "prompt": req.prompt, "seed": seed, "tokens": max_tokens,
            "seconds_taken": round(time.monotonic() - start, 1), "peak_vram_gb": round(hf.peak_vram_gb(), 2),
            "job_id": job_id})

    def unload(self) -> None:
        for name in ("model", "processor"):
            obj = getattr(self, name, None)
            setattr(self, name, None)
            del obj
        self._loaded = False
        hf.free_cuda()


if __name__ == "__main__":
    import sys

    from vani.engines.audioldm2_engine import _cli

    sys.exit(_cli("musicgen-small"))
