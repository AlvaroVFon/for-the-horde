"""Tests del recorte de parches en la calibración."""

from __future__ import annotations

import numpy as np

from for_the_horde.gameio import Rect, take_patch


def make_screen(w: int, h: int) -> np.ndarray:
    ys, xs = np.mgrid[0:h, 0:w]
    arr = (xs + ys) % 256
    return np.stack([arr, arr, arr], axis=-1).astype(np.uint8)


def test_take_patch_center() -> None:
    full = make_screen(800, 600)
    rect = Rect(0, 0, 800, 600)
    cap = take_patch(full, rect, (400, 300), (100, 40))
    assert cap is not None
    assert cap.patch.shape == (40, 100, 3)
    assert cap.center == (400, 300)
    assert cap.size == (100, 40)


def test_take_patch_with_window_offset() -> None:
    """La ventana puede estar en coordenadas negativas (segundo monitor)."""
    full = make_screen(800, 600)
    rect = Rect(-300, -200, 800, 600)  # la imagen empieza en (-300, -200)
    cap = take_patch(full, rect, (-300 + 100, -200 + 50), (60, 20))
    assert cap is not None
    assert cap.center == (-200, -150)
    assert cap.patch.shape[:2] == (20, 60)


def test_take_patch_clips_at_edge() -> None:
    full = make_screen(200, 200)
    rect = Rect(0, 0, 200, 200)
    cap = take_patch(full, rect, (5, 5), (100, 100))
    assert cap is not None
    assert cap.patch.shape[:2] == (55, 55)
    assert cap.center == (28, 28)


def test_take_patch_outside_returns_none() -> None:
    full = make_screen(100, 100)
    rect = Rect(0, 0, 100, 100)
    assert take_patch(full, rect, (500, 500), (20, 20)) is None
