"""Descanso: um tempo parada, sem mandar nada ao jogo, entre as batalhas (RN-164) e ao capturar um raro (RN-169)."""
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
        self._rare = False                       # capturou um raro: este descanso é por isso

    def restart(self) -> None:
        self._from, self._after, self.until, self._rare = self.stats.encounters, 0, 0.0, False

    def caught_rare(self) -> None:
        self._rare = True

    def step(self) -> bool:
        """No mapa, sem batalha. True = está descansando: ninguém mexe no jogo."""
        now, r = time.time(), self.cfg.rest
        if self.until:
            if (self._rare or r.enabled) and now < self.until:
                left = round(self.until - now)
                self.stats.state = f"descansando: volto em {left // 60}:{left % 60:02d}"
                return True
            self.restart()
            self.log("▶ fim do descanso: voltando a caçar")
            return False
        if self._rare:
            if self.bot.trips.busy or self.bot.dialogs.due:
                return False
            return self._stop(random.uniform(r.min_rare_minutes, r.max_rare_minutes), "🎉 capturei um raro")
        if not r.enabled:
            self._after = 0
            return False
        if not self._after:
            self._from, self._after = self.stats.encounters, random.randint(r.min_battles, r.max_battles)
            self.trace(f"próximo descanso daqui a {self._after} batalhas")
        done = self.stats.encounters - self._from
        if done < self._after or self.bot.trips.busy or self.bot.dialogs.due:      # termina o que está fazendo antes
            return False
        return self._stop(random.uniform(r.min_minutes, r.max_minutes), f"☕ {done} batalhas")

    def _stop(self, minutes: float, why: str) -> bool:
        self.until = time.time() + 60 * minutes
        self.bot.walker.release()
        self.log(f"{why}: descanso de {minutes:.1f} min".replace(".", ","))
        return True
