"""As janelas de mensagem privada, “MSG - Fulano”: onde estão, de quem são e o que está escrito (RN-171)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from .hud import hud_scale, last_scale

DRAWN_AT = 1.844                       # tamanho do HUD na tela de onde saíram os desenhos
WIDE, TALL = 250, 150                  # a janela, nas unidades do HUD
ARROW = 18.5                           # do ✕ até a seta que recolhe e abre, para a esquerda
MOST = 4                               # janelas lidas de uma vez
_TITLE = re.compile(r"M[S5]G\s*[-–—_.:]*\s*([A-Za-z0-9_]{2,20})")
_CLOCK = re.compile(r"^\s*\[?\d{1,2}:\d{2}")


@dataclass
class Private:
    name: str
    lines: list[str] = field(default_factory=list)
    open: bool = True                        # False = recolhida: só o título
    arrow: tuple[int, int] | None = None     # onde clicar para abrir
    field: tuple[int, int] | None = None     # o meio do “Click here to chat.”: onde clicar para escrever


@lru_cache(maxsize=1)
def _sheet() -> np.ndarray:
    raw = np.frombuffer((Path(__file__).parent.parent / "assets" / "privada.png").read_bytes(), np.uint8)
    return cv2.imdecode(raw, cv2.IMREAD_GRAYSCALE)


def _find(gray: np.ndarray, want: np.ndarray, least: float, most: int) -> list[tuple[int, int]]:
    """Os cantos de onde `want` aparece, do mais parecido para o menos."""
    if gray.shape[0] < want.shape[0] or gray.shape[1] < want.shape[1]:
        return []
    score = np.nan_to_num(cv2.matchTemplate(gray, want, cv2.TM_CCOEFF_NORMED))
    out = []
    h, w = want.shape
    while len(out) < most:
        _, best, _, (x, y) = cv2.minMaxLoc(score)
        if best < least:
            break
        out.append((x, y))
        score[max(0, y - h):y + h, max(0, x - w):x + w] = 0
    return out


def read(img: np.ndarray, ocr=None) -> list[Private]:
    """As janelas de mensagem privada abertas nesta tela. Sem nenhuma, não há OCR."""
    s = hud_scale(img) or last_scale(img.shape)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    k = DRAWN_AT / s                                   # procura no tamanho em que foi desenhado
    if abs(k - 1) > 0.02:
        gray = cv2.resize(gray, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_LINEAR)
    title, cross = _sheet()[:18, :48], _sheet()[:30, 50:79]
    spots = _find(gray, title, 0.75, MOST)
    if not spots:
        return []
    if ocr is None:
        from .ocr import read_block as ocr
    big = max(0.5, min(1.5, DRAWN_AT / s))
    out = []
    for x, y in spots:
        left, top = round(x / k), round(y / k)
        strip = img[max(0, round(top - 4 * s)):round(top + 14 * s), max(0, round(left - 4 * s)):round(left + 205 * s)]
        m = _TITLE.search(" ".join(t for t, _ in ocr(strip, big)))
        if not m:
            continue
        right = gray[max(0, y - 16):y + 34, x + 48:x + round((WIDE + 60) * DRAWN_AT)]
        close = _find(right, cross, 0.7, 1)
        arrow = None
        if close:
            cx, cy = x + 48 + close[0][0] + 14, max(0, y - 16) + close[0][1] + 15
            arrow = round(cx / k - ARROW * s), round(cy / k)
        body = img[round(top + 15 * s):round(top + TALL * s), max(0, round(left - 7 * s)):round(left + (WIDE - 22) * s)]
        rows = ocr(body, big) if body.size else []
        lines, seen = _lines(rows, s)
        spot = next((at for text, at in rows if _here(text)), None)
        out.append(Private(m[1], lines, seen, arrow, spot and (
            max(0, round(left - 7 * s)) + spot[0], round(top + 15 * s) + spot[1])))
    return out


def _here(text: str) -> bool:
    return "clickhere" in text.replace(" ", "").lower()


def entry(img: np.ndarray, at: tuple[int, int]) -> np.ndarray:
    """O campo de escrever de uma janela, em volta do “Click here to chat.”"""
    s = hud_scale(img) or last_scale(img.shape)
    (x, y), h, w = at, *img.shape[:2]
    return img[max(0, int(y - 5 * s)):min(h, int(y + 5 * s)), max(0, int(x - 40 * s)):min(w, int(x + 40 * s))].copy()


def _lines(rows: list, s: float) -> tuple[list[str], bool]:
    """(as mensagens, a janela está aberta?). Mensagem comprida ocupa mais de uma linha: junta."""
    rows = sorted(rows, key=lambda r: r[1][1])
    out: list[str] = []
    seen = False
    for text, _ in rows:
        if _here(text):                                        # o campo de escrever: daqui para baixo não é dela
            return out, True
        if _CLOCK.match(text):
            out.append(text)
            seen = True
        elif out:
            out[-1] += " " + text
    return out, seen
