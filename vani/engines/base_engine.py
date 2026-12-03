"""Module 1.2: the interface every AI engine implements (BYOM plugins included).

An engine is created by the registry from an EngineSpec, loaded onto the GPU
by ModelManager (one at a time), asked to synthesize(), then unloaded.
Engines import torch lazily inside load(), never at module import.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path

from vani.core.cancel import CancelToken, ProgressFn


@dataclass(frozen=True)
class EngineSpec:
    """One registry entry: which class to build and where its weights come from."""

    id: str
    class_path: str            # "package.module:ClassName"
    domain: str = "soundscape"  # "soundscape" | "tts"
    source: str | None = None   # Hugging Face repo id, e.g. "cvssp/audioldm2"
    local_path: str | None = None  # folder under models/ (BYOM), relative or absolute
    display_name: str | None = None
    # Your own models (BYOM, written by the Add model dialog); built-ins leave these unset.
    languages: tuple[str, ...] = ()   # voice models: the languages it speaks
    license: str | None = None        # from the model card
    est_vram_gb: float | None = None  # estimated from the weights
    enabled: bool = True              # turned off = kept in the registry, not offered


@dataclass
class EngineMetadata:
    id: str
    display_name: str
    domain: str
    sample_rate: int
    max_seconds: float
    est_vram_gb: float
    license: str


@dataclass
class GenerationRequest:
    prompt: str
    seconds: float
    variations: int = 1
    seed: int | None = None
    negative_prompt: str = "Low quality."
    steps: int | None = None


@dataclass
class GenerationResult:
    wav_paths: list[Path]
    sample_rate: int
    seconds: float
    meta: dict = field(default_factory=dict)


@dataclass
class TtsRequest:
    """Speak one piece of text (a segment or a whole verse) in one voice."""

    text: str
    lang: str                  # "sa" | "hi" | "ta"
    voice: str | None = None   # Parler speaker name, or an IndicF5 reference voice id
    style: str = "calm"        # Parler delivery preset (see parler_engine.STYLES)
    seed: int | None = None
    speed: float = 1.0         # IndicF5 only: its own pace control (0.5-1.5); Parler uses style words
    description: str | None = None  # Parler only: a voice profile's own words, in place of the style


@dataclass
class TtsResult:
    wav_path: Path             # 44.1 kHz stereo WAV
    seconds: float
    meta: dict = field(default_factory=dict)


class BaseEngine(ABC):
    def __init__(self, spec: EngineSpec) -> None:
        self.spec = spec
        self._loaded = False

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    @abstractmethod
    def get_metadata(self) -> EngineMetadata:
        """Static facts about the engine. Must work without loading the model."""

    @abstractmethod
    def load(self, device: str = "cuda", dtype: str = "float16") -> None:
        """Load weights onto device. Set self._loaded = True on success."""

    @abstractmethod
    def synthesize(self, req: GenerationRequest, progress: ProgressFn,
                   cancel: CancelToken) -> GenerationResult:
        """Generate audio. Call cancel.check() between steps."""

    @abstractmethod
    def unload(self) -> None:
        """Drop every reference to the model. Set self._loaded = False."""

    def validate(self, req: GenerationRequest) -> None:
        meta = self.get_metadata()
        if not req.prompt.strip():
            raise ValueError("The prompt is empty.")
        if not 0 < req.seconds <= meta.max_seconds:
            raise ValueError(f"{meta.display_name} makes clips up to {meta.max_seconds:g} s; "
                             f"asked for {req.seconds:g} s. Use the loop extender for longer tracks.")
        if not 1 <= req.variations <= 3:
            raise ValueError("Variations must be 1 to 3.")
