"""Status da equipe curado com item da mochila depois da batalha (RN-142)."""
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from hpro.config import Config
from hpro.items import BagItem, choose_status_item, match_item
from hpro.play import cure
from hpro.vision.bag import Backpack, SelectPokemon, find_backpack_button, read_backpack
from hpro.vision.battle import BattleReader, crop
from hpro.vision.hud import FIRST, STEP, hud_scale, party_status
from hpro.vision.layout import ENEMY_STATUS

from .test_bot_flow import make_bot


def test_rn142_status_is_read_from_the_team_panel(fx):
    assert party_status(fx("mochila_no_mapa")) == {5: "par"}
    assert party_status(fx("overworld_route22_edge")) == {2: "par", 4: "par"}       # o 1º desmaiou envenenado: fora
    assert party_status(fx("overworld_2")) == {} == party_status(np.zeros((819, 1456, 3), np.uint8))


@pytest.mark.parametrize("bgr,status", [((40, 100, 240), "brn"), ((230, 210, 90), "frz"), ((255, 110, 210), "psn"),
                                        ((190, 60, 160), "psn"), ((80, 220, 90), "outro")])
def test_rn142_each_colour_is_a_status(fx, bgr, status):
    img, s = fx("mochila_no_mapa"), hud_scale(fx("mochila_no_mapa"))
    y = FIRST + STEP * 2
    cv2.rectangle(img, (int(43 * s), int((y - 22) * s)), (int(59 * s), int((y - 14) * s)), bgr, -1)
    assert party_status(img)[2] == status


def test_rn142_sleeping_badge(fx):
    img = fx("mochila_no_mapa")
    s, asleep = hud_scale(img), fx("battle_pidgey_dormindo_hud_grande")
    badge = crop(asleep, BattleReader().finder.find(asleep).rect(ENEMY_STATUS))
    x1, y1, x2, y2 = (int(v * s) for v in (43, FIRST + STEP * 2 - 22, 59, FIRST + STEP * 2 - 14))
    img[y1:y2, x1:x2] = cv2.resize(badge, (x2 - x1, y2 - y1))
    assert party_status(img)[2] == "slp"


@pytest.mark.parametrize("width", [1456, 1920])
def test_rn142_backpack_on_the_map(fx, width):
    img = fx("mochila_no_mapa")
    k = width / img.shape[1]
    img = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
    s = hud_scale(img)
    pack = read_backpack(img, s)
    have = {b.name: b.qty for b in pack.items}
    assert have["antidote"] == 1 and have["cheri berry"] == 3 and have["pecha berry"] == 5 and have["aspear berry"] == 2
    cheri = next(b for b in pack.items if b.name == "cheri berry")
    for got, want in ((cheri.point, (612, 254)), (pack.close, (949, 165)), (pack.medicine, (949, 260)),
                      (find_backpack_button(img, s), (24, 597))):
        assert abs(got[0] - want[0] * k) < 6 * k and abs(got[1] - want[1] * k) < 6 * k


def test_rn142_no_backpack_open(fx):
    img = fx("battle_select_pokemon")
    assert read_backpack(img, hud_scale(img)) is None


def bag(*names):
    return [BagItem(n, 1, (i + 1, i + 1)) for i, n in enumerate(names)]


def test_rn142_the_specific_item_comes_first():
    full = bag("full restore", "full heal", "lum berry", "potion", "antidote", "cheri berry", "pecha berry")
    assert choose_status_item(full, "psn").name == "pecha berry"
    assert choose_status_item(full, "par").name == "cheri berry"
    assert choose_status_item(full, "brn").name == "lum berry" == choose_status_item(full, "outro").name
    assert choose_status_item(bag("potion", "antidote"), "slp") is None
    assert match_item("ParalyzeHeal") == "paralyze heal" and match_item("Awakening") == "awakening"


class Game:
    """A mochila e a equipe de mentira: cada clique tem o efeito que teria no jogo."""

    def __init__(self, sick, items, works=True):
        self.sick, self.items, self.works = dict(sick), list(items), works
        self.open, self.picked, self.opened, self.used = False, None, 0, []

    def click(self, x, y=None):
        if (x, y) == (900, 0):
            self.open, self.opened = True, self.opened + 1
        elif (x, y) == (901, 0):
            self.open = False
        elif y == 500:
            if self.works:
                self.sick.pop(x, None)
                self.used.append((x, self.picked))
            self.picked = None
        elif (x, y) == (903, 0):
            self.picked = None
        elif self.open and 0 < x <= len(self.items):
            self.picked = self.items[x - 1]

    def pack(self):
        return Backpack(bag(*self.items), (901, 0), (902, 0), (300, 300)) if self.open else None

    def window(self):
        return SelectPokemon([(i, 500) for i in range(6)], (903, 0)) if self.picked else None


@pytest.fixture
def play(tmp_path, monkeypatch):
    made = []

    def make(sick, items, works=True, on=True):
        bot, logs, _ = make_bot(tmp_path, enabled=False)
        made.append(bot)
        game, now = Game(sick, items, works), [1000.0]
        monkeypatch.setattr(cure, "time", SimpleNamespace(time=lambda: now[0],
                                                          sleep=lambda s: now.__setitem__(0, now[0] + s)))
        monkeypatch.setattr(cure, "hud_scale", lambda _i: 1.0)
        monkeypatch.setattr(cure, "party_status", lambda _i: dict(game.sick))
        monkeypatch.setattr(cure, "find_backpack_button", lambda *_a: (900, 0))
        monkeypatch.setattr(cure, "read_backpack", lambda *_a: game.pack())
        monkeypatch.setattr(cure, "find_select_pokemon", lambda *_a, **_k: game.window())
        monkeypatch.setattr(bot, "grab", lambda *_a, **_k: np.zeros((8, 8, 3), np.uint8))
        monkeypatch.setattr(bot.win, "click", game.click)
        monkeypatch.setattr(bot.win, "scroll", lambda *_a: None, raising=False)
        bot.cfg.battle.cure_status = on
        return bot, game, logs, now
    yield make
    for b in made:
        b.vision.stop()


def after_battle(bot):
    bot.battle.ended_at += 1
    return bot.cure.look(np.zeros((8, 8, 3), np.uint8))


def test_rn142_off_by_default(play):
    assert Config().battle.cure_status is False
    bot, game, _, _ = play({5: "par"}, ["cheri berry"], on=False)
    assert not after_battle(bot) and not game.opened


def test_rn142_cures_everyone_after_the_battle_and_closes_the_backpack(play):
    bot, game, logs, _ = play({1: "psn", 5: "par"}, ["antidote", "cheri berry"])
    assert not bot.cure.look(np.zeros((8, 8, 3), np.uint8))              # nenhuma batalha ainda
    assert after_battle(bot)
    assert game.used == [(1, "antidote"), (5, "cheri berry")] and not game.sick and not game.open
    assert any("curado com Cheri Berry" in x for x in logs)


def test_rn142_looks_once_per_battle_and_opens_nothing_when_all_are_well(play):
    bot, game, _, _ = play({}, ["antidote"])
    assert not after_battle(bot) and not game.opened
    game.sick = {0: "psn"}
    assert not bot.cure.look(np.zeros((8, 8, 3), np.uint8)) and not game.opened      # só depois da próxima


def test_rn142_without_the_item_the_backpack_stays_closed_for_a_while(play):
    bot, game, _, now = play({0: "slp"}, ["antidote"])
    assert after_battle(bot) and game.opened == 1 and not game.open and not game.used
    assert not after_battle(bot) and game.opened == 1
    game.sick = {0: "slp", 2: "psn"}                                       # para este há item
    assert after_battle(bot) and game.used == [(2, "antidote")]
    game.items.append("awakening")
    bot.cure.forget()                                                      # voltou das compras
    assert after_battle(bot) and game.used[-1] == (0, "awakening")
    game.sick, game.items = {0: "slp"}, []
    after_battle(bot)
    now[0] += cure.NONE_S + 1
    n = game.opened
    assert after_battle(bot) and game.opened == n + 1


def test_rn142_item_without_effect_is_not_insisted_on(play):
    bot, game, logs, _ = play({3: "brn"}, ["burn heal"], works=False)
    assert after_battle(bot) and not game.open and any("não fez efeito" in x for x in logs)
    assert not after_battle(bot)


def test_rn142_item_further_down_the_list_is_found_by_scrolling(play, monkeypatch):
    bot, game, _, _ = play({4: "slp"}, ["antidote", "potion", "ether", "awakening"])
    every, rolled = list(game.items), []
    game.items = every[:3]

    def scroll(*_a):
        rolled.append(1)
        game.items = every[1:]
    monkeypatch.setattr(bot.win, "scroll", scroll, raising=False)
    assert after_battle(bot) and game.used == [(4, "awakening")] and rolled == [1]
    game.sick, rolled[:] = {4: "frz"}, []
    assert after_battle(bot) and len(rolled) == 1 and len(game.used) == 1              # chegou ao fim: não insiste


def test_rn142_stopping_in_the_middle_uses_nothing_else(play, monkeypatch):
    bot, game, _, _ = play({1: "psn", 5: "par"}, ["antidote", "cheri berry"])
    monkeypatch.setattr(bot, "should_stop", lambda: bool(game.used))
    assert after_battle(bot) and game.used == [(1, "antidote")] and not game.open


def test_rn142_backpack_that_does_not_open_is_left_alone(play, monkeypatch):
    bot, game, logs, _ = play({1: "psn"}, ["antidote"])
    monkeypatch.setattr(cure, "find_backpack_button", lambda *_a: None)
    assert after_battle(bot) and not game.used and any("não consegui abrir a mochila" in x for x in logs)
    game.sick = {2: "par"}
    assert not after_battle(bot)
