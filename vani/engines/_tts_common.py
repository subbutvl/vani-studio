"""Shared base for the Phase 2 voice engines, which run in the voice helper process.

load() starts the helper and loads the model there; unload() stops the helper,
which hands all of its GPU memory back to Windows. The app's own process never
imports the voice libraries (nor torch, for these engines).
"""

from __future__ import annotations

import time
import uuid
from pathlib import Path

from vani.core import paths
from vani.core.cancel import CancelToken, ProgressFn, no_progress
from vani.engines._hf_common import ModelNotDownloaded, OUTPUT_SR, pick_seed
from vani.engines.base_engine import BaseEngine, TtsRequest, TtsResult
from vani.text import indic


class HelperTtsEngine(BaseEngine):
    helper_engine = ""                     # "parler" | "indicf5" inside the helper
    downloads: tuple[str, ...] = ()        # download_models ids this engine needs
    languages: tuple[str, ...] = ()
    out_of_process = True                  # ModelManager: do not import torch for the VRAM check

    def __init__(self, spec) -> None:
        super().__init__(spec)
        self._helper = None
        self.last_load: dict = {}

    # The tests swap this for a fake helper.
    def _new_helper(self):
        from vani.voice.client import VoiceHelper  # noqa: PLC0415

        return VoiceHelper()

    def check_downloaded(self) -> None:
        from vani.tools import download_models as dm  # noqa: PLC0415

        missing = [i for i in self.downloads if not dm.is_downloaded(dm.by_id(i))]
        if missing:
            raise ModelNotDownloaded(
                f"{self.get_metadata().display_name} is not downloaded yet ({', '.join(missing)}). "
                "Sign in to Hugging Face once, then run:  python -m vani.tools.download_models phase2  "
                "(see docs/MODELS.md).")

    def load(self, device: str = "cuda", dtype: str = "float16") -> None:
        self.check_downloaded()
        helper = self._new_helper()
        helper.start()
        try:
            self.last_load = helper.request({"cmd": "load", "engine": self.helper_engine,
                                             "device": device, "dtype": dtype})
        except BaseException:
            helper.stop()
            raise
        self._helper = helper
        self._loaded = True

    def unload(self) -> None:
        helper, self._helper = self._helper, None
        self._loaded = False
        if helper is not None:
            helper.stop()

    def validate_tts(self, req: TtsRequest) -> None:
        if not req.text.strip():
            raise ValueError("There is no text to speak.")
        if req.lang not in self.languages:
            names = ", ".join(indic.LANGS[x] for x in self.languages)
            raise ValueError(f"{self.get_metadata().display_name} speaks {names}, not "
                             f"{indic.LANGS.get(req.lang, req.lang)}.")

    def build_request(self, req: TtsRequest) -> dict:
        """Engine-specific fields of the helper's speak request."""
        raise NotImplementedError

    def synthesize(self, req: TtsRequest, progress: ProgressFn = no_progress,
                   cancel: CancelToken | None = None, job_id: str | None = None) -> TtsResult:
        self.validate_tts(req)
        if not self._loaded or self._helper is None:
            raise RuntimeError("Engine not loaded.")
        cancel = cancel or CancelToken()
        cancel.check()
        seed = pick_seed(req.seed)
        job_id = job_id or f"tts-{uuid.uuid4().hex[:8]}"
        out = paths.job_temp_dir(job_id) / f"{self.spec.id}_{seed}_{uuid.uuid4().hex[:6]}.wav"
        progress(0, "Speaking")
        start = time.monotonic()
        reply = self._helper.request({"cmd": "speak", "text": req.text, "lang": req.lang, "seed": seed,
                                      "out": str(out), **self.build_request(req)}, cancel=cancel)
        progress(100, "Done")
        return TtsResult(Path(reply["path"]), float(reply["seconds"]), {
            "engine": self.spec.id, "voice": req.voice, "style": req.style, "seed": seed,
            "sample_rate": OUTPUT_SR, "seconds_taken": round(time.monotonic() - start, 1),
            "peak_vram_gb": reply.get("vram", {}).get("peak_gb"), "job_id": job_id})
