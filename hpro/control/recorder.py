"""Fotografar o mapa e marcar a zona andando, enquanto a jogadora leva a personagem (bot parado).

Só usa telas em que o jogo está na frente: com outra janela por cima, a foto sairia com ela. Batalha no meio não
atrapalha: o que apareceu pouco antes, durante e logo depois dela não entra na foto (RN-149).
"""
from __future__ import annotations

import math
import threading
import time
from collections import deque

import cv2
import numpy as np

from .photomap import WALK, Cell, Fix, PhotoMap
from .trip import fill

HOLD_S = 0.8                      # uma tela só entra na foto se nenhuma batalha abrir até esse tempo depois dela
SHOTS_S = 0.1                     # uma foto da tela a cada tanto
RAW, MOST = 20, 1500              # telas esperando: as primeiras inteiras, o resto em JPEG, e quantas no máximo
CALM_S = 1.0                      # depois da batalha a janela dela ainda está sumindo


def crossed(before: tuple[float, float] | None, at: tuple[float, float]) -> list[Cell]:
    """Os tiles pisados entre duas olhadas. Correndo, ela raramente é vista bem no centro de um; mas quem vai de 3,4 a
    5,1 na mesma linha passou pelo 4 e pelo 5."""
    c = round(at[0]), round(at[1])
    here = [c] if max(abs(at[0] - c[0]), abs(at[1] - c[1])) <= 0.3 else []
    if before is None:
        return here
    k = 0 if abs(at[0] - before[0]) > abs(at[1] - before[1]) else 1
    a, b = before[k], at[k]
    if abs(at[1 - k] - before[1 - k]) > 0.15 or abs(b - a) > 3:           # virou no meio, ou não dá para saber
        return here
    line = range(math.ceil(a - 0.1), math.floor(b + 0.1) + 1) if b > a else \
        range(math.floor(a + 0.1), math.ceil(b - 0.1) - 1, -1)
    out = [(n, c[1]) if k == 0 else (c[0], n) for n in line]
    return out if not here or c in out else out + here


class Camera:
    """Fotografa a tela num ritmo fixo, enquanto o gravador analisa no ritmo dele (RN-166).

    Analisar uma tela às vezes demora mais que um passo, e muito mais num mapa grande. Fotografando só quando a análise
    acabava, ela corria seis tiles entre duas olhadas e atravessava um mapa inteiro sem ser vista."""

    def __init__(self, win, front, clock, every: float = SHOTS_S):
        self.win, self.front, self.clock, self.every = win, front, clock, every
        self.shots: deque[tuple[float, np.ndarray]] = deque()
        self.failed = 0                        # capturas seguidas que deram erro
        self._over = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True, name="hpro-camera")
        self._thread.start()

    def stop(self) -> None:
        self._over.set()
        if self._thread is not None:
            self._thread.join(timeout=2)

    def _run(self) -> None:
        while not self._over.is_set():
            t = self.clock()
            try:
                self.shoot(t)
                self.failed = 0
            except Exception:  # noqa: BLE001 - uma captura que falhou não perde a gravação
                self.failed += 1
            self._over.wait(max(0.01, self.every - (self.clock() - t)))

    def shoot(self, t: float) -> None:
        # confere antes e depois: a janela pode mudar durante a captura
        if len(self.shots) >= MOST or not self.front():
            return
        img = self.win.capture()
        if img is None or not self.front():
            return
        if len(self.shots) >= RAW:
            img = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 95])[1]
        self.shots.append((t, img))

    def take(self) -> tuple[float, np.ndarray] | None:
        """A tela mais antiga que falta analisar."""
        if not self.shots:
            return None
        t, img = self.shots.popleft()
        return t, img if img.ndim == 3 else cv2.imdecode(img, cv2.IMREAD_COLOR)


class MapRecorder:
    def __init__(self, walker, area: PhotoMap, log=print, paint: bool = False, new: bool = True,
                 interval: float = SHOTS_S):
        """`paint`: pinta de verde por onde ela passar. `new`: foto do zero (senão continua a do mapa)."""
        self.walker, self.map, self.log = walker, area, log
        self.paint, self.new, self.interval = paint, new, interval
        self.now = 0.0                         # a hora da tela que está sendo analisada
        self.path: list[Cell] = []             # tiles por onde ela passou, na ordem
        self._spot: tuple[float, float] | None = None        # onde ela foi vista da última vez
        self._still = 0                        # telas seguidas em que ela não saiu do lugar
        self._seen_at = 0.0
        self.begun = False                     # passou da preparação: o que há é aproveitável
        self.lost = 0
        self.at: tuple[float, float] | None = None           # onde ela está nesta olhada (None = não reconheceu)
        self.at_before: tuple[float, float] | None = None
        self.fighting = False
        self._fought_at = -1e9
        self._waiting: list[tuple[float, np.ndarray, tuple, float, float, float]] = []       # telas à espera de entrar
        self.error = ""
        self._warned = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def active(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="hpro-foto")
        self._thread.start()

    def _front(self) -> bool:
        return bool(getattr(self.walker.win, "in_front", lambda: True)())

    def _run(self) -> None:
        try:
            if not self._begin():
                return
            self.begun = True
            cam, bad = Camera(self.walker.win, self._front, self.walker.clock, self.interval), 0
            cam.start()
            try:
                while True:
                    if self._stop.is_set():
                        cam.stop()                   # ela já chegou: termina de analisar o que foi fotografado
                    shot = cam.take()
                    if shot is None:
                        if self._stop.is_set():
                            break
                        if cam.failed >= 20:
                            raise RuntimeError("o Windows não está entregando a imagem do jogo")
                        time.sleep(0.02)
                        continue
                    try:
                        self.tick(shot)
                        bad = 0
                    except Exception:  # noqa: BLE001 - uma tela estranha não perde a gravação
                        bad += 1
                        if bad >= 5:
                            raise
            finally:
                cam.stop()
        except Exception as e:  # noqa: BLE001 - some com a janela do jogo etc.: aparece no registro
            self.error = f"a gravação parou: {e!r}"
            self.log(f"⚠ {self.error}")
        finally:
            self.walker.release()

    def _begin(self) -> bool:
        w = self.walker
        w.photo = self.map
        try:
            w.win.focus()
        except Exception:  # noqa: BLE001 - sem foco: espera ela clicar no jogo
            pass
        t_end = time.time() + 20
        while not self._front():
            if self._stop.is_set() or time.time() > t_end:
                return self._fail("o jogo não ficou na frente das outras janelas: clique nele e comece de novo")
            time.sleep(0.2)
        time.sleep(0.4)                          # o HUD ainda pode estar sumindo da tela
        if not w.calib.sprite_images():
            if not w.learn_player():
                return self._fail("não reconheci a personagem: deixe os quatro lados dela livres e comece de novo")
            time.sleep(0.4)
        img = w.win.capture()
        if img is None or w.quick_battle(img):
            return self._fail("não consegui ver o mapa (batalha aberta ou janela minimizada)")
        if self.new:
            pos = w.find_player(img, near=False)
            self.map.begin(img, pos, w.calib.tile_for(img))
            if self.map.locate(img, pos) is None:
                return self._fail("o cenário tem poucos detalhes aqui: comece num lugar com mais coisas em volta")
            self.log("📷 fotografando: ande por toda a região e clique em “Concluir”")
        elif self.paint:
            self.log("🚶 marcando: ande por onde ela vai caçar e clique em “Concluir”")
        self.tick()                              # o tile em que ela começa também conta
        return True

    def _fail(self, why: str) -> bool:
        self.error = why
        self.log(f"⚠ {why}")
        return False

    def _shot(self) -> tuple[float, np.ndarray] | None:
        """Uma tela, agora."""
        if not self._front():
            return None
        t = self.walker.clock()
        img = self.walker.win.capture()
        return None if img is None or not self._front() else (t, img)

    def tick(self, shot: tuple[float, np.ndarray] | None = None) -> None:
        """Uma olhada: acha a posição, aumenta a foto e anota o tile."""
        shot = shot or self._shot()
        if shot is None:
            return
        w = self.walker
        now, img = shot
        self.now = w.t_shot = now
        if now - self._seen_at > 0.25:           # um buraco entre as telas: ela pode ter andado mais de um tile
            w.doubt()
        self._seen_at = now
        self.at = None
        self.fighting = bool(w.quick_battle(img))
        if self.fighting:                        # o mapa continua visível atrás da janela, que ainda pode estar abrindo
            self._waiting.clear()
            self._fought_at = now
            w.doubt()
            return
        at = w.observe(img)
        if at is None:
            w.fix = self._spot = None
            self._waiting.clear()                # a tela de antes já podia ser a de uma porta se fechando
            if not self.calm():
                return
            self.lost += 1
            if self.lost == 30 and not self._warned:
                self._warned = True
                self.log("⚠ não reconheço esta parte: volte um pouco para onde já foi fotografado")
            return
        self._still = self._still + 1 if self.at_before and max(
            abs(at[0] - self.at_before[0]), abs(at[1] - self.at_before[1])) < 0.02 else 0
        if self._still == 1:                     # parou: há tempo de conferir na foto toda
            w.doubt()
        self.at = self.at_before = at
        self.lost, self._warned = 0, False
        if self.calm() and w.sure:
            ox, oy = self.map.origin
            self._waiting.append((now, img, w.pos, w.fix.x - ox, w.fix.y - oy, w.fix.score))
        self._photograph(now - HOLD_S)
        if w.sure:
            self.path += [c for c in crossed(self._spot, at) if not self.path or self.path[-1] != c]
            self._spot = at

    def calm(self) -> bool:
        """Já faz um instante que não há batalha?"""
        return self.now - self._fought_at > CALM_S

    def _photograph(self, until: float) -> None:
        """Aumenta a foto com as telas vistas até `until`: nenhuma batalha abriu logo depois delas."""
        w = self.walker
        while self._waiting and self._waiting[0][0] <= until:
            _, img, pos, dx, dy, score = self._waiting.pop(0)
            ox, oy = self.map.origin
            if self.map.extend(img, pos, Fix(ox + dx, oy + dy, score)) and w.fix is not None:
                # a foto pode ter ganhado margem à esquerda/em cima: o encaixe de agora anda junto
                w.fix = Fix(w.fix.x + self.map.origin[0] - ox, w.fix.y + self.map.origin[1] - oy, w.fix.score)
                w._last = w.fix

    def stop(self) -> bool:
        """Termina. True = há o que guardar."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join()                  # a fila é finita: fechar antes gravaria um trajeto ainda sendo mudado
        if self.begun and self.map.image is not None:
            self._photograph(float("inf"))
        return self.begun and self.map.image is not None

    def finish(self) -> int:
        """Pinta o que ela percorreu, se for o caso. Devolve quantos tiles ficaram verdes."""
        if not self.paint:
            return 0
        done = set(fill(self.path))
        for c in done:
            self.map.cells[c] = WALK
        return len(done)
