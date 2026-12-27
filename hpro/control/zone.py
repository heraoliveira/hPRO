"""O que fazer na zona de caça: percorrê-la em trechos retos e compridos, sem voltas à toa.

Cada passo na grama vale o mesmo para encontrar um Pokémon; o que atrasa é virar e andar de tile em
tile. Por isso a zona vira uma lista de trechos retos (os mais compridos que a cobrem), e o caminho de um
a outro é o que tem menos passos e menos viradas.

Verde é onde caçar, e é uma cerca: de dentro do verde, todo caminho é só pelo verde. O que não está
pintado (e, em último caso, o vermelho) só é atravessado para CHEGAR ao verde quando ela começa fora dele.
"""
from __future__ import annotations

import heapq

from .photomap import BLOCK, WALK, Cell, PhotoMap

DIRS = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}
OPP = {"left": "right", "right": "left", "up": "down", "down": "up"}
TURN = 1.5                     # uma virada custa como andar isso em tiles
Leg = tuple[str, int]          # (tecla, tiles)
Run = tuple[Cell, Cell]        # trecho reto: de uma ponta à outra


class ZoneError(ValueError):
    """A zona ainda não dá para caçar (o texto diz o que falta)."""


def straight_runs(cells: set[Cell]) -> list[Run]:
    """Trechos retos que cobrem a zona, dos mais compridos para os mais curtos.

    Tile solto, que só daria para alcançar andando de um em um, fica de fora: ela passa por ele no caminho."""
    runs = []
    for dx, dy in ((1, 0), (0, 1)):
        for c in cells:
            if (c[0] - dx, c[1] - dy) in cells:
                continue
            e = c
            while (e[0] + dx, e[1] + dy) in cells:
                e = (e[0] + dx, e[1] + dy)
            if e != c:
                runs.append((c, e))
    longest = max((_length(r) for r in runs), default=0)
    least = min(4, longest)
    left, out = set(cells), []
    runs = [r for r in runs if _length(r) >= least]
    while runs:
        new, best = max((len(left & set(_tiles(r))), r) for r in runs)
        if new < min(2, least):
            break
        out.append(best)
        left -= set(_tiles(best))
        runs.remove(best)
    return out


def _length(r: Run) -> int:
    return abs(r[1][0] - r[0][0]) + abs(r[1][1] - r[0][1]) + 1


def _tiles(r: Run) -> list[Cell]:
    (x0, y0), (x1, y1) = r
    return [(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]


def _parts(cells: set[Cell]) -> int:
    left, n = set(cells), 0
    while left:
        n += 1
        stack = [left.pop()]
        while stack:
            x, y = stack.pop()
            for dx, dy in DIRS.values():
                c = (x + dx, y + dy)
                if c in left:
                    left.remove(c)
                    stack.append(c)
    return n


def legs(path: list[str]) -> list[Leg]:
    """['up', 'up', 'left'] -> [('up', 2), ('left', 1)]"""
    out: list[Leg] = []
    for k in path:
        if out and out[-1][0] == k:
            out[-1] = (k, out[-1][1] + 1)
        else:
            out.append((k, 1))
    return out


class Zone:
    def __init__(self, photo: PhotoMap):
        self.photo = photo
        self.walk, self.block = photo.of(WALK), photo.of(BLOCK)
        self.runs = straight_runs(self.walk)
        if not self.runs:
            raise ZoneError("pinte de verde pelo menos 2 tiles seguidos onde ela vai caçar")
        self.parts = _parts(self.walk)       # pedaços de verde que não se encostam
        self.todo = set(self.runs)
        self.goal: Cell | None = None        # ponta para onde está indo
        self._then: Cell | None = None       # a outra ponta, depois de chegar

    def reset(self) -> None:
        self.goal = self._then = None

    def next_legs(self, here: Cell, wall) -> list[Leg] | None:
        """Trechos (tecla, tiles) a partir de `here`. None = não há como chegar a lugar nenhum da zona."""
        if here == self.goal:
            self.goal, self._then = self._then, None
            if self.goal == here:
                self.goal = None
        if here not in self.walk:                          # fora do verde: a volta mais curta
            self.reset()
            got = self._route(here, self.walk, wall)
            return legs(got[1]) if got else None
        if self.goal is not None:
            got = self._route(here, {self.goal}, wall)
            if got:
                return legs(got[1])
        for fresh in (False, True):
            if fresh or not self.todo:
                self.todo = set(self.runs)                 # percorreu tudo: recomeça
            picked = self._pick(here, wall)
            if picked:
                return legs(picked)
        # nenhum trecho inteiro dá para percorrer (algo no meio): vai e volta pelo pedaço que sobrou
        cost, prev = self._reach(here, wall, 0)
        far = max((s for s in cost if s[1]), key=cost.get, default=None)
        return legs(self._back(prev, far)) if far else None

    def _pick(self, here: Cell, wall) -> list[str] | None:
        """Próximo trecho: o mais barato de alcançar, com preferência pelos compridos."""
        ends: dict[Cell, list[tuple[Run, Cell]]] = {}
        for r in self.todo:
            for a, b in (r, r[::-1]):
                ends.setdefault(a, []).append((r, b))
        cost, prev = self._reach(here, wall, 0)
        best = None
        for a, opts in ends.items():
            s = min((s for s in ((a, k) for k in DIRS) if s in cost), key=cost.get, default=None)
            if a == here:
                s = (here, "")
            if s is None:
                continue
            for r, b in opts:
                score = cost[s] - 0.8 * min(_length(r), 12)
                if best is None or score < best[0]:
                    best = (score, s, r, b)
        if best is None:
            return None
        _, s, r, b = best
        self.todo.discard(r)
        self.goal, self._then = s[0], b
        path = self._back(prev, s)
        if path:
            return path
        self.goal, self._then = b, None                # já está na ponta: percorre o trecho
        got = self._route(here, {b}, wall)
        if got:
            return got[1]
        return self._pick(here, wall) if self.todo else None

    def _route(self, here: Cell, goals: set[Cell], wall) -> tuple[Cell, list[str]] | None:
        for level in ((0,) if here in self.walk else (1, 2)):
            cost, prev = self._reach(here, wall, level, goals)
            hits = [s for s in cost if s[0] in goals and s[1]]
            if hits:
                s = min(hits, key=cost.get)
                return s[0], self._back(prev, s)
        return None

    @staticmethod
    def _back(prev: dict, s: tuple[Cell, str]) -> list[str]:
        out = []
        while s in prev:
            out.append(s[1])
            s = prev[s]
        return out[::-1]

    def _price(self, c: Cell, level: int) -> float | None:
        if c in self.walk:
            return 1.0
        if level == 0 or not self.photo.photographed(c):
            return None
        if c in self.block:
            return 15.0 if level == 2 else None
        return 5.0

    def _reach(self, here: Cell, wall, level: int, goals: set[Cell] | None = None):
        """Custo de chegar a cada (tile, última tecla). Níveis: 0 só no verde; 1 também fora da pintura;
        2 até por cima do vermelho (só quando não há outro jeito)."""
        start = (here, "")
        cost, prev = {start: 0.0}, {}
        heap = [(0.0, 0, start)]
        n = 0
        while heap:
            g, _, s = heapq.heappop(heap)
            if g > cost[s]:
                continue
            c, came = s
            if goals and c in goals and came:
                break
            for k, (dx, dy) in DIRS.items():
                to = (c[0] + dx, c[1] + dy)
                p = self._price(to, level)
                if p is None or wall(c, k):
                    continue
                g2 = g + p + (TURN if came and came != k else 0.0)
                if g2 < cost.get((to, k), 1e9):
                    cost[(to, k)], prev[(to, k)] = g2, s
                    n += 1
                    heapq.heappush(heap, (g2, n, (to, k)))
        return cost, prev
