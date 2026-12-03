import json
import logging

from vani.core import config, logging_setup, paths


def test_defaults_without_file(fake_exe):
    cfg = config.load_config()
    assert cfg.models_dir == fake_exe / "models"
    assert cfg.outputs_dir == fake_exe / "outputs"
    assert cfg.vram_limit_gb == 5.5
    assert cfg.auto_purge_temp is True
    assert cfg.offline is False


def test_save_and_reload_keeps_unknown_keys(fake_exe, tmp_path):
    (fake_exe / "config.json").write_text(json.dumps({"future_setting": 42}), encoding="utf-8")
    cfg = config.load_config()
    cfg.vram_limit_gb = 4.0
    cfg.offline = True
    cfg.models_dir = tmp_path / "elsewhere"
    config.save_config(cfg)
    raw = json.loads((fake_exe / "config.json").read_text(encoding="utf-8"))
    assert raw["future_setting"] == 42
    assert raw["outputs_dir"] == "outputs"  # inside the app folder -> stored relative
    assert raw["models_dir"] == str(tmp_path / "elsewhere")
    again = config.load_config()
    assert again.vram_limit_gb == 4.0 and again.offline is True
    assert again.models_dir == tmp_path / "elsewhere"


def test_bad_values_fall_back(fake_exe):
    (fake_exe / "config.json").write_text(json.dumps({"vram_limit_gb": "lots", "offline": "yes"}),
                                          encoding="utf-8")
    cfg = config.load_config()
    assert cfg.vram_limit_gb == 5.5 and cfg.offline is False


def test_offline_setting_sets_hf_offline(fake_exe, monkeypatch):
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    (fake_exe / "config.json").write_text(json.dumps({"offline": True}), encoding="utf-8")
    env = config.apply_cache_env()
    assert env["HF_HUB_OFFLINE"] == "1"


def test_logging_writes_file(fake_exe):
    root = logging.getLogger()
    before = list(root.handlers)
    try:
        log_file = logging_setup.setup_logging(console=False)
        logging.getLogger("vani.test").info("hello log")
        for h in root.handlers:
            h.flush()
        assert log_file == paths.runtime_dir("logs") / "vani.log"
        assert "hello log" in log_file.read_text(encoding="utf-8")
    finally:
        for h in list(root.handlers):
            if h not in before:
                h.close()
                root.removeHandler(h)


def test_friendly_errors():
    msg, details = logging_setup.friendly_error(paths.FfmpegMissingError("x"))
    assert "FFmpeg" in msg and "FfmpegMissingError" in details
    msg, _ = logging_setup.friendly_error(RuntimeError("CUDA out of memory. Tried to allocate"))
    assert "GPU ran out of memory" in msg
