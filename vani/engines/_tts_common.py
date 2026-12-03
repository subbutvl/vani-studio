"""Shared base for the Phase 2 voice engines, which run in the voice helper process.

load() starts the helper and loads the model there; unload() stops the helper,
which hands all of its GPU memory back to Windows. The app's own process never
imports the voice libraries (nor torch, for these engines).
"""

from __future__ import annotations

import logging
import time
import unicodedata
import uuid
from pathlib import Path

from vani.core import paths
from vani.core.cancel import CancelToken, ProgressFn, no_progress
from vani.engines._hf_common import ModelNotDownloaded, OUTPUT_SR, pick_seed
from vani.engines.base_engine import BaseEngine, TtsRequest, TtsResult
from vani.text import indic


log = logging.getLogger(__name__)

MAX_RETRIES = 2
# Measured: Parler and IndicF5 take about 0.1 s per letter, and 0.07 s even at
# speed 1.5. Under 0.03 s per letter is a broken take, not fast speech.
MIN_SECONDS_PER_LETTER = 0.03


def letters(text: str) -> int:
    """Letters plus vowel signs (Devanagari/Tamil vowel signs are marks, not letters)."""
    return sum(1 for c in text if unicodedata.category(c)[0] in "LM")


def min_seconds(text: str) -> float:
    return MIN_SECONDS_PER_LETTER * letters(text)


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

    def model_path(self) -> str | None:
        """Your own model (BYOM): its folder or repo for the helper; None = the built-in one."""
        from vani.engines import registry  # noqa: PLC0415

        if registry.is_builtin(self.spec.id):
            return None
        from vani.engines._hf_common import model_source  # noqa: PLC0415

        return model_source(self.spec)

    @property
    def speaks(self) -> tuple[str, ...]:
        return tuple(self.spec.languages) or self.languages

    def check_downloaded(self) -> None:
        from vani.tools import download_models as dm  # noqa: PLC0415

        if self.model_path() is not None:
            return  # your own model: the Add model dialog checked its files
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
            self.last_load = helper.request({"cmd": "load", "engine": self.helper_engine, "model": self.model_path(),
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
        if req.lang not in self.speaks:
            names = ", ".join(indic.LANGS.get(x, x) for x in self.speaks)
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
        extra = self.build_request(req)
        min_s = min_seconds(req.text)
        retries = 0
        while True:
            reply = self._helper.request({"cmd": "speak", "text": req.text, "lang": req.lang, "seed": seed,
                                          "out": str(out), **extra}, cancel=cancel)
            # These models sometimes stop after a syllable or two (seen with Parler on
            # long verses). Far too short for the text means try again with another seed.
            if float(reply["seconds"]) >= min_s or retries >= MAX_RETRIES:
                break
            log.info("Clip %.2f s is too short for %d letters (min %.2f s): retrying",
                     float(reply["seconds"]), letters(req.text), min_s)
            retries += 1
            seed += 7919
        progress(100, "Done")
        return TtsResult(Path(reply["path"]), float(reply["seconds"]), {
            "engine": self.spec.id, "voice": req.voice, "style": req.style, "seed": seed, "retries": retries,
            "sample_rate": OUTPUT_SR, "seconds_taken": round(time.monotonic() - start, 1),
            "peak_vram_gb": reply.get("vram", {}).get("peak_gb"), "job_id": job_id})
