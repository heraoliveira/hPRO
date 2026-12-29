"""Fotografar o mapa e marcar a zona andando, enquanto a jogadora leva a personagem (bot parado).

Só usa telas em que o jogo está na frente: com outra janela por cima, a foto sairia com ela. Batalha no meio não
atrapalha: o que apareceu pouco antes, durante e logo depois dela não entra na foto (RN-149).
"""
from __future__ import annotations

import threading
import time

import numpy as np

from .photomap import WALK, Cell, Fix, PhotoMap

HOLD_S = 0.8                      # uma tela só entra na foto se nenhuma batalha abrir até esse tempo depois dela
CALM_S = 1.0                      # depois da batalha a janela dela ainda está sumindo


class MapRecorder:
    def __init__(self, walker, area: PhotoMap, log=print, paint: bool = False, new: bool = True,
                 interval: float = 0.12):
        """`paint`: pinta de verde por onde ela passar. `new`: foto do zero (senão continua a do mapa)."""
        self.walker, self.map, self.log = walker, area, log
        self.paint, self.new, self.interval = paint, new, interval
        self.path: list[Cell] = []             # tiles por onde ela passou, na ordem
        self._seen_at = 0.0
        self.begun = False                     # passou da preparação: o que há é aproveitável
        self.lost = 0
        self.at: tuple[float, float] | None = None           # onde ela está nesta olhada (None = não reconheceu)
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
            bad = 0
            while not self._stop.is_set():
                try:
                    self.tick()
                    bad = 0
                except Exception:  # noqa: BLE001 - uma captura que falhou não perde a gravação
                    bad += 1
                    if bad >= 5:
                        raise
                time.sleep(self.interval)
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

    def tick(self) -> None:
        """Uma olhada: acha a posição, aumenta a foto e anota o tile."""
        if not self._front():
            return
        w = self.walker
        img = w.win.capture()
        # confere de novo: a janela pode ter mudado durante a captura
        if img is None or not self._front():
            return
        now = time.time()
        if now - self._seen_at > 0.2:            # PC lento: ela pode ter andado mais de um tile
            w.doubt()
        self._seen_at = now
        self.at = None
        self.fighting = bool(w.quick_battle(img))
        if self.fighting:                        # o mapa continua visível atrás da janela, que ainda pode estar abrindo
            self._waiting.clear()
            self._fought_at = w.clock()
            w.doubt()
            return
        at = w.observe(img)
        if at is None:
            w.fix = None
            self._waiting.clear()                # a tela de antes já podia ser a de uma porta se fechando
            if not self.calm():
                return
            self.lost += 1
            if self.lost == 15 and not self._warned:
                self._warned = True
                self.log("⚠ não reconheço esta parte: volte um pouco para onde já foi fotografado")
            return
        self.at = at
        self.lost, self._warned = 0, False
        if self.calm() and w.sure:
            ox, oy = self.map.origin
            self._waiting.append((w.clock(), img, w.pos, w.fix.x - ox, w.fix.y - oy, w.fix.score))
        self._photograph(w.clock() - HOLD_S)
        c = (round(at[0]), round(at[1]))
        # no meio do passo ainda não chegou: espera cair perto do centro do tile
        if w.sure and max(abs(at[0] - c[0]), abs(at[1] - c[1])) <= 0.3 and (not self.path or self.path[-1] != c):
            self.path.append(c)

    def calm(self) -> bool:
        """Já faz um instante que não há batalha?"""
        return self.walker.clock() - self._fought_at > CALM_S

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
            self._thread.join(timeout=5)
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


def fill(path: list[Cell], gap: int = 4) -> list[Cell]:
    """Completa os tiles pulados entre duas olhadas quando o trecho é reto e curto."""
    out: list[Cell] = []
    for c in path:
        if out:
            a = out[-1]
            dx, dy = c[0] - a[0], c[1] - a[1]
            if (dx == 0) != (dy == 0) and abs(dx) + abs(dy) <= gap:
                sx, sy = (dx > 0) - (dx < 0), (dy > 0) - (dy < 0)
                out += [(a[0] + sx * k, a[1] + sy * k) for k in range(1, abs(dx) + abs(dy))]
        if not out or out[-1] != c:
            out.append(c)
    return out
