"""Os níveis: algarismo por algarismo, conferidos duas vezes (RN-162)."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from hpro.brain import BattleContext, RuleBrain
from hpro.config import Config
from hpro.vision import digits
from hpro.vision.battle import BattleReader

from .test_brain import state
from .test_janelas import bot  # noqa: F401

FIX = Path(__file__).parent / "fixtures"
CROPS = np.load(FIX / "niveis.npz")               # recortes de telas dela, de vários dias e dois tamanhos de HUD


def crops():
    for key in CROPS.files:
        name, scale = key.split("@")
        where, level = name.split("_")
        yield where, int(level), float(scale), CROPS[key]


def read(img, scale, where):
    return digits.read_level(img, scale, digits.PANEL_FIRST if where == "painel" else None)


def test_rn162_reads_every_level_seen_in_the_real_game():
    seen = [(where, level, read(img, scale, where)) for where, level, scale, img in crops()]
    assert len(seen) > 50 and [s for s in seen if s[1] != s[2]] == []
    assert {d for _, level, _ in seen for d in str(level)} == set("0123456789")
    assert (4, 4) not in [(s[1], s[2]) for s in seen] and ("painel", 42, 42) in seen       # o “42” que saía “4”


@pytest.mark.parametrize("factor", [0.5, 0.62, 0.75, 0.9, 1.3, 1.9])
def test_rn162_another_size_is_read_right_or_not_at_all(factor):
    how = cv2.INTER_AREA if factor < 1 else cv2.INTER_CUBIC
    got = [(level, read(cv2.resize(img, None, fx=factor, fy=factor, interpolation=how), scale * factor, where))
           for where, level, scale, img in crops()]
    assert [g for g in got if g[1] not in (g[0], None)] == []
    if factor > 1:
        assert all(g[1] for g in got)


def number(n: int, back: int, one: bool) -> np.ndarray:
    """Um rótulo desenhado com as letras do jogo, para os números que ainda não apareceram."""
    (lv, _), shapes = digits._shapes()
    canvas = np.full((110, 260), back / 255, np.float32)
    canvas[20:76, 20:88] = lv
    x = 20 + digits.AFTER_LV
    for i, d in enumerate(str(n)):
        cell, weight = shapes[int(d)]
        if i and one and str(n)[i - 1] == d == "1":
            x -= digits.PITCH - digits.ONES
        spot = canvas[20:76, x:x + digits.CELL_W]
        spot[:] = spot * (1 - np.minimum(weight, 1)) + cell * np.minimum(weight, 1)
        x += digits.PITCH
    grey = (40 + canvas * 190).clip(0, 255).astype(np.uint8)
    return cv2.cvtColor(grey, cv2.COLOR_GRAY2BGR)


@pytest.mark.parametrize("back", [0, 60, 110])
def test_rn162_every_level_from_1_to_100(back):
    assert [(n, digits.read_level(number(n, back, True), digits.UNIT)) for n in range(1, 101)] == [
        (n, n) for n in range(1, 101)]


def test_rn162_half_covered_digit_is_not_an_empty_place():
    """Uma mancha em cima do “2” de “42”: sem resposta. Nunca “4”."""
    img = number(42, 60, True)
    x = 20 + digits.AFTER_LV + digits.PITCH
    for grey in (0, 90, 160, 255):
        for dx, dy in ((4, 10), (14, 4), (4, 34), (12, 22)):
            bad = img.copy()
            bad[20 + dy:20 + dy + 18, x + dx:x + dx + 16] = grey
            assert digits.read_level(bad, digits.UNIT) in (None, 42), (grey, dx, dy)
    assert digits.read_level(img[:, :x + 6], digits.UNIT) in (None, 42)       # recorte que acaba no meio do número
    assert digits.read_level(np.zeros((0, 0, 3), np.uint8), 2.0) is None
    assert digits.read_level(np.full((40, 90, 3), 255, np.uint8), 2.0) is None


def test_rn162_battle_and_team_panel_agree(fx):
    for name in ("battle_furret_idle", "battle_pidgey_dormindo_hud_grande", "battle_rattata_lv3_idle"):
        img = fx(name)
        st, team = BattleReader().read(img, want_moves=False), digits.party_levels(img)
        assert st.own_level is None or st.own_level in team, (name, st.own_level, team)


def test_rn162_my_level_needs_the_panel_and_the_wild_one_a_majority(bot, monkeypatch):  # noqa: F811
    b = bot.battle
    monkeypatch.setattr("hpro.play.battle.time.sleep", lambda _s: None)
    monkeypatch.setattr(b.bot, "grab", lambda: np.zeros((4, 4, 3), np.uint8))
    monkeypatch.setattr("hpro.play.battle.party_levels", lambda _img: [42, 46, 4, 44, None, None])
    reads = []

    def again(want_moves):
        st = state("ekans", [("Air Slash", 20)])
        st.enemy_level, st.own_level = reads.pop(0)
        return st
    monkeypatch.setattr(b, "_reread", again)
    for reads[:], want in (([(15, 42)] * 4, (15, 42)), ([(1, 4), (15, 4), (15, 42), (15, 42)], (15, 42)),
                           ([(15, 4)] * 4, (15, None)), ([(None, None)] * 4, (None, None))):
        b.ctx = BattleContext()
        st = again(True)
        b._levels(st)
        assert (st.enemy_level, st.own_level) == want
    b.ctx = BattleContext()


def test_rn162_one_bad_reading_in_the_middle_does_not_turn_a_capture_into_an_attack(bot):  # noqa: F811
    cfg = Config()
    cfg.catch.catch_uncaught = True
    brain, b = RuleBrain(cfg), bot.battle
    b.ctx = ctx = BattleContext(team=[0.9])
    moves = [("Sleep Powder", 10), ("Air Slash", 20)]

    def turn(enemy="ekans", encounter="wild", caught=False, status=""):
        st = state(enemy, moves, status=status)
        st.encounter, st.caught = encounter, caught
        b._remember(st)
        return brain.decide(st, ctx)
    assert turn().index == 0
    for bad in ({"enemy": None}, {"encounter": "unknown"}, {"encounter": "other"}, {"caught": True}, {"caught": None},
                {"enemy": None, "encounter": "unknown", "caught": True}, {"enemy": "arbok"}):
        for status in ("", "slp"):
            act = turn(status=status, **bad)
            assert act.kind == "ball" or act.index == 0 and "status" in act.reason or act.kind == "run", (bad, act)
    assert ctx.enemy == "ekans" and ctx.wild


def test_rn162_unreadable_name_follows_the_mark_of_the_game():
    cfg = Config()
    cfg.catch.catch_uncaught = True
    brain = RuleBrain(cfg)
    assert brain.wants_catch(None, False) and not brain.wants_catch(None, True) and not brain.wants_catch(None, None)
    cfg.catch.catch_uncaught = False
    assert not brain.wants_catch(None, False)


def test_rn162_name_known_by_message_stays_and_a_trainer_may_switch(bot):  # noqa: F811
    b = bot.battle
    b.ctx = BattleContext(enemy="furret")                    # “A wild Furret appeared!”, com o título ilegível
    st = state(None, [])
    b._remember(st)
    assert st.enemy == b.ctx.enemy == "furret"
    b.ctx = BattleContext()
    for enemy in ("pidgey", "pidgey", "geodude", None):
        st = state(enemy, [])
        st.encounter = "other"
        b._remember(st)
    assert b.ctx.enemy == "geodude"
