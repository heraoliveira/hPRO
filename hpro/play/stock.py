"""Quanto há na mochila de cada item da lista de compras, e o que falta para completar (RN-180).

A mochila é aberta no começo da caça e de tempos em tempos. No meio, a conta segue pelo que o próprio bot usa e compra,
e pelo que a mochila da batalha mostra."""
from __future__ import annotations

import time

from ..items import SHOP, shop_item
from ..vision.bag import Backpack, find_backpack_button, read_backpack
from ..vision.hud import hud_scale
from ..vision.motion import same_picture
from .part import Part

AGAIN_S = 40 * 60                 # de quanto em quanto tempo confere a mochila (ela também mexe nela)
FAILED_S = 300                    # não conseguiu ler: tenta de novo depois disso
PAGES = 8                         # quantas vezes rola uma aba


class Stock(Part):
    def __init__(self, bot):
        super().__init__(bot)
        self.have: dict[str, int] = {}
        self.known = False                           # a mochila já foi lida nesta caça
        self._next = 0.0
        self._area: tuple[int, int, int, int] | None = None      # onde a janela da mochila está

    def restart(self) -> None:
        self.have, self.known, self._next = {}, False, 0.0

    # ------------------------------------------------------------ a lista
    def wanted(self) -> dict[str, tuple[int, int]]:
        """{item: (mínimo, até ter)}, na ordem do catálogo."""
        s = self.cfg.shop
        got = {**s.balls, **s.potions, **s.cures, **s.others, **s.training}
        return {n: tuple(got[n]) for group in SHOP.values() for n in group if n in got}

    def short(self, skip: set[str] = frozenset()) -> str:
        """Um item que chegou ao mínimo ('' = nenhum). `skip`: os que a loja daqui não vende."""
        if not self.known:
            return ""
        return next((n for n, (low, _) in self.wanted().items() if n not in skip and self.have.get(n, 0) <= low), "")

    def missing(self) -> dict[str, int]:
        """Já que vai à loja, completa todos: {item: quanto falta}."""
        return {n: top - self.have.get(n, 0) for n, (_, top) in self.wanted().items() if self.have.get(n, 0) < top}

    # ------------------------------------------------------------ a conta
    def used(self, name: str, n: int = 1) -> None:
        self._add(name, -n)

    def got(self, name: str, n: int) -> None:
        self._add(name, n)

    def saw(self, bag, whole: bool = False) -> None:
        """O que a mochila da batalha mostrou. `whole`: até o fim, então bola que não apareceu acabou."""
        if whole:
            self.have.update(dict.fromkeys(SHOP["balls"], 0))
        for b in bag:
            if name := shop_item(b.name):
                self.have[name] = b.qty

    def _add(self, name: str, n: int) -> None:
        if name := shop_item(name) or "":
            self.have[name] = max(0, self.have.get(name, 0) + n)

    # ------------------------------------------------------------ a mochila
    def look(self, img) -> bool:
        """No mapa, quando está na hora: abre a mochila e conta. True = mexeu na tela."""
        if time.time() < self._next or not self.wanted() or not self.bot.trips.ready("pokemart"):
            return False
        s = hud_scale(img)
        if s is None:
            return False
        self.stats.state = "conferindo a mochila"
        self.bot.walker.reset()
        got = self._count(img, s)
        self._next = time.time() + (AGAIN_S if got is not None else FAILED_S)
        if got is None:
            self.trace("mochila: não consegui ler agora")
            return True
        self.have, self.known = got, True
        self.log("🎒 na mochila: " + ", ".join(f"{got.get(n, 0)}× {n}" for n in self.wanted()))
        return True

    def _count(self, img, s: float) -> dict[str, int] | None:
        pack = self._pack()
        if pack is None and (spot := find_backpack_button(img, s)):
            self.win.click(*spot)
            pack = self._wait()
        if pack is None:
            return None
        got: dict[str, int] = {}
        ok = True
        for tab in pack.tabs:
            if self.bot.should_stop():
                ok = False
                break
            self.win.click(*tab)
            time.sleep(0.6)
            ok = self._read_tab(got) and ok
        for _ in range(3):
            if (pack := self._pack()) is None and (pack := self._pack()) is None:      # a 2ª olha a tela toda
                break
            self.win.click(*pack.close)
            time.sleep(0.5)
        return got if ok else None

    def _read_tab(self, got: dict[str, int]) -> bool:
        """Lê a aba aberta, rolando até o fim. False = a mochila fechou no meio."""
        before = pack = None
        for _ in range(PAGES):
            if (img := self.grab()) is None:
                return False
            if pack is not None:
                x1, y1, x2, y2 = pack.list
                if same_picture(before, img[y1:y2, x1:x2]):          # não rolou mais: acabou
                    return True
            pack = self._pack(img) or self._pack(img)            # a 2ª olha a tela toda
            if pack is None:
                return False
            got.update(pack.counts)
            x1, y1, x2, y2 = pack.list
            before = img[y1:y2, x1:x2].copy()
            self.win.scroll(*pack.side, -3)
            time.sleep(0.4)
        return True

    def _pack(self, img=None) -> Backpack | None:
        img = self.grab() if img is None else img
        s = None if img is None else hud_scale(img)
        pack = read_backpack(img, s, self._area) if s else None
        self._area = pack.area if pack else None
        return pack

    def _wait(self, seconds: float = 3.0) -> Backpack | None:
        end = time.time() + seconds
        while time.time() < end:
            time.sleep(0.3)
            if pack := self._pack():
                return pack
        return None
