"""A caminhada travou ou não reconhece a tela: resolve sozinho, do mais simples ao mais caro (RN-114, RN-076)."""
from __future__ import annotations

import time

from ..ai.rescue import make_rescue_job
from ..control.reopen import login_buttons
from .part import Part

ASK_AT_MOST = 3                   # perguntas à IA por aperto: a mesma tela dá a mesma resposta
ASK_AFTER_S = 15                  # antes disso quase sempre se resolve sozinho, e carregar a IA pesa no PC
WARN_AFTER_S = 180                # tentando se achar há esse tempo: avisa (e continua tentando)


class Recovery(Part):
    def __init__(self, bot):
        super().__init__(bot)
        self.since = 0.0                 # desde quando a caminhada não anda (0 = tudo certo)
        self._tries = 0
        self._warned = 0.0
        self._token = 0
        self._questions = 0              # à IA, neste aperto

    def restart(self) -> None:
        """Pausa, janela trocada, jogo reaberto: o tempo de antes não conta."""
        self.since, self._tries, self._questions = 0.0, 0, 0

    def found(self) -> None:
        if self._warned:
            self.log("✅ me achei: voltando a caçar")
            self.bot.alert = ""
        self.stats.state = "caçando"
        self.since = self._warned = 0.0
        self._tries = self._questions = 0
        self._token += 1                     # resposta da IA sobre este aperto não serve para o próximo
        self.vision.worker.cancel("rescue")

    def handle(self, kind: str) -> None:
        """A caminhada parou. Resolve sozinho, do mais simples ao mais caro, e não desiste (RN-114).

        Só espera a jogadora o que depende dela: pintar a zona, voltar o tamanho da janela."""
        now = time.time()
        if kind == "size":
            self.attention_pause("a janela do jogo está num tamanho diferente do da foto desta zona: volte ao "
                                 "tamanho de antes ou fotografe o lugar de novo")
            return
        if not self.since:
            self.since, self._tries = now, 0
        self._tries += 1
        n = self._tries
        self.stats.state = "me localizando"
        self.trace(f"🧭 {kind} (tentativa {n})")
        if kind in ("no_path", "no_player") and n > 3:
            self.attention_pause("não há caminho até a parte verde da zona: leve-a para o meio do verde ou pinte a "
                                 "passagem" if kind == "no_path" else
                                 "ainda não conheço o visual dela: leve-a para um tile verde com os quatro lados "
                                 "verdes e livres")
            return
        if kind == "stuck" and n == 3 and self.bot.inject("os toques não estão chegando ao jogo"):
            return
        self.bot.walker.reset()
        if n == 1 and kind != "stuck":
            time.sleep(0.4)                         # quase sempre é só uma animação ou a batalha abrindo
            return
        self.bot.walker.walls.clear()
        if n == 3:
            self.save_debug(self.grab(), "fora_da_foto" if kind == "lost" else "travada")
        if self.bot.dialogs.check() or (
                n >= 3 and now - self.since > ASK_AFTER_S and self._ask_rescue(kind)):
            return
        if now - self.since > WARN_AFTER_S and now - self._warned > WARN_AFTER_S:
            self._warned = now
            self.bot.alert = "não reconheço onde ela está. Leve-a de volta à zona de caça; continuo tentando sozinho"
            self.log(f"⚠ {self.bot.alert}")
            self.bot.alarm()
        self.bot.wait(min(5.0, 0.5 * n))

    def _ask_rescue(self, kind: str) -> bool:
        """Pergunta à IA local o que há na tela e faz a saída segura daquilo. True = agiu."""
        out = self.vision.take("rescue", self._token)
        if out is None or not out.ok:
            if self._questions < ASK_AT_MOST and not self.vision.busy("rescue", self._token):
                img = self.grab()
                if img is not None:
                    self._token += 1
                    self._questions += 1
                    why = "não reconhece a tela no mapa" if kind == "lost" else "a personagem não sai do lugar"
                    self.vision.submit("rescue", self._token, make_rescue_job(img, why))
            return False
        r = out.value
        self.trace(f"🧠 resgate: {r.situation} ({r.confidence:.0%}) {r.evidence}")
        act = r.action
        if r.situation == "disconnected" and self.cfg.reopen.enabled and (img := self.grab()) is not None \
                and login_buttons(img):              # caiu na tela de entrada: entra de novo
            self.bot.reopen_game("o jogo caiu na tela de entrada: reabrindo")
        elif act == "human":
            self.attention_pause(f"a IA viu na tela: {r.label}", text=r.evidence)
        elif act == "battle":
            self.bot.battle.reader.finder.scale = None         # a janela de batalha pode ter mudado de tamanho
        elif act == "focus" and not self.win.background:
            self.win.focus(force=True)              # janela por cima sem ser a ativa (aviso, sobreposição)
        elif act == "esc":
            self.log(f"🧠 a IA viu na tela: {r.label}. Fechando")
            self.win.hold("esc", 0.07)
        elif act == "advance":
            self.log("🧠 a IA viu uma caixa de texto: passando adiante")
            self.win.hold("space", 0.07)
        else:
            return False
        time.sleep(0.6)
        return True
