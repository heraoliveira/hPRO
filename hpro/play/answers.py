"""Responde a quem falou com ela: primeiro as regras, depois a IA local (RN-185).

Um passo de cada vez, no mapa e entre uma batalha e outra. A IA pensa na thread que já existe para ela: enquanto isso a
caça continua, e a resposta é recolhida numa volta seguinte do laço."""
from __future__ import annotations

import re
import time
from collections import deque
from dataclasses import dataclass
from difflib import SequenceMatcher

import numpy as np

from ..ai.answer import KIND, make_answer_job
from ..answers import ANSWERED, IGNORE, Facts, Verdict, judge, same_person
from ..contact import STAFF, Contact, from_her, squash
from ..vision import private
from .greet import when
from .part import Part

FRESH_S = 120                     # da mensagem até a resposta: depois disso a conversa passou
LOOK_S = 3.0                      # de quanto em quanto tempo procura a janela da mensagem para responder nela
STAFF_S = 600                     # mensagem da equipe mais velha que isso não pausa mais a caça
FAILS = 3                         # vezes seguidas em que o campo do chat não respondeu: desiste nesta caça


@dataclass
class Talk:
    contact: Contact
    at: float
    text: str = ""                   # o que vai ser, ou foi, respondido
    ask: int = 0                     # o número da consulta à IA (0 = não consultou)


class Answers(Part):
    def __init__(self, bot):
        super().__init__(bot)
        self._now: Talk | None = None                    # a conversa em andamento: uma por vez
        self._parked: list[Talk] = []                    # respostas prontas, com a janela fora da vista
        self._past: deque[Talk] = deque(maxlen=20)       # as últimas, para o contexto e os limites
        self._fails = 0
        self._look_at = 0.0                              # quando procurar de novo a janela da mensagem

    def restart(self) -> None:
        self._now, self._parked, self._fails, self._look_at = None, [], 0, 0.0

    def step(self, img: np.ndarray) -> bool:
        """No mapa, sem batalha: cuida do próximo contato. True = mexeu no jogo."""
        if self.cfg.chat.replies and self._staff():
            return True
        if not self.cfg.chat.replies or self._fails >= FAILS:
            while self._now or self._unpark():
                self._leave("as respostas foram desligadas" if not self.cfg.chat.replies else "o chat não responde")
            return False
        talk = self._now or self._next() or self._unpark()
        if talk is None:
            return False
        if time.time() - _said_at(talk.contact) > FRESH_S:
            self._leave("a resposta demorou e a conversa passou")
            return False
        if not talk.text and not self._thought(talk):
            return False
        at = self._window(talk, img)
        if at is None:
            return False
        self._send(talk, at)
        return True

    def _window(self, talk: Talk, img: np.ndarray) -> tuple[int, int] | None:
        """Onde escrever na janela desta pessoa. None = não está à vista agora, ou ela mesma já está respondendo."""
        now = time.time()
        if now < self._look_at:
            return None
        self._look_at = now + LOOK_S
        c = talk.contact
        w = _hers(private.read(img), c.name)
        if w is None:
            self._park(talk)
            return None
        if self._she_wrote(w.lines, c):
            self._leave("você mesma já respondeu")
            return None
        return w.field

    def _park(self, talk: Talk) -> None:
        """A janela não está à vista. Se há mais alguém esperando, esta resposta dá a vez."""
        if self._parked or any(c.where == "privada" and not c.outcome for c in self.bot.contacts.found):
            self._parked.append(talk)
            self._now = None

    def _unpark(self) -> Talk | None:
        """A resposta guardada há mais tempo volta a ser a da vez."""
        self._now = self._parked.pop(0) if self._parked else None
        return self._now

    def _she_wrote(self, lines: list[str], c: Contact) -> bool:
        """Ela escreveu na janela depois desta mensagem? O que o bot respondeu ali não conta."""
        mine = [squash(t.text) for t in self._past if t.contact.outcome == "respondida" and same_person(t.contact, c)]
        for line in lines:
            said = from_her(line, self.bot.rares.reader.player_name)
            if said and said[0] >= c.clock and not any(
                    SequenceMatcher(None, squash(said[1]), t).ratio() > 0.8 for t in mine):
                return True
        return False

    def _staff(self) -> bool:
        """Mensagem privada da equipe do jogo: pausa e chama a jogadora (RN-187). True = pausou."""
        new = [c for c in self.bot.contacts.found if c.who == STAFF and c.where == "privada" and not c.outcome]
        for c in new:
            c.outcome = "da equipe: fica para você"
        new = [c for c in new if time.time() - _said_at(c) <= STAFF_S]
        if not new:
            return False
        c = new[-1]
        self.attention_pause(f"mensagem privada de {c.name} ({c.role or 'equipe'})", text=c.text[:120], resume=False)
        return True

    # ------------------------------------------------------------ escolher
    def _next(self) -> Talk | None:
        """O primeiro contato ainda não tratado que merece resposta. Cada um passa por aqui uma vez só."""
        for c in list(self.bot.contacts.found):
            if c.outcome:
                continue
            if time.time() - _said_at(c) > FRESH_S:
                c.outcome = "antiga"
                continue
            v = judge(c, self.bot.rares.reader.player_name, self.facts())
            if v.result != IGNORE and not _reaches(c):
                v = Verdict(IGNORE, why=f"ainda não sei responder em {c.channel or c.where}", hers=True)
            if v.result != IGNORE and self._too_much(c, v.text):
                v = Verdict(IGNORE, why="já respondi bastante por agora")
            if v.result == IGNORE:
                self._let_go(c, v.why, v.hers)
                continue
            talk = Talk(c, time.time(), v.text)
            if v.result != ANSWERED and not self._ask(talk):
                self._let_go(c, "as regras não sabem, e a IA local está desligada ou fora do ar")
                continue
            c.outcome = "respondendo"
            self._now = talk
            self._past.append(talk)
            return talk
        return None

    def _too_much(self, c: Contact, text: str) -> bool:
        """Limites: por pessoa e no total, para uma conversa não virar um vaivém sem fim."""
        now, chat = time.time(), self.cfg.chat
        same = [t for t in self._past if same_person(t.contact, c) and now - t.at < 600]
        return len(same) >= chat.per_person or bool(text) and any(t.text == text for t in same) \
            or sum(now - t.at < 3600 for t in self._past) >= chat.per_hour

    def facts(self) -> Facts:
        cfg, s = self.cfg, self.stats
        return Facts(cfg.hunt_mode == "fish", cfg.zone.replace("_", " "),
                     tuple(t.replace("-", " ") for t in cfg.catch.targets) if cfg.catch.enabled else (),
                     cfg.catch.enabled and cfg.catch.catch_uncaught, s.encounters, s.caught, s.shinies,
                     round(s.minutes()))

    # ------------------------------------------------------------ a IA
    def _ask(self, talk: Talk) -> bool:
        """Põe a pergunta na fila da IA, sem esperar. False = não há IA agora."""
        if not self.cfg.chat.replies_ai:
            return False
        c = talk.contact
        past = [(t.contact.text, t.text) for t in self._past if same_person(t.contact, c)]
        self._asked += 1
        talk.ask = self._asked
        return self.vision.submit(KIND, talk.ask, make_answer_job(c, self.facts(), past))

    def _thought(self, talk: Talk) -> bool:
        """A IA já respondeu, e serve? Uma consulta por mensagem: se falhou, fica sem resposta."""
        out = self.vision.take(KIND, talk.ask)
        if out is None:
            if self.vision.busy(KIND, talk.ask):
                return False
            out = self.vision.take(KIND, talk.ask)       # terminou entre uma olhada e outra
        if out is None or not out.ok:
            self._leave("a IA local não respondeu direito" + (f": {out.error}" if out else ""))
        elif not out.value:
            self._leave("a IA achou melhor deixar para você", hers=True)
        elif any(t.text == out.value and same_person(t.contact, talk.contact) for t in self._past):
            self._leave("seria a mesma resposta de antes")
        else:
            talk.text = out.value
        return bool(talk.text)

    # ------------------------------------------------------------ fim
    def _send(self, talk: Talk, at: tuple[int, int]) -> None:
        self._now, c = None, talk.contact
        c.outcome = "não enviada"                        # se algo interromper no meio, não tenta de novo
        self.bot.walker.reset()
        now = self.grab()                                # já parado: o fundo da janela é transparente
        if now is not None and self.bot.greet.write(now, talk.text, at):
            self._fails, c.outcome = 0, "respondida"
            who = " (IA)" if talk.ask else ""
            self.log(f"💬 {c.name} (privada): “{c.text}” → respondi “{talk.text}”{who}")
        else:
            self._fails += 1
            self.log(f"⚠ não consegui responder a {c.name} no chat: “{c.text}”")

    def _leave(self, why: str, hers: bool = False) -> None:
        talk, self._now = self._now, None
        if talk.ask:
            self.vision.cancel(KIND)
        self._let_go(talk.contact, why, hers)

    def _let_go(self, c: Contact, why: str, hers: bool = False) -> None:
        c.outcome = why
        said = f"{c.name or c.role or 'o jogo'}: “{c.text[:120]}”"
        if hers:
            self.log(f"💬 fica para você ({why}) — {said}")
            if c.where == "privada":
                self.bot.tell("needs", f"💬 Mensagem privada que só você responde. {said}")
        else:
            self.trace(f"💬 sem resposta ({why}) — {said}")


def _hers(windows: list[private.Private], name: str) -> private.Private | None:
    """A janela aberta desta pessoa. None = não está à vista, ou há mais de uma que pode ser a dela."""
    def key(n: str) -> str:                                      # só junta o que o OCR troca: l, I e 1; O e 0
        return re.sub(r"[1i]", "l", n.lower()).replace("o", "0")
    like = [w for w in windows if w.open and w.field and key(w.name) == key(name)]
    exact = [w for w in like if w.name == name]
    if len(exact) == 1:
        return exact[0]
    return like[0] if len(like) == 1 else None


def _reaches(c: Contact) -> bool:
    """Só se responde na janela da mensagem privada: nos canais, a resposta seria pública."""
    return c.where == "privada"


def _said_at(c: Contact) -> float:
    return when(c.clock, time.time()) if c.clock else c.at
