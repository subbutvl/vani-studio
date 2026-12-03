"""Module 3.2: bring your own model. Detect it, check it, and write the registry.

Only fine-tunes and variants of model types the app already runs are accepted,
and only in ways that cannot run code from the model:
  - weights must be .safetensors (pickled .bin/.pt/.ckpt files can run code);
  - nothing that needs trust_remote_code (a config with "auto_map");
  - not above the GPU memory limit in Settings.

    python -m vani.models.byom D:\\models\\my-musicgen         # what the app makes of it
    python -m vani.models.byom facebook/musicgen-stereo-small --add "MusicGen Stereo"
"""

from __future__ import annotations

import json
import re
import shutil
import struct
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from vani.core import paths

# kind -> (engine class, domain, name)
KINDS = {
    "audioldm2": ("vani.engines.audioldm2_engine:AudioLDM2Engine", "soundscape", "AudioLDM 2"),
    "musicgen": ("vani.engines.musicgen_engine:MusicGenEngine", "soundscape", "MusicGen"),
    "parler": ("vani.engines.parler_engine:ParlerTtsEngine", "tts", "Parler-TTS"),
}
PICKLED = (".bin", ".pt", ".pth", ".ckpt", ".pkl")
NO_WEIGHTS = {"tokenizer", "tokenizer_2", "scheduler", "feature_extractor"}  # diffusers parts without weights
BYTES_PER = {"F64": 8, "F32": 4, "F16": 2, "BF16": 2, "I64": 8, "I32": 4, "I16": 2, "I8": 1, "U8": 1, "BOOL": 1,
             "F8_E4M3": 1, "F8_E5M2": 1}
OVERHEAD_GB = 0.6   # activations and CUDA context on top of half-precision weights
REPO_RE = re.compile(r"^[A-Za-z0-9][\w.-]*/[\w.-]+$")


@dataclass
class Detected:
    source: str                          # what you gave: a folder or a repo id
    folder: Path | None = None           # where the files are (a repo's snapshot after download)
    repo: str | None = None
    kind: str | None = None              # a KINDS key, or None
    licence: str = ""
    weights_bytes: int = 0               # the .safetensors files the loader reads
    params: int = 0
    est_vram_gb: float | None = None
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.kind is not None and not self.problems

    @property
    def kind_name(self) -> str:
        return KINDS[self.kind][2] if self.kind in KINDS else "Unknown"

    @property
    def domain(self) -> str:
        return KINDS[self.kind][1] if self.kind in KINDS else ""

    @property
    def class_path(self) -> str:
        return KINDS[self.kind][0] if self.kind in KINDS else ""


# ---------- looking at the files ----------

def _json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def safetensors_params(path: Path) -> tuple[int, int]:
    """(parameters, bytes) from a .safetensors header, without loading the weights."""
    with open(path, "rb") as f:
        n = struct.unpack("<Q", f.read(8))[0]
        if n > 100_000_000:
            raise ValueError(f"{path.name} is not a valid .safetensors file.")
        header = json.loads(f.read(n))
    params = nbytes = 0
    for name, t in header.items():
        if name == "__metadata__":
            continue
        count = 1
        for d in t.get("shape", []):
            count *= int(d)
        params += count
        nbytes += count * BYTES_PER.get(t.get("dtype", "F32"), 4)
    return params, nbytes


def _weights(folder: Path, stem: str) -> tuple[list[Path], list[Path]]:
    """The .safetensors files a loader reads for <stem> in folder (shards via the index),
    and any pickled weights lying beside them."""
    index = folder / f"{stem}.safetensors.index.json"
    if index.is_file():
        files = sorted({folder / f for f in _json(index).get("weight_map", {}).values()})
    elif (folder / f"{stem}.safetensors").is_file():
        files = [folder / f"{stem}.safetensors"]
    else:
        files = []
    pickled = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in PICKLED] if folder.is_dir() else []
    return files, pickled


def _readme_licence(folder: Path) -> str:
    readme = folder / "README.md"
    if not readme.is_file():
        return ""
    text = readme.read_text(encoding="utf-8", errors="replace")
    m = re.match(r"^---\s*\n(.*?)\n---", text, re.S)
    if m:
        lic = re.search(r"^license:\s*(\S+)", m.group(1), re.M)
        if lic:
            return lic.group(1).strip("'\"")
    return ""


def _uses_remote_code(cfg: dict) -> bool:
    return "auto_map" in cfg or any(isinstance(v, dict) and "auto_map" in v for v in cfg.values())


def inspect(folder: Path, source: str | None = None, repo: str | None = None) -> Detected:
    """What kind of model the folder holds, and whether the app may run it."""
    folder = Path(folder)
    d = Detected(source or str(folder), folder, repo)
    if not folder.is_dir():
        d.problems.append(f"Folder not found: {folder}")
        return d
    weights: list[Path] = []
    index = _json(folder / "model_index.json")
    cfg = _json(folder / "config.json")
    if index:
        cls = index.get("_class_name", "")
        if cls != "AudioLDM2Pipeline":
            d.problems.append(f"This is a {cls or 'diffusers'} pipeline. Only AudioLDM 2 pipelines "
                              "(AudioLDM2Pipeline) are supported.")
            return d
        d.kind = "audioldm2"
        for part, spec in index.items():
            sub = folder / part
            if part.startswith("_") or part in NO_WEIGHTS or not isinstance(spec, list) or not sub.is_dir():
                continue
            if _uses_remote_code(_json(sub / "config.json")):
                d.problems.append(f"{part} needs code from the model itself (trust_remote_code), which the app "
                                  "never runs.")
            stem = "diffusion_pytorch_model" if any(sub.glob("diffusion_pytorch_model*")) else "model"
            files, pickled = _weights(sub, stem)
            if not files:
                what = "only pickled weights (.bin), which can run code" if pickled else "no weights"
                d.problems.append(f"{part} has {what}. Only .safetensors weights are loaded.")
            weights += files
    elif cfg:
        mt = cfg.get("model_type", "")
        if _uses_remote_code(cfg):
            d.problems.append("This model needs code from the model itself (trust_remote_code), which the app "
                              "never runs. (IndicF5 variants are like this, so only the built-in IndicF5 runs.)")
            return d
        if mt == "musicgen":
            d.kind = "musicgen"
        elif mt == "parler_tts":
            d.kind = "parler"
        else:
            names = {"musicgen_melody": "MusicGen Melody (it needs a melody input the app has no place for)"}
            d.problems.append(f"Model type {names.get(mt, repr(mt) if mt else 'unknown')} is not supported. "
                              "Supported: AudioLDM 2, MusicGen and Parler-TTS variants.")
            return d
        weights, pickled = _weights(folder, "model")
        if not weights:
            what = "only pickled weights (.bin/.pt), which can run code" if pickled else "no weights"
            d.problems.append(f"The folder has {what}. Only .safetensors weights are loaded. "
                              "See docs/MODELS.md, \"Converting a model you trust\".")
        if d.kind == "musicgen" and not ((folder / "preprocessor_config.json").is_file()
                                         and any((folder / f).is_file() for f in ("tokenizer.json", "spiece.model"))):
            d.problems.append("The text tokenizer or preprocessor files are missing (preprocessor_config.json, "
                              "tokenizer.json or spiece.model).")
        if d.kind == "parler" and not any((folder / f).is_file() for f in ("tokenizer.json", "spiece.model")):
            d.problems.append("The tokenizer files are missing (tokenizer.json or spiece.model).")
    else:
        d.problems.append("No model_index.json or config.json here. Pick the model's own folder (the one with "
                          "config.json in it).")
        return d

    for w in weights:
        try:
            p, b = safetensors_params(w)
        except (OSError, ValueError, struct.error) as exc:
            d.problems.append(f"{w.name} cannot be read: {exc}")
            continue
        d.params += p
        d.weights_bytes += w.stat().st_size
    if d.params:
        d.est_vram_gb = round(d.params * 2 / 2**30 * 1.25 + OVERHEAD_GB, 1)
        from vani.core import config  # noqa: PLC0415

        limit = config.load_config().vram_limit_gb
        if d.est_vram_gb > limit:
            d.problems.append(f"It needs about {d.est_vram_gb:.1f} GB of GPU memory, above the {limit:.1f} GB "
                              "limit in Settings.")
    d.licence = _readme_licence(folder)
    if not d.licence:
        d.warnings.append("No licence found in the model card (README.md). Check it before you share "
                          "anything made with it.")
    elif "nc" in d.licence.lower().split("-"):
        d.warnings.append(f"Licence {d.licence}: non-commercial use only.")
    return d


def detect(path_or_repo: str, progress=None, cancel=None, log=print) -> Detected:
    """A folder on this PC, or a Hugging Face repo id (downloaded into models/hf first)."""
    p = Path(path_or_repo.strip().strip('"'))
    if p.is_dir():
        return inspect(p)
    if REPO_RE.match(path_or_repo.strip()):
        folder = download_repo(path_or_repo.strip(), progress, cancel, log)
        return inspect(folder, path_or_repo.strip(), path_or_repo.strip())
    d = Detected(path_or_repo)
    d.problems.append("Not a folder on this PC, and not a Hugging Face repo id (owner/name).")
    return d


def download_repo(repo: str, progress=None, cancel=None, log=print) -> Path:
    """Fetch a repo's .safetensors weights and small files into models/hf (resumable).
    Pickled weights are skipped, and so is a full-precision copy when a smaller one is there."""
    from fnmatch import fnmatch  # noqa: PLC0415

    from vani.core import config  # noqa: PLC0415
    from vani.models.catalog import _Lines  # noqa: PLC0415
    from vani.tools import download_models as dm  # noqa: PLC0415

    if log is print:  # print() would write back into the redirect below
        def log(s: str) -> None:
            sys.__stdout__.write(s + "\n")
            sys.__stdout__.flush()
    dm.prepare_network_env()
    try:
        from huggingface_hub import HfApi  # noqa: PLC0415

        info = dm._retry(f"{repo} file list", lambda: HfApi().model_info(repo))
        names = [s.rfilename for s in info.siblings]
        ignore = list(dm.ModelDownload("x", repo, 0, "").ignore) + ["*.pt", "*.pth", "*.pkl", "*.onnx_data",
                                                                    "*.gguf", "*.tflite"]
        for n in names:  # model.fp32.safetensors beside model.safetensors: keep the smaller one only
            if ".fp32." in n and n.replace(".fp32", "") in names:
                ignore.append(n)
        model = dm.ModelDownload(f"byom:{repo}", repo, 0.0, "", ignore=tuple(ignore))
        todo = [n for n in names if not any(fnmatch(n, pat) for pat in model.ignore)]

        def out(line: str) -> None:
            log(line.strip())
            s = line.strip()
            if progress is not None and s.startswith("[") and "/" in s.split("]")[0]:
                k, n = s[1:].split("]")[0].split("/")
                progress(int(int(k) / max(1, int(n)) * 95), f"Downloading {repo} ({k} of {n} files)")

        log(f"Downloading {repo}: {len(todo)} files")
        import contextlib  # noqa: PLC0415

        with contextlib.redirect_stdout(_Lines(log)), contextlib.redirect_stderr(_Lines(log)):
            folder = dm.download(model, cancel=cancel, out=out)
    finally:
        config.apply_cache_env()
    return Path(folder)


# ---------- the registry ----------

def _load() -> dict:
    p = paths.registry_path()
    data = _json(p) if p.is_file() else {}
    data.setdefault("engines", [])
    return data


def _save(data: dict) -> None:
    p = paths.registry_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.is_file():
        shutil.copy2(p, p.with_name(p.name + ".bak"))
    tmp = p.with_name(p.name + ".partial")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(p)


def new_id(name: str) -> str:
    from vani.engines import registry  # noqa: PLC0415

    s = "".join(c if unicodedata.category(c)[0] in "LN" else "-" for c in name.strip().lower())
    base = "my-" + (re.sub(r"-+", "-", s).strip("-") or "model")[:40]
    taken = {sp.id for sp in registry.list_specs(include_disabled=True)}
    i, out = 2, base
    while out in taken:
        out, i = f"{base}-{i}", i + 1
    return out


def add(d: Detected, name: str, languages: tuple[str, ...] = ()):
    """Write a checked model to models_registry.json. Returns its EngineSpec."""
    from vani.engines import registry  # noqa: PLC0415
    from vani.text import indic  # noqa: PLC0415

    if not d.ok:
        raise ValueError(" ".join(d.problems) or "The model was not recognised.")
    if not name.strip():
        raise ValueError("Give the model a name.")
    langs = tuple(x for x in languages if x in indic.LANGS)
    if d.domain == "tts" and not langs:
        raise ValueError("Pick the languages this voice model speaks (Sanskrit, Tamil or Hindi).")
    entry = {"id": new_id(name), "class": d.class_path, "domain": d.domain, "display_name": name.strip(),
             "license": d.licence or None, "est_vram_gb": d.est_vram_gb, "enabled": True}
    if d.repo:
        entry["source"] = d.repo
    else:
        folder = d.folder.resolve()
        root = paths.models_dir().resolve()
        entry["local_path"] = str(folder.relative_to(root)) if root in folder.parents else str(folder)
    if langs:
        entry["languages"] = list(langs)
    data = _load()
    data["engines"].append(entry)
    _save(data)
    return registry.spec_from_entry(entry)


def _change(engine_id: str, fn) -> None:
    data = _load()
    for e in data["engines"]:
        if e.get("id") == engine_id:
            fn(e)
            _save(data)
            return
    raise KeyError(f"{engine_id!r} is not one of your models.")


def edit(engine_id: str, display_name: str | None = None, languages: tuple[str, ...] | None = None) -> None:
    def fn(e):
        if display_name is not None:
            if not display_name.strip():
                raise ValueError("Give the model a name.")
            e["display_name"] = display_name.strip()
        if languages is not None:
            if e.get("domain") == "tts" and not languages:
                raise ValueError("A voice model needs at least one language.")
            e["languages"] = list(languages)
    _change(engine_id, fn)


def set_enabled(engine_id: str, enabled: bool) -> None:
    _change(engine_id, lambda e: e.__setitem__("enabled", bool(enabled)))


def remove(engine_id: str) -> None:
    """Take the entry out of the registry. The model's files stay (Delete removes those)."""
    data = _load()
    left = [e for e in data["engines"] if e.get("id") != engine_id]
    if len(left) == len(data["engines"]):
        raise KeyError(f"{engine_id!r} is not one of your models.")
    data["engines"] = left
    _save(data)


def main(argv: list[str] | None = None) -> int:
    import argparse  # noqa: PLC0415

    ap = argparse.ArgumentParser(prog="python -m vani.models.byom", description="Check a model, or add it.")
    ap.add_argument("source", help="a model folder, or a Hugging Face repo id (owner/name)")
    ap.add_argument("--add", metavar="NAME", help="add it under this name")
    ap.add_argument("--lang", nargs="*", default=[], help="voice models: sa ta hi")
    a = ap.parse_args(argv)
    paths.ensure_dirs()
    d = detect(a.source)
    print(f"Type: {d.kind_name}   Weights: {d.weights_bytes / 2**30:.2f} GB ({d.params / 1e6:.0f} M parameters)   "
          f"GPU: ~{d.est_vram_gb or 0:.1f} GB   Licence: {d.licence or '?'}")
    for line in d.problems:
        print(" x", line)
    for line in d.warnings:
        print(" !", line)
    if not d.ok:
        return 1
    if a.add:
        spec = add(d, a.add, tuple(a.lang))
        print(f"Added as {spec.id}. It is on the Models page; press Test there.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
