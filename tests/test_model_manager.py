import json

import pytest

from vani.core.cancel import CancelToken, no_progress
from vani.core.model_manager import InsufficientVramError, ModelManager
from vani.engines import registry
from vani.engines.base_engine import (BaseEngine, EngineMetadata, EngineSpec, GenerationRequest,
                                      GenerationResult)

LOADED: set[str] = set()


class FakeEngine(BaseEngine):
    """CPU stand-in for an AI engine: 'loads' a 10 MB buffer."""

    est_vram_gb = 1.0

    def get_metadata(self):
        return EngineMetadata(self.spec.id, "Fake", "soundscape", 44100, 30, self.est_vram_gb, "test")

    def load(self, device="cuda", dtype="float16"):
        self.buffer = bytearray(10 * 2**20)
        self.device = device
        self._loaded = True
        LOADED.add(self.spec.id)

    def synthesize(self, req, progress, cancel):
        self.validate(req)
        return GenerationResult([], 44100, req.seconds, {"engine": self.spec.id})

    def unload(self):
        del self.buffer
        self._loaded = False
        LOADED.discard(self.spec.id)


class HugeEngine(FakeEngine):
    est_vram_gb = 9.0


@pytest.fixture
def fakes():
    LOADED.clear()
    for name, cls in (("fake-a", "FakeEngine"), ("fake-b", "FakeEngine"), ("huge", "HugeEngine")):
        registry.register(EngineSpec(name, f"{__name__}:{cls}"))
    yield
    for name in ("fake-a", "fake-b", "huge"):
        registry.unregister(name)


def test_only_one_engine_loaded(fakes):
    mm = ModelManager()
    a = mm.acquire("fake-a")
    assert a.is_loaded and LOADED == {"fake-a"}
    b = mm.acquire("fake-b")
    assert not a.is_loaded and b.is_loaded
    assert LOADED == {"fake-b"} and mm.current_engine_id == "fake-b"
    assert mm.acquire("fake-b") is b  # same id: reused, not reloaded
    mm.release_all()
    assert LOADED == set() and mm.current_engine_id is None


def test_vram_limit_refuses(fakes):
    mm = ModelManager(vram_limit_gb=5.5)
    with pytest.raises(InsufficientVramError):
        mm.acquire("huge")
    assert LOADED == set()


def test_request_validation(fakes):
    eng = ModelManager().acquire("fake-a")
    eng.synthesize(GenerationRequest("rain", 20), no_progress, CancelToken())
    with pytest.raises(ValueError, match="up to 30"):
        eng.synthesize(GenerationRequest("rain", 45), no_progress, CancelToken())
    with pytest.raises(ValueError):
        eng.synthesize(GenerationRequest("  ", 10), no_progress, CancelToken())


def test_builtins_listed_and_unknown_rejected():
    ids = {s.id for s in registry.list_specs()}
    assert {"audioldm2-base", "audioldm2-music", "musicgen-small"} <= ids
    registry.register(EngineSpec("broken", "vani.engines.nope:Missing"))
    try:
        with pytest.raises(registry.EngineNotAvailable):
            registry.create_engine("broken")
    finally:
        registry.unregister("broken")
    with pytest.raises(registry.EngineNotAvailable):
        registry.create_engine("does-not-exist")


def test_user_registry_file(fake_exe):
    reg = fake_exe / "models" / "models_registry.json"
    reg.parent.mkdir(parents=True)
    reg.write_text(json.dumps({"engines": [{"id": "mine", "class": f"{__name__}:FakeEngine",
                                            "local_path": "custom/mine"}]}), encoding="utf-8")
    spec = registry.get_spec("mine")
    assert spec.local_path == "custom/mine"
    assert isinstance(registry.create_engine("mine"), FakeEngine)


def test_broken_user_registry_is_ignored(fake_exe):
    reg = fake_exe / "models" / "models_registry.json"
    reg.parent.mkdir(parents=True)
    reg.write_text("{broken", encoding="utf-8")
    assert len(registry.list_specs()) == len(registry.BUILTIN_SPECS)
