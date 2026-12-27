"""A ficha de um Pokémon, que o jogo abre ao clicar nele no painel da equipe: golpes, PP e onde fechar."""
from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np

from ..gamedata import get_data
from .hud import REF_W, last_scale

# medidas a partir do centro da palavra “Moves” (as mesmas unidades do HUD)
ROWS = (-20, 6, 188, 76)               # onde ficam os quatro golpes: x1, y1, x2, y2
CLOSE = (298, -132)                    # o X, no canto de cima
TITLE = (-62, -142, 64, -119)          # nome e nível
STATS = {"atk": 0, "spa": 36}          # em que altura fica cada atributo
STAT_X = (236, 294)


@dataclass
class Summary:
    moves: dict[str, int | None]       # {golpe: PP}
    close: tuple[int, int]
    at: tuple[float, float]            # centro da palavra “Moves”: a próxima ficha abre no mesmo lugar
    pokemon: str | None = None
    attack: tuple[int, int] | None = None      # (Atk., Sp. Atk.) de agora


def read_attack(img: np.ndarray, card: Summary) -> tuple[str | None, tuple[int, int] | None]:
    """(espécie, (Atk., Sp. Atk.)) da ficha aberta, do jeito que ele está agora: nível, natureza, IV e EV já contam."""
    from .ocr import read_line
    s, (cx, cy) = last_scale(img.shape), card.at

    def text(x1: float, y1: float, x2: float, y2: float, zoom: float) -> str:
        x1, y1, x2, y2 = (max(0, round(c + v * s)) for c, v in ((cx, x1), (cy, y1), (cx, x2), (cy, y2)))
        return read_line(img[y1:y2, x1:x2], max(1.0, zoom / s))
    name = re.match(r"[^\W\d_][\w .'♀♂-]*", text(*TITLE, 2.0).strip())
    out = []
    for y in STATS.values():
        # o valor, o IV (sempre 2 algarismos, até 31) e o EV (sempre 3, até 255), colados pelo OCR
        m = re.fullmatch(r"(\d{1,3})(\d\d)(\d{3})", re.sub(r"\D", "", text(STAT_X[0], y - 7, STAT_X[1], y + 7, 3.0)))
        out.append(int(m[1]) if m and int(m[2]) <= 31 and int(m[3]) <= 255 else 0)
    return get_data().find_pokemon(name[0]) if name else None, (out[0], out[1]) if all(out) else None


def read_summary(img: np.ndarray, at: tuple[float, float] | None = None) -> Summary | None:
    """None = não há ficha aberta (ou ainda está abrindo). `at`: olha só ali (a tela toda leva alguns segundos)."""
    from .ocr import read_boxes
    h, w = img.shape[:2]
    s = last_scale(img.shape)
    size = max(0.6, min(1.5, 1.7 * 1920 / REF_W / s))
    x0, y0, x9, y9 = 0, 0, w, h              # ela abre onde foi deixada, até por cima do painel da equipe
    if at is not None:
        x0, y0 = max(0, int(at[0] - 30 * s)), max(0, int(at[1] - 14 * s))
        x9, y9 = int(at[0] + (ROWS[2] + 6) * s), int(at[1] + ROWS[3] * s)
    if x9 - x0 < 20 or y9 - y0 < 20:
        return None
    boxes = [(t, (x0 + b[0], y0 + b[1], x0 + b[2], y0 + b[3])) for t, b in read_boxes(img[y0:y9, x0:x9], size)]
    head = next((b for t, b in boxes if t.strip().lower() == "moves"), None)
    if head is None:
        return None
    cx, cy = (head[0] + head[2]) / 2, (head[1] + head[3]) / 2
    x1, y1, x2, y2 = cx + ROWS[0] * s, cy + ROWS[1] * s, cx + ROWS[2] * s, cy + ROWS[3] * s
    rows: list[tuple[float, str]] = []
    for t, b in sorted(boxes, key=lambda e: e[1][0]):
        y = (b[1] + b[3]) / 2
        if not (x1 <= (b[0] + b[2]) / 2 <= x2 and y1 <= y <= y2):
            continue
        near = next((i for i, (ry, _) in enumerate(rows) if abs(ry - y) < 6 * s), None)
        if near is None:
            rows.append((y, t))
        else:
            rows[near] = (rows[near][0], rows[near][1] + " " + t)
    moves: dict[str, int | None] = {}
    data = get_data()
    for _, text in sorted(rows):
        m = re.search(r"(\d{1,2})\s*/\s*\d{1,2}\s*$", text)
        move = data.find_move(text[:m.start()] if m else re.sub(r"[\d/ ]+$", "", text))
        if move or m:                                # golpe com PP e nome que não entendi: fica o aviso de que existe
            moves[move.name if move else f"?{text}"] = int(m.group(1)) if m else None
    close = round(cx + CLOSE[0] * s), round(cy + CLOSE[1] * s)
    return Summary(moves, close, (cx, cy)) if moves else None
