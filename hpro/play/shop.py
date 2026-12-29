"""Comprar no Pokémart o que falta para completar a lista dela, item por item (RN-176)."""
from __future__ import annotations

import time

from ..vision.hud import hud_scale
from ..vision.shop import ShopView, read_amount, read_shop
from .part import Part

PAGES = 10                        # quantas vezes rola a lista procurando um item


class Shop(Part):
    def __init__(self, bot):
        super().__init__(bot)
        self.unsold: set[str] = set()                # o que a loja daqui não vende: não é motivo para voltar a ela
        self._area: tuple[int, int, int, int] | None = None      # onde a janela da loja está
        self.broke = False                           # o dinheiro acabou na última visita

    def visit(self) -> str:
        """A loja está abrindo: completa a lista e fecha. '' = deu certo (o que faltou vai ao registro)."""
        view = self._wait(lambda v: v.open, 8.0)
        if view is None:
            return "a janela da loja não abriu"
        self.broke = False
        for name, n in self.bot.stock.missing().items():
            if self.bot.should_stop():
                return "parou"
            spot = self._find(name)
            if spot is None:
                self.unsold.add(name)
                self.log(f"🛒 esta loja não vende {name}")
            else:
                why = self._buy(name, n, spot)
                if why == "parou":
                    return why
                if why:
                    self.save_debug(self.grab(), "loja")
                    self.log(f"🛒 {name}: {why}")
                    if why.startswith("dinheiro"):
                        self.broke = True
                        break
        return "" if self.close() else "não consegui fechar a janela da loja"

    # ------------------------------------------------------------ um item
    def _buy(self, name: str, n: int, spot: tuple[int, int]) -> str:
        self.win.click(*spot)
        view = self._wait(lambda v: v.buy and v.width > 20, 4.0)
        if view is None:
            return "não achei o botão de comprar"
        if not self._amount(view, n):
            return f"não consegui pôr a quantidade {n}; não comprei"
        self.win.click(*view.buy)
        ask = self._wait(lambda v: v.yes or v.ok, 4.0)
        if ask is None:
            return "o jogo não pediu a confirmação"
        self.trace(f"loja: {ask.said}")
        if ask.yes:
            self.win.click(*ask.yes)
            ask = self._wait(lambda v: v.ok and not v.yes, 6.0)
            if ask is None:
                return "o jogo não confirmou a compra"
            self.trace(f"loja: {ask.said}")
        self.win.click(*ask.ok)
        self._wait(lambda v: not v.ok, 3.0)
        said = ask.said.lower()
        if any(w in said for w in ("not enough", "enough money", "can't afford", "cannot afford")):
            return "dinheiro não deu"
        self.bot.stock.got(name, n)
        cost = view.prices.get(name)
        self.log(f"🛒 comprei {n}× {name}" + (f" por ${n * cost:,}".replace(",", ".") if cost else "") +
                 f" (agora {self.bot.stock.have.get(name, n)})")
        return ""

    def _amount(self, view: ShopView, n: int) -> bool:
        """Escreve a quantidade e confere na tela antes de comprar."""
        for _ in range(3):
            if (img := self.grab()) is not None and read_amount(img, view) == n:
                return True
            for _ in range(2):                       # dois cliques marcam o número que está lá
                self.win.click(*view.amount)
                time.sleep(0.1)
            for key in ["backspace"] * 4 + list(str(n)):
                self.win.hold(key, 0.05)
                time.sleep(0.08)
            time.sleep(0.4)
        img = self.grab()
        return img is not None and read_amount(img, view) == n

    def _find(self, name: str) -> tuple[int, int] | None:
        """Onde o item está na lista. Rola para baixo e, se não achar, volta ao começo."""
        for way in (-3, 3):
            before: set[str] = set()
            for _ in range(PAGES):
                view = self._look()
                if view is None or not view.items:
                    return None
                if name in view.items:
                    return view.items[name]
                if set(view.items) == before:
                    break                            # não rola mais
                before = set(view.items)
                self.win.scroll(*view.middle(), way)
                time.sleep(0.5)
        return None

    def close(self) -> bool:
        for _ in range(4):
            view = self._look()
            if view is None or not view.open:
                return True
            if view.close is None:                   # sem item escolhido não há botão Buy para medir: escolhe um
                self.win.click(*view.middle())
            else:
                self.win.click(*view.close)
            time.sleep(0.8)
        view = self._look()
        return view is None or not view.open

    # ------------------------------------------------------------ ver
    def _look(self) -> ShopView | None:
        img = self.grab()
        if img is None:
            return None
        s = hud_scale(img)
        view = read_shop(img, int(112 * s) if s else 0, self._area)
        self._area = view.area or (self._area if view.yes or view.ok else None)
        return view

    def _wait(self, good, seconds: float) -> ShopView | None:
        end = time.time() + seconds
        while time.time() < end and not self.bot.should_stop():
            time.sleep(0.3)
            view = self._look()
            if view is not None and good(view):
                return view
        return None
