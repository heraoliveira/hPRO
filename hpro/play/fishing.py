"""Caça pescando (RN-182): parada no ponto, de frente para a água, usa a vara do atalho 1 até um Pokémon morder.

O balão com reticências sobre ela diz que a vara está na água; só dá para usar de novo depois que ele some. A batalha é
a mesma dos outros tipos de caça."""
from __future__ import annotations

import random

from ..control.walker import Step
from ..control.zone import FishZone
from ..vision.balloon import fishing
from .part import Part

ROD = "1"                      # o atalho da vara
CAST = "pescando"
SHOWS_S = 2.5                  # o balão aparece bem antes disso
LASTS_S = 20.0                 # ... e nunca dura isso tudo
LOOK_S = 0.15
AFTER_S = (0.9, 1.6)           # do balão sumir até usar a vara de novo: a batalha pode estar abrindo
DARKER = 0.85                  # a tela escureceu: é a batalha abrindo, e nela a tecla 1 é o Fight
OPENING_S = 3.0
STAY = (10, 25)                # vezes que usa a vara em um ponto antes de trocar
MOVE_ON, GIVE_UP = 3, 8        # vezes seguidas sem o balão: troca de ponto; chama a jogadora


class Fishing(Part):
    def __init__(self, bot):
        super().__init__(bot)
        self.restart()

    def restart(self) -> None:
        self._faced = None               # em que ponto já está virada para a água
        self._left = random.randint(*STAY)
        self._misses = 0                 # vezes seguidas em que o balão não apareceu

    @property
    def on(self) -> bool:
        return isinstance(self.bot.walker.zone, FishZone)

    def step(self) -> Step:
        """Vai até o ponto, se não está nele, e usa a vara uma vez."""
        w = self.bot.walker
        if w.fix is None:                # houve batalha, pausa ou susto
            self._faced = None
        r = w.step()
        if r.trouble or r.battle or w.fix is None or not w.zone.arrived(w.cell):
            return r
        self.stats.state = CAST
        spot = w.cell
        if self._faced != spot and (why := self._face(spot)) is not None:
            return why
        end = self._cast()
        if end == "battle":
            self._misses = 0
            return Step(CAST, r.moved, battle=True)
        if end == "stop":
            return Step("parada", r.moved)
        if end == "done":
            self._misses, self._left = 0, self._left - 1
            if self._left <= 0:
                self._move_on(spot)
            return Step(CAST, r.moved)
        return self._missed(spot, r.moved)

    def _face(self, spot) -> Step | None:
        """Vira para a água com um toque: a água barra o passo. None = virou."""
        w = self.bot.walker
        img = self.grab()
        if img is None or w.quick_battle(img):
            return Step(CAST, battle=img is not None)
        self.win.hold(w.zone.aims[spot], 0.07)
        w.doubt()
        w.sleep(0.4)
        if why := w.look():
            return Step(CAST, trouble=why)
        if w.cell != spot:                                   # andou: daquele lado não há água
            self.trace(f"🎣 em {spot[0]},{spot[1]} ela andou para {w.zone.aims[spot]}: ali não é água")
            return self._missed(spot, 1)
        self._faced = spot
        return None

    def _missed(self, spot, moved: int) -> Step:
        self._misses += 1
        self._faced = None
        self.trace(f"🎣 a vara não foi para a água em {spot[0]},{spot[1]} ({self._misses}ª vez)")
        if self._misses >= GIVE_UP:
            self._misses = 0
            self.attention_pause("não consigo pescar: confira se a vara está no atalho 1 do jogo e se a seta de cada "
                                 "ponto aponta para a água")
        elif self._misses % MOVE_ON == 0 and not self.bot.inject("os toques não estão chegando ao jogo"):
            self._move_on(spot)
        return Step("sem morder", moved)

    def _move_on(self, spot) -> None:
        self._left = random.randint(*STAY)
        w = self.bot.walker
        if w.zone.change(spot, w._wall):
            self.trace(f"🎣 troco para o ponto {w.zone.goal[0]},{w.zone.goal[1]}")

    # ------------------------------------------------------------ a vara
    def _cast(self) -> str:
        """Usa a vara e espera. 'done' | 'missed' (o balão não apareceu) | 'battle' | 'stop'"""
        now = self.bot.walker.clock
        end, up, light = self._look()
        if end:
            return end
        if not up:                                           # um balão de antes da pausa: só espera
            self.win.hold(ROD, 0.07)
            t_end = now() + SHOWS_S
            while not up:
                if now() > t_end:
                    return "missed"
                end, up, light = self._look()
                if end:
                    return end
        t_end, gone = now() + LASTS_S, 0
        while gone < 2 and now() < t_end:                    # uma olhada só pode ter falhado
            end, up, seen = self._look()
            if end:
                return end
            gone = 0 if up else gone + 1
            light = seen if up else light
        t0 = now()
        t_end = t0 + random.uniform(*AFTER_S)
        while now() < t_end:
            end, _, seen = self._look()
            if end:
                return end
            if seen < DARKER * light:
                t_end = t0 + OPENING_S
        return "done"

    def _look(self) -> tuple[str, bool, float]:
        """(por que parar, o balão está lá?, a claridade da tela)"""
        w = self.bot.walker
        w.sleep(LOOK_S)
        if self.bot.should_stop():
            return "stop", False, 0.0
        img = self.grab()
        if img is None:
            return "stop", False, 0.0
        if w.quick_battle(img):
            return "battle", False, 0.0
        return "", fishing(img, w.pos, w.calib.tile_for(img)), float(img[::16, ::16].mean())
