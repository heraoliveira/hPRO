"""Desenha o ícone do hPRO (o irmão vermelho do HDeck) em hpro/assets/hpro.ico. Roda com `python tools/icone.py`."""
from __future__ import annotations

import struct
from pathlib import Path

import cv2
import numpy as np

SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
FINE = 8                          # cada ponto é a média de 8 x 8
TOP, MID, LOW = (255, 92, 92), (226, 32, 48), (120, 8, 26)       # do canto claro ao escuro (RGB)
RIM = (255, 158, 150)


def _rounded(n: int, inset: float, radius: float) -> np.ndarray:
    """Quadrado de cantos redondos, em medidas de 512."""
    k, m = n / 512, np.zeros((n, n), np.uint8)
    a, b, r = round(inset * k), round((512 - inset) * k) - 1, round(radius * k)
    cv2.rectangle(m, (a + r, a), (b - r, b), 255, -1)
    cv2.rectangle(m, (a, a + r), (b, b - r), 255, -1)
    for x in (a + r, b - r):
        for y in (a + r, b - r):
            cv2.circle(m, (x, y), r, 255, -1)
    return m


def _letter(n: int) -> np.ndarray:
    """O h minúsculo: haste, e o arco que desce em perna."""
    k, m = n / 512, np.zeros((n, n), np.uint8)

    def box(x1, y1, x2, y2, v=255):
        cv2.rectangle(m, (round(x1 * k), round(y1 * k)), (round(x2 * k) - 1, round(y2 * k) - 1), v, -1)
    cv2.circle(m, (round(262 * k), round(302 * k)), round(112 * k), 255, -1)
    box(0, 302, 512, 512, 0)                         # do arco, só a metade de cima
    box(150, 302, 374, 392)
    cv2.circle(m, (round(262 * k), round(302 * k)), round(44 * k), 0, -1)
    box(218, 302, 306, 392, 0)
    box(150, 116, 218, 392)
    return m


def draw(size: int) -> np.ndarray:
    """BGRA."""
    n = size * FINE
    y, x = np.mgrid[0:n, 0:n] / (n - 1)
    t = ((x + y) / 2)[..., None]
    top, mid, low = (np.array(c, float) for c in (TOP, MID, LOW))
    color = np.where(t < 0.55, top + (mid - top) * t / 0.55, mid + (low - mid) * (t - 0.55) / 0.45)
    rim = 0 if size < 32 else 8                      # no pequeno, a borda só borraria
    color[_rounded(n, rim, 108 - rim) == 0] = RIM
    color[_letter(n) > 0] = 255
    alpha = (_rounded(n, 0, 108) > 0)[..., None]
    area = cv2.resize((np.dstack([color * alpha, alpha * 255.0])).astype(np.float32), (size, size),
                      interpolation=cv2.INTER_AREA)
    rgb = area[..., :3] / np.maximum(area[..., 3:], 1) * 255
    return np.dstack([rgb[..., ::-1], area[..., 3]]).round().clip(0, 255).astype(np.uint8)


def ico(sizes=SIZES) -> bytes:
    pngs = [cv2.imencode(".png", draw(s))[1].tobytes() for s in sizes]
    head, at = struct.pack("<3H", 0, 1, len(sizes)), 6 + 16 * len(sizes)
    for s, png in zip(sizes, pngs, strict=True):
        head += struct.pack("<4B2H2I", s % 256, s % 256, 0, 0, 1, 32, len(png), at)
        at += len(png)
    return head + b"".join(pngs)


if __name__ == "__main__":
    out = Path(__file__).resolve().parent.parent / "hpro" / "assets"
    (out / "hpro.ico").write_bytes(ico())
    cv2.imwrite(str(out / "hpro.png"), draw(256))
    print(f"ícone gravado em {out}")
