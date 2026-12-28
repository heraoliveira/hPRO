"""O botão de atualizar, no pé da barra lateral (RN-143)."""
from __future__ import annotations

import time
from tkinter import ttk

from ..update import UpdateError, Updater, newer
from .window import put

LOOK_S = 5.0                      # de quanto em quanto confere se a pasta recebeu uma versão nova


class UpdateButton:
    """Parado: procura versão nova. Com uma à vista: baixa, confere e reabre. Na caça, espera a batalha acabar."""

    def __init__(self, app, parent):
        self.app = app
        self.updater = Updater(trace=app.trace)
        self.found = ""                          # versão mais nova que a que está aberta
        self.busy = ""                           # o que está fazendo agora
        self.ready = False                       # tudo na pasta: falta só reabrir
        self._done: tuple[str, str] | None = None        # (versão, erro) que a thread deixou
        self._looked = 0.0
        self.answer = None                       # quem pediu de longe e espera saber no que deu (RN-158)
        self.widget = ttk.Button(parent, style="Side.TButton", takefocus=False, command=self.click)
        self.widget.pack(fill="x", pady=(0, 10))
        self.refresh()

    # ------------------------------------------------------------ ações
    def look(self) -> None:
        """Ao abrir o hPRO: há versão nova no GitHub? Calado se não der para saber."""
        self._work("Procurando…", self.updater.published, quiet=True)

    def click(self) -> None:
        if self.ready:                           # esperando a batalha: o segundo clique desiste
            self.ready = False
            self.app.log("⬆ atualização adiada: clique de novo quando quiser")
        elif not self.busy:
            if self.app.maps.busy():
                self.app.log("⬆ conclua a gravação do mapa antes de atualizar")
                return
            self._work("Atualizando…" if self.found else "Procurando…", self.updater.install)
        self.refresh()

    def _work(self, label: str, job, quiet: bool = False) -> None:
        def run():
            try:
                self._done = (job(), "quiet" if quiet else "")
            except UpdateError as e:
                self._done = ("", "quiet" if quiet else str(e))
            except Exception as e:  # noqa: BLE001 - o botão nunca fica preso em “Atualizando…”
                self.app.trace(f"⚠ atualização: {e!r}")
                self._done = ("", "quiet" if quiet else "algo inesperado; o detalhe está no registro completo")
        self.busy = label
        self.app.background(run)

    # ------------------------------------------------------------ chamado pelo relógio do HUD
    def refresh(self) -> None:
        if self._done is not None:
            (version, error), self._done, self.busy = self._done, None, ""
            self._finished(version, error)
        now = time.time()
        if now - self._looked > LOOK_S:
            self._looked = now
            if newer(self.updater.on_disk(), self.found or self.updater.running):
                self.found = self.updater.on_disk()
        if self.ready and self.app.can_reopen():
            self.ready = False
            self.app.reopen()
            return
        text = self.busy or ("Reabre já, já…" if self.ready else
                             f"⬆  Atualizar para {self.found}" if self.found else "↻  Procurar atualização")
        put(self.widget, text=text, state="disabled" if self.busy else "normal",
            style="SideAccent.TButton" if self.found else "Side.TButton")

    def _finished(self, version: str, error: str) -> None:
        if error != "quiet" and self.answer is not None:
            tell, self.answer = self.answer, None
            tell(f"⬆ Não atualizei: {error}." if error else
                 f"⬆ Versão {version} baixada. Reabro assim que a batalha acabar e aviso aqui."
                 if newer(version, self.updater.running) else
                 f"✅ Você já está na versão mais nova ({self.updater.running}).")
        if error == "quiet":
            if version and newer(version, self.updater.running):
                self.found = version
        elif error:
            self.app.log(f"⬆ não atualizei: {error}")
        elif newer(version, self.updater.running):
            self.found, self.ready = version, True
            self.app.log(f"⬆ versão {version} pronta: reabrindo" + (
                "" if self.app.can_reopen() else " assim que a batalha ou o trajeto acabar"))
        else:
            self.app.log(f"⬆ você já está na versão mais nova ({self.updater.running})")
