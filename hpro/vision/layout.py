"""Posições dos elementos da janela de batalha.

Todas as coordenadas são relativas ao canto superior esquerdo do logo (pokébolas + estrela)
da janela de batalha, medidas numa tela de referência. Em tempo de execução o logo é
localizado por template matching em várias escalas, e tudo é escalado junto.
"""
from __future__ import annotations

from dataclasses import dataclass

Rect = tuple[int, int, int, int]  # x1, y1, x2, y2 (relativos ao logo, escala de referência)
Point = tuple[int, int]

TITLE: Rect = (87, 18, 582, 45)            # "Jogador VS. Wild Rattata"
ENEMY_LABEL: Rect = (10, 60, 132, 74)      # "Rattata  Lv 2"
ENEMY_HP: Rect = (11, 75, 124, 81)
SHINY_MARK: Rect = (-4, 56, 30, 76)        # "S" dourado à esquerda do nome (shiny)
CAUGHT_MARK: Rect = (120, 79, 140, 97)     # pokébola sob o nível = espécie já capturada (o jogo informa)
ENEMY_STATUS: Rect = (106, 51, 126, 61)   # selo PAR/SLP/PSN acima do nível
OWN_NAME: Rect = (302, 247, 372, 260)
OWN_LABEL: Rect = (302, 247, 419, 260)
OWN_HP: Rect = (304, 262, 417, 268)
PANEL_TITLE: Rect = (437, 216, 573, 240)   # "Choose Attack" / "Choose Pokemon"
BAG: Rect = (437, 46, 573, 214)            # lista "Choose Item": a 1ª linha fica logo abaixo do título
MESSAGE: Rect = (4, 303, 425, 346)         # caixa de mensagem sob a arena

MOVE_STEP = 42
MOVE_NAME: Rect = (437, 53, 573, 67)
MOVE_PP: Rect = (532, 68, 573, 82)
MOVE_CLICK: Point = (505, 67)

BUTTONS: dict[str, Point] = {
    "fight": (472, 273),
    "pokemon": (537, 273),
    "items": (472, 326),
    "run": (537, 326),
}
BUTTON_HALF = (16, 10)

# grade 2x3 da aba "Choose Pokemon"
PARTY_SLOTS: list[Point] = [(469, 76), (540, 76), (469, 126), (540, 126), (469, 176), (540, 176)]
PARTY_SLOT_HALF = (16, 16)


def move_rects(i: int) -> tuple[Rect, Rect, Point]:
    dy = MOVE_STEP * i
    n, p, c = MOVE_NAME, MOVE_PP, MOVE_CLICK
    return (n[0], n[1] + dy, n[2], n[3] + dy), (p[0], p[1] + dy, p[2], p[3] + dy), (c[0], c[1] + dy)


@dataclass(frozen=True)
class Anchor:
    x: int
    y: int
    scale: float

    def rect(self, r: Rect) -> Rect:
        s = self.scale
        return (round(self.x + r[0] * s), round(self.y + r[1] * s),
                round(self.x + r[2] * s), round(self.y + r[3] * s))

    def point(self, p: Point) -> Point:
        return round(self.x + p[0] * self.scale), round(self.y + p[1] * self.scale)

# janela "Select Pokemon - <item>" que abre ao usar poção/Ether (as medidas são a partir do título dela)
SELECT_FIRST: Point = (41, 46)           # 1º Pokémon, a partir do começo do título
SELECT_STEP = 48.3
SELECT_CLOSE = 318                       # o X, na linha do título
POPUP_AREA: Rect = (0, 46, 640, 350)     # onde as janelinhas do item abrem
