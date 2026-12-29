"""A mochila na batalha: abrir, ler, escolher e usar (bola, cura e PP)."""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

from ..brain import Action
from ..items import (
    BallContext,
    ball_key,
    ball_multiplier,
    choose_ball,
    choose_hp_item,
    choose_pp_item,
    estimate_max_hp,
)
from ..vision import layout as L
from ..vision.bag import find_move_in_popup, find_select_pokemon, read_bag
from ..vision.battle import BattleState, crop, fit
from ..vision.ocr import read_line
from .part import Part

if TYPE_CHECKING:
    from .battle import Battle

RECHECK_S = 600                    # mochila sem cura: só olha de novo depois disso
LIST = (505, 132)                  # meio da lista de itens (coordenadas do layout)


class Bag(Part):
    def __init__(self, battle: Battle):
        super().__init__(battle.bot)
        self.battle = battle

    ctx = property(lambda self: self.battle.ctx)
    reader = property(lambda self: self.battle.reader)

    def throw_ball(self, act: Action, st: BattleState) -> bool:
        """Abre a mochila, escolhe a bola (lista e ordem do HUD, bônus do encontro) e joga."""
        a = st.anchor
        shiny = act.item == "shiny"
        sect = self.cfg.shiny if shiny else self.cfg.catch
        bag = self._open(a)
        if bag is None:
            return False
        bc = BallContext(turn=self.ctx.turns, enemy=st.enemy, enemy_types=tuple(self.reader.data.types_of(st.enemy)),
                         enemy_level=st.enemy_level, own_level=st.own_level, caught=st.caught)
        pick = choose_ball(bag, sect.balls, sect.ball_order, bc)
        if pick is None:
            img = self.grab()
            self.save_debug(img, "bola_nao_achada")
            seen = ", ".join(f"{b.name} x{b.qty}" for b in bag) or "nada"
            want = ", ".join(sect.balls) or "qualquer pokébola"
            self.log(f"⚠ nenhuma pokébola permitida na mochila (queria: {want}; vi: {seen})")
            self._give_up_ball(a)
            return True
        mult = ball_multiplier(ball_key(pick.name) or "", bc)
        point = self._locate(a, pick)
        if point is None:
            self._give_up_ball(a)
            return True
        if not self.battle.press(point, a):
            return False
        self.log(f"🎾 jogando {pick.name} ({mult:g}×, tinha {pick.qty})")
        self.ctx.turns += 1
        self.stats.balls += 1
        self.battle.bot.stock.used(pick.name)
        self.stats.used(pick.name)
        return True

    def _give_up_ball(self, a) -> None:
        """Nesta batalha não há bola que sirva: volta aos golpes e decide de novo."""
        self.ctx.no_balls = True
        self.ctx.balls_thrown = max(0, self.ctx.balls_thrown - 1)
        self.battle.choose("fight", a)

    def _open(self, a) -> list | None:
        """Abre Items e lê a mochila (rola a lista se precisar). None = a lista não abriu."""
        for _ in range(3):
            self.battle.choose("items", a)
            time.sleep(0.6)
            img = self.grab()
            ok = img is not None and "item" in read_line(crop(img, a.rect(L.PANEL_TITLE)), fit(a, 3.0)).lower()
            if ok:
                break
        else:
            return None
        seen: dict[str, object] = {}
        whole = False                 # leu a lista até o fim
        for _ in range(4):
            img = self.grab()
            if img is None:
                break
            items = read_bag(img, a)
            new = [b for b in items if b.name not in seen]
            for b in items:
                seen[b.name] = b          # posição mais recente (depois de rolar)
            if not new and seen:
                whole = True
                break
            px, py = a.point(LIST)
            self.win.scroll(px, py, -2)
            time.sleep(0.35)
        self.battle.bot.stock.saw(seen.values(), whole)
        return list(seen.values())

    def _locate(self, a, pick) -> tuple[int, int] | None:
        """A lista pode ter rolado: acha o item de novo na parte visível (sobe se precisar). None = não está à vista:
        no lugar em que ele estava pode haver outro."""
        px, py = a.point(LIST)
        for i in range(6):
            img = self.grab()
            if img is not None:
                for b in read_bag(img, a):
                    if b.name == pick.name:
                        return b.point
            self.win.scroll(px, py, 2 if i < 4 else -4)
            time.sleep(0.35)
        self.trace(f"⚠ não reencontrei {pick.name} na lista da mochila")
        return None

    def use(self, act: Action, st: BattleState) -> None:
        """Cura de HP ou de PP escolhendo o item mais econômico que resolve."""
        a = st.anchor
        bag = self._open(a)
        if bag is None:
            return
        heal = act.kind == "heal"
        if heal:
            base = self.reader.data.pokemon.get(st.own or "", {}).get("hp")
            max_hp = estimate_max_hp(st.own, st.own_level, base)
            pick = choose_hp_item(bag, st.own_hp or 0.0, max_hp)
        else:
            empty = sum(1 for m in st.moves if m.move and m.move.is_damaging and m.pp == 0)
            pick = choose_pp_item(bag, empty)
        if pick is None or pick.point is None:
            names = ", ".join(f"{b.name} x{b.qty}" for b in bag) or "nada"
            self.log(f"🎒 sem item de {'HP' if heal else 'PP'} na mochila (vi: {names})")
            if heal:
                self.ctx.no_hp_items = True
                self.battle.no_items_until["hp"] = time.time() + RECHECK_S
            else:
                self.ctx.no_pp_items = True
                self.battle.no_items_until["pp"] = time.time() + RECHECK_S
            self.battle.choose("fight", a)   # volta e decide de novo
            return
        point = self._locate(a, pick)
        if point is None:                    # não insiste nesta batalha
            self.ctx.no_hp_items, self.ctx.no_pp_items = heal or self.ctx.no_hp_items, not heal or self.ctx.no_pp_items
            self.battle.choose("fight", a)
            return
        self.log(f"🎒 usando {pick.name} (tinha {pick.qty})")
        self.win.click(*point)
        who = self._wait_for(lambda i: find_select_pokemon(i, a))
        if who is not None:
            self.win.click(*who.slots[self.ctx.active_slot])
        if not heal:
            want = st.moves[act.index].text if act.index < len(st.moves) else ""
            pt = self._wait_for(lambda i: find_move_in_popup(i, a, want)) if want else None
            if pt:
                self.win.click(*pt)
            else:
                self.save_debug(self.grab(), "ether_escolher_golpe")
                self.trace("⚠ não achei a lista de golpes do item de PP (tela salva em frames/)")
                self.ctx.no_pp_items = True          # não insiste nesta batalha
                self.leave(a)
                return
        self.ctx.turns += 1
        if heal:
            self.ctx.hp_items_used += 1
            self.stats.potions += 1
        self.stats.used(pick.name)
        self.battle.bot.stock.used(pick.name)

    def _wait_for(self, find, seconds: float = 2.5):
        """Espera uma janelinha abrir. None = não abriu."""
        t_end = time.time() + seconds
        while time.time() < t_end:
            time.sleep(0.3)
            img = self.grab()
            hit = None if img is None else find(img)
            if hit is not None:
                return hit
        return None

    def leave(self, a) -> None:
        """Fecha a janela do item, se ficou aberta, e volta aos golpes."""
        img = self.grab()
        who = None if img is None else find_select_pokemon(img, a)
        if who is not None:
            self.win.click(*who.close)
            time.sleep(0.5)
        self.battle.choose("fight", a)
        time.sleep(0.4)
