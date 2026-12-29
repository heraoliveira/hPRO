"""Trajeto por vários mapas (RN-165) e descanso entre batalhas (RN-164)."""
import numpy as np
import pytest

from hpro.control import trip as tr
from hpro.control.trip_recorder import TripRecorder

from .test_bot_flow import make_bot
from .test_gravacao import recorder, wait
from .test_trajetos import OUT, Watch, record, travel, walk, world  # noqa: F401


def tag(n: int) -> np.ndarray:
    t = np.zeros((30, 260), np.float32)
    t[8:22, 20 * n:20 * n + 60] = 1
    return t


def test_rn165_the_name_changing_before_the_door_closes_does_not_hide_the_new_place(world, monkeypatch):  # noqa: F811
    """28/12: o nome “Pokecenter Cerulean” apareceu com a cidade ainda na tela, e o Pokécenter sumiu do trajeto."""
    bot, w = world
    early = [False]
    monkeypatch.setattr("hpro.control.trip_recorder.place_tag", lambda _i: tag(5 if w.at or early[0] else 1))
    names = iter(("Route 4", "Pokecenter Cerulean"))
    monkeypatch.setattr("hpro.control.trip_recorder.place_name", lambda _i: next(names))
    rec = recorder(bot, w)
    walk(w, rec, OUT[:-1])
    early[0] = True
    wait(rec, w, 5)
    assert len(rec.tags[0]) == 1
    walk(w, rec, OUT[-1:])
    rec.watch.got.append((w.clock.now() + 0.5, "space", (0, 0)))      # já falando: só o nome diz que mudou de lugar
    wait(rec, w, 25)
    assert len(rec.trip.places) == 2 and rec.leg.place == 1, bot.logs
    assert rec.trip.names == ["Route 4", "Pokecenter Cerulean"]


def test_rn165_walking_to_the_neighbour_keeps_the_same_map(world, monkeypatch):  # noqa: F811
    bot, w = world
    now = [1]
    monkeypatch.setattr("hpro.control.trip_recorder.place_tag", lambda _i: tag(now[0]))
    monkeypatch.setattr("hpro.control.trip_recorder.place_name", lambda _i: "")
    rec = recorder(bot, w)
    walk(w, rec, OUT[:3])
    now[0] = 5
    walk(w, rec, OUT[3:-1])
    wait(rec, w, 25)
    assert len(rec.trip.places) == 1 and len(rec.tags[0]) == 2 and rec.trip.names == []


def test_rn165_a_step_not_seen_is_not_written_down(world, monkeypatch):  # noqa: F811
    bot, w = world
    rec = recorder(bot, w)
    n, shots = len(rec.path), len(rec._waiting)
    find = bot.walker.find_player

    def guess(img, near):
        at = find(img, near)
        bot.walker.sure = False
        return at[0] + 280, at[1]                                           # “quatro tiles ao lado”
    monkeypatch.setattr(bot.walker, "find_player", guess)
    walk(w, rec, OUT[:2])
    assert len(rec.path) == n and len(rec._waiting) <= shots


def test_rn165_records_only_the_missing_place_and_the_whole_trip_works(world):  # noqa: F811
    bot, w = world
    full = record(bot, w).trip
    full.names = ["", "Pokecenter Cerulean"]
    legs = full.legs
    full.legs = [legs[0], legs[-1]]                         # como se o Pokécenter não tivesse sido visto
    full.legs[0].exit, full.lead = "", [(0, 1)]
    full.places = full.places[:1]
    full.names = []
    full.save(bot.zone)
    trip = tr.load(bot.zone, "pokecenter")
    assert trip.lead == [(0, 1)] and len(trip.places) == 1
    w.at, w.now.x, w.now.y, w.now.visited = 0, 15.0, 6.0, [(15, 6)]
    rec = TripRecorder(bot.walker, bot.zone, "pokecenter", log=bot.logs.append, watch=Watch(), into=(trip, 0))
    bot.walker.reset()
    assert rec._begin(), bot.logs
    rec.begun = True
    walk(w, rec, ["up"])
    wait(rec, w, 25)
    walk(w, rec, ["up", "up"])
    rec.watch.got += [(w.clock.now(), "up", (0, 0)), (w.clock.now(), "space", (0, 0))]
    rec.tick()
    w.clock.sleep(3)
    walk(w, rec, ["down"] * 3)
    wait(rec, w, 25)
    assert w.at == 0
    rec.finish()
    with pytest.raises(ValueError, match="não passa ali depois"):
        tr.Trip("pokecenter", trip.places, [tr.Leg(0, [(0, 0)]), tr.Leg(0, [(1, 0)])]).splice(
            0, tr.Trip("pokecenter", trip.places, rec.trip.legs[:2]))
    trip.splice(0, rec.trip)
    assert [k.place for k in trip.legs] == [0, 1, 1, 0] and trip.problem() == "", bot.logs
    trip.save(bot.zone)
    w.at, w.now.x, w.now.y, w.now.visited = 0, 8.0, 3.0, [(8, 3)]
    bot.trips.restart(bot.zone)
    bot.walker.set_map(bot.zone)
    bot.trips.request("pokecenter")
    monkey = bot.trips._healed
    bot.trips._healed = lambda: bot.hp.__setitem__(0, 1.0) or bot.log("💚 equipe curada") or True
    travel(bot, w)
    bot.trips._healed = monkey
    assert any("voltei do Pokécenter" in m for m in bot.logs), bot.logs


def test_rn165_the_white_dots_are_the_way_she_takes(world):  # noqa: F811
    bot, _ = world
    photo, path = bot.zone, [(5, 2), (6, 2)]
    lead = [(0, 1), (0, 2), (1, 2), (2, 2), (3, 2), (4, 2)]

    def way(track):
        at, out = (0, 0), []
        for key in track._detour(at, lambda _c, _k: False)[0]:
            at = at[0] + tr.DIRS[key][0], at[1] + tr.DIRS[key][1]
            out.append(at)
        return out
    assert way(tr.Track(photo, path)) != [*lead, (5, 2)]
    assert way(tr.Track(photo, path, lead=lead)) == [*lead, (5, 2)]


def test_rn164_rests_after_a_drawn_number_of_battles(tmp_path, monkeypatch):
    bot, _, _ = make_bot(tmp_path, enabled=False)
    now, logs = [1000.0], []
    monkeypatch.setattr("hpro.play.rest.time.time", lambda: now[0])
    bot.log = logs.append
    r = bot.breaks
    r.restart()
    bot.dialogs.due = False
    for _ in range(20):
        first = bot.stats.encounters
        while not r.step():
            bot.stats.encounters += 1
        assert 10 <= bot.stats.encounters - first <= 30
        t = now[0]
        while r.step():
            assert bot.stats.state.startswith("descansando")
            now[0] += 1
        assert 60 <= now[0] - t <= 181
    assert any("☕" in m for m in logs) and "fim do descanso" in logs[-1]
    bot.stats.encounters += 50
    bot.dialogs.due = True                                                  # aprendendo um golpe: termina antes
    r.step()
    bot.stats.encounters += 50
    assert not r.step()
    bot.dialogs.due, bot.trips._want = False, "pokecenter"
    assert not r.step()
    bot.trips._want = ""
    assert r.step()
    bot.cfg.rest.enabled = False                                            # desligou no meio: volta na hora
    assert not r.step() and not r.until


def test_rn166_a_map_only_crossed_is_put_in_the_middle_of_the_first_leg():
    """29/12: Route 24 → Route 25 → Route 24, para subir na ponte. O trajeto ia da grama à ponte pela água."""
    bridge = [(7, y) for y in range(8)]
    old = tr.Trip("pokecenter", [None] * 3, [
        tr.Leg(0, [(0, 0), *bridge], exit="down"), tr.Leg(1, [(0, 0)], exit="up"),
        tr.Leg(2, [(0, 1)], acts=[tr.Act("space")], counter=True), tr.Leg(2, [(0, 2)], exit="down"),
        tr.Leg(1, [(0, 0)], exit="up"), tr.Leg(0, [*bridge[::-1], (0, 0)])], ["Route 24", "Cerulean", "Pokecenter"])
    piece = tr.Trip("pokecenter", [None] * 4, [
        tr.Leg(0, [(0, 0), (0, -1)], exit="up"), tr.Leg(3, [(0, 0), (5, 0)], exit="down"),
        tr.Leg(0, [(7, -1), (7, 0), (7, 1)])], [*old.names, "Route 25"])
    said = old.splice(0, piece)
    assert said == "zona de caça → Route 25 → zona de caça" and [k.place for k in old.legs] == [0, 3, 0, 1, 2, 2, 1, 0]
    assert old.legs[0].path == [(0, 0), (0, -1)] and old.legs[0].exit == "up"
    assert old.legs[2].path == [(7, y) for y in range(-1, 8)] and old.legs[2].exit == "down"
    assert old.legs[4].counter and old.problem() == ""
    back = tr.Trip("pokecenter", [None] * 4, [
        tr.Leg(0, [(7, 0), (7, -1)], exit="up"), tr.Leg(3, [(5, 0), (0, 0)], exit="down"),
        tr.Leg(0, [(0, -1), (0, 0)])], old.names)
    old.splice(7, back)                                                     # e na volta também
    assert [k.place for k in old.legs[-3:]] == [0, 3, 0] and old.legs[-1].path == [(0, -1), (0, 0)]
    assert old.legs[-3].path[-1] == (7, -1) and tr.Trip.jumps(old.legs[-3].path) == 0
    # refazer um trecho no mesmo mapa: só o miolo muda
    again = tr.Trip("pokecenter", [None], [tr.Leg(0, [(7, 2), (8, 2), (8, 3), (8, 4), (7, 4)])], old.names)
    old.splice(2, again)
    assert old.legs[2].path == [(7, -1), (7, 0), (7, 1), (7, 2), (8, 2), (8, 3), (8, 4), (7, 4), (7, 5), (7, 6), (7, 7)]
    assert old.legs[2].exit == "down" and len(old.legs) == 10


def test_rn166_tiles_between_two_looks_count():
    from hpro.control.recorder import crossed
    assert crossed(None, (0.1, 0)) == [(0, 0)] and crossed(None, (0.5, 0)) == []
    assert crossed((3.4, 2), (5.1, 2)) == [(4, 2), (5, 2)] and crossed((1, 5.1), (1, 2.6)) == [(1, 5), (1, 4), (1, 3)]
    assert crossed((0, 0), (9, 0)) == [(9, 0)] and crossed((0, 0), (2, 1)) == [(2, 1)]          # longe demais; virou
    assert tr.fill([(0, 0), (1, 0), (2, 0), (3, 1)]) == [(0, 0), (1, 0), (2, 0), (3, 0), (3, 1)]


def test_rn166_photographs_at_a_steady_pace_even_when_reading_is_slow():
    from hpro.control.recorder import RAW, Camera
    img = np.full((60, 80, 3), 90, np.uint8)

    class Win:
        front = True
        capture = staticmethod(lambda: img)
    win, t = Win(), [0.0]
    cam = Camera(win, lambda: win.front, lambda: t[0])
    for i in range(RAW + 15):
        cam.shoot(i / 10)
    win.front = False                                                       # outra janela na frente: não fotografa
    cam.shoot(99.0)
    got = []
    while (shot := cam.take()) is not None:
        got.append(shot[0])
        assert shot[1].shape == img.shape and abs(int(shot[1][5, 5, 0]) - 90) < 3
    assert got == [i / 10 for i in range(RAW + 15)]


def test_rn166_crosses_a_place_in_half_a_second_and_it_is_not_lost(world, monkeypatch):  # noqa: F811
    bot, w = world
    monkeypatch.setattr("hpro.control.trip_recorder.place_tag", lambda _i: tag(5 if w.at else 1))
    monkeypatch.setattr("hpro.control.trip_recorder.place_name", lambda _i: "Route 25" if w.at else "Route 24")
    rec = recorder(bot, w)
    walk(w, rec, OUT)
    wait(rec, w, 4)                                                         # 0,4 s lá dentro, contando a tela preta
    w.at, w.now.x, w.now.y, w.now.visited = 0, 15.0, 6.0, [(15, 6)]
    wait(rec, w, 12)
    rec.finish()
    assert [k.place for k in rec.trip.legs] == [0, 1, 0] and rec.trip.legs[0].exit == "up", bot.logs
    assert rec.trip.names == ["Route 24", "Route 25"]


def test_rn166_a_leg_that_ends_before_the_door_goes_on_to_it(world):  # noqa: F811
    bot, w = world
    t = record(bot, w).trip
    del t.legs[0].path[-3:]                                                 # acaba 3 tiles antes de virar para a porta
    t.legs[0].path.append((7, 3))
    t.legs[0].path = [c for c in tr.straighten(tr.fill(t.legs[0].path))]
    t.legs[2].path = t.legs[2].path[:1]                                     # e, lá dentro, já no balcão
    t.save(bot.zone)
    w.now.x, w.now.y, w.now.visited = 8.0, 3.0, [(8, 3)]
    bot.trips.restart(bot.zone)
    bot.walker.set_map(bot.zone)
    bot.trips.request("pokecenter")
    bot.trips._healed = lambda: bot.hp.__setitem__(0, 1.0) or True
    travel(bot, w)
    assert any("voltei do Pokécenter" in m for m in bot.logs), bot.logs


def test_rn166_went_through_the_door_with_full_hp_and_goes_on_to_the_counter(world):  # noqa: F811
    """29/12: o caminho gravado passava 1 tile da porta. Com a equipe cheia, ela ia para o fim da volta."""
    bot, w = world
    t = record(bot, w).trip
    t.legs[0].path.append((7, 1))                                           # um tile além da porta
    t.save(bot.zone)
    w.at, w.now.x, w.now.y, w.now.visited = 0, 8.0, 3.0, [(8, 3)]
    bot.trips.restart(bot.zone)
    bot.walker.set_map(bot.zone)
    bot.trips.request("pokecenter")
    bot.trips._enter = lambda i, door=False, e=bot.trips._enter: seen.append(i) or e(i, door)
    seen, bot.hp[:] = [], [1.0] * 6
    bot.trips._healed = lambda: True
    travel(bot, w)
    assert seen == [0, 1, 2, 3] and any("voltei do Pokécenter" in m for m in bot.logs), (seen, bot.logs)


def test_rn166_an_open_shop_does_not_delay_the_reading(world, monkeypatch):  # noqa: F811
    bot, w = world
    monkeypatch.setattr("hpro.control.trip_recorder.place_tag", lambda _i: tag(1))
    rec = recorder(bot, w)
    walk(w, rec, OUT[:2])
    looks = []
    monkeypatch.setattr(bot.walker, "observe", lambda _i: looks.append(1))
    rec.watch.got.append((w.clock.now(), "space", (0, 0)))
    wait(rec, w, 50)
    rec.watch.got.append((w.clock.now(), "", (300, 200)))
    wait(rec, w, 2)
    assert len(looks) < 25 and [a.key for a in rec.leg.acts] == ["space", ""] and rec.leg.acts[1].look is not None


def test_rn169_rests_longer_only_after_catching_a_rare(tmp_path, monkeypatch):
    bot, _, _ = make_bot(tmp_path, enabled=False)
    now = [1000.0]
    monkeypatch.setattr("hpro.play.rest.time.time", lambda: now[0])
    r = bot.breaks

    def fight(result, rare):
        bot.battle.active, bot.battle.ctx.enemy, bot.battle.ctx.result = True, "zubat", result
        bot.battle.ctx.shiny_alerted = rare
        bot.battle.end()
        bot.dialogs.due = False
    try:
        bot.cfg.rest.enabled = False                        # não depende do descanso entre batalhas
        r.restart()
        for result, rare in (("capturado", False), ("derrotado", True), ("fugiu", True)):
            fight(result, rare)
            assert not r.step(), (result, rare)
        fight("capturado", True)
        bot.dialogs.due = True
        assert not r.step()                                 # termina o que está na tela antes
        bot.dialogs.due = False
        t = now[0]
        while r.step():
            now[0] += 1
        assert 180 <= now[0] - t <= 301 and not r.step()    # uma vez só
    finally:
        bot.vision.stop()
