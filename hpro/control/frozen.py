"""O jogo congelou com a janela aberta? Fecha à força, e o bot o abre de novo como em qualquer queda (RN-154).

Dois sinais. O Windows diz que a janela parou de responder: visto numa thread à parte, porque ler a tela de um jogo
travado pode prender quem pediu. E a imagem que não muda em nada: no jogo vivo o relógio e a personagem sempre mudam."""
from __future__ import annotations

import threading
import time

import numpy as np

from . import winapi as api

EVERY_S = 2.0
HUNG_S = 30.0                     # sem responder por isso tudo: uma troca de lugar pesada dura bem menos
OPENING_S = 90.0                  # abrindo, o jogo fica sem responder por mais tempo
STILL_S = 180.0                   # a mesma imagem, ponto por ponto
GAP_S = 20.0                      # sem olhar por isso tudo (PC suspenso, batalha, espera): conta de novo


class FrozenWatch:
    def __init__(self, bot):
        self.bot = bot
        self._over = threading.Event()
        self._hung_at = self._looked = 0.0
        self._img: np.ndarray | None = None
        self._img_at = self._seen = 0.0

    def start(self) -> None:
        self._over = over = threading.Event()
        self._hung_at, self._img = 0.0, None

        def loop():
            while not over.wait(EVERY_S):
                try:
                    self.check()
                except Exception as e:  # noqa: BLE001 - a vigia nunca derruba a caça
                    self.bot.trace(f"vigia do jogo: {e!r}")
        threading.Thread(target=loop, daemon=True, name="hpro-vigia").start()

    def stop(self) -> None:
        self._over.set()

    def check(self) -> None:
        """A janela responde ao Windows? Em pausa não mexe em nada: quem está no jogo é ela."""
        now, b = time.time(), self.bot
        gap, self._looked = now - self._looked, now
        if b.paused or b.stopping or not b.win.hung():
            self._hung_at = 0.0
            return
        if not self._hung_at or gap > GAP_S:
            self._hung_at = now
        if now - self._hung_at >= (OPENING_S if b.out else HUNG_S):
            self._hung_at = 0.0
            self._end("a janela parou de responder")

    def picture(self, img: np.ndarray) -> None:
        """Cada olhada da caça passa por aqui; compara no máximo uma vez a cada 2 s."""
        now = time.time()
        if self._img is not None and now - self._seen < EVERY_S:
            return
        gap, self._seen = now - self._seen, now
        if self._img is None or gap > GAP_S or not np.array_equal(img, self._img):
            self._img, self._img_at = img, now
        elif now - self._img_at >= STILL_S:
            self._img = None
            if not api.screen_locked():
                self._end("a imagem parou")

    def _end(self, why: str) -> None:
        b = self.bot
        b.log(f"⚠ o jogo congelou ({why}): fecho e abro de novo")
        if not b.win.end_game():
            b.log("⚠ não consegui fechar o jogo congelado: tento de novo daqui a pouco")
