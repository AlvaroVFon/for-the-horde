"""Búsqueda de plantillas en pantalla sin OpenCV (solo NumPy).

El motor busca un recorte (la "plantilla", capturado durante la calibración)
dentro de una región de la captura de pantalla, usando correlación cruzada
normalizada (NCC). Es robusto a cambios de brillo/contraste y no necesita
dependencias nativas, así que funciona igual en Windows y en macOS.

Optimizaciones:
  * La búsqueda se limita a una región alrededor de la posición esperada
    (la que se guardó al calibrar), no a toda la pantalla.
  * Las plantillas grandes (mensajes de error) se reducen automáticamente
    antes de correlacionar: se pierde precisión de 2-3 px, que es de sobra.
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np

__all__ = [
    "Match",
    "to_gray",
    "find",
    "resize_nearest",
    "encode_png",
    "save_patch",
    "load_patch",
]

# Por encima de este área (px²) la plantilla se reduce antes de buscar.
_MAX_TEMPLATE_AREA = 6000


@dataclass(frozen=True)
class Match:
    """Coincidencia encontrada. Coordenadas en el sistema de la imagen de entrada."""

    score: float
    x: float  # centro
    y: float
    w: int
    h: int

    @property
    def center(self) -> tuple[float, float]:
        return self.x, self.y


def to_gray(img: np.ndarray) -> np.ndarray:
    a = np.asarray(img)
    if a.ndim == 2:
        return a.astype(np.float32, copy=False)
    a = a[..., :3].astype(np.float32, copy=False)
    return a[..., 0] * 0.299 + a[..., 1] * 0.587 + a[..., 2] * 0.114


def resize_nearest(img: np.ndarray, new_w: int, new_h: int) -> np.ndarray:
    """Redimensionado por vecino más cercano (suficiente para plantillas)."""
    new_w = max(1, int(new_w))
    new_h = max(1, int(new_h))
    if img.shape[0] == new_h and img.shape[1] == new_w:
        return img
    ys = np.minimum((np.arange(new_h) * (img.shape[0] / new_h)).astype(np.int64), img.shape[0] - 1)
    xs = np.minimum((np.arange(new_w) * (img.shape[1] / new_w)).astype(np.int64), img.shape[1] - 1)
    return img[ys][:, xs]


def _ncc_map(search: np.ndarray, tpl: np.ndarray) -> np.ndarray:
    """Mapa de NCC (float32) de `tpl` sobre `search`, ambos en gris.

    El numerador se calcula con correlación por FFT y la desviación típica de
    cada ventana con imágenes integrales: O(N log N) en vez de O(N·plantilla).
    """
    h, w = tpl.shape
    H, W = search.shape
    oh, ow = H - h + 1, W - w + 1
    if oh <= 0 or ow <= 0:
        return np.zeros((0, 0), dtype=np.float32)

    img = np.ascontiguousarray(search, dtype=np.float64)
    t = tpl.astype(np.float64)
    t = t - t.mean()
    t_norm = float(np.sqrt(float((t * t).sum())))
    if t_norm < 1e-6:  # plantilla plana: no hay nada que buscar
        return np.zeros((oh, ow), dtype=np.float32)

    # Numerador: correlación cruzada (válida) vía FFT.
    spec = np.fft.rfft2(img)
    tspec = np.fft.rfft2(t, s=(H, W))
    corr = np.fft.irfft2(spec * np.conj(tspec), s=(H, W))
    num = corr[:oh, :ow]

    # Denominador: suma y suma de cuadrados de cada ventana (imágenes integrales).
    ones_pad = ((1, 0), (1, 0))
    ii = np.pad(img.cumsum(axis=0).cumsum(axis=1), ones_pad)
    ii2 = np.pad((img * img).cumsum(axis=0).cumsum(axis=1), ones_pad)
    ys = np.arange(oh)[:, None]
    xs = np.arange(ow)[None, :]
    s1 = ii[ys + h, xs + w] - ii[ys, xs + w] - ii[ys + h, xs] + ii[ys, xs]
    s2 = ii2[ys + h, xs + w] - ii2[ys, xs + w] - ii2[ys + h, xs] + ii2[ys, xs]
    n = float(h * w)
    var = np.maximum(s2 - (s1 * s1) / n, 0.0)
    den = np.sqrt(var) * t_norm

    return np.divide(num, den, out=np.zeros_like(num), where=den > 1e-9).astype(np.float32)


def _auto_factor(template_area: int) -> int:
    factor = int(round(np.sqrt(template_area / _MAX_TEMPLATE_AREA)))
    return max(1, min(4, factor))


def find(
    screen: np.ndarray,
    template: np.ndarray,
    region: tuple[float, float, float, float] | None = None,
    threshold: float = 0.80,
) -> Match | None:
    """Busca `template` en `screen` dentro de `region` = (x0, y0, x1, y1).

    Devuelve la mejor coincidencia si supera `threshold`, o None.
    Las coordenadas del resultado son absolutas dentro de `screen`.
    """
    gray = to_gray(screen)
    tpl = to_gray(template)
    th, tw = tpl.shape
    if th < 3 or tw < 3:
        return None

    H, W = gray.shape
    if region is None:
        x0, y0, x1, y1 = 0, 0, W, H
    else:
        x0, y0, x1, y1 = region

    x0 = int(max(0, min(W - 1, x0)))
    y0 = int(max(0, min(H - 1, y0)))
    x1 = int(max(x0 + 1, min(W, x1)))
    y1 = int(max(y0 + 1, min(H, y1)))

    crop = gray[y0:y1, x0:x1]
    if crop.shape[0] < th or crop.shape[1] < tw:
        return None

    factor = _auto_factor(th * tw)
    if factor > 1:
        crop_s = resize_nearest(crop, crop.shape[1] // factor, crop.shape[0] // factor)
        tpl_s = resize_nearest(tpl, tw // factor, th // factor)
    else:
        crop_s, tpl_s = crop, tpl

    scores = _ncc_map(np.ascontiguousarray(crop_s, dtype=np.float32), tpl_s)
    if scores.size == 0:
        return None

    idx = int(np.argmax(scores))
    best = float(scores.flat[idx])
    if best < threshold:
        return None

    oy, ox = divmod(idx, scores.shape[1])
    sh, sw = tpl_s.shape
    # Centro en coordenadas del recorte original.
    cx = (ox + sw / 2.0) * factor
    cy = (oy + sh / 2.0) * factor
    return Match(
        score=best,
        x=x0 + cx,
        y=y0 + cy,
        w=int(round(sw * factor)),
        h=int(round(sh * factor)),
    )


# --------------------------------------------------------------------------
# Persistencia de recortes (PNG para mirarlos a ojo + NPY para cargarlos)
# --------------------------------------------------------------------------


def encode_png(img: np.ndarray) -> bytes:
    """Codifica una imagen RGB/RGBA uint8 como PNG (sin dependencias)."""
    a = np.ascontiguousarray(img)
    if a.dtype != np.uint8:
        a = np.clip(a, 0, 255).astype(np.uint8)
    if a.ndim == 2:
        a = np.stack([a, a, a], axis=-1)
    color_type = 2
    if a.shape[2] == 4:
        color_type = 6
    elif a.shape[2] == 3:
        color_type = 2
    else:
        raise ValueError("se esperaba una imagen RGB o RGBA")

    h, w = a.shape[:2]
    raw = b"".join(b"\x00" + a[y].tobytes() for y in range(h))

    def chunk(tag: bytes, payload: bytes) -> bytes:
        body = tag + payload
        return (
            struct.pack(">I", len(payload))
            + body
            + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, color_type, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 6))
        + chunk(b"IEND", b"")
    )


def save_patch(path: Path, img: np.ndarray) -> None:
    """Guarda el recorte como .npy y un .png al lado para inspección manual."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    np.save(path, np.ascontiguousarray(img))
    try:
        path.with_suffix(".png").write_bytes(encode_png(img))
    except Exception:
        pass


def load_patch(path: Path) -> np.ndarray:
    arr = np.load(Path(path), allow_pickle=False)
    if arr.ndim not in (2, 3):
        raise ValueError(f"recorte inválido: {path}")
    return arr
