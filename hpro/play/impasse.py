"""A batalha não anda e as regras não bastaram: a IA local olha a tela e escolhe o próximo passo (RN-141)."""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

from ..ai.impasse import make_impasse_job
from ..vision.battle import BattleState, party_slots
from .part import Part

if TYPE_CHECKING:
    from .battle import Battle

AFTER_S = 20                  # sem nenhuma jogada nem mensagem nova por isso tudo
EVERY_S = 6                   # entre uma tentativa e a seguinte: o jogo precisa de tempo para reagir
TRIES = 6                     # depois disso chama a jogadora, e volta sozinho mais tarde
LABEL = {"switch": "troquei de Pokémon", "fight": "voltei aos golpes", "back": "fechei a lista aberta",
         "window": "respondi à janela", "run": "fugi", "wait": "esperei"}


class Impasse(Part):
    def __init__(self, battle: Battle):
        super().__init__(battle.bot)
        self.battle = battle
        self.tried: list[str] = []
        self._next = 0.0

    def over(self) -> None:
        """A batalha voltou a andar."""
        self.tried, self._next = [], 0.0

    def stuck(self) -> bool:
        return time.time() - self.battle.progress_at > AFTER_S

    def due(self) -> bool:
        """Hora de tentar algo? Entre uma tentativa e outra a batalha segue o caminho normal."""
        return self.stuck() and time.time() >= self._next

    def solve(self, img, st: BattleState) -> None:
        """Um passo para destravar: a IA escolhe; sem ela, tenta na ordem o que ainda não foi tentado."""
        if len(self.tried) >= TRIES:
            self.save_debug(img, "batalha_parada")
            self.attention_pause("a batalha não anda e nada do que tentei resolveu: confira o jogo", img)
            self.over()
            return
        if not self.tried:
            self.save_debug(img, "impasse")
        idle = time.time() - self.battle.progress_at
        said = self.ask_ai("impasse", make_impasse_job(img, idle, self.battle.ctx.last_msg, st.own_hp, st.panel,
                                                       self.tried))
        if self.bot.should_stop():
            return
        if said is not None and said.action == "player" and said.confidence >= 0.7:
            self.attention_pause("a IA viu na tela algo para você", img, said.reason)
            self.over()
            return
        action = self._pick(said, st)
        self.tried.append(action)
        self.log(f"🧠 batalha parada: {LABEL[action]}" + (f" ({said.reason})" if said and said.action == action
                                                         and said.reason else ""))
        self._do(action, img, st)
        self._next = time.time() + EVERY_S

    def _pick(self, said, st: BattleState) -> str:
        """O que a IA disse, se for possível agora; senão, o mais provável ainda não tentado."""
        rare = self.battle.ctx.shiny_alerted             # um raro não é abandonado nem derrubado por engano
        down = st.own_hp == 0
        order = [a for a, fits in (("switch", down or st.panel == "pokemon"), ("back", st.panel == "items"),
                                   ("window", True), ("fight", not down and not rare), ("switch", True),
                                   ("run", not rare), ("wait", True)) if fits]
        fresh = [a for a in dict.fromkeys(order) if a not in self.tried or a == "wait"]
        if said is not None and said.confidence >= 0.5 and said.action in fresh:
            return said.action
        return fresh[0]

    def _do(self, action: str, img, st: BattleState) -> None:
        a, b = st.anchor, self.battle
        if action == "switch":
            if st.panel != "pokemon":
                if not b.choose("pokemon", a):       # a lista não abriu: a próxima tentativa é outra coisa
                    return
                time.sleep(0.5)
                img = self.grab()
            if img is not None and any(s["occupied"] for s in party_slots(img, a)):
                b.replace(img, st)
        elif action in ("fight", "run"):
            b.choose(action, a)
        elif action == "back":
            b.bag.leave(a)
        elif action == "window":
            self.bot.dialogs.check()
