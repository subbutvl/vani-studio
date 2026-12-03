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
from pathlib import Path

from vani.core import config, paths


@dataclass(frozen=True)
class ModelDownload:
    engine_id: str
    repo_id: str
    size_gb: float  # on disk, safetensors only
    license: str
    ignore: tuple[str, ...] = ("*.bin", "*.ckpt", "*.msgpack", "*.h5", "*.onnx", "*.ot")
    allow: tuple[str, ...] = ()  # when set, only files matching these are fetched
    gated: bool = False  # needs a Hugging Face login and the model's terms accepted
    helper: bool = False  # a part another model needs, not a model you pick


PHASE1_MODELS: tuple[ModelDownload, ...] = (
    ModelDownload("audioldm2-base", "cvssp/audioldm2", 4.2, "CC-BY-NC-SA 4.0"),
    ModelDownload("audioldm2-music", "cvssp/audioldm2-music", 4.2, "CC-BY-NC-SA 4.0"),
    ModelDownload("musicgen-small", "facebook/musicgen-small", 2.3, "CC-BY-NC 4.0"),
)

# Phase 2 voices. The two small helpers are fetched at load time by the voice
# libraries, so they are downloaded here to keep recitation fully offline.
PHASE2_MODELS: tuple[ModelDownload, ...] = (
    ModelDownload("indic-parler-tts", "ai4bharat/indic-parler-tts", 3.8, "Apache-2.0", gated=True),
    ModelDownload("flan-t5-tokenizer", "google/flan-t5-large", 0.01, "Apache-2.0", helper=True,
                  allow=("*.json", "spiece.model")),
    ModelDownload("indicf5", "ai4bharat/IndicF5", 1.4, "MIT", gated=True,
                  ignore=("f5_tts/*", "*.pyc", "*.bin", "*.ckpt")),
    ModelDownload("vocos-24khz", "charactr/vocos-mel-24khz", 0.05, "MIT", helper=True,
                  ignore=()),  # its only weights are pytorch_model.bin
)

ALL_MODELS = PHASE1_MODELS + PHASE2_MODELS
GROUPS = {"phase1": PHASE1_MODELS, "phase2": PHASE2_MODELS}


def by_id(engine_id: str) -> ModelDownload:
    for m in ALL_MODELS:
        if engine_id in (m.engine_id, m.repo_id):
            return m
    raise KeyError(f"Unknown model {engine_id!r}. Known: {', '.join(m.engine_id for m in ALL_MODELS)}"
                   f" (or a group: {', '.join(GROUPS)})")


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
            if attempt == ATTEMPTS or _is_access_error(exc):
                raise RuntimeError(f"{what} failed {ATTEMPTS} times. Check the internet connection and run "
                                   "the command again; finished files are kept.") from exc
            wait = min(60, 5 * attempt)
            print(f"       network problem on {what} ({type(exc).__name__}); retry {attempt} in {wait} s ...")
            time.sleep(wait)


def _write_main_ref(repo_id: str, sha: str) -> None:
    """Downloading by commit hash leaves no refs/main, and offline loading by name
    ("ai4bharat/IndicF5") looks there to find the snapshot. Write it."""
    ref = Path(hub_cache()) / ("models--" + repo_id.replace("/", "--")) / "refs" / "main"
    ref.parent.mkdir(parents=True, exist_ok=True)
    ref.write_text(sha, encoding="utf-8")


def download(model: ModelDownload, cancel=None, out=print) -> str:
    """Download one model file by file (each file retried and resumed on its own),
    then record it as complete. Returns the local snapshot folder.
    cancel (a CancelToken) is checked between files; out() gets one line per file."""
    from fnmatch import fnmatch  # noqa: PLC0415

    from huggingface_hub import HfApi, hf_hub_download  # noqa: PLC0415

    api = HfApi()
    info = _retry(f"{model.repo_id} file list", lambda: api.model_info(model.repo_id))
    files = [s.rfilename for s in info.siblings
             if not any(fnmatch(s.rfilename, pat) for pat in model.ignore)
             and (not model.allow or any(fnmatch(s.rfilename, pat) for pat in model.allow))]
    local = ""
    for i, name in enumerate(files, 1):
        if cancel is not None:
            cancel.check()
        out(f"       [{i}/{len(files)}] {name}")
        local = _retry(name, lambda name=name: hf_hub_download(
            model.repo_id, name, revision=info.sha, cache_dir=hub_cache()))
    _write_main_ref(model.repo_id, info.sha)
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
    # HF_HOME points into models/, but `hf auth login` saved the login under the
    # user profile. Read it from there so the token never sits inside the project.
    user_token = Path.home() / ".cache" / "huggingface" / "token"
    if "HF_TOKEN" not in os.environ and "HF_TOKEN_PATH" not in os.environ and user_token.is_file():
        os.environ["HF_TOKEN_PATH"] = str(user_token)
    _prefer_ipv4()
    if "huggingface_hub" in sys.modules:  # imported earlier in offline mode (the app window)
        import huggingface_hub.constants as hc  # noqa: PLC0415

        hc.HF_HUB_OFFLINE = False
    paths.ensure_dirs()


def _is_access_error(exc: BaseException | None) -> bool:
    """A gated repo refused us (no login, or terms not accepted): retrying will not help."""
    if exc is None:
        return False
    text = f"{type(exc).__name__} {exc}"
    return any(k in text for k in ("GatedRepo", "401", "403", "Unauthorized"))


def _prefer_ipv4() -> None:
    """Try IPv4 addresses first. On the target laptop, IPv6 connections to
    huggingface.co were reset 6 times in 8 while IPv4 passed 8 in 8. IPv6 is kept
    as a fallback, so a network that has only IPv6 still works."""
    import socket  # noqa: PLC0415

    if getattr(socket.getaddrinfo, "_vani_ipv4_first", False):
        return
    original = socket.getaddrinfo

    def getaddrinfo(*args, **kwargs):
        return sorted(original(*args, **kwargs), key=lambda r: r[0] != socket.AF_INET)

    getaddrinfo._vani_ipv4_first = True
    socket.getaddrinfo = getaddrinfo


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
    parser.add_argument("models", nargs="*",
                        help="engine ids or a group (phase1, phase2); default: phase1")
    parser.add_argument("--list", action="store_true", help="show which models are downloaded")
    args = parser.parse_args(argv)

    prepare_network_env()

    chosen: list[ModelDownload] = []
    for name in args.models or ["phase1"]:
        chosen += GROUPS[name] if name in GROUPS else [by_id(name)]
    if args.list:
        for m in ALL_MODELS:
            state = "downloaded" if is_downloaded(m) else "not downloaded"
            size = f"~{m.size_gb:.1f} GB" if m.size_gb >= 0.1 else f"~{m.size_gb * 1000:.0f} MB"
            print(f"{m.engine_id:<18} {m.repo_id:<28} {size:>9}  {m.license:<16} {state}")
        print(f"Folder: {hub_cache()}")
        return 0

    for m in chosen:
        if is_downloaded(m):
            print(f"[skip] {m.engine_id}: already in {hub_cache()}")
            continue
        print(f"[get ] {m.engine_id}: {m.repo_id} (~{m.size_gb:.2g} GB, licence {m.license})")
        try:
            print(f"       -> {download(m)}")
        except RuntimeError as exc:
            if m.gated and _is_access_error(exc.__cause__):
                print(f"       {m.repo_id} needs a Hugging Face login and its terms accepted:\n"
                      f"       open https://huggingface.co/{m.repo_id}, click Agree, then run "
                      "`hf auth login` and try again.")
                return 1
            raise

    if mark_offline_if_complete():
        print('All models present: set "offline": true in config.json (no more network use).')
    print("Done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
