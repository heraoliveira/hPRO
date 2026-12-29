"""Mundo simulado para testar a caminhada: tiles de 70 px, câmera seguindo a personagem.

A personagem anda `tps` tiles por segundo enquanto uma tecla está pressionada (tempo real), para
em parede e termina o tile ao soltar a tecla — como no jogo. Grama usa os recortes de fábrica.
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

GRASS_DIR = Path(__file__).parent / "fixtures" / "grass"

T = 70
W, H = 1920, 1080
ORIGIN = (W / 2, H / 2 - 0.014 * H)        # centro do tile da personagem na tela (Calibration.origin)
DIRS = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}
MARGIN = 16


def _tiles():
    rng = np.random.default_rng(1)
    ground = np.full((T, T, 3), (120, 160, 130), np.uint8)
    ground = np.clip(ground.astype(int) + rng.integers(-6, 7, (T, T, 1)), 0, 255).astype(np.uint8)
    wall = np.full((T, T, 3), (40, 60, 110), np.uint8)
    cv2.rectangle(wall, (4, 4), (T - 5, T - 5), (30, 40, 80), 3)
    cv2.line(wall, (0, T // 2), (T, T // 2), (25, 35, 70), 2)
    grass = [cv2.cvtColor(cv2.imread(str(p), cv2.IMREAD_GRAYSCALE), cv2.COLOR_GRAY2BGR)
             for p in sorted(GRASS_DIR.glob("*.png"))]
    return ground, wall, grass


def player_sprite() -> np.ndarray:
    s = np.zeros((77, 46, 3), np.uint8)
    s[:] = (30, 30, 30)
    cv2.circle(s, (23, 16), 12, (60, 200, 250), -1)
    cv2.rectangle(s, (8, 30), (38, 60), (200, 80, 40), -1)
    cv2.rectangle(s, (12, 60), (20, 76), (240, 240, 240), -1)
    cv2.rectangle(s, (26, 60), (34, 76), (240, 240, 240), -1)
    cv2.putText(s, "P", (16, 50), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 0), 2)
    return s


class Clock:
    """Relógio simulado: o tempo só anda quando o bot "dorme" ou olha a tela (custo fixo por olhada).

    Assim o teste não depende da velocidade da máquina (na CI o relógio de verdade deixava a
    personagem andar demais enquanto o Python processava)."""

    def __init__(self, capture_cost: float = 0.04):
        self.t = 1000.0
        self.capture_cost = capture_cost

    def now(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += max(0.0, s)


class FakeGame:
    """Também faz o papel da janela do jogo (capture/key_down/key_up)."""

    def __init__(self, layout: list[str], start: tuple[int, int], tps: float = 12.0, battle_every: int = 0,
                 odd_grass: np.ndarray | None = None, clock: Clock | None = None,
                 edge: bool = False, seed: int = 7, ledges=()):
        self.people: set[tuple[int, int]] = set()      # onde há alguém parado agora
        self.ledges = set(ledges)            # (tile, tecla) que não passa: por ali só se vem
        self.clock = clock or Clock()
        self.edge = edge                     # a câmera para na borda do mapa e ela anda pela tela
        self.light = lambda img: img          # noite, dia, chuva...
        self.front = True
        self.jitter = None                    # atraso sorteado a cada captura (PC ocupado)
        self.grid = [list(row) for row in layout]
        self.rows, self.cols = len(layout), len(layout[0])
        self.tps = tps
        self.x, self.y = float(start[0]), float(start[1])
        self.key: str | None = None
        self.until: float | None = None      # hora marcada para a tecla ser solta
        self.stops = 0                       # vezes em que ficou sem tecla depois de andar
        self.last = self.clock.now()
        self.keys: list[str] = []            # histórico de key_down
        self.events: list[tuple[str, str]] = []   # ("down"/"up", tecla) na ordem
        self.visited: list[tuple[int, int]] = [start]
        self.battle_every = battle_every
        self.grass_steps = 0
        self.in_battle = False
        self.battle_img = None
        ground, wall, grass = _tiles()
        odd = odd_grass if odd_grass is not None else grass[0]
        rng = np.random.default_rng(seed)
        world = np.zeros(((self.rows + 2 * MARGIN) * T, (self.cols + 2 * MARGIN) * T, 3), np.uint8)
        for r in range(self.rows + 2 * MARGIN):
            for c in range(self.cols + 2 * MARGIN):
                ch = self.cell(c - MARGIN, r - MARGIN)
                tile = (ground if ch == "." else wall if ch == "#" else odd if ch == "X"
                        else grass[(r * 7 + c * 3) % len(grass)])
                world[r * T:(r + 1) * T, c * T:(c + 1) * T] = tile
                if ch == "#":                      # árvores e pedras de verdade não são todas iguais
                    x, y = rng.integers(14, T - 14, 2)
                    col = tuple(int(v) for v in rng.integers(20, 150, 3))
                    cv2.circle(world, (c * T + int(x), r * T + int(y)), int(rng.integers(6, 14)), col, -1)
                if ch == ".":                      # chão com detalhes que não se repetem (pedrinhas, flores)
                    for _ in range(4):
                        x, y = rng.integers(4, T - 8, 2)
                        col = tuple(int(v) for v in rng.integers(60, 230, 3))
                        cv2.circle(world, (c * T + int(x), r * T + int(y)), int(rng.integers(3, 8)), col, -1)
        self.world = world
        self.sprite = player_sprite()

    # -------------------------------------------------------------- mundo
    def cell(self, c: int, r: int) -> str:
        if 0 <= r < self.rows and 0 <= c < self.cols:
            return self.grid[r][c]
        return "#"

    def walkable(self, c: int, r: int) -> bool:
        return self.cell(c, r) != "#" and (c, r) not in self.people

    @property
    def here(self) -> tuple[int, int]:
        return int(round(self.x)), int(round(self.y))

    def on_grass(self) -> bool:
        return self.cell(*self.here) in "GX"

    def _enter(self, c: int, r: int) -> None:
        if (c, r) != self.visited[-1]:
            self.visited.append((c, r))
            if self.cell(c, r) in "GX" and self.battle_every:
                self.grass_steps += 1
                if self.grass_steps % self.battle_every == 0:
                    self.in_battle = True
                    self.key = None

    def _update(self) -> None:
        now = self.clock.now()
        if self.until is not None and now >= self.until:       # o relógio solta a tecla, mesmo sem ninguém olhar
            t, self.until = max(self.last, self.until), None
            self._advance(t)
            if self.key:
                self.events.append(("up", self.key))
                self._finish_tile()
                self.key = None
        self._advance(now)

    def _advance(self, now: float) -> None:
        dt, self.last = now - self.last, now
        if self.in_battle or self.key is None:
            return
        dx, dy = DIRS[self.key]
        dist = dt * self.tps
        while dist > 1e-9:
            # próximo tile inteiro no sentido do movimento
            cur = self.x if dx else self.y
            sign = dx or dy
            nxt = np.floor(cur + 1e-9) + 1 if sign > 0 else np.ceil(cur - 1e-9) - 1
            tc = (int(nxt), int(round(self.y))) if dx else (int(round(self.x)), int(nxt))
            if abs(cur - round(cur)) < 1e-9 and (not self.walkable(*tc) or (self.here, self.key) in self.ledges):
                break                                   # parede: fica parada (no tile)
            step = min(dist, abs(nxt - cur))
            if dx:
                self.x += sign * step
            else:
                self.y += sign * step
            dist -= step
            if abs((self.x if dx else self.y) - nxt) < 1e-9:
                self._enter(*tc)
                if self.in_battle:
                    break

    def _finish_tile(self) -> None:
        """Soltar a tecla no meio do tile: termina o passo."""
        if self.key is None:
            return
        dx, dy = DIRS[self.key]
        if dx:
            self.x = float(np.ceil(self.x - 1e-9) if dx > 0 else np.floor(self.x + 1e-9))
        else:
            self.y = float(np.ceil(self.y - 1e-9) if dy > 0 else np.floor(self.y + 1e-9))
        self._enter(*self.here)

    # -------------------------------------------------------------- janela
    def key_down(self, k: str) -> None:
        self._update()
        self.until = None
        if self.key and self.key != k:
            self._finish_tile()
        self.key = k
        self.keys.append(k)
        self.events.append(("down", k))

    def key_up(self, k: str) -> None:
        self.events.append(("up", k))
        self._update()
        self.until = None
        if self.key == k:
            self._finish_tile()
            self.key = None

    def key_until(self, k: str, t: float) -> None:
        self.until = t if self.key == k else None

    def hold(self, k: str, s: float) -> None:
        self.key_down(k)
        self.clock.sleep(s)
        self.key_up(k)

    def lower(self) -> None:
        pass

    def release_all(self) -> None:
        self.key_up("")

    background = False

    def mouse_free(self) -> bool:
        return True

    def landed(self, ok: bool) -> None:
        pass

    def in_front(self) -> bool:
        return self.front

    def usable(self) -> bool:
        return self.front

    def hud_in_front(self) -> bool:
        return False

    def focus(self, force: bool = False) -> None:
        self.front = True

    def find(self) -> bool:
        return True

    def is_minimized(self) -> bool:
        return False

    def end_battle(self) -> None:
        self.in_battle = False
        self.last = self.clock.now()

    def _camera(self) -> tuple[int, int, float, float]:
        """(canto da câmera no mundo, ela na tela)."""
        px, py = (self.x + MARGIN + 0.5) * T, (self.y + MARGIN + 0.5) * T
        x0, y0 = int(round(px - ORIGIN[0])), int(round(py - ORIGIN[1]))
        if self.edge:
            m = (MARGIN - 2) * T
            x0 = min(max(x0, m), self.world.shape[1] - m - W)
            y0 = min(max(y0, m), self.world.shape[0] - m - H)
        return x0, y0, px - x0, py - y0

    def capture(self) -> np.ndarray:
        # olhar a tela custa tempo (ela segue andando)
        self.clock.sleep(self.clock.capture_cost + (self.jitter() if self.jitter else 0))
        self._update()
        if self.in_battle and self.battle_img is not None:
            return self.battle_img.copy()
        x0, y0, px, py = self._camera()
        view = self.world[y0:y0 + H, x0:x0 + W].copy()
        sh, sw = self.sprite.shape[:2]
        sx, sy = int(round(px - sw / 2)), int(round(py - 0.6 * T))
        view[sy:sy + sh, sx:sx + sw] = self.sprite
        return self.light(view)

    def sprite_crops(self) -> list[np.ndarray]:
        from hpro.vision.player import crop_sprite
        img = self.capture()
        _, _, px, py = self._camera()
        c = crop_sprite(img, (int(px), int(py)), T)
        return [c] if c is not None else []


def battle_frame(fx_dir: Path) -> np.ndarray:
    img = cv2.imread(str(fx_dir / "battle_furret_idle.jpg"))
    return cv2.resize(img, (W, H))


class TwoPlaces:
    """Rota e interior ligados por portas: `doors` = {(lugar, tile): (lugar, tile)}. Pisou na porta, troca de lugar."""

    def __init__(self, route: FakeGame, inside: FakeGame, doors: dict):
        self.games, self.doors, self.at = [route, inside], doors, 0
        self.clicks: list[tuple[int, int]] = []
        self.tapped: list[tuple[str, tuple[int, int], int]] = []
        self.dark = 0                                  # telas pretas que faltam mostrar

    def __getattr__(self, name):
        return getattr(self.games[self.at], name)

    @property
    def now(self) -> FakeGame:
        return self.games[self.at]

    def _through(self) -> None:
        to = self.doors.get((self.at, self.now.here))
        if to and (self.now.visited[-1] == self.now.here) and len(self.now.visited) > 1:
            self.now.key = None
            self.at = to[0]
            g = self.now
            g.x, g.y, g.key, g.last = float(to[1][0]), float(to[1][1]), None, g.clock.now()
            g.visited = [to[1]]
            self.dark = 2

    def capture(self) -> np.ndarray:
        img = self.now.capture()
        self._through()
        if self.dark:
            self.dark -= 1
            return np.zeros_like(img)
        return img

    def key_down(self, k: str) -> None:
        if k in DIRS:
            self.now.key_down(k)
        else:
            self.tapped.append((k, self.now.here, self.at))

    def key_up(self, k: str) -> None:
        if k in DIRS:
            self.now.key_up(k)
            self._through()

    def hold(self, k: str, s: float) -> None:
        self.key_down(k)
        self.clock.sleep(s)
        self.key_up(k)

    def click(self, x: int, y: int, jitter: int = 2) -> None:
        self.clicks.append((x, y))
