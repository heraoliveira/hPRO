"""Usar itens na batalha: a mochila e as janelinhas, com um jogo de mentira (RN-014, RN-026, RN-027)."""
import pytest

from hpro.brain import Action
from hpro.config import Config
from hpro.items import BagItem
from hpro.vision.bag import SelectPokemon
from hpro.vision.battle import BattleState
from hpro.vision.layout import Anchor

A = Anchor(400, 200, 1.0)


@pytest.fixture
def bag(tmp_path, monkeypatch):
    from hpro.bot import Bot
    bot = Bot(Config(), log=lambda _m: None, frames_dir=tmp_path)
    b = bot.battle.bag
    b.lines, b.clicks, b.chosen, b.items = [], [], [], []
    bot.log = b.lines.append
    monkeypatch.setattr("hpro.play.bag.time.sleep", lambda _s: None)
    monkeypatch.setattr(bot, "grab", lambda: "tela")
    monkeypatch.setattr(bot, "save_debug", lambda *_a: None)
    monkeypatch.setattr(b, "_open", lambda _a: list(b.items))
    monkeypatch.setattr("hpro.play.bag.read_bag", lambda _i, _a: b.shown if hasattr(b, "shown") else b.items)
    monkeypatch.setattr("hpro.play.bag.find_select_pokemon",
                        lambda _i, _a: SelectPokemon([(700 + i, 1) for i in range(6)], (9, 9)))
    monkeypatch.setattr(bot.battle, "choose", lambda what, *_a: b.chosen.append(what) or True)
    monkeypatch.setattr(bot.battle, "press", lambda pt, _a: b.clicks.append(pt) or True)
    monkeypatch.setattr(b.win, "click", lambda *pt, **_k: b.clicks.append(pt))
    monkeypatch.setattr(b.win, "scroll", lambda *_a: None)
    yield b
    bot.vision.stop()


def state(**kw):
    return BattleState(True, anchor=A, enemy="pidgey", own="pikachu", own_level=20, own_hp=0.2, **kw)


def test_rn026_throws_the_chosen_ball_and_counts_it(bag):
    bag.items = [BagItem("Great Ball", 2, (1, 1)), BagItem("Pokéball", 7, (2, 2))]
    assert bag.throw_ball(Action("ball"), state()) and bag.clicks == [(2, 2)]            # a pior primeiro
    assert bag.stats.balls == 1 and bag.stats.items == {"Pokéball": 1} and bag.ctx.turns == 1


def test_rn026_no_allowed_ball_goes_back_and_decides_again(bag):
    bag.cfg.catch.balls = ["Ultra Ball"]
    bag.items, bag.ctx.balls_thrown = [BagItem("Pokéball", 7, (2, 2))], 1
    assert bag.throw_ball(Action("ball"), state())
    assert bag.ctx.no_balls and bag.ctx.balls_thrown == 0 and bag.chosen == ["fight"] and not bag.clicks


def test_rn027_never_clicks_where_the_item_used_to_be(bag):
    """A lista rolou e o item não foi reencontrado: naquele lugar pode haver outra bola."""
    bag.items, bag.shown = [BagItem("Pokéball", 7, (2, 2))], [BagItem("Master Ball", 1, (2, 2))]
    assert bag.throw_ball(Action("ball"), state()) and not bag.clicks and bag.ctx.no_balls and not bag.stats.balls
    bag.items = [BagItem("potion", 3, (2, 2))]
    bag.use(Action("heal"), state())
    assert not bag.clicks and bag.ctx.no_hp_items and not bag.ctx.no_pp_items and not bag.stats.potions


def test_rn014_heals_the_one_that_is_fighting(bag):
    bag.items, bag.ctx.active_slot = [BagItem("potion", 3, (5, 5))], 2
    bag.use(Action("heal"), state())
    assert bag.clicks == [(5, 5), (702, 1)] and bag.stats.potions == 1 and bag.ctx.hp_items_used == 1


def test_rn014_empty_bag_is_remembered(bag):
    bag.use(Action("restore_pp"), state())
    assert bag.ctx.no_pp_items and bag.battle.no_items("pp") and not bag.battle.no_items("hp")
