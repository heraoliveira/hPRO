"""Solta uma tecla numa hora marcada, numa thread própria.

Quem anda olha a tela para saber quando soltar, e uma olhada que demora (PC ocupado) atrasava a soltura: ela passava do
ponto. Com a hora marcada, a tecla é solta mesmo que a olhada ainda não tenha voltado."""
from __future__ import annotations

import threading
import time


class KeyTimer:
    def __init__(self, release):
        self._release = release                # chamado com a tecla, fora da thread de quem marcou
        self.lock = threading.RLock()
        self._cv = threading.Condition(self.lock)
        self._due: tuple[float, str] | None = None
        self._thread: threading.Thread | None = None

    def at(self, t: float, key: str) -> None:
        with self._cv:
            self._due = t, key
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="solta-tecla", daemon=True)
                self._thread.start()
            self._cv.notify()

    def cancel(self) -> None:
        with self._cv:
            self._due = None

    def _run(self) -> None:
        with self._cv:
            while True:
                if self._due is None:
                    self._cv.wait()
                    continue
                left = self._due[0] - time.time()
                if left > 0:
                    self._cv.wait(left)
                    continue
                key, self._due = self._due[1], None
                self._release(key)             # com a trava: ninguém aperta outra tecla no meio
