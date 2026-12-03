"""Module 2.3: IndicF5 engine (ai4bharat/IndicF5), domain "tts".

IndicF5 speaks in the voice of a short reference clip. A voice is two files
in models/custom/voices/:
    <id>.wav   6-15 s of one person speaking clearly (only voices you may use)
    <id>.txt   exactly what the clip says, in its own script

Built-in voices named parler-<speaker> (parler-jaya, parler-divya, ...) are
made the first time they are used: Parler-TTS speaks a reference line, and
IndicF5 copies that voice. Tamil and Hindi only; Sanskrit is an experiment.
"""

from __future__ import annotations

import logging
from pathlib import Path

from vani.core import paths
from vani.engines._tts_common import HelperTtsEngine
from vani.engines.base_engine import EngineMetadata, TtsRequest
from vani.engines.parler_engine import SPEAKERS

log = logging.getLogger(__name__)

DEFAULT_VOICE = {"ta": "parler-jaya", "hi": "parler-divya", "sa": "parler-divya"}

# Reference lines for the built-in voices (traditional, out of copyright).
REFERENCE_TEXT = {
    "ta": "அகர முதல எழுத்தெல்லாம் ஆதி பகவன் முதற்றே உலகு.",
    "hi": "ॐ जय जगदीश हरे, स्वामी जय जगदीश हरे, भक्त जनों के संकट, क्षण में दूर करे।",
}


# Slow and clear: IndicF5 copies the pace of its reference as well as the voice.
REFERENCE_DESCRIPTION = ("{speaker} speaks very slowly and clearly, with a calm and warm devotional tone. "
                         "The recording is very clear and close-up, with no background noise.")


def _lang_of_speaker(speaker: str) -> str | None:
    for lang, names in SPEAKERS.items():
        if speaker in names and lang in REFERENCE_TEXT:
            return lang
    return None


def builtin_voices() -> list[str]:
    return [f"parler-{s.lower()}" for lang in ("ta", "hi") for s in SPEAKERS[lang]]


def list_voices() -> list[str]:
    """Your own voices (models/custom/voices) first, then the built-in ones."""
    d = paths.voices_dir()
    own = sorted(p.stem for p in d.glob("*.wav") if p.with_suffix(".txt").is_file()) if d.is_dir() else []
    return own + [v for v in builtin_voices() if v not in own]


def voice_files(voice_id: str) -> tuple[Path, Path]:
    if not voice_id or any(c in voice_id for c in "\\/:") or voice_id.startswith("."):
        raise ValueError(f"Bad voice id {voice_id!r}.")
    d = paths.voices_dir()
    return d / f"{voice_id}.wav", d / f"{voice_id}.txt"


class IndicF5Engine(HelperTtsEngine):
    helper_engine = "indicf5"
    downloads = ("indicf5", "vocos-24khz")
    languages = ("ta", "hi", "sa")

    def get_metadata(self) -> EngineMetadata:
        return EngineMetadata(id=self.spec.id, display_name=self.spec.display_name or "IndicF5",
                              domain="tts", sample_rate=44100, max_seconds=30.0, est_vram_gb=1.9,
                              license="MIT (clone only voices you have permission for)")

    @staticmethod
    def default_voice(lang: str) -> str:
        return DEFAULT_VOICE[lang]

    def build_request(self, req: TtsRequest) -> dict:
        wav, txt = self.ensure_voice(req.voice or self.default_voice(req.lang))
        if not 0.5 <= req.speed <= 1.5:
            raise ValueError("IndicF5 speed must be 0.5 to 1.5.")
        return {"ref_wav": str(wav), "ref_text": txt.read_text(encoding="utf-8").strip(), "speed": req.speed}

    def ensure_voice(self, voice_id: str) -> tuple[Path, Path]:
        """The voice's two files; makes a built-in parler-* voice the first time.
        A full path to a .wav (with its .txt beside it) is a clip not saved yet: the
        Voices page's Try it."""
        p = Path(voice_id)
        if p.is_absolute() and p.suffix.lower() == ".wav":
            if p.is_file() and p.with_suffix(".txt").is_file():
                return p, p.with_suffix(".txt")
            raise ValueError(f"The voice clip {p} or its transcript is missing.")
        wav, txt = voice_files(voice_id)
        if wav.is_file() and txt.is_file():
            return wav, txt
        speaker = voice_id.removeprefix("parler-").capitalize()
        lang = _lang_of_speaker(speaker) if voice_id.startswith("parler-") else None
        if lang is None:
            raise ValueError(f"No voice called {voice_id!r}. Put {voice_id}.wav and {voice_id}.txt "
                             f"in {paths.voices_dir()}, or use one of: {', '.join(list_voices())}.")
        self._make_parler_voice(speaker, lang, wav, txt)
        return wav, txt

    def _make_parler_voice(self, speaker: str, lang: str, wav: Path, txt: Path) -> None:
        """Swap the helper to Parler, speak the reference line, swap back. One model at a time."""
        if self._helper is None:
            raise RuntimeError("Engine not loaded.")
        _check_parler_downloaded()
        log.info("Making IndicF5 voice parler-%s from Parler-TTS", speaker.lower())
        wav.parent.mkdir(parents=True, exist_ok=True)
        self._helper.request({"cmd": "load", "engine": "parler"})
        try:
            self._helper.request({"cmd": "speak", "text": REFERENCE_TEXT[lang], "lang": lang, "seed": 108,
                                  "description": REFERENCE_DESCRIPTION.format(speaker=speaker),
                                  "out": str(wav)})
            txt.write_text(REFERENCE_TEXT[lang] + "\n", encoding="utf-8")
        finally:
            self._helper.request({"cmd": "load", "engine": "indicf5"})


def _check_parler_downloaded() -> None:
    from vani.engines._hf_common import ModelNotDownloaded  # noqa: PLC0415
    from vani.engines.parler_engine import ParlerTtsEngine  # noqa: PLC0415
    from vani.tools import download_models as dm  # noqa: PLC0415

    if not all(dm.is_downloaded(dm.by_id(i)) for i in ParlerTtsEngine.downloads):
        raise ModelNotDownloaded("The built-in IndicF5 voices are made with Parler-TTS, which is not downloaded "
                                 "yet. Run:  python -m vani.tools.download_models phase2")
