"""Module 3.1: the model catalog (no network, no GPU)."""

import json
import sys
from pathlib import Path

import pytest

from vani.core import paths
from vani.engines import registry
from vani.engines.base_engine import EngineSpec
from vani.models import catalog
from vani.tools import download_models as dm


@pytest.fixture
def app(fake_exe, monkeypatch, tmp_path):
    """An empty app folder, no Hugging Face sign-in."""
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.setattr(catalog, "hf_token_path", lambda: tmp_path / "no-token")
    monkeypatch.setattr(paths, "default_hf_cache", lambda: tmp_path / "default-cache")
    paths.ensure_dirs()
    return fake_exe


def _fake_download(model, size=1000):
    """What a finished download leaves: a snapshot with a file, and the record."""
    snap = catalog.repo_folder(model.repo_id) / "snapshots" / "abc"
    snap.mkdir(parents=True, exist_ok=True)
    (snap / "model.safetensors").write_bytes(b"x" * size)
    dm._mark_complete(model.repo_id)


def test_empty_app_lists_all_builtins(app):
    rows = {r.engine_id: r for r in catalog.catalog()}
    assert set(catalog.ENGINE_DOWNLOADS) <= set(rows)
    assert rows["audioldm2-base"].status == catalog.NOT_DOWNLOADED
    assert rows["indic-parler-tts"].status == catalog.NEEDS_SIGN_IN  # gated, no sign-in
    assert rows["musicgen-small"].kind_name == "Sounds and music" and rows["indicf5"].kind == "tts"
    assert rows["musicgen-small"].download_gb == pytest.approx(2.3)
    assert [r.builtin for r in catalog.catalog()][:5] == [True] * 5


def test_ready_partly_and_delete(app):
    parts = catalog.downloads_for("indicf5")
    _fake_download(parts[0], 5000)
    assert catalog.row("indicf5").status in (catalog.PARTLY, catalog.NEEDS_SIGN_IN)
    _fake_download(parts[1], 3000)
    r = catalog.row("indicf5")
    assert r.status == catalog.READY and r.size_bytes == 8000
    with pytest.raises(RuntimeError, match="loaded"):
        catalog.delete("indicf5", loaded_engine_id="indicf5")
    assert catalog.delete("indicf5") == 8000
    after = catalog.row("indicf5")
    assert after.size_bytes == 0 and after.status != catalog.READY
    assert not any(dm.is_downloaded(m) for m in parts)


def test_signed_in_changes_the_status(app, monkeypatch, tmp_path):
    token = tmp_path / "token"
    token.write_text("hf_not_a_real_token", encoding="utf-8")
    monkeypatch.setattr(catalog, "hf_token_path", lambda: token)
    assert catalog.hf_signed_in()
    assert catalog.row("indic-parler-tts").status == catalog.NOT_DOWNLOADED


def test_your_own_models(app):
    good = paths.custom_models_dir() / "my-rain"
    good.mkdir(parents=True)
    (good / "w.safetensors").write_bytes(b"y" * 700)
    paths.registry_path().parent.mkdir(parents=True, exist_ok=True)
    paths.registry_path().write_text(json.dumps({"engines": [
        {"id": "my-rain", "class": "vani.engines.musicgen_engine:MusicGenEngine",
         "local_path": "custom/my-rain", "display_name": "My rain"},
        {"id": "gone", "class": "vani.engines.musicgen_engine:MusicGenEngine", "local_path": "custom/gone"},
        {"id": "broken", "class": "vani.engines.nope:Nope", "local_path": "custom/my-rain"},
    ]}), encoding="utf-8")
    rows = {r.engine_id: r for r in catalog.catalog()}
    assert rows["my-rain"].status == catalog.READY and rows["my-rain"].size_bytes == 700
    assert not rows["my-rain"].builtin and rows["my-rain"].licence == "CC-BY-NC 4.0"
    assert rows["gone"].status == catalog.YOURS_MISSING and "Not found" in rows["gone"].problem
    assert rows["broken"].status == catalog.BROKEN and "not available" in rows["broken"].problem
    assert catalog.delete("my-rain") == 700 and not good.exists()


def test_never_deletes_outside_the_models_folder(app, tmp_path):
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "w.safetensors").write_bytes(b"z")
    registry.register(EngineSpec("outside", "vani.engines.musicgen_engine:MusicGenEngine",
                                 local_path=str(outside)))
    try:
        with pytest.raises(ValueError, match="outside the models folder"):
            catalog.delete("outside")
        assert outside.is_dir()
    finally:
        registry.unregister("outside")


def test_download_reports_progress_and_skips_done_parts(app, monkeypatch):
    got = []

    def fake(model, cancel=None, out=print):
        for i in (1, 2):
            out(f"       [{i}/2] file{i}")
        _fake_download(model)
        return ""

    monkeypatch.setattr(dm, "download", fake)
    monkeypatch.setattr(dm, "prepare_network_env", lambda: None)
    parts = catalog.downloads_for("indic-parler-tts")
    _fake_download(parts[1])  # the tokenizer is already there
    progress = []
    catalog.download("indic-parler-tts", lambda p, label="": progress.append(p), None, log=got.append)
    assert catalog.row("indic-parler-tts").status == catalog.READY
    assert progress[-1] == 100 and 50 in progress
    assert sum("Downloading" in g for g in got) == 1  # only the missing part


def test_duplicate_cache_lists_unused_models(app, tmp_path):
    hub = tmp_path / "default-cache" / "hub"
    (hub / "models--someone--thing").mkdir(parents=True)
    assert catalog.duplicate_cache() == ["someone/thing"]


def test_login_command(app, monkeypatch):
    cmd = catalog.login_command()  # fake_exe: frozen
    assert cmd[0].endswith("VaniStudioCLI.exe") and cmd[1] == "--hf-login"
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    assert catalog.login_command()[1:] == ["-m", "vani.app", "--hf-login"]
