"""Escuta a conversa numa thread, entrega ao HUD (`tick`) e manda as respostas, em ordem, por outra thread.

Quem age é o HUD, como se ela tivesse clicado num botão dele. Ordem que ficou esperando com o hPRO fechado ou sem
internet não é cumprida: ela já pode ter mudado de ideia."""
from __future__ import annotations

import queue
import threading
import time

from .. import __version__
from ..messenger import Messenger, MessengerError, Said
from .chat import Chat
from .orders import Orders
from .pages import FIXED, Page, Pages, esc
from .words import LOOK, PANELS, parse, says_yes

WAIT_S = 25                       # cada pergunta ao serviço espera isso por uma mensagem nova
RETRY_S = (5, 15, 60, 300)        # sem internet: cada vez espera mais
NEXT = [[("📊 Caça", "p:caca"), ("🏠 Menu", "p:menu")]]
LATE = "⌛ O hPRO estava fechado ou sem internet quando você mandou isso, então não fiz. Se ainda quiser, repita."


class Remote:
    def __init__(self, app, tg: Messenger | None = None):
        self.app, self.tg = app, tg or app.telegram          # o Telegram ou o Discord: um Remote para cada
        self.pages = Pages(app)
        self.orders = Orders(app, self._tell)
        self._over = threading.Event()
        self.chat = Chat(app, self.pages, self._show, self._over)
        self._heard: queue.Queue[tuple[Said, bool]] = queue.Queue()          # (o que ela mandou, ficou esperando)
        self._out: queue.Queue[tuple[Page | None, Said]] = queue.Queue()     # (página, a que ela responde)

    def start(self) -> None:
        for job, name in ((self._listen, "ordens"), (self._deliver, "respostas")):
            threading.Thread(target=job, daemon=True, name=f"hpro-{name}-{self.tg.name}").start()

    def close(self) -> None:
        self._over.set()

    # ------------------------------------------------------------ escutar (thread própria)
    def _listen(self) -> None:
        after, live, fails = 0, False, 0
        while not self._over.is_set():
            if not (self.tg.ready and self.app.cfg.notify.commands):
                after, live = 0, False
                self.tg.rest()
                self._over.wait(2)
                continue
            try:
                if live and self.tg.greeted != __version__:      # já recebeu o que estava esperando
                    self.tg.greet(__version__, f"✅ hPRO {__version__} no ar.", FIXED, PANELS)
                    self._out.put((self.pages.page("menu", f"✅ hPRO {__version__} no ar.") if self.tg.keeps_menu else
                                   Page("Toque para abrir os painéis.", [[("🏠 Abrir o menu", "p:menu")]]), Said()))
                after, live = self.listen_once(after, live)
                fails = 0
            except MessengerError as e:
                if fails == 1:                       # uma falha só é comum: o Wi-Fi piscou
                    self.app.trace(f"⚠ não consigo ouvir o {self.tg.name}: {e}")
                live = False
                self._over.wait(RETRY_S[min(fails, len(RETRY_S) - 1)])
                fails += 1
            except Exception as e:  # noqa: BLE001 - uma mensagem estranha não encerra a escuta
                self.app.trace(f"⚠ {self.tg.name}: {type(e).__name__}")
                live = False
                self._over.wait(60)

    def listen_once(self, after: int, live: bool) -> tuple[int, bool]:
        """Uma pergunta ao serviço. `live`: já estava escutando, então o que chegar é de agora."""
        new, said = self.tg.hear(after, WAIT_S if live else 0)
        held = self._pass_on(said, live, [])
        while new > after:                           # dá como recebido antes de agir: nenhuma ordem vale duas vezes
            after = new
            new, said = self.tg.hear(after)
            held = self._pass_on(said, live, held)
        for s in held:
            self._heard.put((s, not live))
        return new, True

    def _pass_on(self, said: list[Said], live: bool, held: list[Said]) -> list[Said]:
        """Só abrir um painel não precisa esperar. Devolve o que precisa; depois de uma ordem, tudo segue a ordem."""
        for s in said:
            if held or not (s.tap.startswith("p:") or not s.tap and parse(s.text)[0] in LOOK):
                held.append(s)
            else:
                self._heard.put((s, not live))
        return held

    # ------------------------------------------------------------ responder (relógio do HUD)
    def tick(self) -> None:
        while True:
            try:
                said, late = self._heard.get_nowait()
            except queue.Empty:
                return
            try:
                page = self.answer(said, late)
            except Exception as e:  # noqa: BLE001 - uma ordem nunca derruba o HUD
                self.app.trace(f"💥 ordem do {self.tg.name}: {e!r}")
                page = Page("💥 Algo deu errado do meu lado. O detalhe está no registro completo.")
            if page or said.id:
                self._out.put((page, said))

    def answer(self, said: Said, late: bool = False) -> Page | None:
        if not self.app.cfg.notify.commands:
            return None
        if said.tap:
            return self._tapped(said.tap, late)
        name, rest = parse(said.text)
        order = self.chat.take_order()
        if not name:
            if not order or late or not says_yes(said.text):
                return self.chat.say(said.text)
            name, rest = parse("/" + order)
        if name in LOOK:
            return self.pages.page(name)
        return self._note(LATE if late else self.orders.do(name, rest))

    def _note(self, text: str) -> Page:
        return self.pages.page("menu", text) if self.tg.keeps_menu else Page(esc(text), NEXT)

    def _tell(self, text: str) -> None:
        """O que só se soube depois da ordem."""
        if self.tg.keeps_menu:
            self._out.put((self._note(text), Said()))
        else:
            self.tg.post(text)

    def _tapped(self, tap: str, late: bool) -> Page | None:
        """Um botão dos painéis: abre outro, ou faz e mostra o mesmo painel já mudado."""
        kind, _, rest = tap.partition(":")
        page, _, what = rest.partition(":")
        if page not in LOOK:
            return None
        order = self.chat.take_order(what if kind == "y" else "")      # tocar em outra coisa também é um não
        if kind == "p":
            return self.pages.page(page)
        if late:
            return self.pages.page(page, LATE)
        if kind == "y":
            if not order:
                return self.pages.page(page, "⌛ Essa sugestão já venceu, então não fiz nada. Me peça de novo.")
            kind, what = "d", order
        if kind == "t":
            return self.pages.page(page, self.orders.switch(what))
        name, arg = parse("/" + what)
        if kind != "d" or not name or name in LOOK:
            return None
        note = self.orders.do(name, arg)
        return self.pages.page(page, note)

    # ------------------------------------------------------------ mandar (thread própria)
    def _deliver(self) -> None:
        while not self._over.is_set():
            try:
                page, said = self._out.get(timeout=1)
            except queue.Empty:
                continue
            self._reply(page, said)

    def _reply(self, page: Page | None, said: Said) -> None:
        if page:
            self._show(page, said.message)
            if said.text or said.tap:
                self.app.trace(f"📶 {self.tg.name}: respondi em {time.monotonic() - said.at:.1f} s")
        if said.id:
            self.tg.seen(said.id)

    def _show(self, page: Page, at: int = 0) -> int:
        """Põe a página na conversa, no lugar da mensagem `at` se der. Devolve o número da mensagem."""
        try:
            n = self.tg.show(page.text, page.buttons, at, page.panel)
            if self.tg.keeps_menu and not at and not page.panel:         # a conversa andou: o menu desce junto
                menu = self.pages.page("menu")
                self.tg.show(menu.text, menu.buttons, 0, True)
            return n
        except MessengerError as e:
            self.app.trace(f"⚠ a resposta não chegou ao {self.tg.name}: {e}")
            return 0
