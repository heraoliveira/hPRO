"""O que ela aprendeu andando numa zona, para não errar de novo no mesmo lugar (RN-147)."""
from __future__ import annotations

import json
from pathlib import Path

from ..files import read_text, write_atomic

SURE = 3                          # paredes: em tantas ocasiões diferentes (alguém parado sai dali)
CORNER = 2                        # curvas erradas até passar a parar nelas para conferir


class Lessons:
    """`walls`: passagens que barram sempre. `corners`: curvas em que ela vira um tile antes ou depois."""

    def __init__(self, path: Path | None = None, paint: str = ""):
        self.path, self.paint = path, paint          # mudou a pintura: o que se sabia pode não valer mais
        self.walls: dict[str, int] = {}
        self.corners: dict[str, int] = {}
        self.dirty = False
        if path is None:
            return
        try:
            d = json.loads(read_text(path))
            if d["paint"] == paint:
                self.walls = {str(k): int(v) for k, v in d["walls"].items()}
                self.corners = {str(k): int(v) for k, v in d["corners"].items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass                                     # ainda não há, ou estragou: aprende de novo

    @staticmethod
    def _id(cell, *keys: str) -> str:
        return " ".join([f"{cell[0]},{cell[1]}", *keys])

    def wall(self, cell, key: str) -> bool:
        return self.walls.get(self._id(cell, key), 0) >= SURE

    def hit(self, cell, key: str) -> bool:
        """Bateu ali de novo. True = acabou de virar parede para sempre."""
        k = self._id(cell, key)
        self.walls[k] = self.walls.get(k, 0) + 1
        self.dirty = True
        return self.walls[k] == SURE

    def corner(self, cell, came: str, key: str) -> bool:
        return self.corners.get(self._id(cell, came, key), 0) >= CORNER

    def missed(self, cell, came: str, key: str) -> bool:
        """Virou fora do lugar nesta curva. True = a partir de agora para e confere antes de virar."""
        k = self._id(cell, came, key)
        self.corners[k] = self.corners.get(k, 0) + 1
        self.dirty = True
        return self.corners[k] == CORNER

    def doubt(self) -> None:
        """Com essas paredes não sobra caminho: alguma não era. Esquece todas."""
        if self.walls:
            self.walls.clear()
            self.dirty = True

    def save(self) -> None:
        if self.dirty and self.path is not None:
            write_atomic(self.path, json.dumps({"paint": self.paint, "walls": self.walls, "corners": self.corners}))
            self.dirty = False
