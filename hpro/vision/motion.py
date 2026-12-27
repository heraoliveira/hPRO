"""Odometria visual: quanto o cenário andou entre dois frames (a câmera segue o personagem)."""
from __future__ import annotations

import cv2
import numpy as np

_SCALE = 0.5


def same_picture(a: np.ndarray | None, b: np.ndarray, part: float = 0.0004) -> bool:
    """As duas imagens são iguais aos olhos? `part`: fração de pixels que pode mudar de verdade."""
    if a is None or a.shape != b.shape:
        return False
    d = cv2.absdiff(a, b)
    if d.ndim == 3:
        d = d.max(axis=2)
    return int(cv2.countNonZero(cv2.threshold(d, 40, 1, cv2.THRESH_BINARY)[1])) <= part * d.size


def _prep(img: np.ndarray, blank=(), size: float = 0.0) -> np.ndarray:
    h, w = img.shape[:2]
    if blank and size:
        # a personagem fica parada na tela enquanto o cenário anda: apaga ela (e o Pokémon que a segue)
        img = img.copy()
        fill = img.reshape(-1, img.shape[2]).mean(axis=0) if img.ndim == 3 else float(img.mean())
        for x, y in blank:
            img[max(0, int(y - size * 1.2)):int(y + size * 0.8), max(0, int(x - size * 1.6)):int(x + size * 1.6)] = fill
    # recorta a área central do mundo (sem HUD/chat) e reduz
    roi = img[int(h * 0.12):int(h * 0.78), int(w * 0.12):int(w * 0.76)]
    g = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    g = cv2.resize(g, None, fx=_SCALE, fy=_SCALE, interpolation=cv2.INTER_AREA)
    return np.float32(g)


def world_shift(prev: np.ndarray, cur: np.ndarray, blank=(), size: float = 0.0) -> tuple[float, float, float]:
    """(dx, dy, confiança) do deslocamento do PERSONAGEM em pixels de tela.

    O cenário se move ao contrário do personagem, então invertemos o sinal. `blank`: pontos da tela
    (a personagem nas duas imagens) apagados antes, para ela não "segurar" a correlação em zero.
    """
    a, b = _prep(prev, blank, size), _prep(cur, blank, size)
    win = cv2.createHanningWindow((a.shape[1], a.shape[0]), cv2.CV_32F)
    (sx, sy), resp = cv2.phaseCorrelate(a, b, win)
    return -sx / _SCALE, -sy / _SCALE, float(resp)
