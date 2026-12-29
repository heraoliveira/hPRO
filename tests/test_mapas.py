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
    with pytest.raises(ValueError, match="acabar no lugar"):
        tr.Trip("pokecenter", trip.places, [tr.Leg(0, [(0, 0)]), tr.Leg(0, [(1, 0)])]).insert(
            0, tr.Trip("pokecenter", trip.places, rec.trip.legs[:2]))
    trip.insert(0, rec.trip)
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
        for key in track._detour(at, lambda _c, _k: False):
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
