"""Module 1.7: one-time model download into the central models folder.

    python -m vani.tools.download_models            # all Phase 1 models (~10.7 GB)
    python -m vani.tools.download_models musicgen-small
    python -m vani.tools.download_models --list     # what is downloaded, and sizes

Models land only in models/hf/hub. Anything already downloaded is skipped.
Only the .safetensors weights are fetched (the repos also carry duplicate
.bin copies, which would double the disk use). When every model is present,
config.json gets "offline": true so the app never touches the network again.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass

from vani.core import config, paths


@dataclass(frozen=True)
class ModelDownload:
    engine_id: str
    repo_id: str
    size_gb: float  # on disk, safetensors only
    license: str
    ignore: tuple[str, ...] = ("*.bin", "*.ckpt", "*.msgpack", "*.h5", "*.onnx", "*.ot")


PHASE1_MODELS: tuple[ModelDownload, ...] = (
    ModelDownload("audioldm2-base", "cvssp/audioldm2", 4.2, "CC-BY-NC-SA 4.0"),
    ModelDownload("audioldm2-music", "cvssp/audioldm2-music", 4.2, "CC-BY-NC-SA 4.0"),
    ModelDownload("musicgen-small", "facebook/musicgen-small", 2.3, "CC-BY-NC 4.0"),
)


def by_id(engine_id: str) -> ModelDownload:
    for m in PHASE1_MODELS:
        if engine_id in (m.engine_id, m.repo_id):
            return m
    raise KeyError(f"Unknown model {engine_id!r}. Known: {', '.join(m.engine_id for m in PHASE1_MODELS)}")


def hub_cache() -> str:
    return str(paths.hf_home() / "hub")


def _marker_file():
    return paths.hf_home() / "vani_downloads.json"


def _completed() -> set[str]:
    import json  # noqa: PLC0415

    try:
        return set(json.loads(_marker_file().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return set()


def _mark_complete(repo_id: str, done: bool = True) -> None:
    import json  # noqa: PLC0415

    ids = _completed()
    ids.add(repo_id) if done else ids.discard(repo_id)
    _marker_file().parent.mkdir(parents=True, exist_ok=True)
    _marker_file().write_text(json.dumps(sorted(ids), indent=2), encoding="utf-8")


def is_downloaded(model: ModelDownload) -> bool:
    """True if a finished download of this model is in models/hf (no network used).

    A download only counts once it completed (recorded in models/hf/vani_downloads.json),
    so an interrupted download is resumed rather than treated as done.
    """
    snapshot_dir = paths.hf_home() / "hub" / ("models--" + model.repo_id.replace("/", "--")) / "snapshots"
    return model.repo_id in _completed() and snapshot_dir.is_dir() and any(snapshot_dir.iterdir())


ATTEMPTS = 10  # per network call; the target laptop's connection drops often


def _retry(what: str, fn):
    """Run fn(), retrying network failures with a growing pause. Finished files are kept."""
    import time  # noqa: PLC0415

    for attempt in range(1, ATTEMPTS + 1):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 - connection resets, timeouts, 5xx
            if attempt == ATTEMPTS:
                raise RuntimeError(f"{what} failed {ATTEMPTS} times. Check the internet connection and run "
                                   "the command again; finished files are kept.") from exc
            wait = min(60, 5 * attempt)
            print(f"       network problem on {what} ({type(exc).__name__}); retry {attempt} in {wait} s ...")
            time.sleep(wait)


def download(model: ModelDownload, cancel=None, out=print) -> str:
    """Download one model file by file (each file retried and resumed on its own),
    then record it as complete. Returns the local snapshot folder.
    cancel (a CancelToken) is checked between files; out() gets one line per file."""
    from fnmatch import fnmatch  # noqa: PLC0415

    from huggingface_hub import HfApi, hf_hub_download  # noqa: PLC0415

    api = HfApi()
    info = _retry(f"{model.repo_id} file list", lambda: api.model_info(model.repo_id))
    files = [s.rfilename for s in info.siblings
             if not any(fnmatch(s.rfilename, pat) for pat in model.ignore)]
    local = ""
    for i, name in enumerate(files, 1):
        if cancel is not None:
            cancel.check()
        out(f"       [{i}/{len(files)}] {name}")
        local = _retry(name, lambda name=name: hf_hub_download(
            model.repo_id, name, revision=info.sha, cache_dir=hub_cache()))
    _mark_complete(model.repo_id)
    from pathlib import Path  # noqa: PLC0415

    return str(Path(local).parents[len(Path(files[-1]).parts) - 1]) if local else ""


def prepare_network_env() -> None:
    """Downloading needs the network: clear offline mode for this process only, and
    point the cache at models/ BEFORE huggingface_hub is imported."""
    import os  # noqa: PLC0415

    config.apply_cache_env(offline=False)
    os.environ.pop("HF_HUB_OFFLINE", None)
    # The Xet transfer backend kept dropping connections on the target laptop; plain
    # HTTPS downloads were reliable (2.3 GB in under 2 min), so use those.
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    if "huggingface_hub" in sys.modules:  # imported earlier in offline mode (the app window)
        import huggingface_hub.constants as hc  # noqa: PLC0415

        hc.HF_HUB_OFFLINE = False
    paths.ensure_dirs()


def mark_offline_if_complete() -> bool:
    """Once every Phase 1 model is present, set offline mode in config.json.
    Returns True when it was switched on now."""
    if not all(is_downloaded(m) for m in PHASE1_MODELS):
        return False
    cfg = config.load_config()
    if cfg.offline:
        return False
    cfg.offline = True
    config.save_config(cfg)
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m vani.tools.download_models")
    parser.add_argument("models", nargs="*", help="engine ids (default: all Phase 1 models)")
    parser.add_argument("--list", action="store_true", help="show which models are downloaded")
    args = parser.parse_args(argv)

    prepare_network_env()

    chosen = [by_id(m) for m in args.models] if args.models else list(PHASE1_MODELS)
    if args.list:
        for m in PHASE1_MODELS:
            state = "downloaded" if is_downloaded(m) else "not downloaded"
            print(f"{m.engine_id:<16} {m.repo_id:<26} ~{m.size_gb:.1f} GB  {m.license:<16} {state}")
        print(f"Folder: {hub_cache()}")
        return 0

    for m in chosen:
        if is_downloaded(m):
            print(f"[skip] {m.engine_id}: already in {hub_cache()}")
            continue
        print(f"[get ] {m.engine_id}: {m.repo_id} (~{m.size_gb:.1f} GB, licence {m.license})")
        print(f"       -> {download(m)}")

    if mark_offline_if_complete():
        print('All models present: set "offline": true in config.json (no more network use).')
    print("Done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
