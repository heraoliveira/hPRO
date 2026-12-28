"""O que ela manda pelo celular, na conversa com o robô dela no Telegram (RN-158).

Uma thread escuta; quem responde e age é o HUD, no relógio dele (`tick`), como se ela tivesse clicado num botão. Ordem
que ficou esperando com o hPRO fechado ou sem internet não é cumprida: ela já pode ter mudado de ideia."""
from __future__ import annotations

import queue
import re
import threading
import time
import unicodedata
from pathlib import Path

from . import __version__
from .gamedata import get_data
from .play.ledger import Finds, lines
from .telegram import TelegramError

WAIT_S = 25                       # cada pergunta ao Telegram espera isso por uma mensagem nova
RETRY_S = (5, 15, 60, 300)        # sem internet: cada vez espera mais
BUTTONS = [["📊 Status", "✨ Raros"], ["🎉 Capturas", "📜 Últimas"],
           ["▶ Continuar", "⏸ Pausar"], ["🏥 Curar", "❓ Ajuda"]]
MENU = {"status": "Como está a caça agora", "raros": "Os raros que apareceram e como terminou",
        "capturas": "O que foi capturado", "ultimas": "As últimas linhas do registro",
        "pausar": "Pausar até eu mandar voltar", "continuar": "Voltar a caçar (ou começar)",
        "parar": "Parar a caça", "curar": "Ir ao Pokécenter agora", "reabrir": "Fechar e abrir o jogo",
        "alvos": "O que está marcado para capturar", "capturar": "Marcar: capturar pikachu",
        "naocapturar": "Desmarcar: naocapturar pikachu", "atualizar": "Atualizar o hPRO",
        "ajuda": "O que você pode me pedir"}
ALIASES = {"start": "ajuda", "help": "ajuda", "comandos": "ajuda", "iniciar": "continuar", "retomar": "continuar",
           "comecar": "continuar", "pausa": "pausar", "shiny": "raros", "shinies": "raros", "raro": "raros",
           "ultima": "ultimas", "registro": "ultimas", "alvo": "alvos"}
LOOK = {"status", "raros", "capturas", "ultimas", "alvos", "ajuda"}      # só olham: valem mesmo atrasados


def parse(text: str) -> tuple[str, str]:
    """(comando, resto) de “/pausar”, “⏸ Pausar”, “Últimas” ou “não capturar pikachu”. Comando '' = não entendi."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))
    words = re.sub(r"\bnao[\s_]+capturar\b", "naocapturar", re.sub(r"@\w+", "", plain))
    m = re.search(r"[a-z]+", words)
    if not m:
        return "", ""
    name = ALIASES.get(m[0], m[0])
    return (name if name in MENU else ""), words[m.end():].strip()


class Remote:
    def __init__(self, app):
        self.app, self.tg = app, app.telegram
        self._heard: queue.Queue[tuple[str, bool]] = queue.Queue()       # (texto, ficou esperando)
        self._over = threading.Event()

    # ------------------------------------------------------------ escutar (thread própria)
    def start(self) -> None:
        threading.Thread(target=self._listen, daemon=True, name="hpro-ordens").start()

    def close(self) -> None:
        self._over.set()

    def _listen(self) -> None:
        after, live, fails = 0, False, 0
        while not self._over.is_set():
            if not (self.tg.ready and self.app.cfg.notify.commands):
                after, live = 0, False
                self._over.wait(2)
                continue
            try:
                if live and self.tg.greeted != __version__:      # já recebeu o que estava esperando
                    self.tg.greet(__version__, f"✅ hPRO {__version__} no ar. Toque num botão, ou escreva  ajuda.",
                                  BUTTONS, MENU)
                after, live = self.listen_once(after, live)
                fails = 0
            except TelegramError as e:
                if fails == 1:                       # uma falha só é comum: o Wi-Fi piscou
                    self.app.trace(f"⚠ não consigo ouvir o Telegram: {e}")
                live = False
                self._over.wait(RETRY_S[min(fails, len(RETRY_S) - 1)])
                fails += 1
            except Exception as e:  # noqa: BLE001 - uma mensagem estranha não encerra a escuta
                self.app.trace(f"⚠ Telegram: {type(e).__name__}")
                live = False
                self._over.wait(60)

    def listen_once(self, after: int, live: bool) -> tuple[int, bool]:
        """Uma pergunta ao Telegram. `live`: já estava escutando, então o que chegar é de agora."""
        new, said = self.tg.hear(after, WAIT_S if live else 0)
        fresh = [(t, not live) for t in said]
        while new > after:                           # dá como recebido antes de agir: nenhuma ordem vale duas vezes
            after = new
            new, said = self.tg.hear(after)
            fresh += [(t, not live) for t in said]
        for item in fresh:
            self._heard.put(item)
        return new, True

    # ------------------------------------------------------------ responder (relógio do HUD)
    def tick(self) -> None:
        while True:
            try:
                text, late = self._heard.get_nowait()
            except queue.Empty:
                return
            try:
                said = self.answer(text, late)
            except Exception as e:  # noqa: BLE001 - uma ordem nunca derruba o HUD
                self.app.trace(f"💥 ordem do Telegram: {e!r}")
                said = "💥 Algo deu errado do meu lado. O detalhe está no registro completo."
            if said:
                self.tg.post(said)

    def answer(self, text: str, late: bool = False) -> str:
        name, rest = parse(text)
        if not self.app.cfg.notify.commands:
            return ""
        if not name:
            return "Não entendi. Toque num dos botões, ou escreva  ajuda."
        if late and name not in LOOK:
            return f"⌛ O hPRO estava fechado ou sem internet quando você mandou “{name}”, então não fiz. " \
                   "Se ainda quiser, mande de novo."
        if name not in LOOK:
            self.app.log(f"📱 pelo Telegram: {name} {rest}".rstrip())
        return getattr(self, f"_{name}")(rest)

    @property
    def bot(self):
        """A caça em andamento; None = parada."""
        b = self.app.bot
        return b if b and b.running else None

    # ------------------------------------------------------------ olhar
    def _ajuda(self, _rest: str) -> str:
        return "O que você pode me pedir, com ou sem a barra:\n\n" + "\n".join(f"/{k}: {v}" for k, v in MENU.items())

    def _status(self, _rest: str) -> str:
        bot, last = self.bot, self.app.bot
        if last is None:
            return "⚪ Parado. Ainda não cacei desde que o hPRO abriu.\nPara começar: /continuar"
        s, zone = last.stats, self.app.cfg.zone
        if bot is None:
            head = "⚪ Parado. Para começar: /continuar"
        elif bot.alert:
            back = f"\nVolto sozinho em {max(1, (bot.resume_at - time.time()) / 60):.0f} min." if bot.resume_at else ""
            head = f"🔴 Preciso de você: {bot.alert}.{back}"
        elif bot.paused:
            head = "⏸ Pausado. Para voltar: /continuar"
        else:
            head = f"🟢 {(s.state or 'começando').capitalize()}, em “{zone}”"
        rate, who = lines(s)
        out = [head, "", f"⏱ {_span(s.minutes())} nesta sessão, {s.encounters} encontros",
               f"✨ {_count(s.shinies, 'raro', 'raros')}   🎉 {_count(s.caught, 'captura', 'capturas')}   "
               f"🔴 {_count(s.balls, 'bola usada', 'bolas usadas')}", f"📈 {rate}"]
        if who:
            out.append(f"👥 {who}")
        if s.last_enemy:
            out.append(f"Último encontro: {_name(s.last_enemy)}")
        if bot and not bot.paused and bot.reopens_in:
            out.append(f"🔄 Fecho e abro o jogo daqui a uns {bot.reopens_in:.0f} min")
        return "\n".join(out)

    def _finds(self) -> list[dict]:
        last = self.app.bot
        return (last.finds if last else Finds(Path("frames") / "achados.csv")).rows()

    def _raros(self, _rest: str) -> str:
        rows = [r for r in self._finds() if r["raro"]]
        if not rows:
            return "Nenhum raro apareceu desde que comecei a anotar (versão 1.21)."
        return f"✨ Raros, do mais novo ao mais antigo ({len(rows)} ao todo):\n" + "\n".join(map(_line, rows[:-11:-1]))

    def _capturas(self, _rest: str) -> str:
        rows = [r for r in self._finds() if "capturado" in r["resultado"]]
        if not rows:
            return "Nenhuma captura desde que comecei a anotar (versão 1.21)."
        today = sum(r["quando"].startswith(time.strftime("%Y-%m-%d")) for r in rows)
        return f"🎉 Hoje: {today}. As últimas:\n" + "\n".join(map(_line, rows[:-16:-1]))

    def _ultimas(self, _rest: str) -> str:
        return "\n".join(self.app.recent) or "O registro está vazio."

    def _alvos(self, _rest: str) -> str:
        c = self.app.cfg.catch
        out = ["🎯 Sempre capturo: " + (", ".join(map(_name, c.targets)) or "nenhuma espécie marcada") + "."]
        if c.catch_uncaught:
            out.append("Também capturo qualquer espécie que você ainda não tem.")
        if not c.enabled:
            out.append("⚠ Mas a captura está desligada em Caça: só os raros são capturados.")
        return "\n".join(out)

    # ------------------------------------------------------------ mandar
    def _pausar(self, _rest: str) -> str:
        if self.bot is None:
            return "A caça já está parada."
        self.bot.hold()
        return "⏸ Pausado. Fico assim até você mandar /continuar."

    def _continuar(self, _rest: str) -> str:
        bot = self.bot
        if bot is None:
            why = self.app.start_from_afar()
            return f"⚠ Não consegui começar: {why}." if why else \
                "▶ Comecei. Se o jogo estiver fechado, abro e entro: leva uns dois minutos. Confira em /status."
        if bot.stopping:
            return "Ainda estou parando. Mande de novo daqui a uns segundos."
        if not bot.paused:
            return "Já estou caçando."
        bot.resume()
        return "▶ Voltando a caçar."

    def _parar(self, _rest: str) -> str:
        if self.bot is None:
            return "A caça já está parada."
        self.bot.stop("pelo Telegram")
        return "⏹ Parado. Para começar de novo: /continuar"

    def _curar(self, _rest: str) -> str:
        if self.bot is None:
            return "A caça está parada. Comece com /continuar e depois mande /curar."
        why = self.bot.trips.request("pokecenter")
        if why:
            return f"⚠ Não vou: {why}."
        return "🏥 Vou ao Pokécenter " + ("quando você mandar /continuar." if self.bot.paused else
                                         "assim que a batalha acabar, e volto a caçar.")

    def _reabrir(self, _rest: str) -> str:
        if self.bot is None:
            return "A caça está parada. Com /continuar eu abro o jogo, se ele estiver fechado."
        if self.bot.out:
            return "O jogo já está sendo reaberto."
        self.bot.ask_reopen()
        return "🔄 Fecho e abro o jogo " + ("quando você mandar /continuar." if self.bot.paused else
                                          "assim que a batalha acabar. Leva uns dois minutos.")

    def _capturar(self, rest: str) -> str:
        return self._mark(rest, True)

    def _naocapturar(self, rest: str) -> str:
        return self._mark(rest, False)

    def _mark(self, rest: str, on: bool) -> str:
        if not rest:
            return "Diga qual, por exemplo:  " + ("capturar pikachu" if on else "naocapturar pikachu")
        who = get_data().find_pokemon(rest, cutoff=0.8)
        if not who:
            return f"Não conheço nenhum Pokémon chamado “{rest}”."
        field = self.app.fields["catch.targets"]
        now = list(field.get())
        if (who in now) is on:
            return f"{_name(who)} já {'está' if on else 'não está'} na lista."
        field.set([*now, who] if on else [n for n in now if n != who])
        return ("🎯 Marcado: sempre capturo " if on else "Desmarcado: ") + f"{_name(who)}.\n" + self._saved()

    def _saved(self) -> str:
        app = self.app
        if len(app._values()) < len(app.fields) or not app.save():
            return "⚠ Há uma opção pela metade no hPRO: isto só passa a valer quando ela for corrigida."
        return self._alvos("")

    def _atualizar(self, _rest: str) -> str:
        b = self.app.update_button
        if b.busy or b.ready:
            return "Já estou atualizando: reabro assim que a batalha acabar."
        if self.app.maps.busy():
            return "Há uma gravação de mapa aberta no hPRO: não atualizo no meio dela."
        b.answer = self.tg.post
        b.click()
        return "⬆ Procurando versão nova…"


def _name(species: str) -> str:
    return species.replace("-", " ").title()


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _span(minutes: float) -> str:
    h, m = divmod(round(minutes), 60)
    return f"{h}h{m:02d}" if h else f"{m} min"


def _line(r: dict) -> str:
    """28/12 15:25  Christmas Arbok Lv14: derrotado"""
    day, hour = (r["quando"].split(" ") + [""])[:2]
    when = "/".join(reversed(day.split("-")[1:])) + f" {hour}"
    lv = f" Lv{r['nivel']}" if r["nivel"] else ""
    return f"{when}  {(r['raro'] + ' ') if r['raro'] else ''}{_name(r['especie'] or '?')}{lv}: {r['resultado']}"
