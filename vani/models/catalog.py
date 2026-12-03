"""Module 3.1: every engine in one list, with what is on disk, and the actions on it.

No torch and no network: it reads the registry, engine metadata (classes import
cheaply; models load only in a worker), folder sizes and the download record.

    python -m vani.models.catalog            # the list, as the Models page shows it
"""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from vani.core import paths

KIND_NAMES = {"soundscape": "Sounds and music", "tts": "Voice"}

# The downloads each built-in engine needs (download_models ids). The small helper
# parts belong to one engine each, so deleting the engine deletes them too.
ENGINE_DOWNLOADS: dict[str, tuple[str, ...]] = {
    "audioldm2-base": ("audioldm2-base",),
    "audioldm2-music": ("audioldm2-music",),
    "musicgen-small": ("musicgen-small",),
    "indic-parler-tts": ("indic-parler-tts", "flan-t5-tokenizer"),
    "indicf5": ("indicf5", "vocos-24khz"),
}

# Peak GPU memory measured on the RTX 4050 (docs/MODELS.md); the engines' own
# estimates are a little higher on purpose, for the load check.
MEASURED_VRAM_GB = {"audioldm2-base": 2.8, "audioldm2-music": 2.8, "musicgen-small": 1.9,
                    "indic-parler-tts": 2.1, "indicf5": 1.4}

READY, NOT_DOWNLOADED, PARTLY, NEEDS_SIGN_IN, BROKEN, YOURS_MISSING, TURNED_OFF = (
    "Ready", "Not downloaded", "Partly downloaded", "Needs sign-in", "Broken", "Folder missing", "Turned off")


@dataclass
class ModelRow:
    engine_id: str
    name: str
    kind: str                     # "soundscape" | "tts" | other domain
    status: str                   # one of the constants above
    size_bytes: int               # on disk now
    download_gb: float            # expected download size (built-ins), 0 if unknown
    est_vram_gb: float | None
    licence: str
    builtin: bool
    source: str                   # Hugging Face repo id(s) or the local folder
    folders: list[Path] = field(default_factory=list)
    gated: bool = False
    problem: str = ""
    enabled: bool = True
    languages: tuple[str, ...] = ()

    @property
    def kind_name(self) -> str:
        return KIND_NAMES.get(self.kind, self.kind)

    @property
    def ready(self) -> bool:
        return self.status == READY


def repo_folder(repo_id: str) -> Path:
    return paths.hf_home() / "hub" / ("models--" + repo_id.replace("/", "--"))


def hf_token_path() -> Path:
    """Where `hf auth login` keeps the sign-in: the user profile, never the project."""
    return Path.home() / ".cache" / "huggingface" / "token"


def hf_signed_in() -> bool:
    """True if a Hugging Face sign-in is saved. The token itself is never read."""
    return bool(os.environ.get("HF_TOKEN")) or hf_token_path().is_file()


def _row_for(spec, downloads) -> ModelRow:
    from vani.audio.storage import dir_size  # noqa: PLC0415
    from vani.engines import registry  # noqa: PLC0415
    from vani.tools import download_models as dm  # noqa: PLC0415

    builtin = spec.id in {s.id for s in registry.BUILTIN_SPECS}
    problem = ""
    licence, est = "", None
    try:
        meta = registry.create_engine(spec.id).get_metadata()
        licence, est = meta.license, meta.est_vram_gb
    except Exception as exc:  # noqa: BLE001 - a bad registry entry is shown, not hidden
        problem = str(exc)
    est = MEASURED_VRAM_GB.get(spec.id, est)

    if builtin and spec.id in ENGINE_DOWNLOADS:
        models = [dm.by_id(i) for i in ENGINE_DOWNLOADS[spec.id]]
        folders = [repo_folder(m.repo_id) for m in models]
        have = [dm.is_downloaded(m) for m in models]
        size = sum(dir_size(f) for f in folders)
        gated = any(m.gated for m in models)
        if problem:
            status = BROKEN
        elif all(have):
            status = READY
        elif gated and not hf_signed_in():
            status = NEEDS_SIGN_IN
        elif any(have) or size > 0:
            status = PARTLY
        else:
            status = NOT_DOWNLOADED
        licence = licence or models[0].license
        return ModelRow(spec.id, spec.display_name or spec.id, spec.domain, status, size,
                        sum(m.size_gb for m in models), est, licence, True,
                        ", ".join(m.repo_id for m in models), folders, gated, problem)

    # Your own model: a folder under models/custom, or a downloaded Hugging Face repo.
    if spec.local_path:
        folder = Path(spec.local_path)
        folder = folder if folder.is_absolute() else paths.models_dir() / folder
        source = str(folder)
    elif spec.source:
        folder = repo_folder(spec.source)
        source = spec.source
    else:
        folder, source = None, ""
    folders = [folder] if folder is not None else []
    exists = folder is not None and folder.is_dir()
    status = BROKEN if problem else (READY if exists else YOURS_MISSING)
    if status == YOURS_MISSING:
        problem = f"Not found: {folder}" if folder is not None else "The entry names no folder or repo."
    if status == READY and not spec.enabled:
        status = TURNED_OFF
    return ModelRow(spec.id, spec.display_name or spec.id, spec.domain, status,
                    dir_size(folder) if exists else 0, 0.0, est, licence, False, source, folders,
                    False, problem, spec.enabled, tuple(spec.languages))


def catalog() -> list[ModelRow]:
    """Built-in engines first (in their usual order), then your own."""
    from vani.engines import registry  # noqa: PLC0415

    rows = [_row_for(s, ENGINE_DOWNLOADS.get(s.id, ())) for s in registry.list_specs(include_disabled=True)]
    return sorted(rows, key=lambda r: (not r.builtin, r.kind != "soundscape"))


def row(engine_id: str) -> ModelRow:
    for r in catalog():
        if r.engine_id == engine_id:
            return r
    raise KeyError(engine_id)


def downloads_for(engine_id: str):
    from vani.tools import download_models as dm  # noqa: PLC0415

    return [dm.by_id(i) for i in ENGINE_DOWNLOADS.get(engine_id, ())]


def download(engine_id: str, progress, cancel, log=print) -> None:
    """Download what one built-in engine needs (skips parts already there).
    progress(percent, label); the network is used only inside this call."""
    import contextlib  # noqa: PLC0415

    from vani.core import config  # noqa: PLC0415
    from vani.tools import download_models as dm  # noqa: PLC0415

    todo = [m for m in downloads_for(engine_id) if not dm.is_downloaded(m)]
    if not todo:
        progress(100, "Already downloaded")
        return
    dm.prepare_network_env()
    try:
        total = len(todo)
        for i, m in enumerate(todo):
            label = f"Downloading {m.engine_id} (~{m.size_gb:.2g} GB)"
            progress(int(i / total * 100), label)
            log(f"Downloading {m.repo_id}")
            files = {"n": 0}

            def out(line: str, i=i, label=label, files=files) -> None:
                log(line.strip())
                # "[3/12] name": the file count gives the percent within this model
                if line.strip().startswith("[") and "/" in line.split("]")[0]:
                    k, n = line.strip()[1:].split("]")[0].split("/")
                    progress(int((i + int(k) / max(1, int(n))) / total * 100), label)

            with contextlib.redirect_stdout(_Lines(log)), contextlib.redirect_stderr(_Lines(log)):
                dm.download(m, cancel=cancel, out=out)
        dm.mark_offline_if_complete()
        progress(100, "Downloaded")
    finally:
        config.apply_cache_env()  # back to the saved offline setting


class _Lines:
    """A file-like that hands each printed line to a log function."""

    def __init__(self, emit) -> None:
        if emit is print:  # print() would write back into this redirect
            def emit(s: str) -> None:
                sys.__stdout__.write(s + "\n")
        self.emit, self.buf = emit, ""

    def write(self, s: str) -> int:
        self.buf += s
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            if line.strip():
                self.emit(line.rstrip())
        return len(s)

    def flush(self) -> None:
        pass


def delete(engine_id: str, loaded_engine_id: str | None = None) -> int:
    """Delete a built-in engine's downloads (or your own model's folder under models/).
    Returns bytes freed. Refuses the engine that is loaded right now."""
    from vani.audio import storage  # noqa: PLC0415
    from vani.tools import download_models as dm  # noqa: PLC0415

    if engine_id == loaded_engine_id:
        raise RuntimeError("This model is loaded. Wait for its job to finish, or use another engine first.")
    r = row(engine_id)
    freed = 0
    if r.builtin:
        for m in downloads_for(engine_id):
            dm._mark_complete(m.repo_id, done=False)
            freed += storage.delete_model(m.repo_id)
        return freed
    for folder in r.folders:
        root = paths.models_dir().resolve()
        target = folder.resolve()
        if root not in target.parents:
            raise ValueError(f"{target} is outside the models folder, so the app will not delete it. "
                             "Delete it yourself in Explorer if you want it gone.")
        if target.is_dir():
            import shutil  # noqa: PLC0415

            freed += storage.dir_size(target)
            shutil.rmtree(target)
    if r.source and "/" in r.source and not Path(r.source).is_absolute():
        dm._mark_complete(r.source, done=False)  # a repo you added: download it again to use it
    return freed


def duplicate_cache() -> list[str]:
    """Models in the default Hugging Face cache (user profile) that are not in models/hf."""
    src = paths.default_hf_cache() / "hub"
    if not src.is_dir() or src.resolve() == (paths.hf_home() / "hub").resolve():
        return []
    return [d.name[len("models--"):].replace("--", "/") for d in sorted(src.glob("models--*"))
            if not (paths.hf_home() / "hub" / d.name).exists()]


def login_command() -> list[str]:
    """The official Hugging Face sign-in, run by this app's own Python (or the exe)."""
    if paths.is_frozen():
        return [str(Path(sys.executable).with_name("VaniStudioCLI.exe")), "--hf-login"]
    return [sys.executable, "-m", "vani.app", "--hf-login"]


def open_hf_login() -> subprocess.Popen:
    """Open the sign-in in its own console window. The app never sees the token:
    you type it into Hugging Face's own prompt, which saves it in your profile."""
    flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
    return subprocess.Popen(login_command(), creationflags=flags)  # noqa: S603


def hf_login_main() -> int:
    """--hf-login: Hugging Face's own login prompt, saving to the user profile."""
    os.environ["HF_TOKEN_PATH"] = str(hf_token_path())
    from vani.tools import download_models as dm  # noqa: PLC0415

    dm.prepare_network_env()
    os.environ["HF_TOKEN_PATH"] = str(hf_token_path())
    print("Sign in to Hugging Face for the voice models (Indic Parler-TTS, IndicF5).\n"
          "1. Open https://huggingface.co/settings/tokens and make a token of type Read.\n"
          "2. On each model page, accept its terms:\n"
          "     https://huggingface.co/ai4bharat/indic-parler-tts\n"
          "     https://huggingface.co/ai4bharat/IndicF5\n"
          "3. Paste the token below (nothing shows while you paste) and press Enter.\n")
    try:
        from huggingface_hub import login  # noqa: PLC0415

        login(add_to_git_credential=False)
    except Exception as exc:  # noqa: BLE001
        print(f"\nSign-in failed: {exc}")
        input("Press Enter to close this window.")
        return 1
    print(f"\nSigned in. The sign-in is saved in {hf_token_path().parent}, outside the app folder.")
    input("Press Enter to close this window, then press Download in Vani Studio.")
    return 0


def model_page(engine_id: str) -> str:
    """The Hugging Face page where a gated model's terms are accepted."""
    ms = downloads_for(engine_id)
    return f"https://huggingface.co/{ms[0].repo_id}" if ms else ""


def main(argv: list[str] | None = None) -> int:
    from vani.audio.storage import human  # noqa: PLC0415

    for r in catalog():
        vram = f"{r.est_vram_gb:.1f} GB" if r.est_vram_gb else "?"
        size = human(r.size_bytes) if r.size_bytes else (f"~{r.download_gb:.1f} GB" if r.download_gb else "")
        print(f"{r.name:<26} {r.kind_name:<17} {r.status:<18} {size:>10}  GPU {vram:<7} {r.licence}"
              + (f"  ({r.problem})" if r.problem else ""))
    print(f"Hugging Face sign-in: {'saved' if hf_signed_in() else 'none'}")
    dup = duplicate_cache()
    if dup:
        print(f"Also in the default cache (not used): {', '.join(dup)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
