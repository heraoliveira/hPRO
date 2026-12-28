"""PP: ler certo, não confundir “não serve contra este” com “acabou”, e esperar a cura (RN-011, RN-151, RN-152)."""
import cv2
import numpy as np
import pytest

from hpro.brain import BattleContext, Mate, RuleBrain
from hpro.config import Config
from hpro.control.photomap import WALK
from hpro.vision import hud
from hpro.vision.battle import BattleReader

from .conftest import FIX
from .test_bot_flow import make_bot, sim_bot
from .test_brain import state

RAICHU = [("Thunder Wave", 20), ("Feint", 0), ("Spark", 13), ("Electro Ball", 0)]
HPS = [0.58, 0.0, 0.0, 0.0, 0.03, 0.67]                     # 27/12, 22:40
GRANBULL = Mate("granbull", ["thunder-fang"], (93, 51))


def test_rn011_useless_against_this_one_is_not_out_of_pp():
    """Raichu com Spark 13, Granbull com Thunder Fang 15, um Sandslash na frente: a caça parou “sem PP”."""
    b = RuleBrain(Config())
    c = BattleContext(team=list(HPS), no_pp_items=True, mates={5: GRANBULL})
    act = b.decide(state("sandslash", RAICHU, own="raichu"), c)
    assert act.kind == "run" and not act.no_pp and "serve contra sandslash" in act.reason
    act = b.decide(state("clefairy", RAICHU, own="raichu"), c)
    assert (act.kind, act.index) == ("attack", 2)


def test_rn011_changes_only_to_someone_who_can_hit():
    b = RuleBrain(Config())
    c = BattleContext(team=[0.6, 0.9, 0.5, None, None, None], no_pp_items=True,
                      mates={1: GRANBULL, 2: Mate("poliwhirl", ["bubble-beam"], (60, 60))})
    act = b.decide(state("sandslash", RAICHU, own="raichu"), c)
    assert (act.kind, act.index, act.no_pp) == ("switch", 2, False)          # o Raichu não ficou esgotado


def test_rn011_only_the_whole_team_without_pp_stops_the_hunt():
    b = RuleBrain(Config())
    none = [(n, 0) for n, _ in RAICHU[1:]]
    act = b.decide(state("clefairy", none, own="raichu"), BattleContext(team=list(HPS), no_pp_items=True, drained={5}))
    assert act.kind == "run" and act.no_pp
    act = b.decide(state("clefairy", none, own="raichu"), BattleContext(team=list(HPS), no_pp_items=True))
    assert (act.kind, act.index, act.no_pp) == ("switch", 5, True)


def test_rn015_who_cannot_hurt_the_locals_leaves_the_front(tmp_path):
    bot, _, _ = make_bot(tmp_path, enabled=False)
    t = bot.team
    t.moves[0], t.attack[0] = {"spark": 13, "feint": 0}, ("raichu", (70, 70))
    t.moves[1], t.attack[1] = {"bubble-beam": 9}, ("poliwhirl", (60, 60))
    hps = [0.9, 0.7, None, None, None, None]
    assert t.leader(hps) is None                             # ainda não se sabe quem vive aqui
    bot.stats.seen = {"sandslash": 5, "geodude": 4, "clefairy": 2}
    assert t.leader(hps) == 1
    bot.stats.seen = {"clefairy": 9, "geodude": 2}
    assert t.leader(hps) is None
    bot.vision.stop()


KNOWN = {"battle_mankey_uncaught.png": {"thunder-wave": 19, "growl": 40, "thunder-shock": 25, "tail-whip": 30},
         "battle_snubbull_caught.jpg": {"thunder-wave": 14, "growl": 40, "thunder-shock": 27, "electro-ball": 1}}


@pytest.mark.ocr
@pytest.mark.parametrize("name", KNOWN)
@pytest.mark.parametrize("zoom", [0.8, 1.0, 1.25, 1.6])
def test_rn151_pp_is_right_at_any_hud_size(name, zoom):
    img = cv2.imread(str(FIX / name))
    img = cv2.resize(img, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_AREA if zoom < 1 else cv2.INTER_CUBIC)
    hud._known.clear()
    hud.hud_scale(img)
    r = BattleReader()
    r.known = {n: pp + 1 for n, pp in KNOWN[name].items()}               # o que se sabia no turno anterior
    assert {m.move.name: m.pp for m in r.read(img).moves} == KNOWN[name]
    hud._known.clear()


def test_rn151_doubtful_numbers_are_checked_against_what_was_known(monkeypatch):
    from hpro.gamedata import get_data
    from hpro.vision.layout import Anchor
    r, move, says = BattleReader(), get_data().find_move("Ice Fang"), []
    monkeypatch.setattr("hpro.vision.battle.read_line", lambda *_a, **_k: says.pop(0))
    spot, a = np.zeros((9, 9, 3), np.uint8), Anchor(0, 0, 1.0)
    for known, texts, pp in (({"ice-fang": 1}, ["11/15"] * 3, 1), ({"ice-fang": 12}, ["11/15"], 11),
                             ({"ice-fang": 0}, ["15/15"] * 3, 15), ({}, ["7/15"], 7), ({"ice-fang": 4}, ["?"] * 3, 4)):
        says[:], r.known = texts, known
        assert r._read_pp(spot, a, move)[0] == pp, (known, texts)


def test_rn152_waits_for_the_cure_without_insisting(tmp_path, monkeypatch):
    bot, logs, g = sim_bot(tmp_path)
    bot.alarm = lambda: None
    hps, now = [list(HPS)], [1000.0]
    monkeypatch.setattr("hpro.bot.party_hp", lambda _i: hps[0])
    monkeypatch.setattr("hpro.bot.time.time", lambda: now[0])
    bot.cfg.safety.attention_resume_min = 1

    def look(times):
        for _ in range(times):
            now[0] += 5
            bot._while_paused()
    bot.rest("ninguém da equipe tem PP para atacar")
    n = len(logs)
    look(200)
    assert bot.paused and len(logs) == n                     # 16 minutos: nem voltou, nem repetiu o aviso
    hps[0] = [1.0] * 6                                       # curada, ainda no Pokécenter
    g.light = lambda img: np.zeros_like(img)
    look(5)
    assert bot.paused
    g.light = lambda img: img                                # de volta à zona
    assert bot.walker.photo.cells[(0, 0)] == WALK
    look(3)
    assert not bot.paused and bot.alert == "" and any("equipe curada" in m for m in logs)
    bot.vision.stop()
