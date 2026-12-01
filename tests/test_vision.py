"""Tests de búsqueda de plantillas (NCC con NumPy)."""

from __future__ import annotations

import numpy as np
import pytest

from for_the_horde.vision import encode_png, find, resize_nearest, to_gray


def texture(w: int, h: int, seed: int = 0) -> np.ndarray:
    """Textura pseudoaleatoria (no plana) tipo interfaz."""
    rng = np.random.default_rng(seed)
    ys, xs = np.mgrid[0:h, 0:w]
    base = 128 + 60 * np.sin(xs / 7.0 + seed) * np.cos(ys / 11.0 + seed * 2)
    noise = rng.normal(0, 12, (h, w))
    arr = np.clip(base + noise, 0, 255).astype(np.uint8)
    return np.stack([arr, np.roll(arr, 2, axis=1), np.roll(arr, 4, axis=0)], axis=-1)


def canvas(w: int = 640, h: int = 480) -> np.ndarray:
    rng = np.random.default_rng(99)
    ys, xs = np.mgrid[0:h, 0:w]
    base = 40 + 20 * np.sin(xs / 90.0) + 15 * np.cos(ys / 70.0)
    noise = rng.normal(0, 4, (h, w))
    arr = np.clip(base + noise, 0, 255).astype(np.uint8)
    return np.stack([arr, arr, arr], axis=-1)


def paste(dst: np.ndarray, patch: np.ndarray, cx: int, cy: int) -> None:
    h, w = patch.shape[:2]
    x0, y0 = cx - w // 2, cy - h // 2
    dst[y0 : y0 + h, x0 : x0 + w] = patch


def test_find_exact_position() -> None:
    img = canvas()
    tpl = texture(80, 40, seed=3)
    paste(img, tpl, 300, 200)

    m = find(img, tpl, region=(200, 140, 400, 260), threshold=0.9)
    assert m is not None
    assert m.score > 0.98
    assert abs(m.x - 300) <= 1
    assert abs(m.y - 200) <= 1


def test_find_ignores_brightness_change() -> None:
    img = canvas()
    tpl = texture(70, 70, seed=7)
    paste(img, tpl, 150, 150)
    bright = np.clip(img.astype(np.int16) + 35, 0, 255).astype(np.uint8)

    m = find(bright, tpl, region=(80, 80, 220, 220), threshold=0.85)
    assert m is not None
    assert abs(m.x - 150) <= 1 and abs(m.y - 150) <= 1


def test_find_returns_none_when_missing() -> None:
    img = canvas()
    tpl = texture(64, 64, seed=11)
    assert find(img, tpl, region=(0, 0, 640, 480), threshold=0.85) is None


def test_find_respects_region() -> None:
    img = canvas()
    tpl = texture(50, 50, seed=5)
    paste(img, tpl, 500, 400)
    # Buscando lejos no debe encontrarlo.
    assert find(img, tpl, region=(0, 0, 200, 200), threshold=0.8) is None
    # Y en la zona buena sí.
    assert find(img, tpl, region=(400, 300, 600, 480), threshold=0.8) is not None


def test_find_large_template_downscales() -> None:
    """Los mensajes de error son plantillas grandes: deben seguir funcionando."""
    img = canvas(900, 300)
    tpl = texture(620, 56, seed=13)
    paste(img, tpl, 450, 150)

    m = find(img, tpl, region=(100, 60, 800, 240), threshold=0.82)
    assert m is not None
    assert abs(m.x - 450) <= 6  # con reducción la precisión baja un poco
    assert abs(m.y - 150) <= 6


def test_find_empty_template_area() -> None:
    img = canvas()
    assert find(img, np.zeros((2, 2, 3), dtype=np.uint8), threshold=0.8) is None


def test_to_gray() -> None:
    rgb = np.array([[[255, 255, 255], [0, 0, 0]]], dtype=np.uint8)
    gray = to_gray(rgb)
    assert gray.shape == (1, 2)
    assert gray[0, 0] == pytest.approx(255.0, abs=0.5)
    assert gray[0, 1] == pytest.approx(0.0, abs=0.5)


def test_resize_nearest_shape() -> None:
    arr = np.arange(20, dtype=np.uint8).reshape(4, 5)
    out = resize_nearest(arr, 10, 8)
    assert out.shape == (8, 10)
    assert out[0, 0] == arr[0, 0]


def test_encode_png_is_valid() -> None:
    data = encode_png(texture(10, 6, seed=1))
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    assert data.endswith(b"IEND\xaeB`\x82")
