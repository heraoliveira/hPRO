"""RN-184: golpes de locomoção ficam com o mais forte da equipe que os tem."""
import numpy as np
import pytest

from hpro.brain.moves import choose_forget, worth_forgetting
from hpro.vision.dialogs import LearnMoveDialog

from .test_janelas import bot  # noqa: F401

CUR = ["headbutt", "bite", "play-rough", "ice-fang"]


def test_rn184_a_locked_move_is_never_the_one_that_leaves():
    free = choose_forget("granbull", CUR, "crunch", (93, 51))[0]
    assert free == "bite" or free == "headbutt"
    weak = ["headbutt", "crunch", "play-rough", "close-combat"]
    assert choose_forget("granbull", weak, "earthquake", (93, 51))[0] == "headbutt"
    out, why = choose_forget("granbull", weak, "earthquake", (93, 51), {"headbutt"})
    assert out != "headbutt" and (out or "headbutt fica (locomoção)" in why)
    assert not worth_forgetting("granbull", "headbutt", "earthquake", None, {"headbutt"})
    # nem para o False Swipe, nem quando os quatro são de locomoção
    ways = ["cut", "surf", "strength", "dig"]
    assert choose_forget("linoone", ["cut", "growl", "tackle", "surf"], "false-swipe", None, {"cut", "surf"})[0] in (
        "growl", "tackle")
    assert choose_forget("linoone", ways, "false-swipe", None, set(ways))[0] is None
    # um golpe quase igual, com mais PP, também não tira o de locomoção
    sea = ["surf", "psychic", "ice-beam", "thunderbolt"]
    assert choose_forget("starmie", sea, "scald", None, {"surf"})[0] != "surf"


@pytest.mark.parametrize("levels, stays", [
    ([53, 51], True),              # é o mais forte
    ([51, 53], False),             # o outro é mais forte
    ([53, 53], True),              # mesmo nível: ele está mais acima
    ([None, 53], True), ([51, None], True)])
def test_rn184_with_two_that_know_it_the_strongest_keeps_it(bot, monkeypatch, levels, stays):  # noqa: F811
    t = bot.team
    monkeypatch.setattr("hpro.play.team.party_levels", lambda _i: [*levels, 60, None, None, None])
    t.attack[:3] = [("granbull", (90, 50)), ("butterfree", (40, 80)), ("xatu", (60, 80))]
    t.moves[:3] = [dict.fromkeys(CUR, 10), {"headbutt": 15}, {"psychic": 10}]
    img = np.zeros((4, 4, 3), np.uint8)
    assert t.locked("granbull", CUR, img) == ({"headbutt"} if stays else set())
    if None not in levels:                                                       # um dos dois sempre fica com ele
        assert t.locked("butterfree", ["headbutt"], img) == (set() if stays else {"headbutt"})
    t.moves[1] = {"tackle": 10}                                                  # só ele tem
    assert t.locked("granbull", CUR, img) == {"headbutt"}
    assert t.locked("pidgey", ["cut", "gust"], img) == {"cut"}                   # não sei quem é: fica
    assert t.locked("granbull", ["bite"], img) == set()


def test_rn184_two_of_the_same_species(bot, monkeypatch):  # noqa: F811
    t = bot.team
    monkeypatch.setattr("hpro.play.team.party_levels", lambda _i: [20, 30, None, None, None, None])
    t.attack[:2] = [("raichu", (50, 60)), ("raichu", (70, 80))]
    t.moves[:2] = [{"cut": 30, "spark": 20, "growl": 40}, {"cut": 30, "thunderbolt": 15}]
    img = np.zeros((4, 4, 3), np.uint8)
    assert t.locked("raichu", ["cut", "spark", "growl"], img) == set()
    assert t.locked("raichu", ["cut", "thunderbolt"], img) == {"cut"}


def test_rn184_the_window_of_the_game_follows_it(bot, monkeypatch):  # noqa: F811
    """30/12: o Granbull trocou o Headbutt, o único da equipe, por Crunch."""
    monkeypatch.setattr("hpro.play.team.party_levels", lambda _i: [56, None, None, None, None, None])
    monkeypatch.setattr(bot, "grab", lambda: np.zeros((4, 4, 3), np.uint8))
    bot.team.attack[0], known = ("granbull", (93, 51)), ["headbutt", "play-rough", "close-combat", "ice-fang"]
    bot.team.moves[0] = dict.fromkeys(known, 10)
    spots = {m: (i, i) for i, m in enumerate(known, 1)}
    bot.show(LearnMoveDialog("granbull", "crunch", spots, (9, 9)))
    assert bot.clicks and bot.clicks != [(1, 1)]
    bot.show(LearnMoveDialog("granbull", "crunch", {}, None, True, "headbutt", (7, 7), (8, 8)))
    assert bot.clicks == [(8, 8)]
