"""False Swipe: sempre aprendido, nunca esquecido, e a primeira escolha para capturar (RN-157)."""
import pytest

from hpro.brain import BattleContext, RuleBrain
from hpro.brain.moves import choose_forget, worth_forgetting
from hpro.config import Config
from hpro.gamedata import get_data
from hpro.vision.dialogs import LearnMoveDialog

from .test_brain import state
from .test_captura import catch
from .test_janelas import bot  # noqa: F401


def test_rn157_is_always_learned_and_the_status_stays():
    for cur in (["Hypnosis", "Slash", "X-Scissor", "Night Slash"], ["Sleep Powder", "Bug Buzz", "Air Slash", "Psychic"],
                ["Thunder Wave", "Spark", "Feint", "Slam"]):
        out, why = choose_forget("scyther", cur, "False Swipe")
        assert out in {c.lower().replace(" ", "-") for c in cur[1:]} and "entra sempre" in why
    assert choose_forget("scyther", ["Growl", "Slash", "X-Scissor", "Night Slash"], "False Swipe")[0] == "growl"
    assert choose_forget("scyther", ["Slash", "X-Scissor", "Night Slash", "Wing Attack"], "False Swipe")[0]
    assert choose_forget("scyther", ["Hold Back", "Slash", "X-Scissor", "Hypnosis"], "False Swipe")[0] == "hold-back"


@pytest.mark.parametrize("cur", [["False Swipe", "Hypnosis", "Cut", "Pound"],
                                 ["False Swipe", "Cut", "Pound", "Tackle"],
                                 ["Growl", "Leer", "False Swipe", "Pound"],
                                 ["False Swipe", "Growl", "Leer", "Agility"]])
def test_rn157_no_move_in_the_game_takes_its_place(cur):
    data = get_data()
    known = {data.find_move(c).name for c in cur}
    for new in data.moves:
        if new in known or data.find_move(new) is None:
            continue
        out = choose_forget("scyther", cur, new)[0]
        assert out != "false-swipe", new
        assert "Hypnosis" not in cur or out != "hypnosis" or data.status_value(new, []) > 0, new
        assert not worth_forgetting("scyther", "False Swipe", new)


def test_rn157_sleep_still_enters_next_to_it():
    assert choose_forget("scyther", ["False Swipe", "Slash", "X-Scissor", "Wing Attack"], "Hypnosis")[0] not in (
        None, "false-swipe")
    assert worth_forgetting("scyther", "Slash", "False Swipe") and worth_forgetting("scyther", "Growl", "False Swipe")
    assert not worth_forgetting("scyther", "Hypnosis", "False Swipe")


def test_rn157_an_incomplete_reading_does_not_lose_it(bot):  # noqa: F811
    d = LearnMoveDialog("scyther", "false-swipe", {"hypnosis": (1, 1), "pound": (2, 2), "slash": (3, 3)}, (9, 9))
    assert bot.dialogs._choose(d)[0] == "pound"
    d.new_move = "x-scissor"
    assert bot.dialogs._choose(d)[0] is None
    assert choose_forget("scyther", ["Slash", "???"], "False Swipe")[0] == "slash"
    assert choose_forget("scyther", [], "False Swipe")[0] is None


def test_rn157_is_not_for_winning_battles():
    brain, ctx = RuleBrain(Config()), BattleContext(team=[0.9, 0.9], mates={})
    act = brain.decide(state("pidgey", [("False Swipe", 30), ("Pound", 20)]), ctx)
    assert act.kind == "attack" and act.index == 1                      # poder 40 contra 40: nunca o que não derruba
    act = brain.decide(state("pidgey", [("False Swipe", 30), ("Pound", 0)]), BattleContext(team=[0.9]))
    assert act.kind != "attack"                                         # só ele com PP é estar sem PP


def test_rn157_comes_first_in_a_capture_and_a_mate_brings_it():
    moves = [("Thunder Wave", 10), ("Spark", 10), ("False Swipe", 30)]
    for how in ({}, {"form": "Christmas"}):
        act = catch(moves, own=("pikachu", 41), enemy=("arbok", 14), **how)
        assert act.kind == "attack" and act.index == 2
        ctx = BattleContext(team=[0.9, 0.9, 0.9], helpers={1: ["sleep-powder"], 2: ["false-swipe"]})
        act = catch([("Spark", 10)], own=("pikachu", 41), enemy=("arbok", 14), ctx=ctx, **how)
        assert act.kind == "switch" and act.index == 2
        ctx.left.add(2)                                                 # já saiu: não volta
        assert catch([("Spark", 10)], own=("pikachu", 41), enemy=("arbok", 14), ctx=ctx, **how).index == 1
        ctx = BattleContext(team=[0.9, 0.9, 0.9], helpers={2: ["false-swipe"]})
        assert catch([("Spark", 10)], own=("pikachu", 41), enemy=("gastly", 14), ctx=ctx, **how).kind != "switch"


def test_rn157_one_hp_then_sleep_then_ball_for_common_and_rare():
    """A ordem que ela pediu: False Swipe até 1 de HP, sono ou paralisia, bola."""
    sleeper, cutter = [("Hypnosis", 20), ("Bubble", 20)], [("False Swipe", 30), ("Slash", 20)]
    for how in ({}, {"form": "Christmas"}, {"shiny": True}):
        ctx, seen = BattleContext(team=[0.9, 0.9], helpers={0: ["hypnosis"], 1: ["false-swipe"]}), []
        hp, status = 1.0, ""
        for _ in range(7):
            on = ctx.active_slot
            act = catch(cutter if on else sleeper, own=("scyther" if on else "poliwag", 30), enemy=("snorlax", 40),
                        ctx=ctx, enemy_hp=hp, status=status, **how)
            seen.append((act.kind, on, act.index))
            if act.kind == "switch":
                ctx.left.add(on)                                        # o que Battle._entered faz
                ctx.may_return.discard(act.index)
                ctx.active_slot = act.index
            elif act.kind == "attack" and on:
                hp = max(0.006, hp - 0.4)
            elif act.kind == "attack":
                status = "slp"
        assert seen == [("switch", 0, 1), ("attack", 1, 0), ("attack", 1, 0), ("attack", 1, 0), ("switch", 1, 0),
                        ("attack", 0, 0), ("ball", 0, seen[-1][2])], how


def test_rn157_stops_when_the_bar_no_longer_moves():
    ctx, moves = BattleContext(), [("False Swipe", 30), ("Slash", 20)]
    kinds = [catch(moves, own=("scyther", 41), enemy=("arbok", 14), ctx=ctx, enemy_hp=h, status="slp").kind
             for h in (1.0, 0.2, 0.2, 0.2)]
    assert kinds == ["attack", "attack", "attack", "ball"]              # e nunca o Slash
    assert catch(moves, own=("scyther", 41), enemy=("arbok", 14), enemy_hp=0.03, status="slp").kind == "ball"


def test_rn157_missed_clicks_do_not_count(bot, fx, monkeypatch):  # noqa: F811
    """Dois cliques que o jogo não viu não são dois golpes que não mexeram na barra."""
    b = bot.battle
    b.start()
    b.ctx.enemy = "arbok"
    st = state("arbok", [("False Swipe", 30), ("Slash", 20)], own="scyther")
    st.enemy_level = st.own_level = 14
    bot.cfg.catch.targets = ["arbok"]
    done, works = [], [False]
    for name in ("_settle_rare", "_apply_triage", "_settle_hp", "_levels"):
        monkeypatch.setattr(b, name, lambda _st: None)
    monkeypatch.setattr(b, "_ready", lambda s: s)
    monkeypatch.setattr(b, "_see_team", lambda: None)
    monkeypatch.setattr(b, "_notice", lambda: True)
    monkeypatch.setattr(b, "_execute", lambda act, _st: done.append((act.kind, act.index)) or works[0])
    for _ in range(4):
        b._take_turn(st)
    assert done == [("attack", 0)] * 4 and b.ctx.spared == 0 and b.ctx.spare_stuck == 0
    works[0] = True
    b._take_turn(st)
    assert done[-1] == ("attack", 0) and b.ctx.spared == 1
    b.ctx.left, b.ctx.may_return = {0}, {0}
    b.ctx.active_slot = 1
    b._entered(0)
    assert not b.ctx.may_return                                         # voltou uma vez, não volta outra


def test_rn157_team_with_only_false_swipe_left_is_out_of_pp(bot):  # noqa: F811
    t = bot.team
    t.moves[0] = {"false-swipe": 20, "slash": 0}
    t._judge(0)
    assert 0 in t.drained and t.helpers() == {0: ["false-swipe"]}


def test_rn020_two_of_the_same_species_keep_their_own_levels(bot):  # noqa: F811
    b = bot.battle
    for twins, want in ((True, 12), (False, 40)):
        bot.team.attack = [("xatu", (50, 50))] * (2 if twins else 1) + [None] * 4
        for read in (40, 12):
            b.ctx = BattleContext()
            st = state("arbok", [("Peck", 10)])
            st.own, st.own_level, st.enemy_level = "xatu", read, 14
            b._levels(st)
        assert st.own_level == want
