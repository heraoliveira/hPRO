"""A conversa com a IA do PC (RN-159): o que ela pode saber, a espera e a sugestão de ordem."""
from __future__ import annotations

import html
import re
import secrets
import threading
import time
from collections import Counter

from ..ai import start_ollama
from ..ai.client import OllamaClient, VisionError, VisionUnavailable
from ..ai.schemas import InvalidResult
from ..ai.talk import ask
from ..play.album import Album
from ..play.ledger import Ledger
from .pages import Page, esc, species
from .words import LOOK, ORDERS, PANELS, VIEWS, WITH_REST

DAYS = ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo")
PERIODS = ("de madrugada", "de manhã", "à tarde", "à noite")      # de 6 em 6 horas
PROPOSAL_S = 600                  # um sim depois disso já não vale para o que a IA sugeriu
QUIET_S = 180                     # espera a batalha acabar por até isso
SICK = "🧠 A IA do seu PC não respondeu agora. Os painéis continuam funcionando."


def _commands() -> dict[str, str]:
    out = {k: v for k, v in PANELS.items() if k not in ("menu", "ajuda")} | VIEWS
    for group in ORDERS.values():
        for k, v in group.items():
            out[k] = f"{out[k]}; {v}" if k in out else v
    return out


COMMANDS = _commands()


class Chat:
    def __init__(self, app, pages, show, over):
        self.app, self.pages, self.show, self.over = app, pages, show, over
        self.client = None                           # injetável nos testes
        self.busy = False                            # uma pergunta por vez
        self._order = ("", "", 0.0)                  # (ordem que a IA entendeu, número, quando), à espera do sim dela
        self._past: list[tuple[str, str]] = []

    def say(self, text: str) -> Page | None:
        """Começa a responder. A resposta entra no lugar do “pensando”; None = já está a caminho."""
        v = self.app.cfg.vision
        if not v.enabled:
            return Page("Não entendi. Escolha um assunto no menu, ou escreva <b>ajuda</b>.\n"
                        "Para conversar comigo, ligue a IA local em Ajustes, no hPRO.", [[("🏠 Menu", "p:menu")]])
        if self.busy:
            return Page("Ainda estou pensando na pergunta anterior. Já respondo.")
        self.busy = True
        client = self.client or OllamaClient(v.url, v.model, 90.0, v.keep_alive, v.num_ctx)
        threading.Thread(target=self._think, args=(client, text, self.facts()), daemon=True,
                         name="hpro-conversa").start()
        return None

    def take_order(self, token: str = "") -> str:
        """A ordem que o sim dela confirma, uma vez só. '' = nenhuma, venceu, ou o botão é de outra sugestão."""
        (order, number, when), self._order = self._order, ("", "", 0.0)
        return order if time.time() - when < PROPOSAL_S and token in ("", number) else ""

    def _think(self, client, text: str, facts: str) -> None:
        at = self.show(Page("💭 Pensando…"))
        try:
            page = self._reply(client, text, facts)
        except InvalidResult:
            page = Page("Me enrolei para responder. Pode perguntar de outro jeito?")
        except Exception as e:  # noqa: BLE001 - a conversa nunca atrapalha a caça
            self.app.trace(f"⚠ conversa com a IA: {e if isinstance(e, VisionError) else repr(e)}")
            page = Page(SICK, [[("🏠 Menu", "p:menu")]])
        finally:
            self.busy = False
        self.show(page, at)

    def _reply(self, client, text: str, facts: str) -> Page:
        t_end = time.time() + QUIET_S                # na batalha a placa de vídeo é da caça: um raro pode precisar
        while self.pages.bot and self.pages.bot.battle.active:
            if time.time() > t_end or self.over.wait(0.5):
                return Page("Estou no meio de uma batalha longa. Me pergunte de novo daqui a pouco.")
        try:
            out = ask(client, text, facts, COMMANDS, self._past)
        except VisionUnavailable:
            if not start_ollama(self.app.trace):
                raise
            self.over.wait(12)
            out = ask(client, text, facts, COMMANDS, self._past)
        self._past = [*self._past[-1:], (text, out.text)]
        if not out.command:
            return Page(esc(out.text))
        if out.command in LOOK:
            return Page(esc(out.text), [[("👀 Ver no painel", f"p:{out.command}")]])
        order, number = f"{out.command} {out.arg if out.command in WITH_REST else ''}".strip(), secrets.token_hex(4)
        self._order = (order, number, time.time())
        return Page(f"{esc(out.text)}\n\nQuer que eu faça isto?  <b>{esc(order)}</b>",
                    [[("✅ Sim, faça", f"y:caca:{number}"), ("✖ Não", "p:menu")]])

    # ------------------------------------------------------------ o que ela pode saber
    def facts(self) -> str:
        """Só o que o hPRO contou: nada escrito por outros jogadores entra aqui."""
        now, team = time.localtime(), []
        if last := self.app.bot:
            for who, moves in zip(last.team.attack, last.team.moves, strict=True):
                if who:
                    team.append(f"{species(who[0])} ({', '.join(m for m in moves if m[0] != '?')})")
        caca, *rest = [_bare(self.pages.page(n).text) for n in ("caca", "captura", "limites", "raros", "capturas")]
        parts = [f"Agora são {time.strftime('%H:%M', now)} de {DAYS[now.tm_wday]}, {time.strftime('%d/%m/%Y', now)}.",
                 "Equipe: " + "; ".join(team) if team else "", caca, self._by_period(), self._sessions(), *rest]
        return "\n\n".join(filter(None, parts))

    def _by_period(self) -> str:
        """Encontros de cada parte do dia, nos últimos dias (o registro de encontros guarda três)."""
        seen: dict[tuple[str, int], Counter] = {}
        for r in Album(self.pages.frames() / "encontros").log():
            try:
                t = time.strptime(r["quando"], "%Y%m%d-%H%M%S")
            except (ValueError, KeyError, TypeError):
                continue
            seen.setdefault((time.strftime("%Y-%m-%d", t), t.tm_hour // 6), Counter())[r.get("especie") or "?"] += 1
        out = [f"{day[8:]}/{day[5:7]} {PERIODS[p]}: {sum(c.values())} encontros ("
               + ", ".join(f"{species(s)} {n}" for s, n in c.most_common(4)) + ")"
               for (day, p), c in sorted(seen.items())[-8:]]
        return "Encontros por parte do dia:\n" + "\n".join(out) if out else ""

    def _sessions(self) -> str:
        out = []
        for r in Ledger(self.pages.frames() / "sessoes.csv").rows()[-6:]:
            if r.get("dinheiro") is not None:
                out.append(f"terminou {r['quando']}: {r['zona']}, {r['minutos']} min, {r['batalhas']} batalhas, "
                           f"{r['capturas'] or 0} capturas, {r['exp']} de Exp., ${r['dinheiro']}")
        return "Sessões anteriores:\n" + "\n".join(out) if out else ""


def _bare(text: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", text))
