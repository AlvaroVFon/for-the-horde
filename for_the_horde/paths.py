"""Rutas de datos de la aplicación.

Los ficheros de configuración y calibración viven en una carpeta `data/`
junto al ejecutable (o junto al repo si se lanza con `python -m for_the_horde`).
Así la app es portable: se puede copiar la carpeta a un USB o a otro PC.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ENV_DATA_DIR = "FOR_THE_HORDE_DATA"


def app_root() -> Path:
    """Carpeta base de la app (soporta PyInstaller)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def data_dir(override: str | os.PathLike[str] | None = None) -> Path:
    if override:
        path = Path(override).expanduser().resolve()
    elif os.environ.get(ENV_DATA_DIR):
        path = Path(os.environ[ENV_DATA_DIR]).expanduser().resolve()
    else:
        path = app_root() / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def config_path(base: Path) -> Path:
    return base / "config.json"


def calibration_path(base: Path) -> Path:
    return base / "calibration.json"


def patches_dir(base: Path) -> Path:
    path = base / "patches"
    path.mkdir(parents=True, exist_ok=True)
    return path


def logs_dir(base: Path) -> Path:
    path = base / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path
