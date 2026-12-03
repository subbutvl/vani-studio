"""Module 2.2: Indic Parler-TTS engine (ai4bharat/indic-parler-tts), domain "tts".

Named speakers, and a delivery set in plain words (the "description"). The
style presets below are those descriptions; edit or add to them freely.
Runs in the voice helper process (see vani/voice/helper.py).
"""

from __future__ import annotations

from vani.engines._tts_common import HelperTtsEngine
from vani.engines.base_engine import EngineMetadata, TtsRequest

SPEAKERS: dict[str, tuple[str, ...]] = {
    "sa": ("Aryan",),
    "ta": ("Jaya", "Kavitha"),
    "hi": ("Divya", "Rohit", "Aman", "Rani"),
}

# {speaker} is filled in. Pace words ("slowly", "very slowly") matter most.
STYLES: dict[str, str] = {
    "calm": ("{speaker} speaks slowly and calmly in a devotional, reverent tone. "
             "The recording is very clear and close-up, with no background noise."),
    "chant": ("{speaker} chants very slowly in a deep, steady, resonant voice with a low pitch, "
              "like a priest reciting in a temple. Very clear audio, no background noise."),
    "expressive": ("{speaker} speaks slowly in a highly expressive, emotional and devotional voice, "
                   "with feeling in every word. The recording is very clear, with no background noise."),
    "clear": ("{speaker} speaks at a moderate pace in a clear, neutral voice. "
              "Very clear, close-up audio with no background noise."),
}


def describe(speaker: str, style: str) -> str:
    if style not in STYLES:
        raise ValueError(f"Unknown style {style!r}. Use one of: {', '.join(STYLES)}.")
    return STYLES[style].format(speaker=speaker)


class ParlerTtsEngine(HelperTtsEngine):
    helper_engine = "parler"
    downloads = ("indic-parler-tts", "flan-t5-tokenizer")
    languages = ("sa", "ta", "hi")

    def get_metadata(self) -> EngineMetadata:
        return EngineMetadata(id=self.spec.id, display_name=self.spec.display_name or "Indic Parler-TTS",
                              domain="tts", sample_rate=44100, max_seconds=30.0, est_vram_gb=self.spec.est_vram_gb or 2.6,
                              license=self.spec.license or "Apache-2.0")

    @staticmethod
    def default_voice(lang: str) -> str:
        return SPEAKERS[lang][0]

    def validate_tts(self, req: TtsRequest) -> None:
        super().validate_tts(req)
        every = {s for names in SPEAKERS.values() for s in names}
        if req.voice and req.voice not in every and self.model_path() is None:
            raise ValueError(f"Unknown Parler voice {req.voice!r}. Voices: "
                             + "; ".join(f"{k}: {', '.join(v)}" for k, v in SPEAKERS.items()))
        if req.description:
            if len(req.description) > 600:
                raise ValueError("The Parler description is too long (keep it under 600 letters).")
        else:
            describe("x", req.style)  # raises for an unknown style

    def build_request(self, req: TtsRequest) -> dict:
        speaker = req.voice or self.default_voice(req.lang)
        if req.description:  # a voice profile's own words; {speaker} is filled in
            return {"description": req.description.replace("{speaker}", speaker), "voice": speaker}
        return {"description": describe(speaker, req.style), "voice": speaker}
