"""Module 1.2: which engines exist and how to build them.

Built-in engines are listed below. Your own models (BYOM) go in
models/models_registry.json, in the shape of models/models_registry.example.json.
An entry with the same id as a built-in replaces it.
"""

from __future__ import annotations

import importlib
import json
import logging

from vani.core import paths
from vani.engines.base_engine import BaseEngine, EngineSpec

log = logging.getLogger(__name__)

BUILTIN_SPECS: tuple[EngineSpec, ...] = (
    EngineSpec("audioldm2-base", "vani.engines.audioldm2_engine:AudioLDM2Engine",
               source="cvssp/audioldm2", display_name="AudioLDM 2 (sounds)"),
    EngineSpec("audioldm2-music", "vani.engines.audioldm2_engine:AudioLDM2Engine",
               source="cvssp/audioldm2-music", display_name="AudioLDM 2 (music)"),
    EngineSpec("musicgen-small", "vani.engines.musicgen_engine:MusicGenEngine",
               source="facebook/musicgen-small", display_name="MusicGen Small"),
    EngineSpec("indic-parler-tts", "vani.engines.parler_engine:ParlerTtsEngine", domain="tts",
               source="ai4bharat/indic-parler-tts", display_name="Indic Parler-TTS"),
    EngineSpec("indicf5", "vani.engines.indicf5_engine:IndicF5Engine", domain="tts",
               source="ai4bharat/IndicF5", display_name="IndicF5"),
)

_extra: dict[str, EngineSpec] = {}  # registered at runtime (tests, plugins)


class EngineNotAvailable(RuntimeError):
    """The engine id is unknown, or its class cannot be imported yet."""


def register(spec: EngineSpec) -> None:
    _extra[spec.id] = spec


def unregister(engine_id: str) -> None:
    _extra.pop(engine_id, None)


def spec_from_entry(e: dict) -> EngineSpec:
    vram = e.get("est_vram_gb")
    return EngineSpec(id=e["id"], class_path=e["class"], domain=e.get("domain", "soundscape"),
                      source=e.get("source"), local_path=e.get("local_path"),
                      display_name=e.get("display_name"), languages=tuple(e.get("languages") or ()),
                      license=e.get("license"), est_vram_gb=float(vram) if vram is not None else None,
                      enabled=bool(e.get("enabled", True)))


def _user_specs() -> list[EngineSpec]:
    path = paths.registry_path()
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        entries = data.get("engines", []) if isinstance(data, dict) else data
        return [spec_from_entry(e) for e in entries]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        log.warning("Ignoring %s: %s", path, exc)
        return []


def is_builtin(engine_id: str) -> bool:
    return engine_id in {s.id for s in BUILTIN_SPECS}


def list_specs(include_disabled: bool = False) -> list[EngineSpec]:
    """Built-ins, then your registry entries (an entry with a built-in's id replaces it).
    Entries you turned off are left out unless include_disabled."""
    specs = {s.id: s for s in BUILTIN_SPECS}
    specs.update({s.id: s for s in _user_specs()})
    specs.update(_extra)
    return [s for s in specs.values() if include_disabled or s.enabled]


def get_spec(engine_id: str) -> EngineSpec:
    for spec in list_specs(include_disabled=True):
        if spec.id == engine_id:
            return spec
    raise EngineNotAvailable(f"No engine called {engine_id!r}.")


def create_engine(engine_id: str) -> BaseEngine:
    spec = get_spec(engine_id)
    module_name, _, class_name = spec.class_path.partition(":")
    try:
        cls = getattr(importlib.import_module(module_name), class_name)
    except (ImportError, AttributeError) as exc:
        raise EngineNotAvailable(f"Engine {engine_id!r} is not available yet ({spec.class_path}).") from exc
    if not (isinstance(cls, type) and issubclass(cls, BaseEngine)):
        raise EngineNotAvailable(f"{spec.class_path} is not a BaseEngine.")
    return cls(spec)
