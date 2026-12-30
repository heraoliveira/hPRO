"""O que fazer na zona de caça: percorrê-la em trechos retos e compridos, sem voltas à toa.

Cada passo na grama vale o mesmo para encontrar um Pokémon; o que atrasa é virar e andar de tile em
tile. Por isso a zona vira uma lista de trechos retos (os mais compridos que a cobrem), e o caminho de um
a outro é o que tem menos passos e menos viradas.

Verde é onde caçar, e é uma cerca: de dentro do verde, todo caminho é só pelo verde, e os trechos compridos dão
meia-volta um tile antes da borda (depois dela pode haver um degrau sem volta). O que não está
pintado (e, se a volta for grande, o vermelho) só é atravessado para CHEGAR ao verde quando ela começa fora dele.
"""
from __future__ import annotations

import heapq
import random

from .photomap import BLOCK, WALK, Cell, PhotoMap

DIRS = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}
OPP = {"left": "right", "right": "left", "up": "down", "down": "up"}
NEAR = 2.0                     # ... e mais isto se for rente à borda, onde ela pode ter de parar para conferir
ALIKE = 1.0                    # trechos que custam até isto a mais que o melhor valem o mesmo: sorteia entre eles
TURN = 1.5                     # uma virada custa como andar isso em tiles
LONG = 5                       # trecho a partir do qual ela dá meia-volta um tile antes da borda
AGAIN = 6.0                    # tentar de novo ao lado de onde barrou: custa isto por vez que já barrou nessa linha
Leg = tuple[str, int]          # (tecla, tiles)
Run = tuple[Cell, Cell]        # trecho reto: de uma ponta à outra


class ZoneError(ValueError):
    """A zona ainda não dá para caçar (o texto diz o que falta)."""


def straight_runs(cells: set[Cell], lean: int | None = None) -> list[Run]:
    """Trechos retos que cobrem a zona, dos mais compridos para os mais curtos.

    Tile solto, que só daria para alcançar andando de um em um, fica de fora: ela passa por ele no caminho.
    `lean`: 0 prefere linhas, 1 prefere colunas, quando as duas rendem quase o mesmo."""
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
        _, best = max((len(left & set(_tiles(r))) * (1.25 if _axis(r) == lean else 1.0), r) for r in runs)
        new = len(left & set(_tiles(best)))
        if new < min(2, least):
            break
        out.append(best)
        left -= set(_tiles(best))
        runs.remove(best)
    return out


def _axis(r: Run) -> int:
    return int(r[0][0] == r[1][0])


def _short_of_edge(r: Run) -> Run:
    """O trecho sem os dois tiles das pontas, que são a borda da zona."""
    (x0, y0), (x1, y1) = r
    if _length(r) < LONG:
        return r
    dx, dy = int(x1 > x0), int(y1 > y0)
    return (x0 + dx, y0 + dy), (x1 - dx, y1 - dy)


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
        self.rnd = random.Random()
        # as mesmas linhas todas as voltas seriam sempre o mesmo desenho no chão: alterna entre linhas e colunas
        self.covers = [[_short_of_edge(r) for r in straight_runs(self.walk, lean)] for lean in (0, 1)]
        self.runs = self.covers[0]
        if not self.runs:
            raise ZoneError("pinte de verde pelo menos 2 tiles seguidos onde ela vai caçar")
        self.parts = _parts(self.walk)       # pedaços de verde que não se encostam
        self.todo = set(self.runs)
        self.shut: set[tuple[Cell, str]] = set()     # passos que barraram nesta volta ao verde
        self.goal: Cell | None = None        # ponta para onde está indo
        self._then: Cell | None = None       # a outra ponta, depois de chegar

    def edge(self, c: Cell, key: str) -> bool:
        """Um passo a mais para `key`, a partir de `c`, sairia do verde?"""
        dx, dy = DIRS[key]
        return (c[0] + dx, c[1] + dy) not in self.walk

    def tight(self, corner: Cell, came: str, key: str) -> bool:
        """Virar em `corner` um tile antes ou depois a poria fora do verde? Então não dá para emendar a curva."""
        if key in (came, OPP[came]):
            return False
        (cx, cy), (kx, ky) = DIRS[came], DIRS[key]
        return any((corner[0] + s * cx + i * kx, corner[1] + s * cy + i * ky) not in self.walk
                   for s in (-1, 1) for i in (0, 1, 2) if (corner[0] + i * kx, corner[1] + i * ky) in self.walk)

    def reset(self) -> None:
        self.goal = self._then = None

    def arrived(self, here: Cell) -> bool:
        """Está onde devia parar? Andando não há lugar de parar."""
        return False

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
        self.shut.clear()
        if self.goal is not None:
            got = self._route(here, {self.goal}, wall)
            if got:
                return legs(got[1])
        for fresh in (False, True):
            if fresh or not self.todo:
                self.runs = self.rnd.choice(self.covers)   # percorreu tudo: recomeça
                self.todo = set(self.runs)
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
        found = []
        for a, opts in ends.items():
            s = min((s for s in ((a, k) for k in DIRS) if s in cost), key=cost.get, default=None)
            if a == here:
                s = (here, "")
            if s is None:
                continue
            for r, b in opts:
                score = cost[s] - 0.8 * min(_length(r), 12)
                found.append((score, s, r, b))
        if not found:
            return None
        least = min(f[0] for f in found)
        _, s, r, b = self.rnd.choice([f for f in found if f[0] <= least + ALIKE])
        b = self._turn_early(s[0], b)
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

    def _turn_early(self, a: Cell, b: Cell) -> Cell:
        """Num trecho comprido, nem sempre vai até o fim antes de virar. Não custa nada: a grama rende igual."""
        size = _length((min(a, b), max(a, b)))
        cut = self.rnd.choice((0, 0, 0, 1, 2)) if size >= 8 else 0
        dx, dy = (b[0] > a[0]) - (b[0] < a[0]), (b[1] > a[1]) - (b[1] < a[1])
        return b[0] - dx * cut, b[1] - dy * cut

    def _route(self, here: Cell, goals: set[Cell], wall) -> tuple[Cell, list[str]] | None:
        cost, prev = self._reach(here, wall, 0 if here in self.walk else 1, goals)
        hits = [s for s in cost if s[0] in goals and s[1]]
        if not hits:
            return None
        s = min(hits, key=cost.get)
        return s[0], self._back(prev, s)

    @staticmethod
    def _back(prev: dict, s: tuple[Cell, str]) -> list[str]:
        out = []
        while s in prev:
            out.append(s[1])
            s = prev[s]
        return out[::-1]

    def _ledge(self, c: Cell, key: str) -> int:
        """Quantas vezes já barrou nesta mesma linha, por perto. Um degrau é comprido, e subir por ele não dá em lugar
        nenhum: depois de umas tentativas vale mais a pena dar a volta."""
        i = 1 if DIRS[key][0] else 0                   # a linha do degrau é a do outro eixo
        spots = sorted(s[i] for s, k in self.shut if k == key and s[1 - i] == c[1 - i])
        n = 0
        for s in (1, -1):
            at = c[i]
            for x in spots[::s]:
                if (x - c[i]) * s >= (0 if s == 1 else 1) and abs(x - at) <= 3:
                    n, at = n + 1, x
        return n

    def _price(self, c: Cell, level: int) -> float | None:
        if c in self.walk:
            return 1.0
        if level == 0 or not self.photo.photographed(c):
            return None
        if c in self.block:
            return 15.0
        return 5.0

    def _reach(self, here: Cell, wall, level: int, goals: set[Cell] | None = None):
        """Custo de chegar a cada (tile, última tecla). Níveis: 0 só no verde; 1 por onde der, e o vermelho
        custa caro: só quando a volta por fora dele é bem maior (e talvez nem exista)."""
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
                if self.shut and c not in self.walk:
                    p += AGAIN * self._ledge(c, k)
                g2 = g + p + (TURN if came and came != k else 0.0)
                if came and came != k and level == 0 and self.tight(c, came, k):
                    g2 += NEAR
                if g2 < cost.get((to, k), 1e9):
                    cost[(to, k)], prev[(to, k)] = g2, s
                    n += 1
                    heapq.heappush(heap, (g2, n, (to, k)))
        return cost, prev


class FishZone(Zone):
    """Pontos de pesca (RN-182): ela para em um deles, de frente para a água, e de vez em quando troca de ponto."""

    def __init__(self, photo: PhotoMap):
        self.photo = photo
        self.walk, self.block = photo.of(WALK), photo.of(BLOCK)
        self.aims = {c: k for c, k in photo.aims.items() if c in self.walk}
        if not self.aims:
            raise ZoneError("marque pelo menos um ponto de pesca, com o lado em que fica a água")
        self.rnd = random.Random()
        self.parts = _parts(self.walk)
        self.shut: set[tuple[Cell, str]] = set()
        self.goal: Cell | None = None

    def reset(self) -> None:
        self.goal = None

    def arrived(self, here: Cell) -> bool:
        if self.goal is None and here in self.aims:        # já está num ponto: pesca ali mesmo
            self.goal = here
        return here == self.goal

    def next_legs(self, here: Cell, wall) -> list[Leg] | None:
        if self.arrived(here):
            return []
        got = self._route(here, {self.goal}, wall) if self.goal else None
        got = got or self._route(here, set(self.aims) - {here}, wall)
        self.goal = got[0] if got else None
        return legs(got[1]) if got else None

    def change(self, here: Cell, wall) -> bool:
        """Escolhe outro ponto a que ela chega sem sair do verde. False = não há outro."""
        cost, _ = self._reach(here, wall, 0)
        others = sorted({c for c, _ in cost if c in self.aims and c != here})
        if others:
            self.goal = self.rnd.choice(others)
        return bool(others)


def zone_for(photo: PhotoMap) -> Zone:
    """A zona do tipo de caça para que foi feita. ZoneError se ainda falta algo."""
    return FishZone(photo) if photo.mode == "fish" else Zone(photo)
