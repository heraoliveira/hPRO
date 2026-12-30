"""Caminhada guiada pela tela: a tecla é solta pelo que se VÊ, não por tempo contado.

Com a tecla pressionada, a posição é medida várias vezes por segundo e a tecla é solta quando ela ENTRA no
último tile do trecho (o jogo sempre termina o tile em que ela entrou). Cada medida já nasce velha — a
captura e a conta levam tempo, e mais ainda com o PC ocupado —, então o que vale é onde ela está AGORA:
a última posição vista mais o que andou desde aquela captura, na velocidade medida ali mesmo. Se a
próxima medida só chegaria depois da hora, a tecla é solta na hora prevista, sem esperar por ela.

A zona verde é uma cerca: de dentro dela o bot nunca planeja um passo para fora, e se ela aparecer fora a
tecla é solta na mesma hora e o próximo caminho é a volta mais curta.

Depois da borda pode haver um degrau que só se desce (29/12: caiu dele na Route 25). Por isso toda tecla já nasce com
hora para ser solta, mesmo que a olhada seguinte demore; e a hora marcada é a do tile ANTES da borda até que uma olhada
recente e coerente com as anteriores libere o último. Sem ela, para antes, confere e dá um toque de um tile só.

Na esquina a tecla é trocada na mesma hora, sem parar. Só pára quando há batalha, algo no caminho ou
quando não se reconhece a tela.
"""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass

import numpy as np

from ..vision.player import find_sprite, locate_by_step, sprites_from_shots
from .lessons import Lessons
from .photomap import WALK, Cell, Fix, PhotoMap
from .zone import DIRS, OPP, Zone, zone_for

INTO = 0.15                # já entrou no último tile
AIM = 0.3                  # soltura prevista: mira um pouco depois da entrada
SPEED = 10.0               # tiles por segundo até medir: supor rápido demais só faz soltar antes
FRAME_S = 0.045            # ritmo das medidas andando, perto da hora de soltar
REST_S = 0.13              # ... e no meio de um trecho comprido, onde não há o que decidir
FROZEN_S = 4.0             # sem sair do lugar há esse tempo: há algo na frente (uma janela do jogo, por exemplo)
LATE = 0.6                 # a tecla é solta sozinha, no mais tardar, com isto do último tile andado
LATE_EDGE = 0.4            # ... e com isto, se o último tile é a borda do verde
TAP = 0.75                 # toque de 1 tile: nunca mais longo que isto de um tile
TOP = 4.0                  # tiles por segundo: ninguém anda mais devagar que isto na conta do toque
STALL_S = 0.7              # tecla pressionada sem sair do lugar: tem algo na frente
FAR_SCORE = 0.72           # encaixe mínimo para acreditar que ela foi parar longe
KNOWN_S = 3.0              # por quanto tempo a posição anterior ainda diz onde ela pode estar
OUT_S = 180.0              # fora do verde há esse tempo: não há volta que ela conheça
PERSON_S = 6.0             # ... e um tile onde há alguém, que daqui a pouco pode ter saído
WALL_S = 60.0              # por quanto tempo uma passagem barrada é evitada (pode ser alguém parado)


@dataclass
class Step:
    state: str
    moved: int = 0
    battle: bool = False
    trouble: str = ""      # lost | stuck | no_path | no_player | size (quem resolve é o bot)


class Walker:
    def __init__(self, win, calib, trace=print, quick_battle=None, should_stop=None, clock=time.time,
                 sleep=time.sleep):
        self.win, self.calib, self.trace = win, calib, trace
        self.quick_battle = quick_battle or (lambda img: False)
        self.should_stop = should_stop or (lambda: False)
        self.clock, self.sleep = clock, sleep          # injetáveis: os testes usam um relógio simulado
        self.budget_s = 10.0
        self.photo: PhotoMap | None = None
        self.zone: Zone | None = None
        self.fix: Fix | None = None
        self.pos: tuple[int, int] | None = None        # ela na tela (pixels)
        self.cell: Cell = (0, 0)
        self.held: str | None = None
        self.led = ""                                  # quem anda é a jogadora: a seta que ela aperta (gravação)
        self._was: tuple[float, float, float] | None = None      # (x, y, hora) da última posição no mapa
        self.sure = True                               # a última posição dela na tela foi vista, e não suposta
        self.walls: dict[tuple[Cell, str], float] = {}
        self._bumps: dict[tuple[Cell, str], float] = {}   # barrada uma vez: só vira parede na segunda
        self.lessons = Lessons()                       # o que esta zona já ensinou
        self.speed = self._first_speed()               # tiles por segundo, medida enquanto anda
        self.t_shot = 0.0                              # quando a última tela foi capturada
        self._t_fix = 0.0                              # ... e a da última posição
        self._lag = 0.25                            # tempo entre uma medida e a seguinte (as piores recentes)
        self._looks = 0
        self._jump: Fix | None = None                  # posição distante à espera de confirmação
        self._last: Fix | None = None                  # a última posição boa: palpite para quando se perde
        self._ran = False                              # apertou tecla desde a última posição confirmada parada
        self._timed = False                            # já mediu a velocidade dela nesta sessão
        self._slow = 0                                 # solturas previstas seguidas em que ela nem se mexeu
        self._seen = False                             # o último trecho terminou com ela VISTA no tile certo
        self._due: float | None = None                 # hora marcada para a tecla ser solta
        self._out = 0.0                                # segundos andando fora do verde sem achar a volta
        self._gave_up = 0                              # vezes seguidas em que disse que não há volta
        self.grown = False                             # a foto cresceu: gravar no fim
        self.img: np.ndarray | None = None             # última tela vista (para quem precisar explicar)

    def _first_speed(self) -> float:
        """Até medir nesta sessão: a da última caça, com folga para o caso de ela estar mais rápida agora."""
        known = float(getattr(self.calib, "walk_speed", 0.0) or 0.0)
        return min(SPEED, 1.25 * known) if known > 1.5 else SPEED

    def set_map(self, photo: PhotoMap) -> None:
        self.zone = zone_for(photo)                    # ZoneError se não der para caçar nela
        self.photo, self._last = photo, None
        paint = hashlib.md5(repr(sorted(photo.cells.items())).encode(), usedforsecurity=False).hexdigest()
        self.lessons = Lessons(photo.path / "aprendido.json", paint)
        self.reset()

    def reset(self) -> None:
        """Batalha, pausa ou susto: solta a tecla e não confia mais em onde estava."""
        self.release()
        self.fix = self._was = None
        if self.zone:
            self.zone.reset()

    def flush(self) -> None:
        """Grava o que a foto ganhou durante a caça, e o que ela aprendeu andando."""
        try:
            self.lessons.save()
        except OSError as e:
            self.trace(f"não consegui gravar o que aprendi da zona: {e!r}")
        if self._timed and abs(self.calib.walk_speed - self.speed) > 0.3:
            self.calib.walk_speed = round(self.speed, 1)
            try:
                self.calib.save()
            except OSError as e:
                self.trace(f"não consegui guardar a velocidade dela: {e!r}")
        if self.grown and self.photo is not None:
            self.grown = False
            try:
                self.photo.save()
            except OSError as e:
                self.trace(f"não consegui gravar o mapa: {e!r}")

    # ------------------------------------------------------------ teclas
    def release(self) -> None:
        if self.held:
            try:
                self.win.key_up(self.held)
            finally:
                self.held = self._due = None

    def _press(self, key: str) -> None:
        if self.held != key:
            self.release()
            self.win.key_down(key)
            self.held, self._ran = key, True

    def _until(self, t: float) -> None:
        """A tecla é solta em `t`, mesmo que ninguém volte aqui a tempo."""
        self._due = t
        self.win.key_until(self.held, t)

    def _on_trip(self) -> bool:
        return getattr(self.zone, "people", False)

    def _wall(self, c: Cell, key: str) -> bool:
        dx, dy = DIRS[key]
        there = (c[0] + dx, c[1] + dy), OPP[key]
        if (c, key) in self.walls or there in self.walls:
            return True
        if self._on_trip():                            # o que se aprendeu é da zona de caça, não destes mapas
            return False
        return self.lessons.wall(c, key) or self.lessons.wall(*there)

    # ------------------------------------------------------------ ver
    def _shot(self) -> np.ndarray | None:
        """Captura e anota a hora: é a idade da posição que sair dela. Na dúvida, mais velha (solta antes)."""
        t0 = self.clock()
        self.img = self.win.capture()
        self.t_shot = t0 + 0.4 * (self.clock() - t0)
        self._looks += 1
        return self.img

    def _track(self, img: np.ndarray, pos: tuple[int, int]) -> Fix | None:
        """Procura primeiro onde ela deveria estar agora, depois em volta do último lugar visto."""
        dt = self.t_shot - self._t_fix
        gone = self.speed * dt if self.held else 0.0         # tiles que pode ter andado desde então
        if self.held and 0 < dt < 1.5:
            dx, dy = DIRS[self.held]
            step = self.speed * dt * self.photo.tile
            fix = self.photo.track(img, Fix(self.fix.x + dx * step, self.fix.y + dy * step, self.fix.score), pos)
            if fix is not None:
                return fix
        # de perto primeiro: quanto maior a procura, mais lugares parecidos para confundir
        fix = self.photo.track(img, self.fix, pos) if gone < 0.8 else None
        return fix or self.photo.track(img, self.fix, pos, reach=2.6)

    def find_player(self, img: np.ndarray, near: bool) -> tuple[int, int]:
        """Ela na tela. Perto da borda do mapa a câmera para e é ela que anda pela tela.

        `sure` diz se ela foi mesmo vista. Supor o centro da tela perto da borda erra por vários tiles: a gravação do
        trajeto na cidade saiu em ziguezague por isso (RN-165)."""
        self.sure = True
        sprites, tile = self.calib.sprite_images(), self.calib.tile_for(img)
        if sprites:
            if near and self.pos is not None:
                p, s = find_sprite(img, sprites, tile, near=self.pos, radius_tiles=1.6)
                if p is not None and s >= (0.55 if self._could_be(p, tile) else 0.75):
                    return p
            # não está onde estava (na borda do mapa é ela que anda pela tela): procura na tela toda
            p, s = find_sprite(img, sprites, tile)
            if p is not None and s >= 0.75:
                return p
        ox, oy = self.calib.origin(img)
        if sprites and not near:                               # correndo, o desenho dela muda: no centro, basta parecer
            p, s = find_sprite(img, sprites, tile, near=(int(ox), int(oy)), radius_tiles=0.8)
            if p is not None and s >= 0.55:
                return p
        self.sure = False
        if self.pos is not None and near:
            return self.pos
        return int(ox), int(oy)

    def _could_be(self, p: tuple[int, int], tile: float) -> bool:
        """Ela pode ter ido parar em `p` desde a última olhada? Parada na tela, ou indo para onde a tecla manda.

        Atrás de uma copa ela some, e um detalhe parecido do cenário passava por ela (a câmera o leva para trás)."""
        dx, dy = (p[0] - self.pos[0]) / tile, (p[1] - self.pos[1]) / tile
        if key := self.held or self.led:
            hx, hy = DIRS[key]
            if (ahead := dx * hx + dy * hy) > 0:
                reach = 0.35 + self.speed * (1.0 if self.held else 2.0) * max(0.0, self.t_shot - self._t_fix)
                return ahead <= reach and abs(dx * hy) + abs(dy * hx) <= 0.35
        return max(abs(dx), abs(dy)) <= 0.35

    def observe(self, img: np.ndarray) -> tuple[float, float] | None:
        """Onde ela está no mapa (tiles, com fração). None = a tela não é deste mapa (batalha, janela...)."""
        pos = self.find_player(img, near=self.fix is not None)
        # andou e parou: o rastreio parte de um lugar velho, e num chão que se repete ele acha “quase igual” um ou
        # dois tiles ao lado. Parada há tempo de olhar a foto toda. O mesmo se o encaixe andando ficou fraco.
        parked = not self.held and self._ran
        fix = near = self._track(img, pos) if self.fix else None
        if parked:
            fix = None
        elif fix is not None and fix.score < 0.72:
            full = self.photo.locate(img, pos, fix)
            if full is not None and not self._too_far(full):
                fix = full
        if fix is None:
            guess = near or self.fix or self._last
            if guess is not None and not self.held:            # parada, ela está no centro de um tile
                guess = self._snap(guess, pos)
            fix = self.photo.locate(img, pos, guess)
            if fix is not None and self._too_far(fix):
                return None
            if fix is not None and self.fix is not None:   # estava enganada: procura ela na tela inteira
                seen = self.sure
                again = self.find_player(img, near=False)
                if self.sure or not seen:
                    pos = again
                self.sure = self.sure or seen
        if fix is None:
            return None
        if not self.sure:
            pos = self._hidden(img, fix, pos)
        at = self.photo.world(fix, pos)
        if parked:
            self._ran = False
        self._last, self._was = fix, (*at, self.t_shot)
        self.fix, self.pos, self._t_fix, self._jump = fix, pos, self.t_shot, None
        return at

    def expect(self, cell: Cell) -> None:
        """Acabou de passar por uma porta: deve aparecer perto deste tile."""
        self._was = float(cell[0]), float(cell[1]), self.clock()

    def _hidden(self, img: np.ndarray, fix: Fix, pos: tuple[int, int]) -> tuple[int, int]:
        """Ela não foi vista (o nome de alguém, uma copa por cima). O centro da tela só serve se for perto de onde ela
        estava: na borda do mapa a câmera para, e o centro fica vários tiles adiante. Aí ela ficou indo e voltando na
        ponte da Route 24, achando que estava 6 tiles abaixo (RN-167)."""
        if self._was is None:
            return pos
        x, y, t = self._was
        dt = max(0.0, self.t_shot - t)
        reach = 1.0 + (self.speed * dt if self.held or self.led or self._ran else 0.0)
        wx, wy = self.photo.world(fix, pos)
        if dt > KNOWN_S or max(abs(wx - x), abs(wy - y)) <= reach:
            return pos
        t, (ox, oy) = self.photo.tile, self.photo.origin
        spot = round(ox + x * t - fix.x), round(oy + y * t - fix.y)
        if not (0 <= spot[0] < img.shape[1] and 0 <= spot[1] < img.shape[0]):
            return pos
        p, s = find_sprite(img, self.calib.sprite_images(), self.calib.tile_for(img), near=spot,
                           radius_tiles=min(2.0, reach))
        if p is None or s < 0.4:
            return spot
        # encoberta, ela se parece pouco com o desenho: só serve se foi para onde a tecla manda
        dx, dy = DIRS.get(self.held or self.led, (0, 0))
        mx, my = (p[0] - spot[0]) / t, (p[1] - spot[1]) / t
        return p if mx * dx + my * dy >= -0.35 and abs(mx * dy) + abs(my * dx) <= 0.35 and (dx or dy) else spot

    def _snap(self, fix: Fix, pos: tuple[int, int]) -> Fix:
        """O mesmo encaixe, ajustado para ela cair no centro do tile mais próximo."""
        x, y = self.photo.world(fix, pos)
        cx, cy = self.photo.center((round(x), round(y)))
        return Fix(cx - pos[0], cy - pos[1], fix.score)

    def doubt(self) -> None:
        """Pode ter andado bastante desde a última posição: a próxima olhada confere na foto toda."""
        self._ran = True

    def _too_far(self, fix: Fix) -> bool:
        """Apareceu longe de onde estava há um instante: num chão que se repete é quase sempre engano.
        Só acredita quando a tela seguinte diz a mesma coisa."""
        t = self.photo.tile

        def apart(a: Fix, b: Fix) -> float:
            return max(abs(a.x - b.x), abs(a.y - b.y)) / t
        seen, self._jump = self._jump, None
        if self.fix is None and seen is None:             # começo: não há com o que comparar
            return False
        if self.fix is not None and apart(fix, self.fix) <= 3 + self.speed * max(0.0, self.t_shot - self._t_fix):
            return False
        if seen is not None and apart(fix, seen) <= 2 and fix.score >= FAR_SCORE:
            return False
        self._jump = fix
        return True

    def look(self) -> str:
        """Parada: acha a posição com calma e aproveita para completar a foto. '' = achou."""
        img = self._shot()
        if img is None:
            return "lost"
        if not self.photo.same_size(img):
            return "size"
        at = self.observe(img)
        if at is None:
            self.fix = None
            return "lost"
        self.cell = (round(at[0]), round(at[1]))
        centered = max(abs(at[0] - self.cell[0]), abs(at[1] - self.cell[1])) < 0.12
        if self.fix.score >= 0.6 and centered and not self.quick_battle(img):      # a janela dela não entra na foto
            ox, oy = self.photo.origin
            if self.photo.extend(img, self.pos, self.fix, min_new=0.03):
                self.grown = True
                self.fix = Fix(self.fix.x + self.photo.origin[0] - ox, self.fix.y + self.photo.origin[1] - oy,
                               self.fix.score)
                self._last = self.fix
        return ""

    def _settle(self, goal: Cell | None = None) -> bool:
        """Solta a tecla, espera o passo terminar e confirma o tile. False = não reconheceu.

        Parada bem no centro de `goal`, onde devia parar, uma olhada basta."""
        self.release()
        last, t_end = None, self.clock() + 1.0
        while self.clock() < t_end:
            self.sleep(FRAME_S)
            img = self._shot()
            if img is not None and self.quick_battle(img):    # o mapa continua visível atrás da batalha
                return False
            at = self.observe(img) if img is not None else None
            if at is None:
                last = None
                continue
            if goal and max(abs(at[0] - goal[0]), abs(at[1] - goal[1])) < 0.04 or \
                    last is not None and max(abs(at[0] - last[0]), abs(at[1] - last[1])) < 0.05:
                self.cell = (round(at[0]), round(at[1]))
                return True
            last = at
        return self.look() == ""

    # ------------------------------------------------------------ andar
    def step(self) -> Step:
        """Caça por até `budget_s` e volta (sempre com a tecla solta)."""
        if not self.calib.sprite_images() and (why := self._learn_player()):
            return Step("procurando a personagem", trouble=why)
        t0 = self.clock()
        t_end = t0 + self.budget_s
        moved, bumps, self._looks = 0, 0, 0
        try:
            why = self.look()
            while not why and not self.should_stop() and self.clock() < t_end:
                now = self.clock()
                if not self._on_trip() and self.zone.arrived(self.cell):
                    break
                if self.cell in self.zone.walk or self._on_trip():
                    self._out = self._gave_up = 0
                    self.walls = {w: t for w, t in self.walls.items() if now - t < WALL_S}
                elif self._out > OUT_S:
                    self._gave_up += 1
                    if self._gave_up > 4:                  # já avisou: se mandarem continuar, tenta de novo
                        self._out = self._gave_up = 0
                    return Step("fora do verde", moved, trouble="no_path")
                path = self.zone.next_legs(self.cell, self._wall)
                if not path and (self.walls or self.lessons.walls):
                    self.walls.clear()
                    self.zone.shut.clear()
                    self.lessons.doubt()
                    self._bumps.clear()                    # alguém fechou a passagem: tenta de novo por ela
                    path = self.zone.next_legs(self.cell, self._wall)
                if not path:
                    return Step("sem caminho", moved, trouble="no_path")
                start = self.cell
                end, n = self._follow(path, t_end)
                moved += n
                if end in ("battle", "lost"):
                    return Step("andando", moved, battle=end == "battle", trouble="lost" if end == "lost" else "")
                if end == "stop":
                    break
                if not moved and self.clock() - t0 > FROZEN_S:
                    return Step("travada", trouble="stuck")
                bumps = bumps + 1 if end == "blocked" and self.cell == start else 0
                if bumps >= 6:
                    return Step("travada", moved, trouble="stuck")
            return Step("andando", moved, trouble=why)
        finally:
            self.release()
            if self.zone and self.cell not in self.zone.walk and not self._on_trip():
                self._out += self.clock() - t0
            if moved:
                self.trace(f"ritmo: {moved} tiles, {self._looks / max(0.1, self.clock() - t0):.0f} olhadas/s, "
                           f"{self.speed:.1f} tiles/s, em {self.cell[0]},{self.cell[1]}")

    def _follow(self, path: list[tuple[str, int]], t_end: float) -> tuple[str, int]:
        """Anda os trechos sem parar entre eles. ('done' | 'blocked' | 'battle' | 'lost' | 'stop', tiles)"""
        todo, moved, came = list(path), 0, ""
        while todo:
            key, n = todo[0]
            green = self.cell in self.zone.walk
            end = self.cell[0] + DIRS[key][0] * n, self.cell[1] + DIRS[key][1] * n
            edge = green and self.zone.edge(end, key) and not self._wall(end, key)
            if came and (not self._on_trip() and self.lessons.corner(self.cell, came, key) or edge and n == 1
                         or green and not self._seen and self.zone.tight(self.cell, came, key)):
                came = ""                       # já virou aqui fora do lugar, ou é rente à borda: para e confere antes
                if not self._settle(self.cell):
                    img = self.img
                    return ("battle" if img is not None and self.quick_battle(img) else "lost"), moved
                todo = self.zone.next_legs(self.cell, self._wall) or []
                continue
            todo.pop(0)
            a = self.cell
            how = self._leg(key, n, edge)
            blind = how == "blind" or edge and how == "done"
            if blind:
                if not self._settle(end):
                    img = self.img
                    return ("battle" if img is not None and self.quick_battle(img) else "lost"), moved
                went = abs(self.cell[0] - a[0]) + abs(self.cell[1] - a[1])
                if not self._timed and went < n:          # soltou cedo demais para medir: ela é mais lenta que isso
                    self.speed = max(TOP, 0.8 * self.speed)
                moved += went
                self._slow = 0 if went else self._slow + 1
                if self._slow >= 4:                       # nem segurando mais tempo ela sai do lugar
                    self._slow = 0
                    self._bump(self.cell, key)
                    return "blocked", moved
            elif how != "done":
                if how == "stop":
                    self.release()
                    return how, moved
                if how == "battle":
                    return how, moved
                if not self._settle():
                    img = self.img
                    return ("battle" if img is not None and self.quick_battle(img) else "lost"), moved
                n = abs(self.cell[0] - a[0]) + abs(self.cell[1] - a[1])
                if came and not self._on_trip() and self._missed_corner(a, came, key):
                    pass                                  # não é parede: a curva é que foi feita fora do lugar
                elif how == "blocked":                    # mesmo tendo andado antes: é ali que não passa
                    self._bump(self.cell, key)
                self.trace(f"{a[0]},{a[1]} {key}: {how} em {self.cell[0]},{self.cell[1]}")
                return how, moved + n
            came = "" if blind else key
            if blind:                                     # soltou pela previsão: confere antes de seguir
                if self.clock() >= t_end:
                    break
                todo = self.zone.next_legs(self.cell, self._wall) or []
                continue
            dx, dy = DIRS[key]
            self.cell = (a[0] + dx * n, a[1] + dy * n)    # já entrou nele: é onde o passo vai terminar
            moved += n
            if self.clock() >= t_end:                     # caminho longo não atrasa a leitura do chat
                break
            if not todo:
                todo = self.zone.next_legs(self.cell, self._wall) or []
        goal = self.cell
        if not self._settle(goal):
            img = self.img
            return ("battle" if img is not None and self.quick_battle(img) else "lost"), moved
        if self.cell != goal:
            self.trace(f"queria parar em {goal[0]},{goal[1]} e parou em {self.cell[0]},{self.cell[1]}")
        return "done", moved

    def _bump(self, c: Cell, key: str) -> None:
        """Não saiu do lugar: pode ter sido só um engasgo do jogo. Parede é quando acontece de novo."""
        now = self.clock()
        if self._on_trip():
            dx, dy = DIRS[key]
            x, y = c[0] + dx, c[1] + dy
            if (x, y) in self.zone.walk:                  # por ali se passa: é alguém, visto de qualquer lado
                for k, (ex, ey) in DIRS.items():
                    self.walls[((x - ex, y - ey), k)] = now - WALL_S + PERSON_S
            else:
                self.walls[(c, key)] = now
            return
        if c not in self.zone.walk:                       # fora do verde: tenta por outro lado, sem insistir
            self.walls[(c, key)] = now
            self.zone.shut.add((c, key))
            return
        if now - self._bumps.get((c, key), -1e9) < WALL_S:
            if (c, key) not in self.walls and self.lessons.hit(c, key):
                self.trace(f"🧱 {c[0]},{c[1]} {key}: barra sempre, não tento mais")
            self.walls[(c, key)] = now
        self._bumps[(c, key)] = now

    def _missed_corner(self, corner: Cell, came: str, key: str) -> bool:
        """Era para virar em `corner`, vindo por `came`, e ela saiu um tile antes ou depois?"""
        dx, dy = DIRS[came]
        off = (self.cell[0] - corner[0]) * dx + (self.cell[1] - corner[1]) * dy
        if DIRS[key] in (DIRS[came], DIRS[OPP[came]]) or abs(off) != 1:
            return False
        if self.lessons.missed(corner, came, key):
            self.trace(f"↪ {corner[0]},{corner[1]} {came}→{key}: passo a parar nesta curva para conferir")
        return True

    def _sharp(self) -> bool:
        """As medidas acompanham a personagem (menos de meio tile entre uma e outra)? Então dá para emendar
        o próximo trecho sem parar para conferir."""
        return self._timed and self._lag * self.speed <= 0.5

    def _agrees(self, last: tuple[float, float], along: float) -> bool:
        """A posição de agora é a que se espera, pela anterior e pela velocidade dela?"""
        dt = self.t_shot - last[1]
        return last[0] > 0.08 and dt < 0.4 and abs(along - last[0] - self.speed * dt) < 0.35

    def _leg(self, key: str, n: int, edge: bool = False) -> str:
        """Segura `key` até entrar no n-ésimo tile. Não solta no fim ('done'): quem segue troca a tecla.

        'blind': as medidas estão demorando mais que meio tile (PC ocupado, ela muito rápida); a soltura foi
        pela previsão e é preciso conferir onde ela parou."""
        dx, dy = DIRS[key]
        a = self.cell
        inside = a in self.zone.walk
        self._press(key)
        self._seen = False
        best, t_best, blind, still = -9.0, self.clock(), 0, 0
        t_down = t_best
        full, late = n, LATE
        if edge and n == 1:                                        # já está parada e conferida: um tile, pelo relógio
            pace = max(self.speed, TOP) if self._timed else 1.5 * TOP
            self._until(t_down + min(AIM / pace + 0.12 * self._slow, TAP / pace))
            self.sleep(max(0.0, self._due - self.clock()))
            self.release()
            return "blind"
        if edge:                                       # até ter certeza de onde está, para um tile antes
            n -= 1
        self._until(t_down + (n - 1 + LATE) / max(self.speed, TOP) + 0.12 * self._slow)
        t_check, last = t_best, None                   # last: (posição no trecho, hora da captura)
        while True:
            t0 = self.clock()
            if self.should_stop():
                return "stop"
            if t0 >= self._due:                                # o relógio já soltou
                self.release()
                return "blind"
            # quando ela terá entrado no último tile, pelo que se sabe até aqui
            if last is not None and last[0] > 0.08:
                due = last[1] + (n - 1 + AIM - last[0]) / self.speed
            else:                                              # ainda parada: supõe que sai já
                due = max(t_down, last[1] if last else t_down) + (n - 1 + AIM) / self.speed + 0.12 * self._slow
            if t0 + self._lag > due:                           # a próxima medida chegaria tarde
                if self._sharp() and last is not None and last[0] > 0.08:
                    self.sleep(max(0.0, due - 0.2 / self.speed - t0))    # olha logo que ela entra
                else:
                    self.sleep(max(0.0, due - t0))
                    self.release()
                    return "blind"
            img = self._shot()
            at = self.observe(img) if img is not None else None
            now = self.clock()
            if at is None or now - t_check > 0.25:
                t_check = now
                if img is not None and self.quick_battle(img):
                    self.release()
                    return "battle"
            if at is None:
                blind += 1
                if blind >= 3 or now - self._t_fix > 0.8:      # segurando a tecla sem ver: melhor soltar
                    return "off"
                continue
            if now >= self._due:                               # soltou enquanto a tela era lida: vê onde ela parou
                self.release()
                return "blind"
            blind = 0
            along = (at[0] - a[0]) * dx + (at[1] - a[1]) * dy
            side = abs((at[0] - a[0]) * dy) + abs((at[1] - a[1]) * dx)
            if inside and (round(at[0]), round(at[1])) not in self.zone.walk:
                return "off"                                   # saiu do verde: solta já
            if n < full and along >= n - 2 and last is not None and self._timed and side < 0.2 and self.sure \
                    and self.fix.score >= FAR_SCORE and now - self.t_shot < 0.2 and self._agrees(last, along):
                n, late = full, LATE_EDGE
            if last is not None and self.t_shot > last[1]:
                v = (along - last[0]) / (self.t_shot - last[1])
                if 1.5 < v < 25 and last[0] > 0.1:              # andando de verdade nas duas medidas
                    self.speed += (0.4 if self._timed else 1.0) * (v - self.speed)
                    self._timed = True
            last = (along, self.t_shot)
            if along > 0.08:
                self._until(self.t_shot + max(0.0, n - 1 + late - along) / self.speed)
            elif now - t_down < STALL_S:                       # ainda não saiu: a hora conta de quando sair
                self._until(max(self._due, self.t_shot + (n - 1 + LATE) / max(self.speed, TOP) + 0.12 * self._slow))
            # onde ela está agora: o que se viu, mais o que andou desde aquela captura
            going = along > 0.08
            ahead = along + (self.speed * (now - self.t_shot) if going else 0.0)
            if ahead >= n - 1 + INTO and (side < 0.6 or along >= n):
                if side >= 0.6 or along >= n + 0.6:
                    return "off"
                self._seen = side < 0.3 and n - 1 <= along < n - 0.1
                return "done" if self._sharp() else "blind"
            self._lag = max(FRAME_S, now - t0, 0.93 * self._lag)
            if along > best + 0.08:
                best, t_best, still = along, now, 0
            else:
                still += 1
                if still >= 4 and now - t_best > STALL_S:
                    return "blocked"
            pace = FRAME_S
            if going and side < 0.2:                           # longe do fim: olha menos (a CPU agradece)
                left = (n - 1 + INTO - ahead) / self.speed - self._lag
                pace = min(REST_S, max(FRAME_S, 0.45 * left))
            self.sleep(max(0.004, pace - (self.clock() - t0)))

    # ------------------------------------------------------------ a personagem
    def learn_player(self) -> bool:
        """Dá 1 passo para cada lado e volta, uma vez só, e guarda recortes dela."""
        img = self.win.capture()
        tile = self.calib.tile_for(img)
        self.trace("aprendendo o visual da personagem (1 passo para cada lado e volta)")
        shots: list = []
        pos = locate_by_step(self.win, tile, self.calib.player_offset[1], in_battle=self.quick_battle, shots=shots)
        new = sprites_from_shots(shots, pos, tile) if pos else []
        if not new:
            return False
        self.calib.set_sprites(new)
        if not self.calib.tile:
            self.calib.tile, self.calib.resolution = tile, (img.shape[1], img.shape[0])
        try:
            self.calib.save()
        except OSError:
            pass
        self.pos = pos
        return True

    def _learn_player(self) -> str:
        """Na caça, só aprende se houver verde dos 4 lados: os passos não podem tirá-la da zona."""
        why = self.look()
        if why:
            return "" if self.img is not None and self.quick_battle(self.img) else why
        x, y = self.cell
        around = [(x + dx, y + dy) for dx, dy in DIRS.values()]
        if not all(self.photo.cells.get(c) == WALK for c in [self.cell, *around]) or not self.learn_player():
            return "no_player"
        self.reset()
        return ""
