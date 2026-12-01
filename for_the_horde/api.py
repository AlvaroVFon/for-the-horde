"""Cliente de la API pública de hordeopen.com.

Endpoint: https://hordeopen.com/api/status
Datos de Horde Open (https://hordeopen.com). Uso libre citando la fuente.

El estado se actualiza cada ~10 minutos en el servidor, así que no tiene
sentido consultarlo más de una vez por minuto. El asistente lo usa para:
  * mostrar el estado y la probabilidad,
  * acelerar los intentos cuando la web marca "open",
  * avisar en el log de los cambios de estado.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

from . import __version__

API_URL = "https://hordeopen.com/api/status"
USER_AGENT = f"ForTheHorde/{__version__} (asistente personal; +https://github.com/AlvaroVFon/for-the-horde)"
ATTRIBUTION = "Datos de Horde Open (https://hordeopen.com)"

_CACHE_TTL_S = 20.0


class ApiError(RuntimeError):
    pass


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


@dataclass(frozen=True)
class Status:
    ruleset: str
    name: str
    state: str  # open | locked | unknown
    at: datetime | None
    last_open: datetime | None
    last_lock: datetime | None
    chance_score: int | None
    chance_level: str
    openers: int
    lockers: int
    collected_at: datetime | None
    fetched_at: datetime

    @property
    def is_open(self) -> bool:
        return self.state == "open"

    @property
    def label(self) -> str:
        return {
            "open": "ABIERTO",
            "locked": "CERRADO",
        }.get(self.state, "DESCONOCIDO")

    def last_open_text(self) -> str:
        if not self.last_open:
            return "sin datos"
        delta = datetime.now(timezone.utc) - self.last_open
        secs = max(0, int(delta.total_seconds()))
        if secs < 90:
            return f"hace {secs} s"
        minutes = secs // 60
        if minutes < 90:
            return f"hace {minutes} min"
        hours = minutes // 60
        if hours < 36:
            return f"hace {hours} h"
        return self.last_open.astimezone().strftime("%d/%m %H:%M")


def parse_status(payload: dict, ruleset: str) -> Status:
    rulesets = payload.get("rulesets") or {}
    raw = rulesets.get(ruleset)
    if not isinstance(raw, dict):
        raise ApiError(f"la API no devuelve datos para '{ruleset}'")

    chance = raw.get("chance") or {}
    counts = raw.get("counts") or {}
    score = chance.get("score")
    try:
        score = int(score) if score is not None else None
    except (TypeError, ValueError):
        score = None

    state = str(raw.get("state") or "unknown").lower()
    if state not in {"open", "locked"}:
        state = "unknown"

    return Status(
        ruleset=ruleset,
        name=str(raw.get("name") or ruleset),
        state=state,
        at=_parse_dt(raw.get("at")),
        last_open=_parse_dt(raw.get("lastOpen")),
        last_lock=_parse_dt(raw.get("lastLock")),
        chance_score=score,
        chance_level=str(chance.get("level") or ""),
        openers=int(counts.get("openers") or 0),
        lockers=int(counts.get("lockers") or 0),
        collected_at=_parse_dt(payload.get("collectedAt")),
        fetched_at=datetime.now(timezone.utc),
    )


def fetch_status(ruleset: str = "eu-pvp", timeout: float = 8.0) -> Status:
    req = urllib.request.Request(API_URL, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (URL fija)
            payload = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        raise ApiError(f"no se pudo consultar hordeopen.com: {exc}") from exc
    return parse_status(payload, ruleset)


class StatusPoller:
    """Consulta la API en un hilo aparte y guarda el último estado bueno."""

    def __init__(
        self,
        ruleset: str,
        on_update: Callable[[Status], None] | None = None,
        on_error: Callable[[str], None] | None = None,
        interval_s: float = 20.0,
    ) -> None:
        self.ruleset = ruleset
        self.on_update = on_update
        self.on_error = on_error
        self.interval_s = max(10.0, interval_s)
        self._latest: Status | None = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # -- API pública --------------------------------------------------------
    @property
    def latest(self) -> Status | None:
        with self._lock:
            return self._latest

    def set_ruleset(self, ruleset: str) -> None:
        self.ruleset = ruleset

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="status-poller", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def refresh_now(self) -> None:
        # No bloquear la interfaz: la consulta va en su propio hilo.
        threading.Thread(target=self._poll, name="status-refresh", daemon=True).start()

    # -- interno ------------------------------------------------------------
    def _run(self) -> None:
        while not self._stop.is_set():
            self._poll()
            self._stop.wait(self.interval_s)

    def _poll(self) -> None:
        ruleset = self.ruleset
        try:
            status = fetch_status(ruleset)
        except ApiError as exc:
            if self.on_error:
                self.on_error(str(exc))
            return
        if ruleset != self.ruleset:
            return  # el usuario cambió de ruleset mientras consultábamos
        with self._lock:
            self._latest = status
        if self.on_update:
            self.on_update(status)


class CachedStatusSource:
    """Fuente con caché para el motor: evita consultar la API en cada intento."""

    def __init__(self, ttl_s: float = _CACHE_TTL_S) -> None:
        self.ttl_s = ttl_s
        self._status: Status | None = None
        self._at = 0.0
        self._lock = threading.Lock()

    def push(self, status: Status) -> None:
        with self._lock:
            self._status = status
            self._at = time.monotonic()

    def latest(self) -> Status | None:
        with self._lock:
            return self._status
