"""Module 3.2: bring your own model: detect, safety checks, registry (no GPU, no network)."""

import json
import struct
from pathlib import Path

import pytest

from vani.core import paths
from vani.engines import registry
from vani.models import byom, catalog


@pytest.fixture
def app(fake_exe):
    paths.ensure_dirs()
    return fake_exe


def safetensors(path: Path, shapes: dict, dtype: str = "F16") -> Path:
    """A .safetensors file with a real header (the data is zeros, and may be left short)."""
    header, offset = {}, 0
    for name, shape in shapes.items():
        n = 2
        for d in shape:
            n *= d
        header[name] = {"dtype": dtype, "shape": list(shape), "data_offsets": [offset, offset + n]}
        offset += n
    raw = json.dumps(header).encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.write(struct.pack("<Q", len(raw)) + raw + b"\0" * min(offset, 4096))
    return path


def musicgen_folder(root: Path, licence: str = "cc-by-nc-4.0", params: int = 1000) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "config.json").write_text(json.dumps({"model_type": "musicgen"}), encoding="utf-8")
    (root / "preprocessor_config.json").write_text("{}", encoding="utf-8")
    (root / "tokenizer.json").write_text("{}", encoding="utf-8")
    (root / "README.md").write_text(f"---\nlicense: {licence}\n---\n# A model\n", encoding="utf-8")
    safetensors(root / "model.safetensors", {"w": (params,)})
    return root


def test_detects_a_musicgen_variant(app, tmp_path):
    d = byom.detect(str(musicgen_folder(tmp_path / "mg", params=600_000_000)))
    assert d.ok and d.kind == "musicgen" and d.domain == "soundscape"
    assert d.class_path == "vani.engines.musicgen_engine:MusicGenEngine"
    assert d.params == 600_000_000 and d.est_vram_gb == pytest.approx(2.0, abs=0.1)
    assert d.licence == "cc-by-nc-4.0" and "non-commercial" in d.warnings[0]


def test_refuses_what_it_cannot_run_safely(app, tmp_path):
    pickled = musicgen_folder(tmp_path / "bin")
    (pickled / "model.safetensors").unlink()
    (pickled / "pytorch_model.bin").write_bytes(b"x")
    d = byom.detect(str(pickled))
    assert not d.ok and "pickled" in d.problems[0]

    remote = musicgen_folder(tmp_path / "remote")
    (remote / "config.json").write_text(json.dumps({"model_type": "musicgen", "auto_map": {"AutoModel": "x.Y"}}),
                                        encoding="utf-8")
    assert "trust_remote_code" in byom.detect(str(remote)).problems[0]

    other = musicgen_folder(tmp_path / "bert")
    (other / "config.json").write_text(json.dumps({"model_type": "bert"}), encoding="utf-8")
    assert "not supported" in byom.detect(str(other)).problems[0]

    melody = musicgen_folder(tmp_path / "melody")
    (melody / "config.json").write_text(json.dumps({"model_type": "musicgen_melody"}), encoding="utf-8")
    assert "Melody" in byom.detect(str(melody)).problems[0]

    huge = byom.detect(str(musicgen_folder(tmp_path / "huge", params=3_000_000_000)))
    assert any("above the 5.5 GB limit" in p for p in huge.problems)

    empty = tmp_path / "empty"
    empty.mkdir()
    assert "config.json" in byom.detect(str(empty)).problems[0]
    assert "Not a folder" in byom.detect("no such thing here").problems[0]


def test_audioldm2_pipeline_needs_safetensors_in_every_part(app, tmp_path):
    root = tmp_path / "ldm"
    root.mkdir()
    (root / "model_index.json").write_text(json.dumps({
        "_class_name": "AudioLDM2Pipeline", "unet": ["diffusers", "AudioLDM2UNet2DConditionModel"],
        "vae": ["diffusers", "AutoencoderKL"], "tokenizer": ["transformers", "RobertaTokenizer"]}), encoding="utf-8")
    for part in ("unet", "vae"):
        (root / part).mkdir()
        (root / part / "config.json").write_text("{}", encoding="utf-8")
    (root / "tokenizer").mkdir()
    safetensors(root / "unet" / "diffusion_pytorch_model.safetensors", {"w": (100,)})
    (root / "vae" / "diffusion_pytorch_model.bin").write_bytes(b"x")
    d = byom.detect(str(root))
    assert d.kind == "audioldm2" and not d.ok and d.problems[0].startswith("vae has only pickled")
    safetensors(root / "vae" / "diffusion_pytorch_model.safetensors", {"w": (50,)})
    d = byom.detect(str(root))
    assert d.ok and d.params == 150

    (root / "model_index.json").write_text(json.dumps({"_class_name": "StableDiffusionPipeline"}), encoding="utf-8")
    assert "Only AudioLDM 2" in byom.detect(str(root)).problems[0]


def test_add_edit_turn_off_and_remove(app):
    folder = musicgen_folder(paths.custom_models_dir() / "my-mg")
    spec = byom.add(byom.detect(str(folder)), "Rain music")
    assert spec.id == "my-rain-music" and spec.local_path == str(Path("custom") / "my-mg")
    assert registry.get_spec(spec.id).license == "cc-by-nc-4.0"
    row = catalog.row(spec.id)
    assert row.status == catalog.READY and not row.builtin and row.licence == "cc-by-nc-4.0"
    assert byom.new_id("Rain music") == "my-rain-music-2"

    byom.edit(spec.id, display_name="Rain music 2")
    assert registry.get_spec(spec.id).display_name == "Rain music 2"
    assert paths.registry_path().with_name("models_registry.json.bak").is_file()

    byom.set_enabled(spec.id, False)
    assert spec.id not in {s.id for s in registry.list_specs()}
    assert catalog.row(spec.id).status == catalog.TURNED_OFF
    byom.set_enabled(spec.id, True)
    assert spec.id in {s.id for s in registry.list_specs()}

    byom.remove(spec.id)
    assert spec.id not in {s.id for s in registry.list_specs(include_disabled=True)}
    assert folder.is_dir()  # Remove keeps the files
    with pytest.raises(KeyError):
        byom.remove(spec.id)


def test_a_parler_model_needs_languages_and_gets_voices(app, tmp_path):
    from vani.voice import profiles as vp

    root = tmp_path / "parler"
    root.mkdir()
    (root / "config.json").write_text(json.dumps({"model_type": "parler_tts"}), encoding="utf-8")
    (root / "tokenizer.json").write_text("{}", encoding="utf-8")
    safetensors(root / "model.safetensors", {"w": (100,)})
    d = byom.detect(str(root))
    assert d.ok and d.domain == "tts" and "No licence" in d.warnings[0]
    with pytest.raises(ValueError, match="languages"):
        byom.add(d, "Temple Parler")
    spec = byom.add(d, "Temple Parler", ("ta",))
    assert spec.languages == ("ta",) and spec.local_path == str(root)
    ids = {p.id for p in vp.list_profiles("ta")}
    assert f"{spec.id}-jaya-chant" in ids
    assert not any(p.engine == spec.id for p in vp.list_profiles("sa"))
    p = vp.get(f"{spec.id}-jaya-chant")
    assert p.engine_name == "Temple Parler" and p.tts_fields()["voice"] == "Jaya"
    from vani.engines.parler_engine import ParlerTtsEngine

    eng = registry.create_engine(spec.id)
    assert isinstance(eng, ParlerTtsEngine) and eng.model_path() == str(root) and eng.speaks == ("ta",)
    eng.check_downloaded()  # your own model: no download record needed


def test_download_skips_pickles_and_the_fp32_twin(app, monkeypatch):
    from types import SimpleNamespace

    from vani.tools import download_models as dm

    files = ["config.json", "model.safetensors", "model.fp32.safetensors", "pytorch_model.bin",
             "spiece.model", "only.fp32.safetensors"]
    got = {}

    class Api:
        def model_info(self, repo):
            return SimpleNamespace(siblings=[SimpleNamespace(rfilename=f) for f in files], sha="abc")

    monkeypatch.setattr("huggingface_hub.HfApi", Api)
    monkeypatch.setattr(dm, "prepare_network_env", lambda: None)

    def fake_download(model, cancel=None, out=print):
        from fnmatch import fnmatch

        got["files"] = [f for f in files if not any(fnmatch(f, p) for p in model.ignore)]
        return str(paths.hf_home() / "snap")

    monkeypatch.setattr(dm, "download", fake_download)
    folder = byom.download_repo("someone/thing", log=lambda s: None)
    assert folder == paths.hf_home() / "snap"
    assert got["files"] == ["config.json", "model.safetensors", "spiece.model", "only.fp32.safetensors"]
