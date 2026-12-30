"""O que toda parte da caçada precisa do bot, num lugar só."""
from __future__ import annotations

from dataclasses import dataclass, field
from time import sleep, time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..bot import Bot


AI_WAIT_S = 75                    # a 1ª consulta ainda carrega o modelo: com o jogo aberto, 37 s ou mais


@dataclass
class Stats:
    started: float = field(default_factory=time)
    encounters: int = 0
    defeated: int = 0
    caught: int = 0
    fled: int = 0
    balls: int = 0
    potions: int = 0
    items: dict[str, int] = field(default_factory=dict)
    shinies: int = 0
    exp: int = 0                      # o que o jogo anunciou: somando a equipe toda
    exp_by: dict[str, int] = field(default_factory=dict)
    money: int = 0
    waited: float = 0.0               # segundos em pausa: não entram no rendimento por hora
    seen: dict[str, int] = field(default_factory=dict)
    last_enemy: str = ""
    state: str = "parado"
    ended: float = 0.0                # fim da sessão (o cronômetro para aqui)

    def minutes(self) -> float:
        return ((self.ended or time()) - self.started) / 60

    def active(self) -> float:
        """Minutos caçando de verdade."""
        return max(0.0, self.minutes() - self.waited / 60)

    def used(self, item: str) -> None:
        self.items[item] = self.items.get(item, 0) + 1


class Part:
    """Uma parte da caçada. Lê do bot na hora do uso: a janela, a configuração e os números podem ser trocados."""

    def __init__(self, bot: Bot):
        self.bot = bot
        self._asked = 0                  # consultas feitas: resposta de uma não serve para outra

    cfg = property(lambda self: self.bot.cfg)
    win = property(lambda self: self.bot.win)
    log = property(lambda self: self.bot.log)                    # o que interessa a quem joga (vai ao HUD)
    trace = property(lambda self: self.bot.trace)                # passos e leituras (só no hpro.log)
    stats = property(lambda self: self.bot.stats)
    vision = property(lambda self: self.bot.vision)
    grab = property(lambda self: self.bot.grab)
    save_debug = property(lambda self: self.bot.save_debug)
    attention_pause = property(lambda self: self.bot.attention_pause)

    def ask_ai(self, kind: str, job):
        """Pergunta à IA local e espera a resposta. None = sem IA, demorou, ou a resposta não serve."""
        self._asked += 1
        if not self.vision.submit(kind, self._asked, job):
            return None
        self.stats.state = "perguntando à IA"
        out, t_end = None, time() + AI_WAIT_S
        while out is None and time() < t_end and not self.bot.should_stop():
            sleep(0.2)
            out = self.vision.take(kind, self._asked)
        return out.value if out is not None and out.ok else None
