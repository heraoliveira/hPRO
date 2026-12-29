"""Depois da batalha: tira paralisia, veneno, sono, queimadura e congelamento com item da mochila (RN-142)."""
from __future__ import annotations

import time

from ..items import BagItem, choose_status_item
from ..vision.bag import Backpack, find_backpack_button, find_select_pokemon, read_backpack
from ..vision.hud import hud_scale, party_status
from ..vision.layout import Anchor
from .part import Part

NONE_S = 1800                      # sem item para este status: só abre a mochila de novo depois disso
NAMES = {"par": "paralisado", "psn": "envenenado", "slp": "dormindo", "brn": "queimado", "frz": "congelado",
         "outro": "com um status"}


class Cure(Part):
    def __init__(self, bot):
        super().__init__(bot)
        self._battle = 0.0               # fim da última batalha já conferida
        self._not_before: dict[str, float] = {}      # {status: quando procurar item de novo}

    def forget(self) -> None:
        """Fez compras: pode haver item novo."""
        self._not_before.clear()

    def look(self, img) -> bool:
        """Uma olhada no painel da equipe por batalha. True = mexeu na tela."""
        ended = self.bot.battle.ended_at
        if not self.cfg.battle.cure_status or ended == self._battle or hud_scale(img) is None:
            return False
        self._battle = ended
        now = time.time()
        sick = {i: st for i, st in party_status(img).items() if now >= self._not_before.get(st, 0.0)}
        if not sick:
            return False
        self.stats.state = "curando a equipe"
        self.bot.walker.reset()
        pack = self._open(img)
        for i, st in sick.items():
            if pack is None or self.bot.should_stop():
                break
            if time.time() >= self._not_before.get(st, 0.0):
                self._heal(i, st, pack)
                pack = self._pack() or self._open(self.grab())
        self._close()
        return True

    # ------------------------------------------------------------ a mochila
    def _pack(self) -> Backpack | None:
        img = self.grab()
        s = None if img is None else hud_scale(img)
        return read_backpack(img, s) if s else None

    def _open(self, img) -> Backpack | None:
        """Abre a mochila na aba dos remédios."""
        s = None if img is None else hud_scale(img)
        spot = find_backpack_button(img, s) if s else None
        pack = None
        if spot is not None:
            pack = self._pack()                      # ela pode ter deixado aberta
            if pack is None:
                self.win.click(*spot)
                pack = self._wait(self._pack)
        if pack is None:
            self._give_up("não consegui abrir a mochila", *NAMES)
            return None
        self.win.click(*pack.medicine)
        time.sleep(0.6)
        return self._pack()

    def _close(self) -> None:
        for _ in range(3):
            pack = self._pack()
            if pack is None:
                return
            self.win.click(*pack.close)
            time.sleep(0.5)

    def _find(self, status: str, pack: Backpack) -> BagItem | None:
        """O item que cura, à vista na tela. Rola a lista se precisar."""
        before: set[str] = set()
        for _ in range(5):
            pick = choose_status_item(pack.items, status)
            names = {b.name for b in pack.items}
            if pick is not None or names <= before:
                return pick
            before |= names
            self.win.scroll(*pack.middle, -3)
            time.sleep(0.5)
            pack = self._pack()
            if pack is None:
                return None
        return None

    def _heal(self, slot: int, status: str, pack: Backpack) -> None:
        who = f"{slot + 1}º da equipe {NAMES[status]}"
        pick = self._find(status, pack)
        if pick is None:
            self._give_up(f"{who}: não há item para isso na mochila", status)
            return
        self.win.click(*pick.point)
        window = self._wait(self._select)
        if window is not None:
            self.win.click(*window.slots[slot])
        if self._wait(lambda: self._healed(slot)):
            self.log(f"💊 {who}: curado com {pick.name.title()}")
            self.stats.used(pick.name)
            self.bot.stock.used(pick.name)
            return
        self.save_debug(self.grab(), "curar_status")
        self._give_up(f"{who}: {pick.name.title()} não fez efeito", status)
        window = self._select()
        if window is not None:
            self.win.click(*window.close)
            time.sleep(0.4)

    def _select(self):
        """A janela “Select Pokemon”, em qualquer lugar da tela."""
        img = self.grab()
        s = None if img is None else hud_scale(img)
        return find_select_pokemon(img, Anchor(0, 0, s), whole=True) if s else None

    def _healed(self, slot: int) -> bool:
        img = self.grab()
        return img is not None and hud_scale(img) is not None and slot not in party_status(img)

    def _give_up(self, why: str, *status: str) -> None:
        self.log(f"💊 {why}. Tento de novo em {NONE_S // 60} min")
        self._not_before.update(dict.fromkeys(status, time.time() + NONE_S))

    @staticmethod
    def _wait(check, seconds: float = 3.0):
        end = time.time() + seconds
        while time.time() < end:
            time.sleep(0.3)
            found = check()
            if found:
                return found
        return None
