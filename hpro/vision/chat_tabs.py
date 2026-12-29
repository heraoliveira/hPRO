"""As abas do chat: ele está aberto? Na Local? Pela cor de um pedaço pequeno, sem OCR (RN-172).

As medidas são do canto inferior direito, nas unidades do HUD (RN-133)."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .hud import hud_scale
from .motion import same_picture

OPEN_Y, SHUT_Y = 162, 33                 # altura das abas com o chat aberto e recolhido
LOCAL_X, BEFORE_X = 23.5, 176            # a Local é a última; antes da primeira conhecida só há cenário
ARROW = (6.5, 15)                        # a seta que abre o chat recolhido


@dataclass
class Tabs:
    open: bool
    local: bool                          # a do canto está escolhida
    more: bool                           # há uma aba além das de sempre
    strip: np.ndarray                    # o desenho das abas: só muda quando elas mudam
    spot: tuple[int, int]                # onde clicar na do canto
    arrow: tuple[int, int]

    def same(self, other: Tabs | None) -> bool:
        return other is not None and (self.open, self.more) == (other.open, other.more) \
            and same_picture(self.strip, other.strip, 0.04)


def _tab(img: np.ndarray, x: float, y: float, s: float) -> str:
    """on = aba escolhida (azul), off = outra (cinza), '' = não há aba ali."""
    h, w = img.shape[:2]
    cx, cy = w - x * s, h - y * s
    p = img[int(cy - 5 * s):int(cy + 5 * s), int(cx - 14 * s):int(cx + 14 * s)].reshape(-1, 3)
    if not p.size:
        return ""
    b, g, r = (float(v) for v in np.median(p, axis=0))
    letters = float((p.min(axis=1) > 120).mean())
    if not 0.02 < letters < 0.45 or not 45 < b < 95:
        return ""
    return "on" if b - r > 30 and g < b else "off" if 0 <= b - r < 24 and abs(g - r) < 9 else ""


def look(img: np.ndarray) -> Tabs | None:
    """None = as abas não estão à vista (coberto, entrando no jogo, HUD fora da tela)."""
    s = hud_scale(img)
    if s is None:
        return None
    h, w = img.shape[:2]
    for y in (OPEN_Y, SHUT_Y):
        if state := _tab(img, LOCAL_X, y, s):
            cy = h - y * s
            return Tabs(y == OPEN_Y, state == "on", bool(_tab(img, BEFORE_X, y, s)),
                        img[int(cy - 6 * s):int(cy + 6 * s), int(w - 145 * s):int(w - 4 * s)].copy(),
                        (int(w - LOCAL_X * s), int(cy)), (int(w - ARROW[0] * s), int(h - ARROW[1] * s)))
    return None


def chosen(img: np.ndarray, spot: tuple[int, int]) -> bool:
    s = hud_scale(img) or img.shape[1] / 1456
    return _tab(img, (img.shape[1] - spot[0]) / s, (img.shape[0] - spot[1]) / s, s) == "on"


def read(img: np.ndarray, y: int) -> list[tuple[str, tuple[int, int]]]:
    """Os nomes das abas e onde estão. É OCR: só quando elas mudam."""
    from .ocr import read_block
    s = hud_scale(img) or img.shape[1] / 1456
    top, left = max(0, int(y - 9 * s)), max(0, int(img.shape[1] - 420 * s))
    return [(t.strip(), (left + x, top + cy)) for t, (x, cy) in
            read_block(img[top:int(y + 9 * s), left:], max(0.75, min(1.5, 2.2 / s)))]
