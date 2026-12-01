"""Motor de intentos: decide qué clicar, cada cuánto y qué ha pasado.

Este módulo es Python puro: no importa nada de Windows ni de Tkinter, así que
se puede testear con un `GameIO` falso y un reloj simulado.
"""

from __future__ import annotations

import random
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Callable

import numpy as np

from .config import Calibration, Config, Target, WindowInfo
from .gameio import FoundWindow, GameIO, Rect
from .vision import find, load_patch, resize_nearest

# Claves de la calibración
T_HORDE = "horde"
T_RACE = "race"
T_CLASS = "class"
T_CUSTOMIZE = "customize"
T_APPEARANCE = "appearance"
T_NAME = "name"
T_NAME2 = "name2"
T_CREATE = "create"
T_CONFIRM = "confirm"
T_CREATED = "created"
T_LOCK = "lock"
T_ERROR_ACCEPT = "error_accept"
T_THROTTLE = "throttle"
T_NAME_TAKEN = "name_taken"
T_ALLIANCE = "alliance"

# Errores del juego que sabemos interpretar (si el usuario los calibró).
# El segundo valor es el `AttemptResult` correspondiente.
ERROR_TARGETS: tuple[tuple[str, str], ...] = (
    (T_ALLIANCE, "alliance"),
    (T_LOCK, "locked"),
    (T_THROTTLE, "throttle"),
    (T_NAME_TAKEN, "name_taken"),
)
ERROR_LABELS = {
    "alliance": "tienes un personaje de la Alianza en ese ruleset",
    "locked": "la Horda sigue bloqueada",
    "throttle": "el juego está limitando los intentos",
    "name_taken": "el nombre ya está en uso",
}

# Objetivos sobre los que se clica.
CLICKABLE_TARGETS = (
    T_HORDE,
    T_RACE,
    T_CLASS,
    T_CUSTOMIZE,
    T_APPEARANCE,
    T_NAME,
    T_NAME2,
    T_CREATE,
    T_CONFIRM,
)

# Qué puntos pueden verse en cada pantalla. La comprobación de calibración no
# puede exigir que estén todos a la vez: «created» vive en la lista de
# personajes y los avisos de error solo aparecen cuando el juego los muestra.
LIST_SCREEN_TARGETS = frozenset({T_CREATED})
CREATION_SCREEN_TARGETS = frozenset(
    {T_HORDE, T_RACE, T_CLASS, T_CUSTOMIZE, T_APPEARANCE, T_NAME, T_NAME2, T_CREATE, T_CONFIRM}
)
ERROR_SCREEN_TARGETS = frozenset({T_LOCK, T_ERROR_ACCEPT, T_THROTTLE, T_NAME_TAKEN, T_ALLIANCE})


class AttemptResult(str, Enum):
    LOCKED = "locked"
    THROTTLE = "throttle"
    NAME_TAKEN = "name_taken"
    CREATED = "created"
    ALLIANCE = "alliance"
    UNKNOWN = "unknown"


@dataclass
class EngineEvent:
    kind: str  # log | attempt | result | countdown | status | finished
    text: str = ""
    data: dict = field(default_factory=dict)


class Stopped(Exception):
    """Se pidió parar (F8, botón, failsafe)."""


# --------------------------------------------------------------------------
# Nombres
# --------------------------------------------------------------------------

_ONSETS = "b br d dr f g gr h k kr l m n p r s sk st t th tr v z b d g k m n r s t".split()
_NUCLEI = "a e i o u a e i o u a e ai au ea ei ia ie oa ua".split()
_CODAS = ["", "", "", "", "b", "d", "g", "k", "l", "m", "n", "r", "s", "sh", "th", "z", "rk", "rn", "st", "ng"]


class NameGenerator:
    """Genera nombres pseudofantasy cortos y pronunciables."""

    def __init__(self, preferred: list[str] | None = None, seed: int | None = None) -> None:
        self._preferred = list(preferred or [])
        self._rng = random.Random(seed)
        self._used: set[str] = set()

    def next(self) -> str:
        while self._preferred:
            name = self._preferred.pop(0).strip()
            if name and name.lower() not in self._used:
                self._used.add(name.lower())
                return name
        for _ in range(200):
            name = self._make()
            if name.lower() not in self._used:
                self._used.add(name.lower())
                return name
        name = f"Grask{self._rng.randint(10, 99)}"
        self._used.add(name.lower())
        return name

    def _make(self) -> str:
        syllables = self._rng.choice((2, 2, 3))
        parts = [
            self._rng.choice(_ONSETS) + self._rng.choice(_NUCLEI) + self._rng.choice(_CODAS)
            for _ in range(syllables)
        ]
        name = "".join(parts).title()
        return name[:10]


# --------------------------------------------------------------------------
# Motor
# --------------------------------------------------------------------------


class Engine:
    """Bucle de intentos.

    `source` solo necesita un método `latest()` que devuelva un objeto con
    `.state` ("open"/"locked") o None. Normalmente es un `CachedStatusSource`.
    """

    def __init__(
        self,
        io: GameIO,
        calibration: Calibration,
        config: Config,
        source,
        data_dir: Path | None = None,
        on_event: Callable[[EngineEvent], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
        rng: random.Random | None = None,
    ) -> None:
        self.io = io
        self.calib = calibration
        self.cfg = config
        self.source = source
        self.data_dir = data_dir
        self._emit_cb = on_event
        self.clock = clock
        self._sleep_raw = sleeper
        self.rng = rng or random.Random()
        self.names = NameGenerator(config.names, seed=self.rng.randrange(1 << 30))
        self.surnames = NameGenerator(config.surnames, seed=self.rng.randrange(1 << 30))
        self.attempts = 0
        self.created = False
        self.finished_reason: str | None = None
        self._running = False
        self._rect = Rect(0, 0, 0, 0)
        self._patches: dict[str, np.ndarray] = {}
        self._last_state: str | None = None
        self._window: FoundWindow | None = None

    # -- control -----------------------------------------------------------
    def stop(self) -> None:
        self._running = False

    @property
    def running(self) -> bool:
        return self._running

    # -- utilidades de eventos ---------------------------------------------
    def _emit(self, kind: str, text: str = "", **data) -> None:
        if self._emit_cb:
            self._emit_cb(EngineEvent(kind=kind, text=text, data=data))

    def _log(self, text: str) -> None:
        self._emit("log", text)

    # -- bucle principal ---------------------------------------------------
    def run(self, max_attempts: int | None = None) -> None:
        limit = self.cfg.max_attempts if max_attempts is None else max_attempts
        self._running = True
        try:
            self._window = self.io.attach()
        except Exception as exc:
            self._finish("error", f"No puedo usar la ventana del juego: {exc}")
            return

        if not self.calib.is_complete:
            self._finish("error", "Falta la calibración. Pulsa «Calibrar» antes de empezar.")
            return

        self._log(f"Ventana detectada: «{self._window.title}» ({self._window.rect.width}×{self._window.rect.height})")
        self._log("Recuerda: pulsa F8 para parar en cualquier momento.")
        self._countdown(3)

        errors = 0
        while self._running and not self.io.stop_requested():
            status = self.source.latest() if self.source else None
            interval = self._interval_for(status)

            self.attempts += 1
            self._emit("attempt", f"Intento #{self.attempts}", attempt=self.attempts, interval=interval)
            try:
                result = self._attempt()
            except Stopped:
                break
            except Exception as exc:
                errors += 1
                self._log(f"Error en el intento: {exc}")
                if errors >= 3:
                    self._finish("error", f"Se repite el mismo error ({exc}). He parado para no insistir.")
                    return
                if limit and self.attempts >= limit:
                    self._finish("limit", f"Alcanzado el límite de {limit} intentos.")
                    return
                self._sleep(max(5.0, interval / 3))
                continue
            errors = 0

            if result is AttemptResult.CREATED:
                self.created = True
                self._emit("result", "¡HORDA CREADA!", result=result.value)
                self._finish("created", "¡Personaje de la Horda creado! Revisa la pantalla del juego.")
                return
            if result is AttemptResult.ALLIANCE:
                self._emit("result", ERROR_LABELS["alliance"], result=result.value)
                self._finish(
                    "alliance",
                    "Hay un personaje de la Alianza en ese ruleset. Bórralo (nivel 10+) y vuelve a intentarlo.",
                )
                return
            if result is AttemptResult.UNKNOWN:
                self._emit("result", "No sé interpretar la pantalla.", result=result.value)
                self._finish(
                    "unknown",
                    "La pantalla no coincide con nada conocido. He parado para no clicar a ciegas. "
                    "Revisa el juego y vuelve a calibrar si cambió la interfaz.",
                )
                return

            if result is AttemptResult.LOCKED:
                self._emit("result", "Sigue bloqueada.", result=result.value)
            elif result is AttemptResult.THROTTLE:
                interval = self.cfg.interval_throttle_s
                self._emit("result", "Throttling: espero más antes del siguiente intento.", result=result.value)
            elif result is AttemptResult.NAME_TAKEN:
                interval = max(4.0, interval / 4)
                self._emit("result", "Nombre ocupado: pruebo con otro.", result=result.value)

            # Cierra el aviso del juego antes de esperar. Si no, el diálogo se
            # queda encima y el siguiente intento clica a ciegas sobre él.
            if result in (AttemptResult.LOCKED, AttemptResult.THROTTLE, AttemptResult.NAME_TAKEN):
                self._accept_dialog()

            if limit and self.attempts >= limit:
                self._finish("limit", f"Alcanzado el límite de {limit} intentos.")
                return

            self._sleep(interval)

        self._finish("stopped", "Parado.")

    # -- un intento --------------------------------------------------------
    def _attempt(self) -> AttemptResult:
        self._rect = self.io.client_rect()
        self._check_stop()
        self.io.focus()
        self._check_stop()

        img = self.io.screenshot()

        # Si venimos de aceptar un aviso, el juego puede seguir en la pantalla
        # de personalización con el nombre ya puesto. En ese caso no volvemos a
        # pulsar Horda/Raza/Clase/Personalizar: repetiríamos clics a ciegas.
        # El campo de nombre solo existe después de «Personalizar».
        already_customizing = self._locate(img, T_NAME, strict=True) is not None
        if not already_customizing:
            plan = self._plan(img)
            for key in (T_HORDE, T_RACE, T_CLASS):
                self._click_target(img, key, plan)

            # La pantalla de nombre y apariencia se abre con «Personalizar».
            # Hasta ese momento no se ven ni el botón de aleatorizar ni las
            # cajas de nombre, así que replanificamos sobre una captura nueva.
            if T_CUSTOMIZE in self.calib.targets:
                self._click_target(img, T_CUSTOMIZE, plan)
                self._sleep_short(0.4)
                img = self.io.screenshot()

        plan = self._plan(img)

        if self.cfg.randomize_appearance and T_APPEARANCE in self.calib.targets:
            self._click_target(img, T_APPEARANCE, plan)

        name = self.names.next()
        surname = self.surnames.next()
        # Dos nombres distintos: si coinciden, pedimos otro apellido.
        for _ in range(5):
            if surname.lower() != name.lower():
                break
            surname = self.surnames.next()
        self._log(f"Nombre: {name} · Apellido: {surname}")
        self._fill_field(img, T_NAME, name, plan)
        self._fill_field(img, T_NAME2, surname, plan)

        self._click_target(img, T_CREATE, plan)
        if self.cfg.confirm_dialog and T_CONFIRM in self.calib.targets:
            self._sleep_short(0.6)
            img2 = self.io.screenshot()
            self._click_target(img2, T_CONFIRM, plan)

        return self._wait_result()

    def _fill_field(self, img: np.ndarray, key: str, text: str, plan: dict[str, tuple[int, int]]) -> None:
        """Clica un campo de texto, lo vacía y escribe el valor."""
        self._click_target(img, key, plan)
        self.io.hotkey("ctrl", "a")
        self.io.type_text(text)
        self._sleep_short(self.cfg.click_delay_s)

    def _accept_dialog(self) -> None:
        """Cierra el aviso de error del juego para poder reintentar.

        Sin esto, el diálogo de bloqueo se queda encima y el siguiente intento
        clica sobre él en vez de volver a crear el personaje.
        """
        self._check_stop()
        if T_ERROR_ACCEPT not in self.calib.targets:
            # Aviso sin botón calibrado: si se cierra solo, el bucle sigue; si
            # es un diálogo modal, el usuario debe calibrar su botón «Aceptar».
            return
        img = self.io.screenshot()
        pos = self._locate(img, T_ERROR_ACCEPT, strict=True)
        if pos is not None:
            x, y = pos
            self.io.click(self._rect.left + x, self._rect.top + y)
        else:
            # El botón está calibrado pero no se ve: probamos Enter, que suele
            # activar el botón por defecto del diálogo.
            self.io.hotkey("enter")
        self._sleep_short(self.cfg.click_delay_s)

    def _plan(self, img: np.ndarray) -> dict[str, tuple[int, int]]:
        """Localiza de golpe los botones sobre una sola captura."""
        plan: dict[str, tuple[int, int]] = {}
        for key in CLICKABLE_TARGETS:
            if key not in self.calib.targets:
                continue
            pos = self._locate(img, key)
            if pos is not None:
                plan[key] = pos
        return plan

    def _click_target(self, img: np.ndarray, key: str, plan: dict[str, tuple[int, int]]) -> None:
        self._check_stop()
        pos = plan.get(key) or self._locate(img, key)
        if pos is None:
            if key == T_APPEARANCE:
                return
            raise RuntimeError(f"No encuentro en pantalla el elemento «{key}». Recalibra.")
        x, y = pos
        self.io.click(self._rect.left + x, self._rect.top + y)
        self._sleep_short(self.cfg.click_delay_s)

    def _locate(self, img: np.ndarray, key: str, strict: bool = False) -> tuple[int, int] | None:
        """Localiza un punto. En modo estricto no usa la posición esperada como
        comodín: si la plantilla no se ve, devuelve None. Es lo que necesita la
        comprobación de calibración para no dar falsos positivos."""
        target = self.calib.targets.get(key)
        if target is None:
            return None
        cw, ch = self._rect.width, self._rect.height
        if cw < 100 or ch < 100:
            return None

        ex = int(target.x_frac * cw)
        ey = int(target.y_frac * ch)
        rx = max(28, int(target.rx_frac * cw))
        ry = max(18, int(target.ry_frac * ch))

        tpl = self._patch(target)
        if tpl is None:
            return None if strict or target.mode == "patch" else (ex, ey)
        tpl = self._scaled(tpl, target)
        # El radio se aplica al centro, así que la región debe crecer medio
        # tamaño de plantilla para que el recorte quepa entero.
        half_w, half_h = tpl.shape[1] / 2.0, tpl.shape[0] / 2.0

        def box(scale: float) -> tuple[float, float, float, float]:
            return (
                ex - rx * scale - half_w,
                ey - ry * scale - half_h,
                ex + rx * scale + half_w,
                ey + ry * scale + half_h,
            )

        match = find(img, tpl, box(1.0), threshold=target.threshold)
        if match is None and target.mode == "template":
            # Segundo intento, con más margen (ventana redimensionada, UI movida).
            match = find(img, tpl, box(3.0), threshold=max(0.68, target.threshold - 0.1))
        if match is not None:
            return int(match.x), int(match.y)

        # Los mensajes de error no llevan fallback: si no se ven, no están.
        if target.mode == "patch" or key in {k for k, _ in ERROR_TARGETS} | {T_CREATED}:
            return None
        return None if strict else (ex, ey)

    def _seen(self, img: np.ndarray, key: str) -> bool:
        return self._locate(img, key) is not None

    def _patch(self, target: Target) -> np.ndarray | None:
        if target.patch not in self._patches:
            try:
                self._patches[target.patch] = load_patch(target.patch_path(self.data_dir or Path(".")))
            except Exception:
                return None
        return self._patches[target.patch]

    def _scaled(self, tpl: np.ndarray, target: Target) -> np.ndarray:
        ref_w = self.calib.window.client_w or 0
        if ref_w <= 0:
            return tpl
        scale = self._rect.width / ref_w
        if abs(scale - 1.0) < 0.02:
            return tpl
        h, w = tpl.shape[:2]
        return resize_nearest(tpl, max(3, int(round(w * scale))), max(3, int(round(h * scale))))

    def _wait_result(self) -> AttemptResult:
        deadline = self.clock() + self.cfg.settle_s
        pending: AttemptResult | None = None
        streak = 0
        while self.clock() < deadline:
            self._sleep_short(0.4)
            self._check_stop()
            img = self.io.screenshot()
            result, confident = self._classify(img)
            if result is AttemptResult.UNKNOWN:
                pending, streak = None, 0
                continue
            if confident:
                return result
            # Heurística (p. ej. «ya no veo el botón Crear»): exigimos dos
            # capturas seguidas para no confundir una animación con un éxito.
            if result is pending:
                streak += 1
            else:
                pending, streak = result, 1
            if streak >= 2:
                return result
        return AttemptResult.UNKNOWN

    def _classify(self, img: np.ndarray) -> tuple[AttemptResult, bool]:
        """Interpreta la pantalla. El segundo valor indica si es fiable."""
        for key, code in ERROR_TARGETS:
            if key in self.calib.targets and self._seen(img, key):
                return AttemptResult(code), True
        if T_CREATED in self.calib.targets and self._seen(img, T_CREATED):
            return AttemptResult.CREATED, True
        # Si el botón de crear ya no está, probablemente hemos salido de la
        # pantalla de creación (lista de personajes o pantalla de carga).
        if T_CREATE in self.calib.targets and not self._seen(img, T_CREATE):
            self._log("No veo el botón «Crear personaje»: parece que se creó.")
            return AttemptResult.CREATED, False
        return AttemptResult.UNKNOWN, False

    # -- esperas -----------------------------------------------------------
    def _interval_for(self, status) -> float:
        state = getattr(status, "state", None)
        if state and state != self._last_state:
            self._last_state = state
            self._log(
                {
                    "open": "hordeopen.com marca ABIERTO: voy rápido.",
                    "locked": "hordeopen.com marca cerrado: ritmo normal.",
                    "unknown": "hordeopen.com no da estado claro.",
                }.get(state, f"Estado en la web: {state}")
            )
        base = self.cfg.interval_open_s if state == "open" else self.cfg.interval_locked_s
        jitter = self.cfg.jitter_pct / 100.0
        if jitter <= 0:
            return base
        return base * self.rng.uniform(1 - jitter, 1 + jitter)

    def _sleep(self, seconds: float) -> None:
        self._emit("countdown", seconds=round(seconds, 1))
        end = self.clock() + max(0.0, seconds)
        while True:
            self._check_stop()
            remaining = end - self.clock()
            if remaining <= 0:
                return
            self._sleep_raw(min(0.2, remaining))

    def _sleep_short(self, seconds: float) -> None:
        self._sleep_raw(max(0.0, seconds))
        self._check_stop()

    def _countdown(self, seconds: int) -> None:
        for n in range(seconds, 0, -1):
            self._check_stop()
            self._emit("countdown", f"Cediendo el control del ratón en {n}…", seconds=n)
            self._sleep_raw(1.0)

    def _check_stop(self) -> None:
        if not self._running:
            raise Stopped()
        try:
            if self.io.stop_requested():
                raise Stopped()
        except Stopped:
            raise
        except Exception:
            pass

    def _finish(self, reason: str, text: str) -> None:
        self._running = False
        self.finished_reason = reason
        self._emit("finished", text, reason=reason)


# --------------------------------------------------------------------------
# Utilidades para la UI
# --------------------------------------------------------------------------


def describe_calibration(cal: Calibration) -> str:
    w: WindowInfo = cal.window
    n = len(cal.targets)
    missing = REQUIRED_LABELS - set(cal.targets)
    text = f"{n} puntos calibrados · ventana {w.client_w}×{w.client_h}"
    if missing:
        text += f" · faltan: {', '.join(sorted(missing))}"
    return text


REQUIRED_LABELS = {"horde", "race", "class", "customize", "name", "name2", "create", "created", "lock"}
