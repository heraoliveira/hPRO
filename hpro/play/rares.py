"""Encontro raro anunciado pelo jogo, no chat (lido em segundo plano) ou numa janela (RN-024)."""
from __future__ import annotations

import time
from concurrent.futures import Future, ThreadPoolExecutor

from ..chat import ChatReader
from ..gamedata import get_data
from ..vision import private
from .part import Part


class Rares(Part):
    def __init__(self, bot):
        super().__init__(bot)
        self.reader = ChatReader(self.cfg.safety.chat_check_s)
        self.job: Future | None = None
        self._private: Future | None = None  # as mensagens privadas, depois do chat e fora de batalha
        self._img = None
        self._rare_ahead = ("", False, 0.0)  # (anúncio, pode ser antigo, hora), lido antes de a batalha ser vista
        self._unnamed: list[tuple[float, str]] = []         # (hora, o quê) dos anúncios de “A player”
        self._pool: ThreadPoolExecutor | None = None

    @property
    def pool(self) -> ThreadPoolExecutor:
        """Uma leitura do chat e uma do meio da tela podem andar juntas."""
        if self._pool is None:
            self._pool = ThreadPoolExecutor(2, thread_name_prefix="hpro-leitura")
        return self._pool

    def close(self) -> None:
        if self._pool is not None:
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = None

    def rare_notice(self, form: str) -> None:
        """O jogo abriu a janela de encontro raro: vale para a batalha aberta ou para a que está abrindo."""
        if self.bot.battle.active:
            self.bot.battle.ctx.form = form
        else:
            self._rare_ahead = (form, False, time.time())

    def take_rare(self) -> tuple[str, bool]:
        """O anúncio lido um instante antes de a janela da batalha aparecer: (texto, pode ser antigo)."""
        (rare, old, when), self._rare_ahead = self._rare_ahead, ("", False, 0.0)
        return (rare, old) if time.time() - when < 15 else ("", False)

    def unnamed_rare(self, species: str | None, since: float) -> str:
        """O jogo às vezes anuncia “A player encountered a Christmas X”, sem o nome. A mesma espécie, no segundo em que
        esta batalha abriu, é o encontro dela."""
        find = get_data().find_pokemon
        for when, what in reversed(self._unnamed):
            form, _, who = what.partition(" ")
            if species and since - 6 <= when <= since + 4 and who and find(who) == species:
                return form
        return ""

    def finish_reading(self, seconds: float) -> None:
        """Espera a leitura em andamento, até o prazo."""
        t_end = time.time() + seconds
        while self.job is not None and not self.job.done() and time.time() < t_end:
            time.sleep(0.05)

    def check(self) -> None:
        """Recolhe a leitura do chat que terminou e começa outra, se já é hora."""
        if self.job is not None and self.job.done():
            job, self.job = self.job, None
            try:
                job.result()
                self._announced()
                self.bot.contacts.chat(self.reader.lines)
                self.bot.greet.heard(self.reader.lines)
            except Exception as e:  # noqa: BLE001 - OCR falhou: tenta na próxima
                self.trace(f"⚠ leitura do chat falhou: {e!r}")
            if self._private is None and self._img is not None and not self.bot.battle.active:
                self._private = self.pool.submit(private.read, self._img)
            self._img = None
        if self._private is not None and self._private.done():
            seen, self._private = self._private, None
            try:
                self.bot.contacts.private(seen.result())
            except Exception as e:  # noqa: BLE001 - como a do chat
                self.trace(f"⚠ leitura das mensagens privadas falhou: {e!r}")
        if self.job is None and self.reader.due():
            self.read_chat()

    def read_chat(self) -> None:
        img = self.grab()
        if img is not None and self.job is None:
            self._img = img
            self.job = self.pool.submit(self.reader.check, img, None, self.bot.battle.bottom())

    def _announced(self) -> None:
        """O chat anunciou um encontro raro desta jogadora: vale para a batalha aberta ou para a que está abrindo."""
        for at, what in self.reader.anonymous:
            try:
                when = time.mktime(time.strptime(time.strftime("%Y%m%d") + at, "%Y%m%d%H%M%S"))
            except ValueError:
                continue
            self._unnamed = [*self._unnamed[-20:], (when, what)]
        if not self.reader.rare:
            return
        self.trace(f"✨ o chat anunciou: {self.reader.rare}")
        if self.bot.battle.active:
            ctx = self.bot.battle.ctx
            ctx.announced, ctx.announced_old = self.reader.rare, self.reader.rare_maybe_old
        else:
            self._rare_ahead = (self.reader.rare, self.reader.rare_maybe_old, time.time())
