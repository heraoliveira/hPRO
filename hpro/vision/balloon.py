"""O balão com reticências sobre a personagem enquanto a vara está na água (RN-182)."""
from __future__ import annotations

from functools import lru_cache

import cv2
import numpy as np

TALL, WIDE = 0.76, 0.98                # tamanho do balão, em tiles
ABOVE = 1.02                           # o centro dele, em tiles acima do centro do tile dela
LIKE = 0.72                            # semelhança mínima com o desenho


@lru_cache(maxsize=4)
def _drawing(tile: int) -> np.ndarray:
    """Balão claro de borda escura com três pontos, num fundo neutro. Só o contraste conta, não o brilho."""
    k = 4
    w, h = round(tile * WIDE) * k, round(tile * TALL) * k
    img = np.full((h, w), 110, np.uint8)
    b = round(0.04 * tile * k)
    for inset, tone in ((0, 45), (b, 240)):
        r = round(0.2 * tile * k)
        a, z = (inset, inset), (w - 1 - inset, h - 1 - inset)
        cv2.rectangle(img, (a[0] + r, a[1]), (z[0] - r, z[1]), tone, -1)
        cv2.rectangle(img, (a[0], a[1] + r), (z[0], z[1] - r), tone, -1)
        for x in (a[0] + r, z[0] - r):
            for y in (a[1] + r, z[1] - r):
                cv2.circle(img, (x, y), r, tone, -1)
    d = round(0.05 * tile * k)
    for i in (-1, 0, 1):
        x, y = w // 2 + round(i * 0.2 * tile * k), round(0.57 * h)
        cv2.rectangle(img, (x - d, y - d), (x + d, y + d), 20, -1)
    return cv2.resize(img, (w // k, h // k), interpolation=cv2.INTER_AREA)


def likeness(img: np.ndarray, pos: tuple[int, int], tile: float) -> float:
    """O quanto o que está sobre ela (em `pos`, o centro do tile) parece o balão, de 0 a 1."""
    want = _drawing(round(tile))
    h, w = want.shape
    room = round(0.3 * tile)
    x, y = round(pos[0] - w / 2) - room, round(pos[1] - ABOVE * tile - h / 2) - room
    if x < 0 or y < 0:
        return 0.0
    spot = img[y:y + h + 2 * room, x:x + w + 2 * room]
    if spot.shape[0] < h or spot.shape[1] < w:
        return 0.0
    score = cv2.matchTemplate(cv2.cvtColor(spot, cv2.COLOR_BGR2GRAY), want, cv2.TM_CCOEFF_NORMED)
    return max(0.0, float(np.nan_to_num(score).max()))


def fishing(img: np.ndarray, pos: tuple[int, int], tile: float) -> bool:
    return likeness(img, pos, tile) >= LIKE
