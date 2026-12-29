"""Descanso entre batalhas: um tempo parada, sem mandar nada ao jogo (RN-164)."""
from __future__ import annotations

import random
import time

from .part import Part


class Rest(Part):
    def __init__(self, bot):
        super().__init__(bot)
        self._from = 0                           # quantas batalhas a sessão tinha quando começou a contar
        self._after = 0                          # descansa depois de quantas (0 = ainda não sorteado)
        self.until = 0.0                         # descansando até quando (0 = não está)

    def restart(self) -> None:
        self._from, self._after, self.until = self.stats.encounters, 0, 0.0

    def step(self) -> bool:
        """No mapa, sem batalha. True = está descansando: ninguém mexe no jogo."""
        now, r = time.time(), self.cfg.rest
        if self.until:
            if r.enabled and now < self.until:
                left = round(self.until - now)
                self.stats.state = f"descansando: volto em {left // 60}:{left % 60:02d}"
                return True
            self.restart()
            self.log("▶ fim do descanso: voltando a caçar")
            return False
        if not r.enabled:
            self._after = 0
            return False
        if not self._after:
            self._from, self._after = self.stats.encounters, random.randint(r.min_battles, r.max_battles)
            self.trace(f"próximo descanso daqui a {self._after} batalhas")
        done = self.stats.encounters - self._from
        if done < self._after or self.bot.trips.busy or self.bot.dialogs.due:      # termina o que está fazendo antes
            return False
        seconds = 60 * random.uniform(r.min_minutes, r.max_minutes)
        self.until = now + seconds
        self.bot.walker.release()
        self.log(f"☕ {done} batalhas: descanso de {seconds / 60:.1f} min".replace(".", ","))
        return True
