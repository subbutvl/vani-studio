"""Module 1.7: how much disk the models and temp files use, and safe clean-up.

Works on the central models folder only (models/hf/hub for Hugging Face,
models/custom for your own models). Needs no Hugging Face library.

CLI:  python -m vani.audio.storage --report
"""

from __future__ import annotations

import argparse
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from vani.core import paths


@dataclass
class CacheEntry:
    repo_id: str      # "cvssp/audioldm2", or "custom/<folder>"
    kind: str         # "hf" | "custom"
    path: Path
    size_bytes: int


def dir_size(path: Path) -> int:
    """Bytes used under path. Hugging Face snapshots are links to blobs, so links are skipped."""
    total = 0
    if not path.exists():
        return 0
    for p in path.rglob("*"):
        try:
            if p.is_file() and not p.is_symlink():
                total += p.stat().st_size
        except OSError:
            pass
    return total


def hf_hub_dir() -> Path:
    return paths.hf_home() / "hub"


def scan_models() -> list[CacheEntry]:
    entries: list[CacheEntry] = []
    hub = hf_hub_dir()
    if hub.is_dir():
        for d in sorted(hub.glob("models--*")):
            repo_id = d.name[len("models--"):].replace("--", "/")
            entries.append(CacheEntry(repo_id, "hf", d, dir_size(d)))
    custom = paths.custom_models_dir()
    if custom.is_dir():
        for d in sorted(p for p in custom.iterdir() if p.is_dir()):
            entries.append(CacheEntry(f"custom/{d.name}", "custom", d, dir_size(d)))
    return sorted(entries, key=lambda e: e.size_bytes, reverse=True)


def delete_model(repo_id: str) -> int:
    """Delete one downloaded model. Returns bytes freed (0 if it was not there)."""
    if repo_id.startswith("custom/"):
        target = paths.custom_models_dir() / repo_id.split("/", 1)[1]
        root = paths.custom_models_dir()
    else:
        target = hf_hub_dir() / ("models--" + repo_id.replace("/", "--"))
        root = hf_hub_dir()
    target = target.resolve()
    if root.resolve() not in target.parents:  # never delete outside the models folder
        raise ValueError(f"Refusing to delete {target}: not inside {root}.")
    if not target.exists():
        return 0
    freed = dir_size(target)
    shutil.rmtree(target)
    return freed


def temp_usage() -> int:
    return dir_size(paths.runtime_dir("temp"))


def _default_verify(path: Path) -> bool:
    from vani.audio.ffmpeg_tools import probe_duration  # noqa: PLC0415

    try:
        return probe_duration(path) > 0
    except Exception:  # noqa: BLE001
        return False


def purge_job_temp(job_id: str, verified_output: Path,
                   verify: Callable[[Path], bool] = _default_verify) -> int:
    """Delete temp/<job_id>/ only once the job's output exists, is not empty and plays.
    Returns bytes freed; raises if the output does not pass."""
    out = Path(verified_output)
    if not out.is_file() or out.stat().st_size == 0 or not verify(out):
        raise RuntimeError(f"Keeping temp files: the output {out} is missing or unreadable.")
    work = paths.runtime_dir("temp") / job_id
    if not work.is_dir():
        return 0
    freed = dir_size(work)
    shutil.rmtree(work)
    return freed


def disk_free(path: Path | None = None) -> int:
    path = Path(path or paths.app_root())
    while not path.exists():
        path = path.parent
    return shutil.disk_usage(path).free


def human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024
    return f"{n:.1f} TB"


def adopt_default_cache() -> list[str]:
    """Move models from the default Hugging Face cache (~/.cache/huggingface/hub)
    into models/hf/hub, so they are not downloaded twice. Models already present
    in models/hf are left where they are. Returns the moved repo ids."""
    src_hub = paths.default_hf_cache() / "hub"
    dst_hub = hf_hub_dir()
    if not src_hub.is_dir() or src_hub.resolve() == dst_hub.resolve():
        return []
    dst_hub.mkdir(parents=True, exist_ok=True)
    moved = []
    for d in sorted(src_hub.glob("models--*")):
        target = dst_hub / d.name
        if target.exists():
            continue
        shutil.move(str(d), str(target))
        moved.append(d.name[len("models--"):].replace("--", "/"))
    return moved


def report() -> str:
    lines = [f"Models folder: {paths.models_dir()}"]
    entries = scan_models()
    for e in entries:
        lines.append(f"  {e.repo_id:<40} {human(e.size_bytes):>10}")
    if not entries:
        lines.append("  (no models downloaded yet)")
    lines.append(f"Models total:  {human(sum(e.size_bytes for e in entries))}")
    lines.append(f"Temp files:    {human(temp_usage())}  ({paths.runtime_dir('temp')})")
    lines.append(f"Free disk:     {human(disk_free())}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m vani.audio.storage")
    parser.add_argument("--report", action="store_true", help="print model and temp sizes")
    parser.add_argument("--delete", metavar="REPO_ID", help="delete one model, e.g. cvssp/audioldm2")
    parser.add_argument("--adopt-default-cache", action="store_true",
                        help=r"move models from %%USERPROFILE%%\.cache\huggingface into models\hf")
    args = parser.parse_args(argv)
    if args.adopt_default_cache:
        moved = adopt_default_cache()
        print("Moved: " + ", ".join(moved) if moved else "Nothing to move.")
    if args.delete:
        print(f"Freed {human(delete_model(args.delete))}")
    print(report())
    return 0


if __name__ == "__main__":
    sys.exit(main())
