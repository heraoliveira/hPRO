"""Trajetos gravados até o Pokécenter e o Pokémart (RN-135)."""

import cv2
import numpy as np
import pytest

from hpro.control import trip as tr
from hpro.control.photomap import PhotoMap
from hpro.control.trip_recorder import TripRecorder
from hpro.play.team import Team

from .sim_world import DIRS, FakeGame, TwoPlaces
from .test_bot_flow import sim_bot

ROUTE = ["######################",
         "#....................#",
         "#..GGGGGGGGGG........#",
         "#..GGGGGGGGGG........#",
         "#...........######...#",
         "#...........#....#...#",
         "#................#...#",
         "######################"]
INSIDE = ["##########",
          "#........#",
          "#........#",
          "#........#",
          "#........#",
          "##########"]
DOOR_IN, DOOR_OUT = (0, (15, 5)), (1, (5, 4))       # entra pelo tile 15,5 da rota e sai pelo 5,4 de dentro
OUT = ["down"] * 3 + ["right"] * 7 + ["up"]         # da grama até a porta


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    bot, logs, g = sim_bot(tmp_path, layout=ROUTE, start=(8, 3),
                           green=[(x, y) for x in range(-5, 5) for y in (-1, 0)])
    room = FakeGame(INSIDE, (5, 3), tps=6, clock=g.clock, seed=11)
    room.sprite = g.sprite
    w = TwoPlaces(g, room, {DOOR_IN: (1, (5, 3)), DOOR_OUT: (0, (15, 6))})
    bot.win = bot.walker.win = w
    monkeypatch.setattr("time.time", g.clock.now)
    monkeypatch.setattr("time.sleep", g.clock.sleep)
    bot.logs, bot.hp = logs, [0.1, None, None, None, None, None]
    monkeypatch.setattr("hpro.play.trips.party_hp", lambda _img: list(bot.hp))
    monkeypatch.setattr("hpro.control.trip_recorder.party_hp", lambda _img: [1.0])
    monkeypatch.setattr("hpro.play.team.party_hp", lambda _img: list(bot.hp))
    monkeypatch.setattr(Team, "look", lambda self, img: False)
    monkeypatch.setattr("hpro.control.trip_recorder.hud_scale", lambda _img: 1.3)
    bot.cfg.battle.use_hp_items = bot.cfg.battle.use_pp_items = False
    bot.zone = PhotoMap.load(bot.cfg.zone)
    yield bot, w
    bot.vision.stop()


class Watch:
    """No lugar das teclas do Windows."""
    def __init__(self):
        self.got = []

    def start(self):
        pass

    stop = start

    def take(self):
        got, self.got = self.got, []
        return got


def walk(w, rec, keys):
    """Ela anda, um tile por vez, com o gravador olhando."""
    for key in keys:
        n, t_end = (w.at, w.now.here), w.clock.now() + 3
        rec.watch.got.append((w.clock.now(), key, (0, 0)))
        w.key_down(key)
        while (w.at, w.now.here) == n and w.clock.now() < t_end:
            w.clock.sleep(0.03)
            w.now._update()
            w._through()
        w.key_up(key)
        for _ in range(3):
            rec.tick()


def record(bot, w, kind="pokecenter", clicks=(), only_there=False):
    watch = Watch()
    rec = TripRecorder(bot.walker, bot.zone, kind, log=bot.logs.append, watch=watch)
    bot.walker.reset()
    assert rec._begin(), bot.logs
    rec.begun = True
    walk(w, rec, OUT)
    for _ in range(25):                                  # a tela preta e o lugar novo aparecendo
        rec.tick()
        w.clock.sleep(0.1)
    assert w.at == 1 and len(rec.trip.places) == 2, bot.logs
    walk(w, rec, ["up", "up"])
    watch.got.append((w.clock.now(), "up", (0, 0)))
    for _ in range(2):
        watch.got.append((w.clock.now(), "space", (0, 0)))
        rec.tick()
        w.clock.sleep(1.0)
    for at in clicks:
        watch.got.append((w.clock.now(), "", at))
        rec.tick()
        w.clock.sleep(1.0)
    w.clock.sleep(2)
    if only_there:                                       # concluiu no balcão
        rec.tick()
        rec.finish()
        return rec
    walk(w, rec, ["down", "down", "down"])
    for _ in range(25):
        rec.tick()
        w.clock.sleep(0.1)
    assert w.at == 0
    back = {"up": "down", "down": "up", "left": "right", "right": "left"}
    walk(w, rec, [back[k] for k in reversed(OUT[:-1])])
    rec.finish()
    return rec


def travel(bot, w, steps=60):
    for _ in range(steps):
        bot._walk()
        if bot.trips.trip is None and bot.trips._not_before or bot._pause.is_set():
            return


def test_rn135_records_every_tile_and_repeats_it(world):
    bot, w = world
    rec = record(bot, w)
    t = rec.trip
    assert t.problem() == "" and [k.place for k in t.legs] == [0, 1, 1, 0]
    assert t.legs[0].path[0] == (0, 0) and t.legs[0].exit == "up" and t.legs[2].exit == "down"
    assert [a.key for a in t.legs[1].acts] == ["space", "space"] and t.legs[1].facing == "up"
    assert t.legs[-1].path[-1] == (0, 0) and [k.counter for k in t.legs] == [False, True, False, False]
    for k in t.legs:                                     # um tile de cada vez, sem pular nenhum
        assert all(abs(a[0] - b[0]) + abs(a[1] - b[1]) == 1 for a, b in zip(k.path, k.path[1:], strict=False)), k.path
    base = t.save(bot.zone)
    assert (base / "trajeto.json").exists() and '"passos": [\n    "0,0"' in (base / "trajeto.json").read_text("utf-8")
    # agora sozinha, de outro ponto da grama
    w.now.x, w.now.y, w.tapped = 4.0, 2.0, []
    bot.trips.restart(bot.zone)
    w.now.visited = [(4, 2)]
    monkey = w.key_down

    def heal(k):
        monkey(k)
        if k == "space" and len(w.tapped) == 2:
            bot.hp[0] = 1.0
    w.key_down = heal
    travel(bot, w)
    assert not bot._pause.is_set() and bot.trips.trip is None, bot.logs
    assert w.at == 0 and w.now.here == (8, 3)
    assert [x[0] for x in w.tapped] == ["space", "space"] and all(x[1:] == ((5, 1), 1) for x in w.tapped)
    assert any("equipe curada" in m for m in bot.logs) and any("voltei do Pokécenter" in m for m in bot.logs)
    bot._walk()
    assert w.now.on_grass() and bot.stats.state == "caçando"
    assert bot.trips.trip is None                        # curada: não vai de novo


def _heals(bot, w):
    press = w.key_down

    def heal(k):
        press(k)
        if k == "space" and w.at == 1:
            bot.hp[0] = 1.0
    w.key_down = heal


def test_rn135_red_around_the_grass_does_not_hold_her(world):
    """Route 3: todas as saídas da grama pintadas de vermelho, e a gravação começando já fora dela."""
    bot, w = world
    t = record(bot, w).trip
    t.legs[0].path = t.legs[0].path[4:]
    t.legs[-1].path = t.legs[-1].path[:-4]
    ring = {(x, y): "block" for x in range(-6, 6) for y in range(-2, 2) if x in (-6, 5) or y in (-2, 1)}
    for photo in (t.places[0], bot.zone):
        photo.cells.update(ring)
    bot.zone.save()
    t.save(bot.zone)
    bot.walker.set_map(bot.zone)
    w.now.x, w.now.y, w.now.visited = 4.0, 2.0, [(4, 2)]
    bot.trips.restart(bot.zone)
    _heals(bot, w)
    travel(bot, w)
    assert not bot._pause.is_set() and any("voltei do Pokécenter" in m for m in bot.logs), bot.logs
    for _ in range(10):
        bot._walk()
    assert w.at == 0 and w.now.on_grass()


def test_rn135_the_nurse_asks_and_the_answer_is_yes(world, monkeypatch):
    """Route 3: a gravação perdeu o 1º espaço, e o “1” saiu antes de a pergunta abrir."""
    from pathlib import Path

    from hpro.vision.dialogs import yes_key
    img = cv2.imread(str(Path(__file__).parent / "fixtures" / "enfermeira_pergunta.jpg"))
    assert yes_key(img) == "1" and yes_key(np.zeros_like(img)) == ""
    bot, w = world
    t = record(bot, w).trip
    t.legs[1].acts = [tr.Act("1"), tr.Act("space")]
    t.save(bot.zone)
    bot.trips.restart(bot.zone)
    asked = []
    monkeypatch.setattr("hpro.play.trips.yes_key", lambda _i: "1" if asked else "")
    press = w.key_down

    def talk(k):
        press(k)
        if w.at == 1 and k == "space":
            asked.append(1)
        elif k == "1" and asked:
            bot.hp[0] = 1.0
    w.key_down = talk
    travel(bot, w)
    assert not bot._pause.is_set() and any("voltei do Pokécenter" in m for m in bot.logs), bot.logs


def test_rn135_exit_key_recorded_wrong(world):
    bot, w = world
    t = record(bot, w).trip
    assert t.legs[2].exit == "down"
    t.legs[2].exit = "left"
    t.save(bot.zone)
    bot.trips.restart(bot.zone)
    _heals(bot, w)
    travel(bot, w)
    assert not bot._pause.is_set() and w.at == 0 and bot.trips.trip is None, bot.logs


def test_rn135_going_back_and_forth_is_not_advancing(world, monkeypatch):
    """Sem saída, ela anda de um lado para o outro e foge das batalhas: desiste e avisa."""
    from hpro.control.walker import Fix, Step
    bot, w = world
    record(bot, w).trip.save(bot.zone)
    bot.trips.restart(bot.zone)
    n = [0]

    def step():
        n[0] += 1
        w.clock.sleep(10)
        bot.walker.fix, bot.walker.cell = Fix(0, 0, 1.0), (n[0] % 3, 1)
        return Step("andando", 8, battle=n[0] % 4 == 0)
    monkeypatch.setattr(bot.walker, "step", step)
    travel(bot, w)
    assert bot._pause.is_set() and "não consigo seguir" in bot.alert and 9 <= n[0] <= 20


def test_rn135_belongs_only_to_the_zone_where_it_was_recorded(world):
    bot, w = world
    record(bot, w).trip.save(bot.zone)
    other = PhotoMap("outra rota")
    img = w.capture()
    other.begin(img, bot.walker.find_player(img, near=False), 70)
    other.save()
    assert tr.load(bot.zone, "pokecenter") and tr.load(bot.zone, "pokemart") is None
    assert tr.load(other, "pokecenter") is None
    bot.trips.restart(other)
    assert not bot.trips.ask("pokecenter", "teste")


def test_rn135_wakes_up_at_the_pokecenter_and_walks_back(world):
    """Desmaiou: o jogo a leva ao Pokécenter, curada."""
    bot, w = world
    record(bot, w).trip.save(bot.zone)
    bot.trips.restart(bot.zone)
    bot.hp[0] = 1.0
    w.at = 1
    w.now.x, w.now.y, w.now.visited = 3.0, 2.0, [(3, 2)]
    bot.walker.reset()
    bot.recovery.since = w.clock.now()
    for _ in range(40):
        bot._walk()
        if w.at == 0 and bot.trips.trip is None and w.now.on_grass():
            break
    assert w.at == 0 and w.now.on_grass() and not w.tapped, bot.logs


def test_rn176_buys_from_the_list_and_not_from_the_recording(world, monkeypatch):
    bot, w = world
    t = record(bot, w, "pokemart", clicks=[(300, 400)]).trip
    act = t.legs[1].acts[-1]
    assert not act.key and act.at == (300, 400) and act.look is not None
    t.save(bot.zone)
    bot.trips.restart(bot.zone)
    bot.hp[0] = 1.0
    bot.cfg.shop.balls, bot.stock.known = {"Pokéball": [5, 30]}, True
    bot.stock.have["Pokéball"] = 20
    bot._walk()
    assert not bot.trips.trip
    bot.stock.have["Pokéball"] = 5
    monkeypatch.setattr(bot.stock, "look", lambda _img: False)
    monkeypatch.setattr(bot.shop, "visit", lambda: bot.stock.got("Pokéball", 25) or "")
    travel(bot, w)
    assert not w.clicks and w.at == 0 and not bot._pause.is_set(), bot.logs      # a compra é da lista, não da gravação
    assert any("restam 5× Pokéball" in m for m in bot.logs) and any("voltei do Pokémart" in m for m in bot.logs)
    # a janela da loja não abriu: chama
    bot.trips._not_before.clear()
    bot.stock.have["Pokéball"] = 0
    monkeypatch.setattr(bot.shop, "visit", lambda: "a janela da loja não abriu")
    travel(bot, w)
    assert not w.clicks and bot._pause.is_set() and "não abriu" in bot.alert


def test_rn135_not_healed_calls_her_and_does_not_insist(world):
    bot, w = world
    record(bot, w).trip.save(bot.zone)
    bot.trips.restart(bot.zone)
    travel(bot, w)
    assert bot._pause.is_set() and "não foi curada" in bot.alert
    assert not bot.trips.ask("pokecenter", "de novo")


def test_rn135_incomplete_recordings_are_refused():
    leg = tr.Leg(0, [(0, 0), (1, 0)], acts=[tr.Act("space")])         # falou só com alguém na rota
    assert "falar com ninguém" in tr.Trip("pokecenter", [], [leg]).problem()
    talk = tr.Leg(1, [(0, 0)], "up", [tr.Act("space")])
    assert "curada" in tr.Trip("pokecenter", [], [leg, talk]).problem()
    talk.counter = True
    assert "volta" in tr.Trip("pokecenter", [], [leg, talk]).problem()
    assert tr.Trip("pokecenter", [], [leg, talk, tr.Leg(0, [(1, 0)])]).problem() == ""


def test_rn135_path_without_loops_and_around_people(world):
    bot, _ = world
    assert tr.straighten([(0, 0), (1, 0), (1, 1), (1, 0), (2, 0)]) == [(0, 0), (1, 0), (2, 0)]
    path = [(x, 0) for x in range(6)]
    t = tr.Track(bot.zone, path)
    assert t.next_legs((0, 0), lambda c, k: False) == [("right", 5)] and t.next_legs((5, 0), None) == []
    round_ = t.next_legs((2, 0), lambda c, k: c == (2, 0) and k == "right")         # alguém parado no 3,0
    x, y = 2, 0
    for key, n in round_:
        x, y = x + DIRS[key][0] * n, y + DIRS[key][1] * n
    assert (x, y) in path[3:] and round_[0][0] != "right"


def test_rn135_on_the_way_it_flees():
    from hpro.brain import BattleContext, RuleBrain
    from hpro.config import Config

    from .test_brain import PIKA, state
    cfg = Config()
    st = state("rattata", PIKA)
    assert RuleBrain(cfg).decide(st, BattleContext(hurry=True)).kind == "run"
    cfg.catch.targets = ["Rattata"]
    assert RuleBrain(cfg).decide(st, BattleContext(hurry=True)).kind != "run"


def test_rn135_button_is_recognized_even_highlighted():
    img = np.full((400, 600, 3), 40, np.uint8)
    cv2.putText(img, "Buy", (280, 205), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (230, 230, 230), 2)
    act = tr.Act("", (300, 200), look=tr.patch(img, (300, 200)))
    assert tr.looks_same(cv2.convertScaleAbs(img, alpha=1.2, beta=15), act)
    assert not tr.looks_same(np.full_like(img, 40), act)
    assert tr._unpack(tr._pack(act)).at == (300, 200)


def test_rn135_talking_on_the_way_is_not_the_counter(world):
    """Uma tecla ou conversa antes do balcão é repetida, mas a cura só é conferida no balcão."""
    bot, w = world
    t = record(bot, w).trip
    first = t.legs[0]
    t.legs[:1] = [tr.Leg(0, first.path[:4], "down", [tr.Act("space")]), tr.Leg(0, first.path[3:], exit=first.exit)]
    t.save(bot.zone)
    bot.trips.restart(bot.zone)
    press = w.key_down

    def heal(k):
        press(k)
        if k == "space" and w.at == 1:
            bot.hp[0] = 1.0
    w.key_down = heal
    travel(bot, w)
    assert not bot._pause.is_set() and w.at == 0 and [x[2] for x in w.tapped] == [0, 1, 1], bot.logs



def test_rn136_pause_at_the_counter_continues_where_it_stopped(world):
    """Pausou depois de virar para o balcão e da 1ª tecla: nada do que já foi feito se repete."""
    bot, w = world
    record(bot, w).trip.save(bot.zone)
    bot.trips.restart(bot.zone)
    press, taps = w.key_down, []

    def tap(k):
        press(k)
        if w.at == 1 and k in ("space", "up"):
            taps.append(k)
        if k == "space":
            if taps.count("space") == 1:
                bot._pause.set()
            else:
                bot.hp[0] = 1.0
    w.key_down = tap
    travel(bot, w)
    assert bot._pause.is_set() and taps.count("space") == 1
    ups = taps.count("up")
    bot.resume()
    travel(bot, w)
    assert taps.count("space") == 2 and taps.count("up") == ups and w.at == 0, (taps, bot.logs)


@pytest.mark.parametrize("kind", ["pokecenter", "pokemart"])
def test_rn181_only_the_way_there_is_recorded_and_the_way_back_is_proven_at_once(world, monkeypatch, kind):
    bot, w = world
    t = record(bot, w, kind, only_there=True).trip
    assert t.one_way and "faltou a volta" in t.problem(), [(k.place, k.counter, len(k.path)) for k in t.legs]
    t.mirror()
    assert t.problem() == "" and not t.one_way and [(k.place, k.exit) for k in t.legs] == \
        [(0, "up"), (1, ""), (1, "down"), (0, "")]
    assert t.legs[-1].path == t.legs[0].path[::-1]
    t.save(bot.zone)
    from hpro.control.trip import unproven
    assert unproven(bot.zone.slug) == [t.title] and not load_tested(bot, kind)
    # na hora: do balcão até a zona de caça, e para ali
    bot.hp[0] = 1.0
    monkeypatch.setattr(bot.shop, "close", lambda: True)
    bot.trips.check_back = kind
    bot.trips.restart(bot.zone)
    assert w.at == 1 and bot.trips.trip
    for _ in range(60):
        bot._walk()
        if bot.trips.trip is None:
            break
    assert w.at == 0 and w.now.here == (8, 3) and not bot._pause.is_set(), bot.logs
    assert bot._stop.is_set() and any("conferida" in m for m in bot.logs)
    assert load_tested(bot, kind) and not unproven(bot.zone.slug)


def load_tested(bot, kind):
    return tr.load(bot.zone, kind).tested


def test_rn181_a_way_back_that_does_not_work_says_what_to_do(world, monkeypatch):
    bot, w = world
    t = record(bot, w, only_there=True).trip
    t.mirror()
    t.save(bot.zone)
    bot.hp[0] = 1.0
    bot.trips.check_back = "pokecenter"
    bot.trips.restart(bot.zone)
    w.games[1].ledges = {((x, y), "down") for x in range(20) for y in range(20)}         # só se sobe
    for _ in range(60):
        bot._walk()
        if bot._pause.is_set():
            break
    assert bot._pause.is_set() and "Gravar a partir daqui" in bot.alert and not load_tested(bot, "pokecenter")


def test_rn181_the_recording_asks_and_nothing_is_lost_on_closing(world, monkeypatch):
    from types import SimpleNamespace

    from hpro.ui import map_tools
    bot, w = world
    rec = record(bot, w, only_there=True)
    said, went = [], []
    app = SimpleNamespace(log=said.append, trace=said.append, check_way_back=went.append)
    maps = map_tools.MapTools(app)
    used = []
    monkeypatch.setattr(maps, "use", used.append)
    monkeypatch.setattr(map_tools.messagebox, "askyesno", lambda *_a, **_k: False)
    maps._finish_trip(rec)
    assert tr.load(bot.zone, "pokecenter") is None and any("faltou a volta" in x for x in said) and not went
    maps._finish_trip(rec, ask=False)                    # fechou o hPRO: guarda, sem sair andando
    assert not load_tested(bot, "pokecenter") and not went
    rec = record_again(bot, w)
    monkeypatch.setattr(map_tools.messagebox, "askyesno", lambda *_a, **_k: True)
    maps._finish_trip(rec)
    assert went == ["pokecenter"] and used == [bot.zone.slug]


def record_again(bot, w):
    """O mesmo, sem refazer o caminho."""
    t = tr.load(bot.zone, "pokecenter")
    del t.legs[2:]
    from types import SimpleNamespace
    return SimpleNamespace(finish=t.tiles, trip=t, into=None, zone=bot.zone, last_look=None)
