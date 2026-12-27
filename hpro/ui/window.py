"""Miudezas do tkinter usadas no HUD inteiro: atualizar sem redesenhar, quebrar texto e caber no monitor."""
from __future__ import annotations

import re

SIZE, MIN_SIZE = (1140, 800), (1000, 680)
MAXIMIZED = "max:"                         # prefixo da posição guardada com o HUD maximizado


def put(widget, **values) -> None:
    """Muda só o que mudou: cada `configure` faz o Tk redesenhar, mesmo com o valor igual."""
    old = widget.__dict__.setdefault("_shown", {})
    new = {k: v for k, v in values.items() if old.get(k) != v}
    if new:
        old.update(new)
        widget.configure(**new)


def wrap(label) -> None:
    """O texto quebra na largura que o rótulo tem (largura fixa cortava ou sobrava)."""
    label.bind("<Configure>", lambda e: label.configure(wraplength=max(120, e.width - 6)), add="+")


def fit(geometry: str, areas: list[tuple[int, int, int, int]]) -> str:
    """Tamanho e lugar guardados, corrigidos para o HUD caber inteiro no monitor em que estava.

    `areas`: monitores (esquerda, topo, direita, base). Sem isso, um HUD fechado maximizado voltava do tamanho da
    tela mas deslocado, com o botão Iniciar do lado de fora."""
    m = re.fullmatch(r"(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", geometry.strip())
    if not m:
        return "%dx%d" % SIZE
    w, h, x, y = map(int, m.groups())
    if w < MIN_SIZE[0] or h < MIN_SIZE[1]:           # guardado por uma versão com o HUD menor
        w, h = SIZE
    if areas:
        frame = 40                                   # barra de título e bordas
        left, top, right, bottom = max(areas, key=lambda a: (max(0, min(x + w, a[2]) - max(x, a[0]))
                                                             * max(0, min(y + h, a[3]) - max(y, a[1]))))
        if w > right - left - 16 or h > bottom - top - frame:
            w, h = min(SIZE[0], right - left - 16), min(SIZE[1], bottom - top - frame)
        x, y = max(left, min(x, right - w - 16)), max(top, min(y, bottom - h - frame))
    return f"{w}x{h}+{x}+{y}"
