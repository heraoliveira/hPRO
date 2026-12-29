"""Os painéis: cada assunto num lugar, com os botões do que dá para fazer ali.

Texto em HTML do Telegram. Botão: (rótulo, o que faz); `p:x` abre o painel x, `d:x:ordem` cumpre a ordem e volta ao
painel x, `t:x:opção` liga ou desliga a opção, `y:x:número` diz sim à sugestão da IA."""
from __future__ import annotations

import html
import time
from dataclasses import dataclass, field
from pathlib import Path

from .. import __version__
from ..play.ledger import Finds, big
from .words import ORDERS, VIEWS

FIXED = [["📊 Status", "🏠 Menu"], ["▶ Continuar", "⏸ Pausar"]]       # sempre à mão, embaixo da conversa
MENU = [[("📊 Caça", "p:caca"), ("🎮 Controle", "p:controle")],
        [("✨ Achados", "p:achados"), ("🎯 Captura", "p:captura")],
        [("⏰ Limites", "p:limites"), ("🔔 Avisos", "p:avisos")],
        [("🧰 Sistema", "p:sistema"), ("❓ Ajuda", "p:ajuda")]]
BACK = [("‹ Menu", "p:menu")]
SWITCHES = {"notify.rare": "Quando aparecer um raro", "notify.photo": "Com a foto da batalha",
            "notify.needs": "Quando a caça parar ou precisar de você",
            "catch.catch_uncaught": "Capturar o que ainda não tenho"}
MANY = 8                          # alvos com botão de tirar; mais que isso, só escrevendo


@dataclass
class Page:
    text: str
    buttons: list[list[tuple[str, str]]] = field(default_factory=list)
    panel: bool = False              # um dos painéis: onde só há um, entra no lugar dele


class Pages:
    def __init__(self, app):
        self.app = app

    @property
    def bot(self):
        """A caça em andamento; None = parada."""
        b = self.app.bot
        return b if b and b.running else None

    def page(self, name: str, note: str = "") -> Page:
        """O painel, com o resultado do que ela acabou de fazer em cima."""
        p = getattr(self, f"_{name}")()
        return Page(f"{esc(note)}\n\n{p.text}" if note else p.text, p.buttons, True)

    # ------------------------------------------------------------ começo
    def _menu(self) -> Page:
        return Page(f"🏠 <b>hPRO</b>\n{self._head()}\n\nEscolha um assunto, ou me escreva como quiser.", MENU)

    def _ajuda(self) -> Page:
        out = ["❓ <b>O que você pode escrever</b>", "Com ou sem a barra. Tudo isto também está nos botões do menu."]
        for title, group in ORDERS.items():
            out += ["", f"<b>{title}</b>", *(f"<b>{k}</b>: {esc(v)}" for k, v in group.items())]
        out += ["", "<b>✨ Achados e registro</b>", *(f"<b>{k}</b>: {v}" for k, v in VIEWS.items()), "",
                "<b>💬 Conversar</b>",
                "Qualquer outra frase vai para a IA do seu PC. Ela responde e, se você pedir uma ação, pergunta antes "
                "de fazer. Ela pode errar: os números certos são os dos painéis."]
        return Page("\n".join(out), [BACK])

    # ------------------------------------------------------------ a caça
    def _head(self) -> str:
        bot = self.bot
        if bot is None:
            return "⚪ <b>Parado</b>"
        if bot.alert:
            back = f"\nVolto sozinho em {max(1, (bot.resume_at - time.time()) / 60):.0f} min." if bot.resume_at else ""
            return f"🔴 <b>Preciso de você</b>\n{esc(bot.alert)}.{back}"
        if bot.paused:
            return "⏸ <b>Pausado</b>"
        return f"🟢 <b>{esc(self._doing(bot).capitalize())}</b> em {esc(self.zone())}"

    @staticmethod
    def _doing(bot) -> str:
        return "começando" if bot.stats.state in ("", "parado") else bot.stats.state      # “parado” é o de antes

    def zone(self) -> str:
        from ..control.photomap import list_areas
        key = self.app.cfg.zone
        return list_areas().get(key, key) or "nenhuma zona"

    def _caca(self) -> Page:
        buttons = [[("🔄 Atualizar", "p:caca"), ("🎮 Controle", "p:controle")], [("📜 Registro", "p:registro"), *BACK]]
        last = self.app.bot
        if last is None:
            return Page(f"{self._head()}\nAinda não cacei desde que o hPRO abriu.", buttons)
        s, hours = last.stats, last.stats.active() / 60
        rate = hours >= 1 / 30                       # nos primeiros 2 minutos a conta por hora ainda pula muito
        out = [self._head(), "", f"<b>Sessão</b> · {span(s.minutes())}",
               f"⚔ {count(s.encounters, 'encontro', 'encontros')}"
               + (f" ({s.encounters / hours:.0f} por hora)" if rate else ""),
               f"✨ {count(s.shinies, 'raro', 'raros')}  ·  🎉 {count(s.caught, 'captura', 'capturas')}  ·  "
               f"🔴 {count(s.balls, 'bola', 'bolas')}", "", "<b>Ganhos</b>",
               f"📈 {big(s.exp)} de Exp." + (f" ({big(s.exp / hours)} por hora)" if rate else ""),
               f"💰 ${big(s.money)}"]
        who = sorted(s.exp_by.items(), key=lambda kv: -kv[1])[:8]
        if who:
            wide = max(len(species(n)) for n, _ in who)
            out += ["", "<b>Exp. da equipe</b>",
                    "<pre>" + "\n".join(f"{esc(species(n)):<{wide}}  {big(x):>8}" for n, x in who) + "</pre>"]
        more = []
        if s.last_enemy:
            more.append(f"👀 Último encontro: {esc(species(s.last_enemy))}")
        if self.bot and not self.bot.paused and self.bot.reopens_in:
            more.append(f"🔄 Reabro o jogo em uns {self.bot.reopens_in:.0f} min")
        if self.bot and self.app.cfg.safety.stop_at:
            more.append(f"⏰ Paro às {self.app.cfg.safety.stop_at}")
        return Page("\n".join(out + [""] * bool(more) + more), buttons)

    def _controle(self) -> Page:
        bot = self.bot
        if bot is None:
            return Page(f"🎮 <b>Controle</b>\n{self._head()}\n\nAo começar, abro o jogo se ele estiver fechado.",
                        [[("▶ Começar", "d:controle:continuar")], [("📊 Caça", "p:caca"), *BACK]])
        go = ("▶ Continuar", "d:controle:continuar") if bot.paused else ("⏸ Pausar", "d:controle:pausar")
        return Page(f"🎮 <b>Controle</b>\n{self._head()}",
                    [[go, ("⏹ Parar", "d:controle:parar")],
                     [("🏥 Ir ao Pokécenter", "d:controle:curar"), ("🔄 Reabrir o jogo", "d:controle:reabrir")],
                     [("📊 Caça", "p:caca"), *BACK]])

    # ------------------------------------------------------------ achados
    def frames(self) -> Path:
        return self.app.bot.frames_dir if self.app.bot else Path("frames")

    def finds(self) -> tuple[list[dict], list[dict]]:
        """(raros, capturas), do mais novo para o mais antigo."""
        rows = Finds(self.frames() / "achados.csv").rows()[::-1]
        return [r for r in rows if r["raro"]], [r for r in rows if "capturado" in r["resultado"]]

    def _achados(self) -> Page:
        rare, got = self.finds()
        today = time.strftime("%Y-%m-%d")
        n = [sum(r["quando"].startswith(today) for r in rows) for rows in (rare, got)]
        last = f"\n\n<b>Último raro</b>\n{find(rare[0])}" if rare else ""
        return Page(f"✨ <b>Achados</b>\nHoje: {count(n[0], 'raro', 'raros')} e {count(n[1], 'captura', 'capturas')}."
                    f"\nAo todo: {count(len(rare), 'raro', 'raros')} e {count(len(got), 'captura', 'capturas')}.{last}",
                    [[(f"✨ Raros ({len(rare)})", "p:raros"), (f"🎉 Capturas ({len(got)})", "p:capturas")], BACK])

    def _raros(self) -> Page:
        return self._list("✨ <b>Raros</b>", self.finds()[0][:10], "Nenhum raro desde que comecei a anotar.")

    def _capturas(self) -> Page:
        return self._list("🎉 <b>Capturas</b>", self.finds()[1][:15], "Nenhuma captura desde que comecei a anotar.")

    @staticmethod
    def _list(title: str, rows: list[dict], none: str) -> Page:
        body = "\n".join(map(find, rows)) if rows else none
        return Page(f"{title}\nDo mais novo ao mais antigo\n\n{body}" if rows else f"{title}\n{body}",
                    [[("✨ Raros", "p:raros"), ("🎉 Capturas", "p:capturas")], [("‹ Achados", "p:achados"), *BACK]])

    # ------------------------------------------------------------ opções
    def _captura(self) -> Page:
        c = self.app.cfg.catch
        out = ["🎯 <b>Captura</b>"] + ["⚠ Desligada no hPRO: só os raros são capturados."] * (not c.enabled)
        out += ["", "<b>Sempre capturo</b>", esc(", ".join(map(species, c.targets))) or "Nenhum marcado",
                "Para marcar, escreva:  <b>capturar pikachu</b>", "",
                f"<b>Bolas por batalha</b>: até {c.max_balls}", f"Nos raros: até {self.app.cfg.shiny.max_balls}"]
        n, buttons = c.max_balls, [[self._switch("captura", "catch.catch_uncaught")]]
        buttons.append([(f"{by:+d} 🔴", f"d:captura:bolas {n + by}") for by in (-5, -1, 1, 5) if 1 <= n + by <= 99])
        gone = [(f"✖ {species(t)}", f"d:captura:naocapturar {t}") for t in c.targets[:MANY]]
        return Page("\n".join(out), [*buttons, *(gone[i:i + 2] for i in range(0, len(gone), 2)), BACK])

    def _limites(self) -> Page:
        s = self.app.cfg.safety
        done = self.bot.stats.encounters if self.bot else 0
        text = "\n".join(("⏰ <b>Limites</b>", "Quando eu paro sozinho:", "",
                          f"🕙 Hora: <b>{s.stop_at or 'nenhuma'}</b>",
                          f"⚔ Batalhas: <b>{s.max_battles or 'sem limite'}</b>"
                          + (f" (já foram {done})" if done else ""),
                          f"⏱ Minutos: <b>{s.max_minutes or 'sem limite'}</b>", "",
                          "Outros valores, escreva:  <b>parar às 22h30</b>,  <b>batalhas 800</b>,  <b>minutos 240</b>"))
        buttons = [[(f"em {h}h", f"d:limites:parar em {h}h") for h in (1, 2, 4, 8)],
                   [(f"+{n} bat.", f"d:limites:batalhas {done + n}") for n in (100, 250, 500)]]
        off = [("✖ Sem hora", "d:limites:parar nunca")] * bool(s.stop_at)
        off += [("✖ Sem batalhas", "d:limites:batalhas 0")] * bool(s.max_battles)
        off += [("✖ Sem minutos", "d:limites:minutos 0")] * bool(s.max_minutes)
        return Page(text, [*buttons, *([off] if off else []), BACK])

    def _avisos(self) -> Page:
        off = "" if self.app.cfg.notify.enabled else "\n⚠ Os avisos estão desligados no hPRO, em Avisos e limites."
        keys = ("notify.rare", "notify.photo", "notify.needs")
        return Page(f"🔔 <b>Avisos</b>\nO que chega aqui sem você pedir. Toque para ligar ou desligar.{off}",
                    [*([self._switch("avisos", k)] for k in keys), BACK])

    def _switch(self, page: str, key: str) -> tuple[str, str]:
        sect, name = key.split(".")
        return ("✅ " if getattr(getattr(self.app.cfg, sect), name) else "⬜ ") + SWITCHES[key], f"t:{page}:{key}"

    # ------------------------------------------------------------ o programa
    def _sistema(self) -> Page:
        found = self.app.update_button.found
        news = f"⬆ Há uma versão nova: {found}" if found else "Nenhuma versão nova à vista."
        ai = f"ligada ({esc(self.app.cfg.vision.model)})" if self.app.cfg.vision.enabled else "desligada"
        return Page(f"🧰 <b>Sistema</b>\nhPRO {__version__}\n{news}\n🧠 IA do PC: {ai}",
                    [[("⬆ Atualizar o hPRO", "d:sistema:atualizar"), ("📜 Registro", "p:registro")], BACK])

    def _registro(self) -> Page:
        lines = "\n".join(self.app.recent) or "Vazio."
        return Page(f"📜 <b>Registro</b>\nAs últimas linhas\n\n{esc(lines)}",
                    [[("🔄 Atualizar", "p:registro"), ("📊 Caça", "p:caca")], BACK])


# ---------------------------------------------------------------- palavras
def esc(text: str) -> str:
    return html.escape(text, quote=False)


def species(name: str) -> str:
    return name.replace("-", " ").title()


def count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def span(minutes: float) -> str:
    h, m = divmod(round(minutes), 60)
    return f"{h}h{m:02d}" if h else f"{m} min"


def find(r: dict) -> str:
    """⚔ 28/12 15:25 · Christmas Arbok Lv14: derrotado"""
    day, hour = (r["quando"].split(" ") + [""])[:2]
    when = "/".join(reversed(day.split("-")[1:])) + f" {hour}"
    who = f"{(r['raro'] + ' ') if r['raro'] else ''}{species(r['especie'] or '?')}"
    lv = f" Lv{r['nivel']}" if r["nivel"] else ""
    icon = "🎉" if "capturado" in r["resultado"] else "⚔"
    return f"{icon} {when} · <b>{esc(who)}</b>{esc(lv)}: {esc(r['resultado'])}"
