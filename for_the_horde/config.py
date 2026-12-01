"""Configuración persistente y datos de calibración."""

from __future__ import annotations

import json
import shutil
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import paths

CONFIG_VERSION = 1
CALIBRATION_VERSION = 1


# --------------------------------------------------------------------------
# Configuración de ejecución
# --------------------------------------------------------------------------


@dataclass
class Config:
    ruleset: str = "eu-pvp"
    # Segundos entre intentos. La web suele tardar en reflejar el estado, así
    # que cuando está "open" se reintenta mucho más rápido.
    interval_locked_s: float = 30.0
    interval_open_s: float = 6.0
    # El juego responde "currently throttled" si se machaca el botón.
    interval_throttle_s: float = 45.0
    jitter_pct: int = 20
    max_attempts: int = 0  # 0 = sin límite
    settle_s: float = 2.5  # espera tras pulsar "Crear personaje"
    click_delay_s: float = 0.35
    randomize_appearance: bool = True
    confirm_dialog: bool = False
    names: list[str] = field(default_factory=list)
    surnames: list[str] = field(default_factory=list)
    alarm_repeats: int = 6
    log_to_file: bool = True
    version: int = CONFIG_VERSION

    # -- validación ---------------------------------------------------------
    def normalized(self) -> "Config":
        self.interval_locked_s = _clamp(self.interval_locked_s, 10, 600, 30)
        self.interval_open_s = _clamp(self.interval_open_s, 3, 600, 6)
        self.interval_throttle_s = _clamp(self.interval_throttle_s, 20, 900, 45)
        self.jitter_pct = int(_clamp(self.jitter_pct, 0, 60, 20))
        self.max_attempts = int(max(0, self.max_attempts))
        self.settle_s = _clamp(self.settle_s, 0.8, 15, 2.5)
        self.click_delay_s = _clamp(self.click_delay_s, 0.1, 3, 0.35)
        self.alarm_repeats = int(_clamp(self.alarm_repeats, 1, 30, 6))
        self.names = [n.strip() for n in self.names if n and n.strip()][:50]
        self.surnames = [n.strip() for n in self.surnames if n and n.strip()][:50]
        if self.ruleset not in VALID_RULESETS:
            self.ruleset = "eu-pvp"
        return self

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Config":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        cfg = cls(**{k: v for k, v in (data or {}).items() if k in known})
        return cfg.normalized()


VALID_RULESETS = ("eu-pvp", "eu-rppvp", "us-pvp", "us-rppvp")


def _clamp(value: float, low: float, high: float, default: float) -> float:
    try:
        return float(min(high, max(low, float(value))))
    except (TypeError, ValueError):
        return default


def load_config(base: Path | None = None) -> Config:
    base = base or paths.data_dir()
    path = paths.config_path(base)
    if not path.exists():
        cfg = Config()
        save_config(cfg, base)
        return cfg
    try:
        return Config.from_dict(json.loads(path.read_text(encoding="utf-8")))
    except Exception:
        # Config corrupta: se aparta y se empieza de cero.
        try:
            shutil.move(str(path), str(path.with_suffix(".bad.json")))
        except Exception:
            pass
        cfg = Config()
        save_config(cfg, base)
        return cfg


def save_config(cfg: Config, base: Path | None = None) -> None:
    base = base or paths.data_dir()
    path = paths.config_path(base)
    path.write_text(json.dumps(cfg.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")


# --------------------------------------------------------------------------
# Calibración (dónde están los botones)
# --------------------------------------------------------------------------


@dataclass
class WindowInfo:
    title: str = ""
    exe: str = ""
    client_w: int = 0
    client_h: int = 0


@dataclass
class Target:
    """Un punto de la interfaz calibrado por el usuario.

    x_frac/y_frac son la posición relativa al área cliente de la ventana, de
    modo que la app funciona aunque la ventana se mueva o cambie de tamaño.
    """

    x_frac: float
    y_frac: float
    w: int
    h: int
    patch: str
    mode: str = "template"  # template | patch
    threshold: float = 0.80
    rx_frac: float = 0.06  # radio de búsqueda horizontal (fracción del ancho)
    ry_frac: float = 0.03  # radio de búsqueda vertical

    def patch_path(self, base: Path) -> Path:
        p = Path(self.patch)
        return p if p.is_absolute() else base / p


@dataclass
class Calibration:
    window: WindowInfo = field(default_factory=WindowInfo)
    targets: dict[str, Target] = field(default_factory=dict)
    created_at: str = ""
    version: int = CALIBRATION_VERSION

    @property
    def is_complete(self) -> bool:
        return REQUIRED_TARGETS.issubset(self.targets)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "created_at": self.created_at,
            "window": asdict(self.window),
            "targets": {k: asdict(v) for k, v in self.targets.items()},
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Calibration":
        window = WindowInfo(**(data.get("window") or {}))
        known = set(Target.__dataclass_fields__)  # type: ignore[attr-defined]
        targets = {}
        for key, raw in (data.get("targets") or {}).items():
            if not isinstance(raw, dict):
                continue
            try:
                targets[key] = Target(**{k: v for k, v in raw.items() if k in known})
            except TypeError:
                continue
        return cls(
            window=window,
            targets=targets,
            created_at=data.get("created_at", ""),
            version=data.get("version", CALIBRATION_VERSION),
        )


REQUIRED_TARGETS = {
    "horde",
    "race",
    "class",
    "customize",
    "name",
    "name2",
    "create",
    "created",
    "lock",
}


def load_calibration(base: Path | None = None) -> Calibration | None:
    base = base or paths.data_dir()
    path = paths.calibration_path(base)
    if not path.exists():
        return None
    try:
        return Calibration.from_dict(json.loads(path.read_text(encoding="utf-8")))
    except Exception:
        return None


def save_calibration(cal: Calibration, base: Path | None = None) -> None:
    base = base or paths.data_dir()
    cal.created_at = cal.created_at or datetime.now(timezone.utc).isoformat()
    path = paths.calibration_path(base)
    path.write_text(
        json.dumps(cal.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8"
    )
