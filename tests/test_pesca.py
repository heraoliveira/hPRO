"""RN-182: caça pescando."""
import random
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from hpro.config import Config
from hpro.control.photomap import WALK, PhotoMap
from hpro.control.zone import FishZone, Zone, ZoneError, zone_for
from hpro.play.fishing import CAST, GIVE_UP, Fishing
from hpro.vision.balloon import _drawing, fishing, likeness

from .sim_world import T
from .test_ui import needs_display, open_app
from .test_walker import make

LAND = ["#" * 12, *["#" + "." * 10 + "#"] * 6, "#" * 12]          # a borda (#) faz o papel da água
START = (1, 3)


def pond(monkeypatch, aims, passage=(), start=START, bite_every=0, rod=True, shows=5.0):
    """(jogo, Fishing, bot de mentira). O jogo mostra o balão por `shows` segundos quando a vara é usada."""
    g, w, a, logs = make(start=start, layout=LAND)
    a.mode = "fish"
    a.cells = {**{c: WALK for c in aims}, **{c: WALK for c in passage}}
    a.aims = dict(aims)
    w.set_map(a)
    g.until_t, g.facing, g.casts, g.early = 0.0, "", [], 0
    down, capture = g.key_down, g.capture

    def key_down(k):
        if k in ("left", "right", "up", "down"):
            g.facing = k
            down(k)
        elif k == "1":
            assert not g.in_battle, "a tecla 1 na batalha é o Fight"
            if g.clock.now() < g.until_t:
                g.early += 1
            elif rod and g.facing == {(1, 3): "left", (1, 4): "left", (5, 1): "up"}.get(g.here):
                g.until_t = g.clock.now() + shows
                g.casts.append((g.here, g.facing))

    def picture():
        img = capture()
        if g.until_t and not g.in_battle:
            if g.clock.now() < g.until_t:
                d = cv2.cvtColor(_drawing(T), cv2.COLOR_GRAY2BGR)
                _, _, px, py = g._camera()
                y, x = int(py - 1.02 * T - d.shape[0] / 2), int(px - d.shape[1] / 2)
                img[y:y + d.shape[0], x:x + d.shape[1]] = d
            elif bite_every and len(g.casts) % bite_every == 0:
                g.in_battle, g.until_t = True, 0.0
        return img
    monkeypatch.setattr(g, "key_down", key_down)
    monkeypatch.setattr(g, "capture", picture)
    asked = []
    bot = SimpleNamespace(walker=w, win=g, cfg=Config(), log=logs.append, trace=logs.append, grab=g.capture,
                          stats=SimpleNamespace(state=""), should_stop=lambda: False, inject=lambda why: False,
                          attention_pause=lambda why, *_a, **_k: asked.append(why))
    return g, Fishing(bot), bot, asked


def test_rn182_the_balloon_is_seen_by_day_and_by_night(fx):
    yes, no = fx("pescando_balao"), fx("pescando_sem_balao")
    spot, tile = (728 - 560, 397 - 200), 70 * 1456 / 1920
    for light in (np.ones(3), np.full(3, 0.4), np.array([0.8, 0.5, 0.4])):
        assert fishing((yes * light).astype(np.uint8), spot, tile)
        assert not fishing((no * light).astype(np.uint8), spot, tile)
    assert likeness(yes, spot, tile) - likeness(no, spot, tile) > 0.4
    assert not fishing(yes, (5, 5), tile)                              # encostada no canto da tela


def test_rn182_faces_the_water_and_waits_for_the_balloon_to_go(monkeypatch):
    g, f, _, asked = pond(monkeypatch, {(0, 0): "left"})
    f._left = 99
    t0 = g.clock.now()
    assert all(f.step().state == CAST for _ in range(6))
    assert g.casts == [(START, "left")] * 6 and g.early == 0 and g.here == START and not asked
    assert g.keys.count("left") == 1                                   # virou uma vez só
    assert (g.clock.now() - t0) / 6 < 9                                # 5 s de balão e pouco mais


def test_rn182_battle_opens_and_the_rod_is_not_used_in_it(monkeypatch):
    g, f, bot, _ = pond(monkeypatch, {(0, 0): "left"}, bite_every=2)
    f._left = 99
    fought = 0
    for _ in range(12):
        if f.step().battle:
            fought += 1
            g.end_battle()
            bot.walker.reset()
    assert fought >= 3 and len(g.casts) >= 6
    assert g.keys.count("left") >= fought                              # depois da batalha confere para onde olha


def test_rn182_screen_going_dark_is_the_battle_opening(monkeypatch):
    g, f, _, _ = pond(monkeypatch, {(0, 0): "left"})
    f.step()
    t = g.clock.now()
    g.light = lambda img: img if g.clock.now() < g.until_t else (img * 0.6).astype(np.uint8)
    f.step()
    assert g.clock.now() - t > 5 + 2.5


def test_rn182_changes_between_joined_spots(monkeypatch):
    random.seed(3)
    g, f, _, _ = pond(monkeypatch, {(0, 0): "left", (0, 1): "left"})
    seen = set()
    for _ in range(6):
        f._left = 1
        for _ in range(3):
            f.step()
        seen.add(g.casts[-1][0])
    assert seen == {(1, 3), (1, 4)} and set(g.visited) == seen         # nunca saiu dos dois


def test_rn182_crosses_the_passage_to_a_spot_with_another_side(monkeypatch):
    way = [(x, 0) for x in range(5)] + [(4, -1)]
    g, f, _, _ = pond(monkeypatch, {(0, 0): "left", (4, -2): "up"}, way)
    f._left = 1
    for _ in range(8):
        f.step()
    assert (START, "left") in g.casts and ((5, 1), "up") in g.casts


def test_rn182_starting_away_from_the_spot_walks_to_it(monkeypatch):
    g, f, _, _ = pond(monkeypatch, {(-3, 0): "left"}, start=(4, 3))
    for _ in range(4):
        f.step()
    assert g.here == START and g.casts


def test_rn182_no_rod_asks_for_help_instead_of_insisting(monkeypatch):
    g, f, _, asked = pond(monkeypatch, {(0, 0): "left"}, rod=False)
    for _ in range(GIVE_UP):
        assert not asked
        f.step()
    assert len(asked) == 1 and "atalho 1" in asked[0] and not g.casts


def test_rn182_wrong_side_is_noticed(monkeypatch):
    g, f, _, asked = pond(monkeypatch, {(0, 0): "right"})
    for _ in range(3 * GIVE_UP):
        f.step()
    assert asked and max(x for x, _ in g.visited) <= START[0] + 1       # um tile, e volta


def test_rn182_zone_needs_a_spot_and_keeps_it_on_disk(tmp_path):
    a = PhotoMap("Vermilion", folder=tmp_path, mode="fish")
    a.cells = {(0, 0): WALK, (0, 1): WALK}
    with pytest.raises(ZoneError, match="ponto de pesca"):
        zone_for(a)
    shown = {(0, 0): "left", (0, 1): "walk", (3, 3): "block"}
    a.paint(shown)
    assert a.cells[(0, 0)] == WALK and a.aims == {(0, 0): "left"} and a.painted() == shown
    a.begin(np.random.default_rng(0).integers(0, 255, (1080, 1920, 3), np.uint8), (960, 525), 70)
    a.save()
    b = PhotoMap.load("Vermilion", tmp_path)
    assert b.painted() == shown and isinstance(zone_for(b), FishZone)
    b.mode = "walk"
    assert type(zone_for(b)) is Zone


@needs_display
def test_rn182_editor_marks_the_side_of_the_water(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    from hpro import gui
    from hpro.ui.area_editor import FishEditor, render
    monkeypatch.setattr(gui, "CFG_PATH", tmp_path / "c.yaml")
    m = PhotoMap("Lago (pescando)", mode="fish")
    m.begin(np.random.default_rng(0).integers(0, 255, (1080, 1920, 3), np.uint8), (960, 525), 70)
    m.save()
    app = open_app(gui)
    try:
        app.cfg.switch_mode("fish")
        app.maps.use(m.slug)
        app.update()
        assert "ponto de pesca" in app.maps.why_not()
        app.maps.edit()
        ed = next(w for w in app.winfo_children() if isinstance(w, FishEditor))
        ed.paint([(0, 0)], "left")
        ed.paint([(0, 1)], "up")
        assert ed.kind((0, 0)) == "pesca para a esquerda" and ed.kind((5, 5)) == "sem pintura"
        pics = [render(ed.map, {(0, 0): k}, (900, 500), 0.7, (300, 300)) for k in ("walk", "left", "up")]
        assert np.abs(pics[0].astype(int) - pics[1]).max() > 100 and np.abs(pics[1].astype(int) - pics[2]).max() > 100
        ed.save_and_use()
        assert PhotoMap.load(m.slug).aims == {(0, 0): "left", (0, 1): "up"} and not app.maps.why_not()
    finally:
        app.destroy()
