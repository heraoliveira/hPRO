"""Ligar o hPRO aos robôs dela no Telegram (RN-145) e no Discord (RN-168), passo a passo."""
from __future__ import annotations

import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import ttk

from .. import discord
from ..messenger import Messenger, MessengerError
from .theme import C
from .window import put, wrap

HELLO = ("✅ hPRO ligado. É por aqui que eu aviso quando aparecer um raro ou eu precisar de você, "
         "e que você me dá ordens: escreva  {word}.")
TELEGRAM = ("Leva 2 minutos e só precisa ser feito uma vez. Faça neste PC, com o Telegram aberto no navegador "
            "(web.telegram.org) ou instalado:\n"
            "1.  Clique em “Abrir o BotFather”. É a conta oficial do Telegram que cria robôs. Clique em Começar.\n"
            "2.  Escreva  /newbot  e envie. Ele pede um nome: pode ser  hPRO.\n"
            "3.  Ele pede um endereço, que precisa terminar em bot e ser só seu, como  hpro_da_hera_bot.\n"
            "4.  Ele responde com uma chave comprida. Copie, cole aqui embaixo e clique em Ligar.\n"
            "5.  Abre a conversa com o seu robô: clique em Começar. Pronto, chega um aviso de teste.\n"
            "Não mande essa chave para ninguém. O hPRO nunca pede sua senha nem código do Telegram.")
DISCORD = ("O hPRO entra como a Herazinha e conversa só com você: o menu fica no privado, e os avisos nos canais do "
           "servidor, se você criar. Não precisa abrir o programa dela, e a parte de música não é tocada.\n"
           "“Usar a Herazinha” procura a chave que já está neste PC. Se ela foi trocada, copie a nova no site do "
           "Discord, cole aqui e clique em Ligar. A chave fica guardada nas credenciais do Windows.")


class RobotCard:
    """O que os dois têm igual. Quem herda diz os passos, os botões e como ligar."""
    steps_text = ""

    def __init__(self, app, card, robot: Messenger):
        self.app, self.tg = app, robot
        self.busy = ""                               # o que está fazendo agora
        self._said = ""                              # o que a thread deixou para mostrar
        self._url = ""                               # página a abrir, pedida pela thread
        self._linked = False                         # acabou de ligar: liga também a opção
        self._stop = False
        self.box = ttk.Frame(card, style="Card.TFrame")
        self.box.grid(row=card._row, column=0, columnspan=2, sticky="we", pady=(4, 0))
        card._row += 1
        self.steps = ttk.Label(self.box, text=self.steps_text, style="Hint.TLabel", justify="left")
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
        self.off, self.on = tk.Frame(self.box, bg=C["card"]), tk.Frame(self.box, bg=C["card"])
        self._button(self.on, "📨  Enviar um teste", self.test)
        self._more()
        self._button(self.on, "Desligar deste PC", self.disconnect)
        self._shown: bool | None = None
        self.refresh()

    @staticmethod
    def _button(where, text: str, do) -> ttk.Button:
        b = ttk.Button(where, text=text, command=do, takefocus=False)
        b.pack(side="left", padx=(0, 10))
        return b

    def _more(self) -> None:
        """Os botões que só este tem."""

    def connect(self) -> None:
        raise NotImplementedError

    def linked(self) -> str:
        """A linha de quem já está ligado."""
        raise NotImplementedError

    # ------------------------------------------------------------ ações
    def _work(self, label: str, job) -> None:
        if self.busy:
            return

        def run():
            try:
                self._said = job()
            except MessengerError as e:
                self._said, self._url = f"⚠ {e}", getattr(e, "url", "")
            except Exception as e:  # noqa: BLE001 - o botão nunca fica preso
                self.app.trace(f"⚠ {self.tg.name}: {type(e).__name__}")
                self._said = "⚠ algo inesperado: tente de novo"
            finally:
                self.busy = ""
        self.busy = label
        self.app.background(run)
        self.refresh()

    def test(self) -> None:
        def job() -> str:
            self.tg.send("👋 Teste do hPRO: está tudo certo.")
            return "Enviado: confira no celular."
        self._work("Enviando…", job)

    def disconnect(self) -> None:
        if not self.busy:
            self.tg.forget()
            self._said = "Desligado deste PC. O robô continua existindo."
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
        put(self.state, text=self.busy or self._said or (self.linked() if self._shown else ""))


class TelegramCard(RobotCard):
    steps_text = TELEGRAM

    def _more(self) -> None:
        self._button(self.off, "🤖  Abrir o BotFather", lambda: webbrowser.open("https://t.me/BotFather"))

    def connect(self) -> None:
        key = self.key.get()

        def job() -> str:
            self._url = self.tg.connect(key)
            self.busy = "A chave está certa. Agora clique em Começar na conversa que abriu…"
            self.tg.wait_start(lambda: self._stop)
            self._linked = True
            self.tg.send(HELLO.format(word="ajuda"))
            return "Ligado! Mandei um aviso de teste: confira no celular."
        self._work("Conferindo a chave…", job)

    def linked(self) -> str:
        return f"Ligado ao robô @{self.tg.robot}."


class DiscordCard(RobotCard):
    steps_text = DISCORD
    folder = Path("..") / "herazinha"                # ao lado da pasta do hPRO

    def _more(self) -> None:
        self._button(self.off, "🤖  Usar a Herazinha", self.connect_here)
        self._button(self.on, "🗂  Criar os canais no servidor", self.make_channels)
        self.server = tk.StringVar(value="Hera News")
        ttk.Entry(self.on, textvariable=self.server, width=16).pack(side="left", padx=(0, 10))

    def connect(self) -> None:
        self._link([self.key.get()])

    def connect_here(self) -> None:
        self._link(None)

    def _link(self, keys: list[str] | None) -> None:
        def job() -> str:
            hello = HELLO.format(word="menu")
            if keys is None:
                self.tg.connect_any(discord.keys_here(self.folder), hello)
            else:
                self.tg.connect(keys[0], hello)
            self._linked = True
            return f"Ligado! {self.tg.robot} mandou uma mensagem no privado de @{self.tg.her}: confira no Discord."
        self._work("Conferindo a chave…", job)

    def make_channels(self) -> None:
        server, pages = self.server.get().strip(), {k: self.app.remotes[0].pages.page(k).text
                                                    for k in ("raros", "capturas")}

        def job() -> str:
            new = not self.tg.channels
            where = self.tg.make_channels(server)
            if new:                                  # começa com o que já apareceu
                for k, text in pages.items():
                    self.tg.pin(k, text, quiet=True)
            return f"Pronto: os canais estão em {where}. Além de você e do robô, só administradores do servidor veem."
        self._work("Criando os canais…", job)

    def linked(self) -> str:
        board = f" Canais em {self.tg.server}." if self.tg.server else ""
        return f"Ligado como {self.tg.robot}, só para @{self.tg.her}.{board}"
