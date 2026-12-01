"""Tests del motor de intentos con un juego falso.

Se simula la pantalla del juego con texturas sintéticas y se comprueba que el
motor localiza los botones, clica donde toca y clasifica bien el resultado.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from for_the_horde.automation import Engine, NameGenerator
from for_the_horde.config import Calibration, Config, Target, WindowInfo
from for_the_horde.gameio import FoundWindow, Rect
from for_the_horde.vision import save_patch

W, H = 1280, 720

POS = {
    "horde": (220, 210),
    "race": (220, 320),
    "class": (220, 430),
    "customize": (900, 430),
    "appearance": (1050, 500),
    "name": (640, 610),
    "name2": (640, 550),
    "create": (1080, 650),
    "created": (640, 300),
    "lock": (640, 170),
    "error_accept": (640, 470),
    "alliance": (640, 170),
    "throttle": (640, 170),
    "name_taken": (640, 170),
}

SIZES = {
    "horde": (130, 60),
    "race": (90, 90),
    "class": (90, 90),
    "customize": (170, 50),
    "appearance": (170, 50),
    "name": (260, 54),
    "name2": (260, 54),
    "create": (240, 60),
    "created": (240, 70),
    "lock": (620, 56),
    "error_accept": (170, 50),
    "alliance": (680, 56),
    "throttle": (680, 56),
    "name_taken": (620, 56),
}

STANDARD = ("horde", "race", "class", "customize", "name", "name2", "create", "created", "lock")


# -- utilidades ----------------------------------------------------------------


def texture(w: int, h: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    ys, xs = np.mgrid[0:h, 0:w]
    base = 128 + 60 * np.sin(xs / 7.0 + seed) * np.cos(ys / 11.0 + seed * 2)
    arr = np.clip(base + rng.normal(0, 12, (h, w)), 0, 255).astype(np.uint8)
    return np.stack([arr, np.roll(arr, 2, axis=1), np.roll(arr, 4, axis=0)], axis=-1)


def background(w: int = W, h: int = H) -> np.ndarray:
    rng = np.random.default_rng(1234)
    ys, xs = np.mgrid[0:h, 0:w]
    arr = np.clip(35 + 25 * np.sin(xs / 90.0) + 15 * np.cos(ys / 70.0) + rng.normal(0, 3, (h, w)), 0, 255)
    return np.stack([arr, arr, arr], axis=-1).astype(np.uint8)


def paste(dst: np.ndarray, patch: np.ndarray, cx: int, cy: int) -> None:
    ph, pw = patch.shape[:2]
    x0, y0 = cx - pw // 2, cy - ph // 2
    dst[y0 : y0 + ph, x0 : x0 + pw] = patch


def render(patches: dict[str, np.ndarray], keys) -> np.ndarray:
    img = background()
    for key in keys:
        paste(img, patches[key], *POS[key])
    return img


def clicked(io: "FakeIO", key: str) -> list[tuple[int, int]]:
    cx, cy = POS[key]
    return [(x, y) for x, y in io.clicks if abs(x - cx) <= 3 and abs(y - cy) <= 3]


class FakeClock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += seconds


class FakeIO:
    def __init__(self, screens: dict[str, np.ndarray], after_create: str) -> None:
        self.rect = Rect(0, 0, W, H)
        self.screens = screens
        self.after_create = after_create
        self.state = "start"
        self.clicks: list[tuple[int, int]] = []
        self.typed: list[str] = []
        self.hotkeys: list[tuple[str, ...]] = []
        self._stop_after_clicks: int | None = None

    # -- GameIO ------------------------------------------------------------
    def attach(self) -> FoundWindow:
        return FoundWindow(hwnd=1, title="World of Warcraft", exe="wow.exe", rect=self.rect)

    def client_rect(self) -> Rect:
        return self.rect

    def focus(self) -> None:
        pass

    def screenshot(self) -> np.ndarray:
        return self.screens[self.state]

    def click(self, x: int, y: int) -> None:
        self.clicks.append((x, y))
        if (
            abs(x - POS["customize"][0]) <= 3
            and abs(y - POS["customize"][1]) <= 3
            and self.state == "start"
        ):
            self.state = "customize"
        elif abs(x - POS["create"][0]) <= 3 and abs(y - POS["create"][1]) <= 3:
            self.state = self.after_create
        elif abs(x - POS["error_accept"][0]) <= 3 and abs(y - POS["error_accept"][1]) <= 3:
            # Aceptar el aviso devuelve al juego a la pantalla de personalización.
            self.state = "customize"

    def type_text(self, text: str) -> None:
        self.typed.append(text)

    def hotkey(self, *keys: str) -> None:
        self.hotkeys.append(tuple(keys))

    def sleep(self, seconds: float) -> None:
        pass

    def stop_requested(self) -> bool:
        if self._stop_after_clicks is not None:
            return len(self.clicks) >= self._stop_after_clicks
        return False

    def cursor(self) -> tuple[int, int]:
        return 0, 0


class FakeSource:
    def __init__(self, state: str = "locked") -> None:
        self.state = state

    def latest(self):
        return SimpleNamespace(state=self.state)


@pytest.fixture()
def setup(tmp_path):
    keys = (*STANDARD, "alliance", "throttle", "name_taken", "error_accept")
    patches = {key: texture(*SIZES[key], seed=i + 1) for i, key in enumerate(keys)}
    cal = Calibration(window=WindowInfo(title="World of Warcraft", exe="wow.exe", client_w=W, client_h=H))
    for key in keys:
        w, h = SIZES[key]
        wide = key in {"lock", "alliance", "created", "throttle", "name_taken"}
        save_patch(tmp_path / "patches" / f"{key}.npy", patches[key])
        cal.targets[key] = Target(
            x_frac=POS[key][0] / W,
            y_frac=POS[key][1] / H,
            w=w,
            h=h,
            patch=f"patches/{key}.npy",
            threshold=0.86 if wide else 0.82,
            rx_frac=0.30 if wide else 0.06,
            ry_frac=0.03,
        )

    start_targets = ("horde", "race", "class", "customize")
    customize_targets = ("name", "name2", "create")
    screens = {
        "start": render(patches, start_targets),
        "customize": render(patches, customize_targets),
        "locked": render(patches, (*customize_targets, "lock", "error_accept")),
        "created": render(patches, ("created",)),
        "alliance": render(patches, (*customize_targets, "alliance", "error_accept")),
        "throttle": render(patches, (*customize_targets, "throttle", "error_accept")),
        "name_taken": render(patches, (*customize_targets, "name_taken", "error_accept")),
        "blank": background(),
    }
    return tmp_path, cal, patches, screens


def make_engine(tmp_path, cal, screens, after_create="created", source=None, cfg=None, events=None):
    io = FakeIO(screens, after_create)
    clock = FakeClock()
    engine = Engine(
        io=io,
        calibration=cal,
        config=cfg or Config(jitter_pct=0, settle_s=1.2, click_delay_s=0.05),
        source=source or FakeSource(),
        data_dir=tmp_path,
        on_event=(events.append if events is not None else None),
        clock=clock,
        sleeper=clock.sleep,
    )
    return engine, io, clock


# -- tests ---------------------------------------------------------------------


def test_creates_character_when_window_opens(setup) -> None:
    tmp_path, cal, _patches, screens = setup
    events = []
    engine, io, _clock = make_engine(tmp_path, cal, screens, after_create="created", events=events)

    engine.run(max_attempts=1)

    assert engine.created is True
    assert engine.finished_reason == "created"
    assert any(e.kind == "finished" and e.data.get("reason") == "created" for e in events)

    # Debe haber clicado horda, raza, clase, personalizar, nombre, segundo
    # nombre y crear.
    for key in ("horde", "race", "class", "customize", "name", "name2", "create"):
        assert any(
            abs(x - POS[key][0]) <= 3 and abs(y - POS[key][1]) <= 3 for x, y in io.clicks
        ), f"no clicó {key}: {io.clicks}"
    # Rellena los dos campos de nombre con nombres distintos.
    assert len(io.typed) == 2
    assert io.typed[0] and io.typed[1]
    assert io.typed[0] != io.typed[1]
    assert io.hotkeys.count(("ctrl", "a")) == 2


def test_keeps_trying_while_locked(setup) -> None:
    tmp_path, cal, _patches, screens = setup
    engine, io, clock = make_engine(tmp_path, cal, screens, after_create="locked")

    engine.run(max_attempts=2)

    assert engine.finished_reason == "limit"
    assert engine.attempts == 2
    assert engine.created is False
    assert len(io.clicks) == 12  # 8 el primer intento + 4 el segundo
    # Entre intentos debe esperar el intervalo configurado.
    assert clock.t > 30


def test_alliance_character_is_fatal(setup) -> None:
    tmp_path, cal, _patches, screens = setup
    engine, _io, _clock = make_engine(tmp_path, cal, screens, after_create="alliance")

    engine.run(max_attempts=5)

    assert engine.finished_reason == "alliance"
    assert engine.attempts == 1


def test_unknown_screen_stops_instead_of_clicking_blindly(setup) -> None:
    tmp_path, cal, _patches, screens = setup
    engine, _io, _clock = make_engine(tmp_path, cal, screens, after_create="blank")

    engine.run(max_attempts=5)

    assert engine.finished_reason == "unknown"
    assert engine.attempts == 1


def test_throttle_waits_and_keeps_going(setup) -> None:
    tmp_path, cal, _patches, screens = setup
    events = []
    engine, io, _clock = make_engine(tmp_path, cal, screens, after_create="throttle", events=events)

    engine.run(max_attempts=1)

    assert engine.finished_reason == "limit"
    assert any(e.kind == "result" and e.data.get("result") == "throttle" for e in events)
    assert len(io.clicks) == 8


def test_name_taken_tries_a_different_name(setup) -> None:
    tmp_path, cal, _patches, screens = setup
    engine, io, _clock = make_engine(tmp_path, cal, screens, after_create="name_taken")

    engine.run(max_attempts=2)

    assert engine.finished_reason == "limit"
    assert len(io.typed) == 4  # nombre y apellido por cada intento
    assert io.typed[0] != io.typed[1]  # los dos campos del intento 1 no coinciden
    assert io.typed[2] != io.typed[3]  # los dos campos del intento 2 no coinciden
    assert io.typed[0] != io.typed[2]  # el nombre cambia entre intentos
    assert io.typed[1] != io.typed[3]  # el apellido cambia entre intentos


def test_uses_configured_names_and_surnames(setup) -> None:
    tmp_path, cal, _patches, screens = setup
    cfg = Config(jitter_pct=0, settle_s=1.2, click_delay_s=0.05, names=["Thrall"], surnames=["Garrosh"])
    engine, io, _clock = make_engine(tmp_path, cal, screens, cfg=cfg)

    engine.run(max_attempts=1)

    assert io.typed == ["Thrall", "Garrosh"]


def test_strict_locate_does_not_use_expected_position(setup) -> None:
    """La comprobación no debe decir «encontrado» si la plantilla no se ve."""
    tmp_path, cal, _patches, screens = setup
    engine, _io, _clock = make_engine(tmp_path, cal, screens)
    engine._rect = Rect(0, 0, W, H)

    blank = background()
    assert engine._locate(blank, "horde", strict=True) is None
    assert engine._locate(blank, "horde") == POS["horde"]

    assert engine._locate(screens["start"], "horde", strict=True) is not None


def test_accepts_error_and_retries_from_customize_screen(setup) -> None:
    """Tras el error de bloqueo se acepta el aviso y no se repite el inicio."""
    tmp_path, cal, _patches, screens = setup
    engine, io, _clock = make_engine(tmp_path, cal, screens, after_create="locked")

    engine.run(max_attempts=2)

    # Un clic en «Aceptar» por cada aviso de bloqueo.
    assert len(clicked(io, "error_accept")) == 2
    # Horda/Raza/Clase/Personalizar solo se pulsan la primera vez.
    for key in ("horde", "race", "class", "customize"):
        assert len(clicked(io, key)) == 1, f"{key}: {clicked(io, key)}"
    # Pero sí vuelve a rellenar nombres y pulsar Crear en el segundo intento.
    assert len(clicked(io, "create")) == 2
    assert len(io.typed) == 4


def test_stop_request_stops_between_clicks(setup) -> None:
    tmp_path, cal, _patches, screens = setup
    engine, io, _clock = make_engine(tmp_path, cal, screens, after_create="locked")
    io._stop_after_clicks = 2

    engine.run(max_attempts=5)

    assert engine.finished_reason == "stopped"
    assert len(io.clicks) == 2


def test_interval_uses_open_state(setup) -> None:
    tmp_path, cal, _patches, screens = setup
    cfg = Config(jitter_pct=0, interval_open_s=6, interval_locked_s=30)
    engine, _io, _clock = make_engine(tmp_path, cal, screens, source=FakeSource("open"), cfg=cfg)

    assert engine._interval_for(FakeSource("open").latest()) == pytest.approx(6)
    assert engine._interval_for(FakeSource("locked").latest()) == pytest.approx(30)


def test_refuses_without_calibration(setup) -> None:
    tmp_path, _cal, _patches, screens = setup
    engine, io, _clock = make_engine(tmp_path, Calibration(), screens)

    engine.run(max_attempts=1)

    assert engine.finished_reason == "error"
    assert io.clicks == []


def test_name_generator_prefers_configured_names() -> None:
    gen = NameGenerator(["Thrall", "Garrosh"], seed=1)
    assert gen.next() == "Thrall"
    assert gen.next() == "Garrosh"
    generated = gen.next()
    assert 4 <= len(generated) <= 10
    assert generated[0].isupper()


def test_name_generator_is_unique() -> None:
    gen = NameGenerator(seed=42)
    names = {gen.next() for _ in range(60)}
    assert len(names) == 60


def test_surname_generator_prefers_configured_surnames() -> None:
    gen = NameGenerator(["Stonefang", "Ragehowl"], seed=7)
    assert gen.next() == "Stonefang"
    assert gen.next() == "Ragehowl"
    generated = gen.next()
    assert generated[0].isupper()
