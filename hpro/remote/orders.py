"""O que ela mandou fazer. Cada ordem devolve, em texto simples, o que aconteceu."""
from __future__ import annotations

import time

from ..bot import next_time
from ..gamedata import get_data
from .pages import SWITCHES, count, species
from .words import NUMBERS, clock

HALF = "⚠ Há uma opção pela metade no hPRO: isto só passa a valer quando ela for corrigida."
EXAMPLE = {"bolas": "bolas 10", "batalhas": "batalhas 500", "minutos": "minutos 240"}


class Orders:
    def __init__(self, app, tell):
        self.app, self._tell = app, tell             # `tell`: para o que só se sabe depois

    @property
    def bot(self):
        b = self.app.bot
        return b if b and b.running else None

    def do(self, name: str, rest: str = "") -> str:
        self.app.log(f"📱 pelo Telegram: {name} {rest}".rstrip())
        return self._number(name, rest) if name in NUMBERS else getattr(self, f"_{name}")(rest)

    # ------------------------------------------------------------ a caça
    def _pausar(self, _rest: str) -> str:
        if self.bot is None:
            return "A caça já está parada."
        self.bot.hold()
        return "⏸ Pausei. Fico assim até você mandar continuar."

    def _continuar(self, _rest: str) -> str:
        bot = self.bot
        if bot is None:
            why = self.app.start_from_afar()
            return f"⚠ Não consegui começar: {why}." if why else \
                "▶ Comecei. Se o jogo estiver fechado, abro e entro: leva uns dois minutos."
        if bot.stopping:
            return "Ainda estou parando. Tente de novo daqui a uns segundos."
        if not bot.paused:
            return "Já estou caçando."
        bot.resume()
        return "▶ Voltei a caçar."

    def _parar(self, rest: str) -> str:
        if rest == "nunca":
            return self._set("safety.stop_at", "", "✅ Sem hora para parar.")
        if rest not in ("", "agora", "ja"):
            at = clock(rest)
            if not at:
                return "Não entendi a hora, então não mexi em nada. Assim:  parar às 22h30  ou  parar em 2h"
            day = "hoje" if time.localtime(next_time(at)).tm_mday == time.localtime().tm_mday else "amanhã"
            return self._set("safety.stop_at", at, f"⏰ Paro {day} às {at}, uma vez só." + (
                "" if self.bot else " A caça está parada agora: isso vale quando você começar."))
        if self.bot is None:
            return "A caça já está parada."
        self.bot.stop("pelo Telegram")
        return "⏹ Parei a caça."

    def _curar(self, _rest: str) -> str:
        if self.bot is None:
            return "A caça está parada. Comece primeiro e depois mande curar."
        why = self.bot.trips.request("pokecenter")
        if why:
            return f"⚠ Não vou: {why}."
        return "🏥 Vou ao Pokécenter " + ("quando você mandar continuar." if self.bot.paused else
                                         "assim que a batalha acabar, e volto a caçar.")

    def _reabrir(self, _rest: str) -> str:
        if self.bot is None:
            return "A caça está parada. Ao começar, eu abro o jogo se ele estiver fechado."
        if self.bot.out:
            return "O jogo já está sendo reaberto."
        self.bot.ask_reopen()
        return "🔄 Fecho e abro o jogo " + ("quando você mandar continuar." if self.bot.paused else
                                          "assim que a batalha acabar. Leva uns dois minutos.")

    def _atualizar(self, _rest: str) -> str:
        b = self.app.update_button
        if b.busy or b.ready:
            return "Já estou atualizando: reabro assim que a batalha acabar."
        if self.app.maps.busy():
            return "Há uma gravação de mapa aberta no hPRO: não atualizo no meio dela."
        b.answer = self._tell
        b.click()
        return "⬆ Procurando versão nova…"

    # ------------------------------------------------------------ opções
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
        now = list(self.app.fields["catch.targets"].get())
        if (who in now) is on:
            return f"{species(who)} já {'está' if on else 'não está'} na lista."
        return self._set("catch.targets", [*now, who] if on else [n for n in now if n != who],
                         f"🎯 Marquei: sempre capturo {species(who)}." if on else f"✅ Desmarquei {species(who)}.")

    def _number(self, name: str, rest: str) -> str:
        key, lo, hi = NUMBERS[name]
        if not rest.isdigit() or not lo <= int(rest) <= hi:
            return f"Diga um número de {lo} a {hi}, por exemplo:  {EXAMPLE[name]}"
        n, s = int(rest), self.bot.stats if self.bot else None
        done = 0 if s is None or name == "bolas" else s.encounters if name == "batalhas" else int(s.minutes())
        if 0 < n <= done:
            return f"A sessão já tem {done} {name}, então eu pararia agora. Escolha um número maior, ou mande parar."
        if name == "bolas":
            balls = count(n, "bola", "bolas")
            return self._set(key, n, f"✅ Até {balls} por batalha. Nos raros o limite é outro, bem maior.")
        what = count(n, name[:-1], name)
        return self._set(key, n, f"✅ Paro depois de {what} na sessão." if n else f"✅ Sem limite de {name}.")

    def switch(self, key: str) -> str:
        """Liga ou desliga uma das opções dos painéis; nenhuma outra."""
        if key not in SWITCHES:
            return ""
        on = not self.app.fields[key].get()
        self.app.log(f"📱 pelo Telegram: {SWITCHES[key]}: {'ligado' if on else 'desligado'}")
        return self._set(key, on, "")

    def _set(self, key: str, value, said: str) -> str:
        """Como se ela mudasse o campo no HUD: vale na hora e fica gravado."""
        app = self.app
        app.fields[key].set(value)
        return said if len(app._values()) == len(app.fields) and app.save() else HALF
