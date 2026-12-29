"""Os números de nível do jogo, lidos algarismo por algarismo (RN-162).

O leitor de texto comum (OCR) serve para frases, e engolia algarismos: “42” saía “4”, e a decisão seguinte derrubava
quem era para capturar. As letras do jogo são sempre o mesmo desenho, branco com contorno preto, em tamanho conhecido:
cada lugar depois do “Lv.” é comparado com os dez algarismos. Ou é claramente um deles, ou está claramente vazio. No
meio do caminho não há palpite: a resposta é None, e quem chamou olha de novo."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from .hud import FIRST, SLOTS, STEP, hud_scale

ASSETS = Path(__file__).resolve().parent.parent / "assets"
UNIT = 6                          # pixels por unidade do HUD na comparação (os desenhos de assets/digitos.png)
LV_W, CELL_W = 68, 34             # largura dos desenhos: “Lv.” e cada algarismo
PITCH, ONES = 33, 25              # de um algarismo ao próximo; no “11” a letra do jogo cola os dois
AFTER_LV = 77                     # do “Lv.” branco ao primeiro algarismo
PANEL_FIRST = 68                  # onde começa o primeiro no recorte do painel da equipe (ali o “Lv.” é amarelo)
SURE, EMPTY = 0.82, 0.66          # nas telas dela: algarismo de verdade, 0,91 ou mais; outra coisa, 0,58 ou menos
CLEAR = 0.05                      # quanto o melhor algarismo tem de ganhar do segundo
SMALLEST = 1.2                    # menor que isto as letras se desmancham: não lê (o menor HUD numa tela de 1920 é 1,3)
SLACK = 5                         # folga na posição, em pixels da comparação


@lru_cache(maxsize=1)
def _shapes() -> tuple[tuple[np.ndarray, np.ndarray], list[tuple[np.ndarray, np.ndarray]]]:
    """(“Lv.”, [de 0 a 9]), cada um (desenho, peso). O peso cobre a letra e o contorno: a arena atrás não conta."""
    raw = cv2.imdecode(np.frombuffer((ASSETS / "digitos.png").read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)
    sheet = raw.astype(np.float32) / 255

    def pair(shape: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        near = cv2.dilate((shape > 0.5).astype(np.float32), np.ones((7, 7)))
        return shape.copy(), cv2.GaussianBlur(near, (3, 3), 0) + 1e-4
    return pair(sheet[:, :LV_W]), [pair(sheet[:, LV_W + CELL_W * d:LV_W + CELL_W * (d + 1)]) for d in range(10)]


def _white(img: np.ndarray, scale: float) -> np.ndarray:
    """O quanto cada ponto é branco (0 a 1), no tamanho da comparação."""
    big = cv2.resize(img, None, fx=UNIT / scale, fy=UNIT / scale, interpolation=cv2.INTER_CUBIC)
    return np.clip((big.min(axis=2).astype(np.float32) - 40) / 190, 0, 1)


def _likeness(img: np.ndarray, shape: np.ndarray, weight: np.ndarray) -> np.ndarray:
    """Correlação (até 1) do desenho com cada posição, contando só onde ele tem peso."""
    n = float(weight.sum())
    t = (shape - float((shape * weight).sum()) / n) * weight
    mean, square = (cv2.matchTemplate(p, weight, cv2.TM_CCORR) for p in (img, img * img))
    spread = np.maximum(square - mean * mean / n, 1e-3)
    return cv2.matchTemplate(img, t, cv2.TM_CCORR) / np.sqrt(spread * float((t * t / weight).sum()))


def _blank(white: np.ndarray, row: int, x: int) -> bool:
    """O lugar está mesmo vazio? Não parecer com nenhum algarismo não basta: um borrado também não parece. Vazio é bem
    mais escuro que o algarismo de antes (noite, painel) ou, claro como a areia de dia, não tem o contorno preto."""
    here, before = (white[row + 8:row + 48, max(0, at):at + CELL_W - 2] for at in (x + 2, x - PITCH + 2))
    if not here.size or not before.size:
        return False
    bright = np.percentile(here, 97) / max(float(np.percentile(before, 97)), 0.01)
    return bool(bright < 0.5 or bright < 0.85 and (here < 0.1).mean() < 0.15)


def read_level(img: np.ndarray, scale: float, first: int | None = None) -> int | None:
    """O nível num recorte do HUD. `scale`: pixels por unidade. `first`: onde começa o número; None = depois do “Lv.”.

    None = não há certeza de cada algarismo e de quantos são."""
    lv, shapes = _shapes()
    if img.size == 0 or scale < SMALLEST:
        return None
    white = _white(img, scale)
    if white.shape[0] < lv[0].shape[0] or white.shape[1] < LV_W + CELL_W:
        return None
    row = None
    if first is None:
        _, score, _, (x, row) = cv2.minMaxLoc(_likeness(white, *lv))
        if score < 0.6:
            return None
        first = x + AFTER_LV
    width = white.shape[1]
    white = cv2.copyMakeBorder(white, 0, 0, 0, CELL_W, cv2.BORDER_REPLICATE)
    maps = np.stack([_likeness(white, s, w) for s, w in shapes])
    digits = ""
    x = first
    for _ in range(4):
        low = 0 if row is None else max(0, row - SLACK)

        def look(at: int, low: int = low, row: int | None = row) -> np.ndarray:
            return maps[:, low:None if row is None else row + SLACK + 1, max(0, at - SLACK):at + SLACK + 1]
        if digits.endswith("1") and look(x - PITCH + ONES)[1].max(initial=0) >= SURE:
            x += ONES - PITCH
        spot = look(x)
        if spot.size == 0:
            return None
        best = spot.reshape(10, -1).max(axis=1)
        top, second = np.sort(best)[::-1][:2]
        if top <= EMPTY and digits and x + CELL_W // 2 <= width and _blank(white, row, x):
            break
        if top < SURE or top - second < CLEAR:
            return None
        digit = int(best.argmax())
        digits += str(digit)
        y, dx = np.unravel_index(int(spot[digit].argmax()), spot[digit].shape)
        x, row = max(0, x - SLACK) + int(dx) + PITCH, low + int(y)         # o próximo sai de onde este está de verdade
    return int(digits) if digits and digits[0] != "0" and int(digits) <= 100 else None


def party_levels(img: np.ndarray) -> list[int | None]:
    """O nível de cada um da equipe, no painel do canto: está sempre à vista, até na batalha."""
    s = hud_scale(img)
    if s is None:
        return [None] * SLOTS
    out = []
    for i in range(SLOTS):
        y = FIRST + STEP * i
        out.append(read_level(img[max(0, round((y - 6) * s)):round((y + 9) * s), round(20 * s):round(46 * s)], s,
                              PANEL_FIRST))
    return out
