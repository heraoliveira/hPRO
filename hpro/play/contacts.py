"""Quem falou com ela, no chat ou numa janela, e o chat aberto na aba All (RN-171, RN-172).

Aproveita o texto que o bot já lê para outras coisas. O que identifica fica na memória, em `found`."""
from __future__ import annotations

import time
from collections import deque
from difflib import SequenceMatcher

from ..contact import Contact, from_chat, from_private, from_tab, from_window, same_name, split, squash
from ..vision import chat_tabs
from ..vision.private import Private
from .part import Part

LOOK_S = 5.0                      # de quanto em quanto tempo confere as abas (2 ms cada vez)
TRIES, GIVE_UP_S = 3, 300.0       # cliques sem efeito nas abas: depois disso espera
BASE = {same_name("All"), same_name("Al")}      # a aba em que o chat fica; o OCR às vezes come uma letra


class Contacts(Part):
    def __init__(self, bot):
        super().__init__(bot)
        self.found: deque[Contact] = deque(maxlen=50)
        self._read: deque[str] = deque(maxlen=200)       # linhas do chat já analisadas
        self._tabs: chat_tabs.Tabs | None = None
        self._base: tuple[int, int] | None = None       # onde está a aba All
        self._look_at, self._tries = 0.0, 0
        self._shut: list[Private] = []                   # mensagens privadas recolhidas, para abrir e ler
        self._opened: dict[str, list[float]] = {}        # {de quem: quando clicou para abrir}

    # ------------------------------------------------------------ identificar
    def chat(self, lines: list[str]) -> None:
        """As linhas que o leitor do chat acabou de ler. Cada uma é analisada uma vez."""
        me = self.bot.rares.reader.player_name
        for line in lines:
            if line in self._read:
                continue
            self._read.append(line)
            for part in split(line):
                self._note(from_chat(part, me))

    def window(self, text: str, buttons: bool, invite: bool = False) -> None:
        """O texto de uma janela que o bot acabou de ler."""
        self._note(from_window(text, self.bot.rares.reader.player_name, buttons, invite))

    def private(self, windows: list[Private]) -> None:
        """As janelas de mensagem privada que o leitor acabou de ver."""
        self._shut = [w for w in windows if not w.open and w.arrow]
        for w in windows:
            for line in w.lines:
                self._note(from_private(line, w.name))

    def open_private(self) -> bool:
        """No mapa: abre a mensagem privada que está recolhida, para poder ler. True = clicou."""
        shut, self._shut = self._shut, []
        now = time.time()
        for w in shut:
            times = [t for t in self._opened.get(w.name, []) if now - t < GIVE_UP_S]
            if len(times) >= 2:                          # não abriu: espera antes de insistir, e tenta a próxima
                continue
            self._opened[w.name] = [*times, now]
            self.trace("💬 abro uma mensagem privada que estava recolhida")
            self.bot.walker.release()
            self.win.click(*w.arrow)
            self.bot.rares.reader.soon()
            return True
        return False

    def _note(self, c: Contact | None) -> None:
        if c is not None and not self._repeated(c):
            self.found.append(c)

    def _repeated(self, c: Contact) -> bool:
        """A mesma mensagem lida outra vez? A hora do chat faz parte; o OCR pode ler uma letra diferente."""
        for k in self.found:
            fresh = c.at - k.at < (86000 if c.clock else 600)
            if fresh and (k.where, k.clock, same_name(k.name)) == (c.where, c.clock, same_name(c.name)) \
                    and SequenceMatcher(None, squash(k.text), squash(c.text)).ratio() > 0.8:
                return True
        return False

    # ------------------------------------------------------------ o chat aberto na All
    def keep_chat_open(self, img) -> bool:
        """No mapa: abre o chat e volta para a aba All, se for preciso. True = clicou."""
        now = time.time()
        if now < self._look_at:
            return False
        self._look_at = now + LOOK_S
        tabs = chat_tabs.look(img)
        if tabs is None:
            return False
        if not tabs.same(self._tabs):                    # só aí lê os nomes: uma aba nova pode ser alguém chamando
            self._tabs, self._base = tabs, None
            for name, spot in chat_tabs.read(img, tabs.spot[1]):
                if same_name(name) in BASE:
                    self._base = spot
                elif tabs.more:
                    self._note(from_tab(name))
        if tabs.open and (self._base is None or chat_tabs.chosen(img, self._base)):
            self._tries = 0                              # já está certo, ou não há All à vista
            return False
        if self._tries >= TRIES:
            self._tries, self._look_at = 0, now + GIVE_UP_S
            self.trace("⚠ não consegui deixar o chat aberto na aba All: tento de novo daqui a pouco")
            return False
        self._tries += 1
        self.trace("💬 " + ("volto o chat para a aba All" if tabs.open else "abro o chat"))
        self.bot.walker.release()
        self.win.click(*(self._base if tabs.open else tabs.arrow))
        return True

    def on_base(self, img) -> bool:
        """O chat está aberto na All agora?"""
        tabs = chat_tabs.look(img)
        return bool(tabs and tabs.open and self._base and tabs.same(self._tabs) and chat_tabs.chosen(img, self._base))
