"""Quem está sem PP ou com HP baixo dá lugar a outro, para a caça não parar (RN-015)."""
import time

import pytest

from hpro.brain import Action, BattleContext, RuleBrain
from hpro.config import Config
from hpro.vision.battle import BattleState
from hpro.vision.layout import Anchor

from .test_bot_flow import make_bot
from .test_brain import state

TEAM = [0.4, 0.9, None, 0.95, 0.2, 0.0]
EMPTY = [("Thunder Shock", 0), ("Growl", 40)]
FULL = [("Thunder Shock", 30), ("Growl", 40)]


def ctx(**kw):
    return BattleContext(**{"team": list(TEAM), "no_hp_items": True, "no_pp_items": True, **kw})


def decide(moves=FULL, c=None, cfg=None, **kw):
    return RuleBrain(cfg or Config()).decide(state("rattata", moves, **kw), c or ctx())


def test_rn015_no_pp_switches_to_the_healthiest():
    act = decide(EMPTY)
    assert act.kind == "switch" and act.index == 3 and act.no_pp
    assert decide(EMPTY, ctx(drained={3})).index == 1                      # o 4º também está sem PP
    assert decide(EMPTY, ctx(drained={3}, left={1})).index == 4            # sem PP, serve quem ainda está de pé
    last = decide(EMPTY, ctx(drained={3, 4}, left={1}))
    assert last.kind == "run" and not last.no_pp                           # o 2º já saiu, mas serve na próxima batalha
    last = decide(EMPTY, ctx(drained={1, 3, 4}))
    assert last.kind == "run" and last.no_pp                               # ninguém mesmo


def test_rn015_low_hp_switches_only_without_a_potion():
    assert decide(own_hp=0.2).index == 3 and decide(own_hp=0.2).kind == "switch"
    assert decide(own_hp=0.2, c=ctx(no_hp_items=False)).kind == "heal"
    assert decide(own_hp=0.5).kind == "attack"
    assert decide(own_hp=0.2, enemy_hp=0.05).kind == "attack"              # está quase: termina
    assert decide(own_hp=0.2, c=ctx(team=[0.2, 0.3, 0.25])).kind == "attack"      # ninguém bem melhor


def test_rn015_can_be_turned_off():
    cfg = Config()
    cfg.battle.switch_weak = False
    assert decide(own_hp=0.2, cfg=cfg).kind == "attack" and decide(EMPTY, cfg=cfg).kind == "run"


def test_rn015_newcomer_without_a_useful_move_gives_way():
    useless = [("Harden", 30), ("Growl", 40)]
    assert decide(useless, ctx(left={0}, active_slot=3)).index == 1
    assert decide(useless).kind == "run"                                   # sem troca antes: como sempre foi


@pytest.fixture
def bot(tmp_path, monkeypatch):
    b, logs, _ = make_bot(tmp_path, enabled=False)
    b.logs, b.clicked = logs, []
    monkeypatch.setattr("hpro.play.battle.time.sleep", lambda _s: None)
    monkeypatch.setattr(b.battle, "press", lambda pt, _a: b.clicked.append(pt) or True)
    b.battle.start()
    yield b
    b.vision.stop()


def slots(*bright):
    return lambda *_a: [{"slot": i, "occupied": True, "bright": i in bright} for i in range(6)]


def test_rn015_switch_opens_the_team_and_forgets_the_previous_one(bot, monkeypatch):
    b, st = bot.battle, BattleState(True, anchor=Anchor(0, 0, 1.0))
    monkeypatch.setattr("hpro.play.battle.party_slots", slots(1, 3))
    b.ctx.own, b.ctx.used_moves = "pikachu", {0: 3}
    assert b._execute(Action("switch", index=3, reason="sem PP: entra o 4º", no_pp=True), st)
    assert bot.clicked == [b.reader.click_point(st.anchor, "pokemon"), b.reader.click_point(st.anchor, "party", 3)]
    assert b.ctx.active_slot == 3 and b.ctx.own is None and not b.ctx.used_moves and b.ctx.left == {0}
    assert b.bot.team.drained == {0} and not bot.paused
    b.start()
    assert b.ctx.drained == {0} and not b.ctx.left      # a batalha seguinte lembra


def test_rn015_pokemon_that_cannot_enter_is_not_tried_again(bot, monkeypatch):
    b, st = bot.battle, BattleState(True, anchor=Anchor(0, 0, 1.0))
    monkeypatch.setattr("hpro.play.battle.party_slots", slots(1))
    assert not b._execute(Action("switch", index=3), st)
    assert 3 in b.ctx.left and b.ctx.active_slot == 0 and len(bot.clicked) == 2


def test_rn015_active_is_the_first_one_standing(bot, monkeypatch):
    monkeypatch.setattr("hpro.play.battle.party_hp", lambda _i: [0.0, None, 0.7, 0.9])
    bot.battle._see_team()
    assert bot.battle.ctx.active_slot == 2


def test_rn015_fainted_is_replaced_by_the_best_with_pp(bot, monkeypatch):
    b = bot.battle
    monkeypatch.setattr("hpro.play.battle.party_hp", lambda _i: [0.0, 0.5, 0.9, 1.0])
    monkeypatch.setattr("hpro.play.battle.party_slots", slots(1, 2, 3))
    b.bot.team.drained.add(3)
    b.replace(bot.win.img, BattleState(True, anchor=Anchor(0, 0, 1.0)))
    assert b.ctx.active_slot == 2


def test_rn015_attacking_again_means_the_pp_is_back(bot):
    b = bot.battle
    b.bot.team.drained.update({0, 2})
    b._execute(Action("attack", index=0), BattleState(True, anchor=Anchor(0, 0, 1.0)))
    assert not b.bot.team.drained


def test_rn015_bag_without_cure_is_not_opened_every_battle(bot, monkeypatch):
    b = bot.battle
    monkeypatch.setattr(b.bag, "_open", lambda _a: [])
    b.bag.use(Action("heal"), BattleState(True, anchor=Anchor(0, 0, 1.0)))
    b.start()
    assert b.ctx.no_hp_items and not b.ctx.no_pp_items
    b.no_items_until["hp"] = time.time() - 1
    b.start()
    assert not b.ctx.no_hp_items


def test_rn015_only_pauses_when_nobody_is_left(bot, monkeypatch):
    team = [0.05, 0.8]
    monkeypatch.setattr("hpro.bot.party_hp", lambda _i: list(team))
    bot.battle.ctx.no_hp_items = True
    assert not bot._team_down(bot.win.img) and not bot.paused
    bot.team.drained.add(1)
    assert bot._team_down(bot.win.img) and bot.paused


# ---------------------------------------------------------------- quem entra
def _hurt_ponyta(own_hp=0.28, **kw):
    """27/12, 11:59: Ponyta com 28% contra um Sandshrew. Entrou o Natu, e o Rollout o derrubou."""
    from hpro.brain import Mate
    mates = {0: Mate("ponyta", ["ember", "flame-charge"], (45, 40)), 1: Mate("poliwag", ["bubble-beam", "hypnosis"]),
             2: Mate("butterfree", ["confusion", "sleep-powder"]), 3: Mate("natu", ["stored-power", "peck"]),
             4: Mate("granbull", ["headbutt", "bite"]), 5: Mate("raichu", ["spark", "feint"])}
    ctx = BattleContext(team=[own_hp, 0.94, 0.32, 0.73, 0.42, 0.25], mates=mates,
                        helpers={1: ["hypnosis"], 2: ["sleep-powder"]}, no_hp_items=True, **kw)
    st = state("sandshrew", [("Ember", 9), ("Flame Charge", 9)], own="ponyta", own_hp=own_hp)
    return st, ctx


def test_rn015_who_fits_the_enemy_goes_in_and_not_just_the_healthiest():
    st, ctx = _hurt_ponyta()
    act = RuleBrain(Config()).decide(st, ctx)
    assert act.kind == "switch" and act.index == 1                       # Poliwag: água contra terra
    st, ctx = _hurt_ponyta()
    ctx.team[1] = 0.0
    assert RuleBrain(Config()).decide(st, ctx).index == 3                # sem ele, terra não acerta o Natu...
    st, ctx = _hurt_ponyta(enemy_hits={"rock"})
    ctx.team[1], ctx.team[4] = 0.0, 0.5
    assert RuleBrain(Config()).decide(st, ctx).index == 4                # ... mas, visto o Rollout, a Granbull


def test_rn015_leaves_before_the_hit_that_would_knock_it_out():
    b = RuleBrain(Config())
    st, ctx = _hurt_ponyta(own_hp=0.9)
    assert b.decide(st, ctx).kind == "attack"
    st.own_hp = 0.5
    assert b.decide(st, ctx).kind == "switch"                            # perdeu 40%: o próximo pode ser o último
    st, ctx = _hurt_ponyta(own_hp=0.9)
    b.decide(st, ctx)
    st.own_hp = 0.75
    assert b.decide(st, ctx).kind == "attack"


def test_rn015_enemy_attacks_are_remembered(bot):
    bot.battle.start()
    bot.battle._on_message("The opposing Sandshrew attacks Natu with Rollout.")
    bot.battle._on_message("The opposing Sandshrew attacks Natu with Sand Attack.")
    bot.battle._on_message("Natu attacks Sandshrew with Peck.")
    assert bot.battle.ctx.enemy_hits == {"rock"}


def test_rn015_a_little_above_the_limit_on_the_map_is_already_weak(bot):
    """O mapa mostrava 32% e a batalha 28%: ficava na frente e gastava um turno para sair, em toda batalha."""
    bot.battle.no_items_until["hp"] = time.time() + 60
    assert bot.team.leader([0.32, 0.9, 0.5, None, None, None]) == 1
    assert bot.team.leader([0.40, 0.9, 0.5, None, None, None]) is None
