"""Tests de configuración y calibración persistida."""

from __future__ import annotations

import json

from for_the_horde.config import (
    Calibration,
    Config,
    Target,
    WindowInfo,
    load_calibration,
    load_config,
    save_calibration,
    save_config,
)


def test_defaults_are_valid() -> None:
    cfg = Config().normalized()
    assert cfg.ruleset == "eu-pvp"
    assert cfg.interval_locked_s >= cfg.interval_open_s
    assert cfg.names == []
    assert cfg.surnames == []


def test_normalized_clamps_values() -> None:
    cfg = Config(interval_locked_s=1, interval_open_s=9999, jitter_pct=500, max_attempts=-4, ruleset="xx")
    cfg = cfg.normalized()
    assert cfg.interval_locked_s == 10
    assert cfg.interval_open_s == 600
    assert cfg.jitter_pct == 60
    assert cfg.max_attempts == 0
    assert cfg.ruleset == "eu-pvp"


def test_config_roundtrip(tmp_path) -> None:
    cfg = Config(ruleset="us-pvp", names=["Thrall", "  Garrosh  ", ""], surnames=["Stonefang", "  ", "Ragehowl"])
    save_config(cfg, tmp_path)
    loaded = load_config(tmp_path)
    assert loaded.ruleset == "us-pvp"
    assert loaded.names == ["Thrall", "Garrosh"]
    assert loaded.surnames == ["Stonefang", "Ragehowl"]


def test_config_corrupt_recovers(tmp_path) -> None:
    (tmp_path / "config.json").write_text("{no es json", encoding="utf-8")
    cfg = load_config(tmp_path)
    assert cfg.ruleset == "eu-pvp"
    assert (tmp_path / "config.bad.json").exists()


def test_calibration_roundtrip(tmp_path) -> None:
    cal = Calibration(
        window=WindowInfo(title="WoW", exe="wow.exe", client_w=1920, client_h=1080),
        targets={"horde": Target(x_frac=0.1, y_frac=0.2, w=100, h=50, patch="patches/horde.npy")},
    )
    save_calibration(cal, tmp_path)
    loaded = load_calibration(tmp_path)
    assert loaded is not None
    assert loaded.window.client_w == 1920
    assert loaded.targets["horde"].x_frac == 0.1
    assert loaded.targets["horde"].patch_path(tmp_path).name == "horde.npy"


def test_calibration_incomplete_detected(tmp_path) -> None:
    cal = Calibration()
    assert not cal.is_complete
    for key in ("horde", "race", "class", "customize", "name", "name2", "create", "created", "lock"):
        cal.targets[key] = Target(x_frac=0.1, y_frac=0.1, w=10, h=10, patch=f"patches/{key}.npy")
    assert cal.is_complete


def test_calibration_ignores_unknown_fields(tmp_path) -> None:
    data = {
        "version": 1,
        "window": {"title": "WoW", "exe": "wow.exe", "client_w": 800, "client_h": 600},
        "targets": {"horde": {"x_frac": 0.5, "y_frac": 0.5, "w": 10, "h": 10, "patch": "p.npy", "basura": 1}},
    }
    (tmp_path / "calibration.json").write_text(json.dumps(data), encoding="utf-8")
    cal = load_calibration(tmp_path)
    assert cal is not None
    assert "horde" in cal.targets
