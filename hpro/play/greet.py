"""“gz” no chat All para quem encontrou um shiny (RN-183)."""
from __future__ import annotations

import random
import time
from collections import deque

import cv2
import numpy as np

from ..chat import shiny_of_others
from ..control.win import Elsewhere
from ..vision.hud import hud_scale
from ..vision.private import entry
from .part import Part

TEXT = "gz"
FRESH_S = 30                   # da hora do anúncio no chat até a mensagem: depois disso o momento passou
WAIT_S = (1.0, 4.0)            # do anúncio lido até a mensagem
FAILS = 3                      # vezes seguidas em que o campo do chat não respondeu: desiste nesta caça


def field(img: np.ndarray) -> np.ndarray | None:
    """O começo do campo onde se escreve, com o “Press Enter to chat”."""
    s = hud_scale(img)
    if s is None:
        return None
    h, w = img.shape[:2]
    return img[int(h - 16 * s):int(h - 5 * s), int(w - 297 * s):int(w - 200 * s)].copy()


def differs(a: np.ndarray, b: np.ndarray) -> bool:
    d = cv2.absdiff(a, b).max(axis=2)
    return float((d > 45).mean()) > 0.03


class Greet(Part):
    _left = False            # há um texto pela metade no campo. É da classe: cada caça começa com um Bot novo

    def __init__(self, bot):
        super().__init__(bot)
        self._seen: deque[str] = deque(maxlen=60)        # a hora dos anúncios já vistos
        self._at = 0.0                   # quando mandar (0 = nada a mandar)
        self._until = 0.0                # depois disso não faz mais sentido
        self._nameless = 0.0             # a hora do anúncio, se foi “A player…”: pode ser o dela (0 = tinha nome)
        self._fails = 0

    def restart(self) -> None:
        self._at, self._fails = 0.0, 0

    def heard(self, lines: list[str]) -> None:
        """As linhas do chat que acabaram de ser lidas."""
        me, now = self.bot.rares.reader.player_name, time.time()
        for line in lines:
            clock, who = shiny_of_others(line, me)
            if not clock or clock in self._seen:
                continue
            self._seen.append(clock)
            at = when(clock, now)
            if now - at > FRESH_S or not self.cfg.chat.gz:
                continue
            if not self._at:                                  # dois anúncios juntos: um “gz” serve para os dois
                self._at, self._until = now + random.uniform(*WAIT_S), at + FRESH_S
                self._nameless = 0.0 if who else at
            else:
                self._until = at + FRESH_S
                if who:
                    self._nameless = 0.0

    def step(self, img: np.ndarray) -> bool:
        """No mapa, sem batalha: manda, se é hora. True = mexeu no jogo."""
        if self._left:
            self._clean()
            return True
        now = time.time()
        if not self._at or now < self._at or self._fails >= FAILS:
            return False
        if now > self._until or not self.cfg.chat.gz or self._hers():
            self._at = 0.0
            return False
        if not self.bot.contacts.on_base(img):
            return False
        self._at = 0.0
        self.bot.walker.reset()
        if self.write(img):
            self._fails = 0
            ago = now - self._until + FRESH_S
            self.log(f"🎉 gz no chat: alguém encontrou um shiny há {ago:.0f} s")
        else:
            self._fails += 1
            self.trace("⚠ o campo do chat não respondeu: o gz não foi")
        return True

    def _hers(self) -> bool:
        """O “A player…” saiu na hora em que ela encontrou um raro? O bot confere os sinais uns segundos depois."""
        return bool(self._nameless) and -65 <= self.bot.battle.rare_at - self._nameless <= 65

    def write(self, img: np.ndarray, text: str = TEXT, at: tuple[int, int] | None = None) -> bool:
        """Escreve na aba All, ou na janela de mensagem cujo campo está em `at`, e envia.

        False = não foi: o campo não respondeu, ou mandaram parar no meio."""
        try:
            return self._type(img, text, at)
        except Elsewhere:                                     # Parar, ou ela trocou de janela
            if self._left:
                try:
                    self._clean()
                except Elsewhere:                             # nem o Esc sai agora: fica para a próxima volta
                    pass
            raise

    def _type(self, img: np.ndarray, text: str, at: tuple[int, int] | None = None) -> bool:
        empty = entry(img, at) if at else field(img)
        if empty is None:
            return False
        Greet._left = True                                    # até o fim: um erro no meio deixa o texto lá
        if at:
            self.win.click(*at)
            time.sleep(random.uniform(0.2, 0.35))
        else:
            self._tap("enter")
        for key in text:
            if self.bot.should_stop():
                self._clean()
                return False
            self._tap("space" if key == " " else key, quick=len(text) > 5)
        written = self._field(at)
        if written is None or not differs(empty, written):    # o que foi escrito não apareceu: não envia
            self._clean()
            return False
        self._tap("enter")
        after = self._field(at)
        if after is None or differs(empty, after):            # o campo tem de voltar ao que era, para as setas andarem
            self._clean()
        Greet._left = False
        return True

    def _clean(self) -> None:
        """Larga o que estava escrito, sem enviar."""
        self.win.escape()
        Greet._left = False

    def _tap(self, key: str, quick: bool = False) -> None:
        self.win.hold(key, 0.04 if quick else 0.06)
        time.sleep(random.uniform(0.04, 0.08) if quick else random.uniform(0.12, 0.25))

    def _field(self, at: tuple[int, int] | None = None) -> np.ndarray | None:
        time.sleep(0.4)
        img = self.grab()
        return None if img is None else entry(img, at) if at else field(img)


def when(clock: str, now: float) -> float:
    """“113427” de hoje; se ainda não chegou, foi ontem."""
    try:
        at = time.mktime(time.strptime(time.strftime("%Y%m%d", time.localtime(now)) + clock, "%Y%m%d%H%M%S"))
    except ValueError:
        return 0.0
    return at if at <= now + 60 else at - 86400
