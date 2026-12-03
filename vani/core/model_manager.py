"""Module 1.2: keeps at most one AI engine in GPU memory.

acquire() unloads whatever is loaded, checks free VRAM against the engine's
estimate and the configured limit, then loads the new engine. release_all()
frees GPU memory (del, gc.collect, torch.cuda.empty_cache, ipc_collect).

torch is only touched if it is already imported (an engine imported it) or
when the --vram CLI asks for it, so the GUI never pays for importing torch.

CLI:  python -m vani.core.model_manager --vram
"""

from __future__ import annotations

import argparse
import gc
import logging
import sys
import threading
from dataclasses import dataclass

from vani.engines import registry
from vani.engines.base_engine import BaseEngine

log = logging.getLogger(__name__)


class InsufficientVramError(RuntimeError):
    pass


@dataclass
class VramStatus:
    available: bool
    device_name: str = ""
    total_gb: float = 0.0
    free_gb: float = 0.0
    used_gb: float = 0.0
    peak_gb: float = 0.0  # peak allocated by this process since the last reset

    def summary(self) -> str:
        if not self.available:
            return "GPU: not in use"
        return f"{self.device_name}: {self.used_gb:.1f}/{self.total_gb:.1f} GB used, peak {self.peak_gb:.1f} GB"


def _torch(import_if_needed: bool = False):
    if "torch" in sys.modules:
        return sys.modules["torch"]
    if import_if_needed:
        try:
            import torch  # noqa: PLC0415

            return torch
        except ImportError:
            return None
    return None


def read_vram(import_torch: bool = False) -> VramStatus:
    torch = _torch(import_torch)
    if torch is None or not torch.cuda.is_available():
        return VramStatus(available=False)
    free, total = torch.cuda.mem_get_info(0)
    gb = 2**30
    return VramStatus(True, torch.cuda.get_device_name(0), total / gb, free / gb,
                      (total - free) / gb, torch.cuda.max_memory_allocated(0) / gb)


class ModelManager:
    def __init__(self, vram_limit_gb: float = 5.5) -> None:
        self.vram_limit_gb = vram_limit_gb
        self._lock = threading.RLock()
        self._engine: BaseEngine | None = None
        self.current_engine_id: str | None = None

    def acquire(self, engine_id: str, device: str | None = None) -> BaseEngine:
        """Return a loaded engine, unloading any other engine first."""
        with self._lock:
            if self._engine is not None and self.current_engine_id == engine_id and self._engine.is_loaded:
                return self._engine
            self.release_all()
            engine = registry.create_engine(engine_id)
            meta = engine.get_metadata()
            if meta.est_vram_gb > self.vram_limit_gb:
                raise InsufficientVramError(
                    f"{meta.display_name} needs about {meta.est_vram_gb:.1f} GB, above the "
                    f"{self.vram_limit_gb:.1f} GB limit in Settings.")
            # Loading always happens in a worker, so importing torch here is fine (not in the UI thread).
            # Voice engines run in their own process and check GPU memory there: importing
            # torch here would only cost RAM and a CUDA context in the app.
            out_of_process = getattr(engine, "out_of_process", False)
            status = read_vram(import_torch=device != "cpu" and not out_of_process)
            if out_of_process and device is None:
                device = "cuda"
            if status.available and meta.est_vram_gb > status.free_gb:
                raise InsufficientVramError(
                    f"{meta.display_name} needs about {meta.est_vram_gb:.1f} GB but only "
                    f"{status.free_gb:.1f} GB is free. Close other GPU programs and try again.")
            if device is None:
                device = "cuda" if status.available else "cpu"
            log.info("Loading engine %s on %s", engine_id, device)
            engine.load(device=device)
            self._engine = engine
            self.current_engine_id = engine_id
            torch = _torch()
            if device.startswith("cuda") and torch is not None and torch.cuda.is_available():
                torch.cuda.reset_peak_memory_stats()
            return engine

    def release_all(self) -> None:
        with self._lock:
            engine, self._engine, self.current_engine_id = self._engine, None, None
            if engine is not None:
                log.info("Unloading engine %s", engine.spec.id)
                try:
                    engine.unload()
                finally:
                    del engine
            gc.collect()
            torch = _torch()
            if torch is not None and torch.cuda.is_available():
                torch.cuda.empty_cache()
                torch.cuda.ipc_collect()

    def vram_status(self) -> VramStatus:
        return read_vram()


_instance: ModelManager | None = None
_instance_lock = threading.Lock()


def get_model_manager() -> ModelManager:
    """Process-wide ModelManager, using vram_limit_gb from config.json."""
    global _instance
    with _instance_lock:
        if _instance is None:
            from vani.core.config import load_config

            _instance = ModelManager(load_config().vram_limit_gb)
        return _instance


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m vani.core.model_manager")
    parser.add_argument("--vram", action="store_true", help="print GPU memory status")
    parser.add_argument("--list", action="store_true", help="list registered engines")
    args = parser.parse_args(argv)
    if args.list:
        for spec in registry.list_specs():
            print(f"{spec.id:<20} {spec.class_path}  ({spec.source or spec.local_path})")
    if args.vram or not args.list:
        status = read_vram(import_torch=True)
        if not status.available:
            print("No CUDA GPU visible to PyTorch (or PyTorch not installed; it arrives in PR 2).")
            return 1
        print(f"{status.device_name}: {status.free_gb:.2f} GB free of {status.total_gb:.2f} GB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
