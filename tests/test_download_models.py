"""Model download list and network helpers (no network used)."""

import socket
from fnmatch import fnmatch

from vani.tools import download_models as dm


def _kept(model, names):
    return [n for n in names
            if not any(fnmatch(n, p) for p in model.ignore)
            and (not model.allow or any(fnmatch(n, p) for p in model.allow))]


def test_phase2_group_and_lookup():
    ids = [m.engine_id for m in dm.GROUPS["phase2"]]
    assert ids == ["indic-parler-tts", "flan-t5-tokenizer", "indicf5", "vocos-24khz"]
    assert dm.by_id("ai4bharat/IndicF5").gated
    assert all(m.engine_id in [x.engine_id for x in dm.ALL_MODELS] for m in dm.PHASE1_MODELS)


def test_file_filters():
    f5 = dm.by_id("indicf5")
    assert _kept(f5, ["model.safetensors", "f5_tts/infer/utils_infer.py", "prompts/a.wav", "model.py"]) == [
        "model.safetensors", "prompts/a.wav", "model.py"]
    t5 = dm.by_id("flan-t5-tokenizer")
    assert _kept(t5, ["model.safetensors", "tokenizer.json", "spiece.model", "pytorch_model.bin"]) == [
        "tokenizer.json", "spiece.model"]
    assert _kept(dm.by_id("vocos-24khz"), ["pytorch_model.bin", "config.yaml"]) == ["pytorch_model.bin", "config.yaml"]


def test_main_ref_is_written(tmp_path, monkeypatch):
    monkeypatch.setattr(dm, "hub_cache", lambda: str(tmp_path))
    dm._write_main_ref("ai4bharat/IndicF5", "abc123")
    assert (tmp_path / "models--ai4bharat--IndicF5" / "refs" / "main").read_text() == "abc123"


def test_access_errors_are_not_retried():
    assert dm._is_access_error(RuntimeError("401 Client Error: Unauthorized"))
    assert not dm._is_access_error(ConnectionResetError(10054, "forcibly closed"))
    assert not dm._is_access_error(None)


def test_prefer_ipv4_sorts_but_keeps_ipv6(monkeypatch):
    v6 = (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::1", 443, 0, 0))
    v4 = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [v6, v4])
    dm._prefer_ipv4()
    assert socket.getaddrinfo("x", 443) == [v4, v6]
    patched = socket.getaddrinfo
    dm._prefer_ipv4()  # a second call does not wrap again
    assert socket.getaddrinfo is patched
