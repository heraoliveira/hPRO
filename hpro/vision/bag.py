"""A mochila aberta na batalha e as janelinhas de usar um item: em quem, e em que golpe."""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

import numpy as np

from ..items import BALLS, BagItem, ball_key, match_item, shop_item
from . import layout as L
from .battle import fit
from .layout import Anchor
from .ocr import read_block, read_boxes


def read_bag(img: np.ndarray, a: Anchor) -> list[BagItem]:
    """Itens visíveis no painel "Choose Item": nome + quantidade + ponto para clicar."""
    x1, y1, x2, y2 = a.rect(L.BAG)
    lines = sorted(read_block(img[y1:y2, x1:x2], fit(a, 2.0) if a.scale > 1.4 else 1.5), key=lambda t: t[1][1])
    out = []
    for i, (text, (cx, cy)) in enumerate(lines):
        name = match_item(text)
        if name is None and (k := ball_key(text)):
            name = BALLS[k]
        if name is None:
            continue
        qty = 1
        same = re.search(r"x\s*(\d+)\s*$", text.lower())
        if same:
            qty = int(same.group(1))
        for t2, (_, cy2) in ([] if same else lines[i + 1:i + 3]):
            m = re.search(r"x\s*(\d+)", t2.lower())
            if m and 0 < cy2 - cy < (y2 - y1) * 0.2:
                qty = int(m.group(1))
                break
        out.append(BagItem(name, qty, (x1 + cx, y1 + cy)))
    return out


@dataclass
class SelectPokemon:
    """Janela “Select Pokemon - <item>”: em quem usar. Ela abre em lugares diferentes."""
    slots: list[tuple[int, int]]
    close: tuple[int, int]


def find_select_pokemon(img: np.ndarray, a: Anchor, whole: bool = False) -> SelectPokemon | None:
    """`whole`: procura na tela toda (fora da batalha), menos no painel da equipe."""
    x1, y1, x2, y2 = (112 * a.scale, 0, img.shape[1], img.shape[0]) if whole else a.rect(L.POPUP_AREA)
    x1 = int(x1)
    x1, y1 = max(0, x1), max(0, y1)
    for text, (left, top, _, bottom) in read_boxes(img[y1:y2, x1:x2], fit(a, 1.0) if a.scale > 1.2 else 1.5):
        if text.lower().replace(" ", "").replace("é", "e").startswith("selectpok"):
            x, y, s = x1 + left, y1 + (top + bottom) / 2, a.scale
            return SelectPokemon([(round(x + (dx + L.SELECT_STEP * i) * s), round(y + dy * s))
                                  for i in range(6) for dx, dy in [L.SELECT_FIRST]],
                                 (round(x + L.SELECT_CLOSE * s), round(y)))
    return None


def find_move_in_popup(img: np.ndarray, a: Anchor, move_text: str) -> tuple[int, int] | None:
    """Depois do Ether: procura o nome do golpe na janelinha e devolve onde clicar."""
    x1, y1, x2, y2 = a.rect(L.POPUP_AREA)
    x1, y1 = max(0, x1), max(0, y1)
    want = move_text.lower().replace(" ", "")
    best, score = None, 0.0
    for text, (cx, cy) in read_block(img[y1:y2, x1:x2], fit(a, 1.5)):
        r = difflib.SequenceMatcher(None, want, text.lower().replace(" ", "")).ratio()
        if r > score:
            best, score = (x1 + cx, y1 + cy), r
    return best if score >= 0.7 else None


# ---------------------------------------------------------------- a mochila fora da batalha
# medidas a partir da borda esquerda da palavra “Search..” e da altura dela, nas unidades do HUD
PACK_X, PACK_MEDICINE = (128, -1), (128, 67)              # o X e a aba dos remédios
PACK_TABS = ((128, 23), (128, 45), PACK_MEDICINE)          # itens, bolas e remédios: onde fica o que se compra
PACK_LIST = (-172, 14, 104, 230)                          # onde ficam os itens: x1, y1, x2, y2


@dataclass
class Backpack:
    items: list[BagItem]
    close: tuple[int, int]
    medicine: tuple[int, int]
    middle: tuple[int, int]            # meio da lista, para rolar
    tabs: list[tuple[int, int]] = field(default_factory=list)      # as abas com coisas que se compram
    counts: dict[str, int] = field(default_factory=dict)           # {nome na loja: quantidade} à vista
    area: tuple[int, int, int, int] = (0, 0, 0, 0)                 # onde está a janela: a próxima leitura olha só ali
    list: tuple[int, int, int, int] = (0, 0, 0, 0)                 # ... e a lista, dentro dela
    side: tuple[int, int] = (0, 0)     # onde rolar sem que a dica de um item cubra os outros


def find_backpack_button(img: np.ndarray, s: float) -> tuple[int, int] | None:
    """O ícone da mochila, no menu do canto de baixo, achado pelo nome ao lado dele."""
    y0 = max(0, int(img.shape[0] - 230 * s))
    for text, (left, top, _, bottom) in read_boxes(img[y0:, :int(112 * s)], max(0.8, 2.1 / s)):
        if difflib.SequenceMatcher(None, "backpack", text.lower()).ratio() > 0.75:
            return max(1, round(left - 15 * s)), round(y0 + (top + bottom) / 2 - 7 * s)
    return None


def read_backpack(img: np.ndarray, s: float, area: tuple[int, int, int, int] | None = None) -> Backpack | None:
    """A mochila aberta no mapa, em duas colunas. None = não está aberta. `area`: onde ela estava na última leitura."""
    x0, y0, right, low = area or (int(112 * s), 0, img.shape[1], img.shape[0])
    boxes = [(t.strip(), (x0 + b[0], y0 + b[1], x0 + b[2], y0 + b[3]))
             for t, b in read_boxes(img[y0:low, x0:right], max(0.6, 1.6 / s))]
    head = next((b for t, b in boxes if t.lower().startswith("search")), None)
    if head is None:
        return None
    hx, hy = head[0], (head[1] + head[3]) / 2

    def at(dx: float, dy: float) -> tuple[int, int]:
        return round(hx + dx * s), round(hy + dy * s)
    (x1, y1), (x2, y2) = at(*PACK_LIST[:2]), at(*PACK_LIST[2:])
    inside = [(t, b) for t, b in boxes if x1 <= b[0] <= x2 and y1 <= b[1] and b[3] <= y2]
    items, counts = [], {}
    for text, b in inside:
        name, sold = match_item(text), shop_item(text)
        if name is None and sold is None:
            continue
        below = (re.fullmatch(r"x?\s*(\d+)", t.lower()) for t, q in inside
                 if abs(q[0] - b[0]) < 8 * s and 0 < q[1] - b[1] < 18 * s)
        qty = next((int(m[1]) for m in below if m), 1)
        if sold:
            counts[sold] = qty
        if name:
            items.append(BagItem(name, qty, (round((b[0] + b[2]) / 2), round((b[1] + b[3]) / 2))))
    return Backpack(items, at(*PACK_X), at(*PACK_MEDICINE), ((x1 + x2) // 2, (y1 + y2) // 2),
                    [at(*t) for t in PACK_TABS], counts,
                    (max(0, x1 - 8), max(0, at(0, -14)[1]), at(140, 0)[0], y2 + 8), (x1, y1, x2, y2),
                    at(108, (PACK_LIST[1] + PACK_LIST[3]) / 2))
