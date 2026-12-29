"""Quem falou com ela, no chat ou numa janela, e o chat sempre aberto na aba Local (RN-171, RN-172).

Identifica e anota em frames/contatos.csv; outras funções se ligam em `on_contact`. Aproveita o texto que o bot já lê
para outras coisas."""
from __future__ import annotations

import csv
import io
import time
from collections import deque
from collections.abc import Callable
from difflib import SequenceMatcher
from pathlib import Path

from ..contact import STAFF, Contact, from_chat, from_tab, from_window, same_name, split, squash
from ..files import read_text, write_atomic
from ..vision import chat_tabs
from .part import Part

LOOK_S = 5.0                      # de quanto em quanto tempo confere as abas (2 ms cada vez)
TRIES, GIVE_UP_S = 3, 300.0       # cliques sem efeito nas abas: depois disso espera
KEEP = 500
FIELDS = ("quando", "onde", "quem", "nome", "cargo", "canal", "pede", "com_ela", "certeza", "hora_do_chat", "texto")


class Contacts(Part):
    def __init__(self, bot):
        super().__init__(bot)
        self.path = Path(bot.frames_dir) / "contatos.csv"
        self.on_contact: Callable[[Contact], None] | None = None
        self.found: deque[Contact] = deque(maxlen=50)
        self._read: deque[str] = deque(maxlen=200)       # linhas do chat já analisadas
        self._known: deque[tuple[str, str, str, float]] | None = None      # (onde+hora, nome, texto, quando)
        self._tabs: chat_tabs.Tabs | None = None
        self._local: tuple[int, int] | None = None       # onde está a aba Local
        self._look_at, self._tries = 0.0, 0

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

    def _note(self, c: Contact | None) -> None:
        if c is None or self._repeated(c):
            return
        self.found.append(c)
        self.trace(f"💬 contato ({c.where}): {c.who} {c.role} {c.name} {f'pede {c.asks}' if c.asks else ''}".rstrip())
        try:
            if c.who == STAFF or c.where == "janela" and c.asks in ("codigo", "resposta"):
                self.save_debug(self.grab(), "contato")      # como a equipe aparece no jogo: ainda não há exemplo
            self._write(c)
        except Exception as e:  # noqa: BLE001 - anotar nunca atrapalha a caça
            self.trace(f"⚠ não consegui anotar o contato: {e!r}")
        if self.on_contact is not None:
            self.on_contact(c)

    def _repeated(self, c: Contact) -> bool:
        """A mesma mensagem lida outra vez? A hora do chat faz parte; o OCR pode ler uma letra diferente."""
        if self._known is None:
            self._known = deque(((r["onde"] + r["hora_do_chat"], same_name(r["nome"]), squash(r["texto"]), _when(r))
                                 for r in self.rows()[-60:]), maxlen=100)
        key, name, text = c.where + c.clock, same_name(c.name), squash(c.text)
        for k, n, t, when in self._known:
            fresh = c.at - when < (86000 if c.clock else 600)
            if fresh and k == key and n == name and SequenceMatcher(None, t, text).ratio() > 0.8:
                return True
        self._known.append((key, name, text, c.at))
        return False

    def _write(self, c: Contact) -> None:
        new = (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(c.at)), c.where, c.who, c.name, c.role, c.channel,
               c.asks, "sim" if c.to_her else "não", "sim" if c.sure else "não", c.clock, c.text)
        out = io.StringIO()
        w = csv.DictWriter(out, FIELDS, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows([*self.rows(), dict(zip(FIELDS, new, strict=True))][-KEEP:])
        self.path.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(self.path, out.getvalue())

    def rows(self) -> list[dict]:
        """O que já foi anotado, do mais antigo para o mais novo."""
        try:
            return [r for r in csv.DictReader(io.StringIO(read_text(self.path)))
                    if all(r.get(k) is not None for k in FIELDS)]
        except (OSError, csv.Error, UnicodeDecodeError):
            return []

    # ------------------------------------------------------------ o chat aberto na Local
    def keep_chat_open(self, img) -> bool:
        """No mapa: abre o chat e volta para a aba Local, se for preciso. True = clicou."""
        now = time.time()
        if now < self._look_at:
            return False
        self._look_at = now + LOOK_S
        tabs = chat_tabs.look(img)
        if tabs is None:
            return False
        if not tabs.same(self._tabs):                    # só aí lê os nomes: uma aba nova pode ser alguém chamando
            self._tabs, self._local = tabs, None
            for name, spot in chat_tabs.read(img, tabs.spot[1]):
                if same_name(name) == same_name("Local"):
                    self._local = spot
                elif tabs.more:
                    self._note(from_tab(name))
        if tabs.open and (self._local is None or chat_tabs.chosen(img, self._local)):
            self._tries = 0                              # já está certo, ou não há Local à vista
            return False
        if self._tries >= TRIES:
            self._tries, self._look_at = 0, now + GIVE_UP_S
            self.trace("⚠ não consegui deixar o chat aberto na aba Local: tento de novo daqui a pouco")
            return False
        self._tries += 1
        self.trace("💬 " + ("volto o chat para a aba Local" if tabs.open else "abro o chat"))
        self.bot.walker.release()
        self.win.click(*(self._local if tabs.open else tabs.arrow))
        return True


def _when(row: dict) -> float:
    try:
        return time.mktime(time.strptime(row["quando"], "%Y-%m-%d %H:%M:%S"))
    except ValueError:
        return 0.0
