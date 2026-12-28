"""Ligar o hPRO ao Telegram dela, passo a passo (RN-145)."""
from __future__ import annotations

import tkinter as tk
import webbrowser
from tkinter import ttk

from ..telegram import TelegramError
from .theme import C
from .window import put, wrap

STEPS = ("Leva 2 minutos e só precisa ser feito uma vez. Faça neste PC, com o Telegram aberto no navegador "
         "(web.telegram.org) ou instalado:\n"
         "1.  Clique em “Abrir o BotFather”. É a conta oficial do Telegram que cria robôs. Clique em Começar.\n"
         "2.  Escreva  /newbot  e envie. Ele pede um nome: pode ser  hPRO.\n"
         "3.  Ele pede um endereço, que precisa terminar em bot e ser só seu, como  hpro_da_hera_bot.\n"
         "4.  Ele responde com uma chave comprida. Copie, cole aqui embaixo e clique em Ligar.\n"
         "5.  Abre a conversa com o seu robô: clique em Começar. Pronto, chega um aviso de teste.\n"
         "Não mande essa chave para ninguém. O hPRO nunca pede sua senha nem código do Telegram.")


class TelegramCard:
    def __init__(self, app, card, telegram):
        self.app, self.tg = app, telegram
        self.busy = ""                               # o que está fazendo agora
        self._said = ""                              # o que a thread deixou para mostrar
        self._url = ""                               # conversa a abrir, pedida pela thread
        self._linked = False                         # acabou de ligar: liga também a opção
        self._stop = False
        self.box = ttk.Frame(card, style="Card.TFrame")
        self.box.grid(row=card._row, column=0, columnspan=2, sticky="we", pady=(10, 0))
        card._row += 1
        self.steps = ttk.Label(self.box, text=STEPS, style="Hint.TLabel", justify="left")
        wrap(self.steps)
        self.line = tk.Frame(self.box, bg=C["card"])
        self.key = tk.StringVar()
        self.entry = ttk.Entry(self.line, textvariable=self.key, show="•", width=44)
        self.entry.pack(side="left", padx=(0, 10))
        self.entry.bind("<Return>", lambda _e: self.connect())
        self.go = ttk.Button(self.line, text="Ligar", command=self.connect, takefocus=False)
        self.go.pack(side="left")
        self.state = ttk.Label(self.box, style="Hint.TLabel", justify="left")
        wrap(self.state)
        self.off = tk.Frame(self.box, bg=C["card"])
        ttk.Button(self.off, text="🤖  Abrir o BotFather", takefocus=False,
                   command=lambda: webbrowser.open("https://t.me/BotFather")).pack(side="left")
        self.on = tk.Frame(self.box, bg=C["card"])
        ttk.Button(self.on, text="📨  Enviar um teste", takefocus=False, command=self.test).pack(side="left")
        ttk.Button(self.on, text="Desligar deste PC", takefocus=False, command=self.disconnect).pack(
            side="left", padx=(10, 0))
        self._shown: bool | None = None
        self.refresh()

    # ------------------------------------------------------------ ações
    def _work(self, label: str, job) -> None:
        if self.busy:
            return

        def run():
            try:
                self._said = job()
            except TelegramError as e:
                self._said = f"⚠ {e}"
            except Exception as e:  # noqa: BLE001 - o botão nunca fica preso
                self.app.trace(f"⚠ Telegram: {type(e).__name__}")
                self._said = "⚠ algo inesperado: tente de novo"
            finally:
                self.busy = ""
        self.busy = label
        self.app.background(run)
        self.refresh()

    def connect(self) -> None:
        key = self.key.get()

        def job() -> str:
            self._url = self.tg.connect(key)
            self.busy = "A chave está certa. Agora clique em Começar na conversa que abriu…"
            self.tg.wait_start(lambda: self._stop)
            self._linked = True
            self.tg.send("✅ hPRO ligado. É por aqui que eu aviso quando aparecer um raro ou eu precisar de você, "
                         "e que você me dá ordens: escreva  ajuda.")
            return "Ligado! Mandei um aviso de teste: confira no celular."
        self._work("Conferindo a chave…", job)

    def test(self) -> None:
        def job() -> str:
            self.tg.send("👋 Teste do hPRO: está tudo certo.")
            return "Enviado: confira no celular."
        self._work("Enviando…", job)

    def disconnect(self) -> None:
        if not self.busy:
            self.tg.forget()
            self._said = "Desligado. Para apagar o robô de vez, mande /deletebot ao BotFather."
            self.refresh()

    def close(self) -> None:
        self._stop = True

    # ------------------------------------------------------------ chamado pelo relógio do HUD
    def refresh(self) -> None:
        if self._url:
            url, self._url = self._url, ""
            webbrowser.open(url)
        if self._linked:
            self._linked = False
            self.app.fields["notify.enabled"].set(True)
        if self.tg.ready and self.key.get():
            self.key.set("")                         # já está guardada: não fica na tela
        if self.tg.ready is not self._shown:
            self._shown = self.tg.ready
            for w in (self.steps, self.off, self.line, self.on, self.state):
                w.pack_forget()
            for w, gap in (((self.on, 4),) if self._shown else ((self.steps, 0), (self.off, 10), (self.line, 10))):
                w.pack(anchor="w", fill="x", pady=(gap, 0))
            self.state.pack(anchor="w", fill="x", pady=(8, 0))
        put(self.go, state="disabled" if self.busy else "normal")
        put(self.state, text=self.busy or self._said or (f"Ligado ao robô @{self.tg.robot}." if self._shown else ""))
