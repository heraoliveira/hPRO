"""RN-121..124: caminhada guiada pela tela, só na zona pintada."""
import random
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

from hpro.calibration import Calibration
from hpro.control.photomap import BLOCK, WALK, PhotoMap
from hpro.control.walker import Walker
from hpro.control.zone import Zone, ZoneError, legs, straight_runs
from hpro.vision.battle import AnchorFinder

from .sim_world import FakeGame, battle_frame

FIX = Path(__file__).parent / "fixtures"
FIELD = ["##########################",
         "#........................#",
         "#........................#",
         "#......##................#",
         "#......##................#",
         "#........................#",
         "#........................#",
         "#........................#",
         "##########################"]


def rect(x0, y0, x1, y1):
    return {(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)}


def make(start=(5, 5), layout=FIELD, tps=3.5, sprites=True, **kw):
    """(jogo simulado, Walker, foto com o tile 0,0 em `start`, registro)"""
    g = FakeGame(layout, start, tps=tps, **kw)
    g.battle_img = battle_frame(FIX)
    c = Calibration(tile=70, resolution=(1920, 1080))
    c.save = lambda folder=None: None
    if sprites:
        c.set_sprites(g.sprite_crops())
    logs = []
    w = Walker(g, c, trace=logs.append, quick_battle=AnchorFinder().quick, clock=g.clock.now, sleep=g.clock.sleep)
    w.budget_s = 6.0
    a = PhotoMap("teste")
    img = g.capture()
    a.begin(img, w.find_player(img, near=False), 70)
    return g, w, a, logs


def zone(w, a, cells, block=()):
    a.cells = {**{c: WALK for c in cells}, **{c: BLOCK for c in block}}
    w.set_map(a)


def hunt(g, w, steps):
    out = []
    for _ in range(steps):
        r = w.step()
        assert not r.trouble, (r, w.cell, g.here)
        assert g.key is None                         # entre uma chamada e outra a tecla está solta
        if r.battle:
            g.end_battle()
        out.append(r)
    return out


def at(start, cells):
    return {(x + start[0], y + start[1]) for x, y in cells}


# ---------------------------------------------------------------- caminhada
@pytest.mark.parametrize(("tps", "stall"), [(3.8, 0.6), (3.8, 1.5), (8.0, 0.8)])
def test_rn173_never_steps_past_the_border_even_when_the_pc_chokes(tps, stall):
    """29/12, Route 25: a olhada demorou no fim da linha, ela passou um tile e caiu de um degrau sem volta."""
    g, w, a, _ = make((4, 5), tps=tps)
    g.clock.capture_cost = 0.07
    rnd = random.Random(5)
    g.jitter = lambda: rnd.uniform(0, 0.05) + (rnd.uniform(0.15, stall) if rnd.random() < 0.05 else 0)
    cells = rect(0, 0, 12, 2) - rect(5, 0, 6, 0)
    zone(w, a, cells)
    hunt(g, w, 14)
    assert set(g.visited) <= at((4, 5), cells)
    assert len(set(g.visited)) >= 0.6 * len(cells)


def test_rn173_the_key_is_released_by_the_clock_while_the_screen_is_still_being_read():
    from hpro.control.keytimer import KeyTimer
    up = []
    t = KeyTimer(lambda k: up.append((k, time.time())))
    due = time.time() + 0.05
    t.at(due, "left")
    time.sleep(0.15)                                 # a captura que não volta
    assert [k for k, _ in up] == ["left"] and 0 <= up[0][1] - due < 0.05
    t.at(time.time() + 0.03, "left")
    t.cancel()                                       # já foi solta por quem anda: não solta a próxima
    time.sleep(0.08)
    assert len(up) == 1


def test_rn173_released_during_a_slow_look_she_stops_to_check():
    g, w, a, _ = make((4, 5))
    zone(w, a, rect(0, 0, 12, 0))
    assert not w.look()
    looks = iter([0, 0, 0, 5.0])
    g.jitter = lambda: next(looks, 0)
    assert w._leg("right", 9) == "blind" and w.held is None and g.key is None
    g.jitter = None
    assert w._settle() and w.cell[0] <= 9


def test_rn173_reaches_full_speed_at_once():
    """29/12: enquanto não media a velocidade, andava aos soquinhos: 2 tiles por segundo no lugar de 4."""
    def pace(speed):
        g, w, a, _ = make((5, 5), tps=3.8)
        w.calib.walk_speed = speed
        w = Walker(g, w.calib, trace=lambda _t: None, clock=g.clock.now, sleep=g.clock.sleep)
        w.budget_s = 6.0
        g.clock.capture_cost = 0.09
        zone(w, a, rect(0, 0, 5, 2))
        g.visited, t0 = [g.here], g.clock.now()
        for _ in range(3):
            assert not w.step().trouble
        assert set(g.visited) <= at((5, 5), rect(0, 0, 5, 2)) and w._timed
        w.flush()
        assert abs(w.calib.walk_speed - 3.8) < 0.8
        return len(g.visited) / (g.clock.now() - t0)
    first, known = pace(0.0), pace(3.8)
    assert first > 3.7 and known > 3.7


def test_rn174_finds_the_way_around_a_ledge():
    """Do lado de baixo de um degrau comprido, subir não dá em nenhum tile dele: a volta é pela ponta."""
    field = ["#" * 24] + ["#" + "." * 22 + "#"] * 7 + ["#" * 24]
    ledge = {((x, 5), "up") for x in range(1, 21)}
    g, w, a, _ = make((8, 6), layout=field, ledges=ledge)
    zone(w, a, {(x, y) for x in range(-5, 8) for y in (-4, -3)})
    for _ in range(12):
        r = w.step()
        assert not r.trouble
        if w.cell in w.zone.walk:
            break
    assert w.cell in w.zone.walk and g.clock.now() < 1000 + 75
    assert not w.lessons.walls                       # o degrau não vira parede guardada da zona


def test_rn174_gives_up_and_calls_when_there_is_no_way_back():
    field = ["#" * 24] + ["#" + "." * 22 + "#"] * 7 + ["#" * 24]
    g, w, a, _ = make((8, 6), layout=field, ledges={((x, 5), "up") for x in range(1, 23)})
    zone(w, a, {(x, y) for x in range(-5, 8) for y in (-4, -3)})
    for _ in range(60):
        if (r := w.step()).trouble == "no_path":
            break
        w.reset()
    assert [w.step().trouble for _ in range(3)] == ["no_path"] * 3       # a quarta seguida pausa e chama
    assert r.trouble == "no_path" and g.clock.now() < 1000 + 300


@pytest.mark.parametrize("tps", [3.5, 7.0])
@pytest.mark.parametrize("edge", [False, True])
def test_rn121_never_leaves_the_zone_even_on_a_busy_pc(tps, edge):
    """O caso de 25/12: pedir 1 tile e andar 2. Capturas lentas e irregulares não podem mais fazer isso."""
    g, w, a, logs = make((3, 5), tps=tps, edge=edge)
    rnd = random.Random(1)
    g.jitter = lambda: rnd.uniform(0, 0.07 if tps < 5 else 0.03)
    cells = rect(0, 0, 8, 2)
    zone(w, a, cells)
    hunt(g, w, 6)
    assert set(g.visited) <= at((3, 5), cells)
    assert len(set(g.visited)) >= 0.7 * len(cells)
    # pode soltar um pouco antes; nunca depois
    assert len([x for x in logs if "queria parar" in x]) <= 2


@pytest.mark.parametrize(("tps", "cost", "extra"), [(5, 0.12, 0.3), (9, 0.08, 0.15)])
def test_rn126_very_slow_pc_shortens_the_steps_instead_of_leaving(tps, cost, extra):
    """26/12: com 2 a 4 olhadas por segundo ela passava do fim do trecho e saía da zona."""
    g, w, a, logs = make((8, 5), tps=tps)
    g.clock.capture_cost = cost
    rnd = random.Random(4)
    g.jitter = lambda: rnd.uniform(0, extra)
    cells = rect(0, 0, 8, 2)
    zone(w, a, cells)
    hunt(g, w, 8)
    assert set(g.visited) <= at((8, 5), cells)
    assert len(set(g.visited)) >= 0.7 * len(cells)


def test_rn126_far_away_position_needs_a_second_look():
    from hpro.control.photomap import Fix
    g, w, a, _ = make((5, 5))
    w.photo = a
    here = w.observe(g.capture())
    track, locate = a.track, a.locate
    a.track = lambda *_a, **_k: None
    a.locate = lambda *_a: Fix(w.fix.x + 900, w.fix.y, 0.7)
    assert w.observe(g.capture()) is None              # um engano isolado não vale
    fixed = w.fix
    w.fix, a.locate = None, locate                     # largou a posição: o próximo lugar ainda tem que se confirmar
    assert w.observe(g.capture()) is None
    assert w.observe(g.capture()) == pytest.approx(here, abs=0.05)
    w.fix, a.track = fixed, track
    assert w.observe(g.capture()) == pytest.approx(here, abs=0.05)


def test_rn102_battle_over_the_map_stops_the_keys_at_once():
    """26/12: a batalha abria com o mapa visível atrás e o bot seguia apertando tecla por 5 a 7 s."""
    layout = [r.replace(".", "G") if i in (5, 6, 7) else r for i, r in enumerate(FIELD)]
    g, w, a, _ = make((3, 5), layout, battle_every=5)
    zone(w, a, rect(0, 0, 8, 2))
    battle = [False]
    w.quick_battle = lambda img: battle[0] or g.in_battle
    g.battle_img = None                                # a tela continua sendo o mapa
    t0 = g.clock.now()
    r = w.step()
    assert r.battle and g.key is None and g.clock.now() - t0 < 5


def test_rn121_turns_without_stopping():
    g, w, a, _ = make((3, 5))
    zone(w, a, rect(0, 0, 8, 2))
    r = hunt(g, w, 5)
    # 30 s a 3,5 tiles/s dariam 105 tiles sem nenhuma pausa
    assert sum(s.moved for s in r) >= 85


def test_rn121_single_tile_moves_are_exact():
    g, w, a, _ = make((5, 5))
    zone(w, a, rect(0, 0, 1, 0))
    hunt(g, w, 3)
    assert set(g.visited) == {(5, 5), (6, 5)}


def test_rn121_battles_keep_her_inside():
    layout = [r.replace(".", "G") if i in (5, 6, 7) else r for i, r in enumerate(FIELD)]
    g, w, a, _ = make((3, 5), layout, battle_every=6)
    cells = rect(0, 0, 8, 2)
    zone(w, a, cells)
    r = hunt(g, w, 25)
    assert sum(s.battle for s in r) >= 10 and set(g.visited) <= at((3, 5), cells)


def test_rn121_obstacle_in_the_green_is_avoided():
    g, w, a, _ = make((5, 3))
    zone(w, a, rect(0, -1, 6, 0))                     # a parede (7..8, 3) ficou pintada de verde
    hunt(g, w, 6)
    assert {(5, 3), (10, 3), (9, 2)} <= set(g.visited)
    assert g.keys.count("right") + g.keys.count("left") < 60          # não fica batendo nela


def test_rn121_stop_releases_the_key_at_once():
    g, w, a, _ = make((3, 5))
    zone(w, a, rect(0, 0, 12, 0))
    asked = []

    def stop():
        if g.visited[-1] == (7, 5):
            asked.append(1)
        return bool(asked)
    w.should_stop = stop
    w.step()
    assert g.key is None and g.here[0] <= 8            # no máximo termina o passo em que estava


def test_rn121_long_route_returns_on_time():
    """O chat é lido entre uma chamada e outra: um caminho comprido não pode segurar isso."""
    g, w, a, _ = make((3, 5))
    zone(w, a, rect(0, 0, 12, 0))
    w.budget_s = 1.0
    w.zone.next_legs = lambda here, wall: [("right", 2), ("up", 2), ("right", 2), ("down", 2), ("right", 4)]
    t0 = g.clock.now()
    assert not w.step().trouble
    assert g.clock.now() - t0 < 3 and g.key is None


# ---------------------------------------------------------------- luz
def _lamps():
    glow = np.zeros((1080, 1920), np.uint8)
    for x, y in ((500, 300), (1300, 700)):
        cv2.circle(glow, (x, y), 260, 230, -1)
    return cv2.cvtColor(cv2.blur(cv2.blur(glow, (201, 201)), (121, 121)), cv2.COLOR_GRAY2BGR)


LAMPS = _lamps()


def night(img):
    """Escuro, azulado e com dois lampiões acesos."""
    dark = cv2.add(cv2.convertScaleAbs(img, alpha=0.4), (25, 0, 0, 0))
    return cv2.add(dark, cv2.multiply(img, LAMPS, scale=1 / 255))


def test_rn111_photo_taken_at_night_works_by_day_and_back():
    g, w, a, _ = make((3, 5))
    g.light = night
    img = g.capture()
    a = PhotoMap("noite")
    a.begin(img, w.find_player(img, near=False), 70)
    zone(w, a, rect(0, 0, 8, 2))
    hunt(g, w, 1)
    g.light = lambda i: i                              # amanheceu
    hunt(g, w, 2)
    g.light = night
    hunt(g, w, 1)
    assert set(g.visited) <= at((3, 5), rect(0, 0, 8, 2))


def test_rn111_finds_her_even_when_the_landmarks_fail():
    """Na CI do Windows, à noite, os pontos marcantes só traziam um lugar errado: vale o palpite conferido."""
    g, w, a, _ = make((5, 5))
    zone(w, a, rect(0, 0, 6, 2))
    hunt(g, w, 1)
    a._votes = lambda d: [(a.origin[0] - 2000.0, 0.0)]
    hunt(g, w, 2)
    track, a.track = a.track, lambda *_a, **_k: None   # nem o rastreio: ela anda às cegas até soltar e conferir
    for _ in range(3):
        w.step()
        assert w.cell == (g.here[0] - 5, g.here[1] - 5)
    a.track = track
    w.reset()                                          # batalha: solta a posição
    hunt(g, w, 1)
    assert set(g.visited) <= at((5, 5), rect(0, 0, 6, 2))


def test_rn112_photo_grows_while_hunting():
    g, w, a, _ = make((3, 5))
    before = cv2.countNonZero(a.known)
    zone(w, a, rect(0, 0, 12, 1))
    hunt(g, w, 4)
    assert w.grown and cv2.countNonZero(a.known) > before * 1.06


def test_rn114_unknown_screen_releases_and_reports():
    g, w, a, _ = make()
    zone(w, a, rect(0, 0, 3, 0))
    g.world = np.random.default_rng(3).integers(0, 255, g.world.shape, np.uint8)
    r = w.step()
    assert r.trouble == "lost" and g.key is None and g.visited == [(5, 5)]
    a.resolution = (1280, 720)
    assert w.step().trouble == "size"


def test_rn113_learning_the_character_never_steps_out_of_the_green():
    g, w, a, _ = make((12, 6))
    zone(w, a, rect(0, 0, 5, 0))                       # faixa de 1 tile: em cima e embaixo não é verde
    w.calib.set_sprites([])
    assert w.step().trouble == "no_player" and not g.keys
    learned = []
    w.learn_player = lambda: learned.append(1) or w.calib.set_sprites(g.sprite_crops()) or True
    zone(w, a, rect(-1, -1, 5, 1))
    assert not w.step().trouble and learned == [1]


# ---------------------------------------------------------------- plano
def blank(cells, block=()):
    a = PhotoMap("p", tile=10, origin=(500.0, 500.0), seen=np.full((1000, 1000), 255, np.uint8))
    a.cells = {**{c: WALK for c in cells}, **{c: BLOCK for c in block}}
    return a


def walk_plan(z, here, n):
    """Segue o plano por n pedidos, sem jogo. Devolve (tiles pisados, trechos)."""
    seen, all_legs = [here], []
    for _ in range(n):
        for k, m in z.next_legs(here, lambda c, k: False):
            if all_legs and all_legs[-1][0] == k:             # a mesma tecla continua apertada
                all_legs[-1] = k, all_legs[-1][1] + m
            else:
                all_legs.append((k, m))
            dx, dy = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}[k]
            for _i in range(m):
                here = (here[0] + dx, here[1] + dy)
                seen.append(here)
    return seen, all_legs


def test_rn122_long_straight_runs_and_few_short_moves():
    z = Zone(blank(rect(0, 0, 9, 3)))
    seen, ls = walk_plan(z, (0, 0), 40)
    assert rect(1, 0, 8, 3) <= set(seen) <= rect(0, 0, 9, 3)      # dá meia-volta um tile antes da borda
    assert sum(m for _, m in ls) / len(ls) >= 3.5      # em média, por tecla


def test_rn175_the_route_varies_without_costing_steps():
    """Um quadrado não é varrido sempre do mesmo jeito, e variar não encurta os trechos nem repete mais tiles."""
    drawn = set()
    for seed in range(8):
        z = Zone(blank(rect(0, 0, 9, 9)))
        z.rnd.seed(seed)
        seen, ls = walk_plan(z, (4, 4), 30)
        drawn.add(tuple(ls))
        assert set(seen) <= rect(0, 0, 9, 9)
        assert sum(m for _, m in ls) / len(ls) >= 3.3
    assert len(drawn) == 8


def test_rn122_irregular_zone_like_the_real_one():
    """A Rota 2 de 25/12: colunas com buracos. Nada de ficar andando de um em um."""
    rows = ["oooooooooo#oooo", "o#......oo#oo#o", "ooo.....ooooooo", "ooo.....oo#oooo", "oooo...ooooooo.",
            "o#oo...ooooo...", "oo#oo.oooooo...", "o#ooooooo##....", "ooooooo#ooo....", "o#o#o#oooo.....",
            "oooooo#oo......", "..oooooo.......", ".oo#ooo........", ".##ooo........."]
    cells = {(x, y) for y, r in enumerate(rows) for x, c in enumerate(r) if c == "o"}
    red = {(x, y) for y, r in enumerate(rows) for x, c in enumerate(r) if c == "#"}
    ones = []
    for seed in range(8):                          # o percurso é sorteado: um só, às vezes, passa um pouco do limite
        z = Zone(blank(cells, red))
        z.rnd.seed(seed)
        seen, ls = walk_plan(z, (11, 7 - 1), 80)
        assert not set(seen) & red and set(seen) <= cells
        assert len(set(seen)) >= 0.75 * len(cells)
        assert sum(m for _, m in ls) / len(ls) >= 2.8
        ones.append(sum(m == 1 for _, m in ls) / len(ls))
    assert sum(ones) / len(ones) <= 0.35


def test_rn123_red_is_avoided_but_never_traps_her():
    ring = rect(-1, -1, 1, 1) - {(0, 0)}
    z = Zone(blank(rect(3, 0, 8, 0), ring))
    assert z.next_legs((0, 0), lambda c, k: False)     # cercada de vermelho: sai por cima dele
    z = Zone(blank(rect(0, 0, 8, 0) - {(4, 0)}, {(4, 0)}))
    seen, _ = walk_plan(z, (0, 0), 12)
    assert set(seen) == rect(0, 0, 3, 0) and z.parts == 2      # o vermelho separa: fica na parte em que está


def test_rn126_green_is_a_fence():
    """O caso de 26/12: uma passagem dada como fechada fazia o caminho sair do verde (e podia trocar de mapa)."""
    z = Zone(blank(rect(0, 0, 5, 0)))
    z.goal = (5, 0)
    shut = lambda c, k: c == (2, 0) and k == "right"   # noqa: E731
    assert z._route((0, 0), {(5, 0)}, shut) is None    # por fora daria: não vai
    for _ in range(6):
        path = z.next_legs((0, 0), shut)
        assert path and path[0][0] == "right" and path[0][1] <= 2
    # deixada fora do verde: a volta mais curta, e só até entrar
    assert Zone(blank(rect(0, 0, 5, 0))).next_legs((2, 3), lambda c, k: False) == [("up", 3)]
    assert z._reach((0, 0), lambda c, k: False, 0)[0].keys() <= {(c, k) for c in rect(0, 0, 5, 0)
                                                                 for k in ("", "left", "right", "up", "down")}


def test_rn113_zone_needs_two_tiles_in_a_row():
    for cells in (set(), {(0, 0)}, {(0, 0), (2, 0)}):
        with pytest.raises(ZoneError, match="pinte de verde"):
            Zone(blank(cells))
    assert straight_runs({(0, 0), (1, 0)}) == [((0, 0), (1, 0))]
    assert legs(["up", "up", "left"]) == [("up", 2), ("left", 1)]


def test_rn111_scenery_does_not_pass_for_her_behind_a_tree(monkeypatch):
    """27/12: metade dos tropeços na Route 2 saía de dentro da árvore, onde um desenho lembrava o rosto dela."""
    g, w, a, _ = make()
    zone(w, a, rect(1, 1, 10, 5))
    img, home = g.capture(), (960, 525)
    w.pos, w.speed, w.t_shot, w._t_fix = home, 4.0, 10.0, 9.9
    seen = {}

    def see(at, score):
        seen["near"] = at, score
        monkeypatch.setattr("hpro.control.walker.find_sprite",
                            lambda *_a, near=None, **_k: seen["near"] if near else (None, 0.3))
        return w.find_player(img, near=True)
    w.held = "right"
    assert see((960 - 70, 525), 0.6) == home                  # a câmera leva o cenário para trás
    assert see((960, 525 + 80), 0.6) == home                  # de lado ela não foi
    assert see((960 + 130, 525), 0.6) == home                 # nem tão longe em 0,1 s
    assert see((960 + 40, 525), 0.6) == (1000, 525)           # na borda do mapa é ela que anda pela tela
    assert see((960 - 70, 525), 0.9) == (890, 525)            # inconfundível: é ela
    w.held = None
    assert see((960 + 70, 525), 0.6) == home and see((965, 520), 0.6) == (965, 520)


def test_rn167_hidden_by_a_name_near_the_edge_she_is_not_at_the_centre():
    """29/12, ponte da Route 24: o nome “Camper Ethan” a cobria no topo do mapa, e o hPRO a supunha 6 tiles abaixo."""
    big = ["#" * 40] + ["#" + "." * 38 + "#"] * 28 + ["#" * 40]
    g, w, a, _ = make((20, 3), layout=big, edge=True, tps=4)               # perto do topo: a câmera já parou
    w.photo = a
    first = w.observe(w._shot())
    assert first is not None and w.sure
    g.key_down("down")
    w._press("down")
    hidden, seen = [True], []

    def cover(img):
        if hidden[0]:
            _, _, px, py = g._camera()
            img[int(py) - 60:int(py) + 50, int(px) - 60:int(px) + 60] = (30, 60, 90)
        return img
    g.light = cover
    for _ in range(12):
        at = w.observe(w._shot())
        if at is not None:
            seen.append((round(at[1] - first[1], 1), g.y - 3, w.sure))
        g.clock.sleep(0.05)
    assert seen and not any(s for *_, s in seen)
    assert all(abs(a - b) <= 2.5 for a, b, _ in seen), seen
    hidden[0] = False
    at = w.observe(w._shot())
    assert w.sure and abs(at[1] - first[1] - (g.y - 3)) < 0.5
