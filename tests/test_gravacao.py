"""Gravar com batalhas no meio, entrando correndo, e se achar numa caverna de chão repetido (RN-149, RN-111)."""
from pathlib import Path

import cv2
import numpy as np

from hpro.control.photomap import PhotoMap
from hpro.control.recorder import MapRecorder
from hpro.control.trip import fill
from hpro.control.trip_recorder import TripRecorder
from hpro.vision.hud import hud_scale, place_tag, same_tag

from .test_map import make
from .test_trajetos import INSIDE, OUT, Watch, walk, world  # noqa: F401

FX = Path(__file__).parent / "fixtures"


class Fight:
    """Uma batalha no caminho: a janela surge aos poucos, fica um tempo e some aos poucos."""

    def __init__(self, clock, start: float, fade: float = 0.5, last: float = 4.0):
        self.clock, self.a, self.fade, self.last = clock, start, fade, last
        self.window = np.random.default_rng(5).integers(0, 255, (790, 1345, 3), np.uint8)

    def seen(self) -> float:
        t = self.clock.now() - self.a
        return min(max(0.0, t / self.fade), 1.0) if t < self.last else max(0.0, 1 - (t - self.last) / self.fade)

    def __call__(self, img: np.ndarray) -> np.ndarray:
        k = self.seen()
        if k:
            spot = img[210:1000, 455:1800]
            img[210:1000, 455:1800] = cv2.addWeighted(spot, 1 - k, self.window, k, 0)
        return img

    def quick(self, _img) -> bool:
        return self.seen() > 0.8


def recorder(bot, w):
    rec = TripRecorder(bot.walker, bot.zone, "pokecenter", log=bot.logs.append, watch=Watch())
    bot.walker.reset()
    assert rec._begin(), bot.logs
    rec.begun = True
    return rec


def wait(rec, w, looks):
    for _ in range(looks):
        rec.tick()
        w.clock.sleep(0.1)


def counter(rec, w):
    rec.watch.got.append((w.clock.now(), "up", (0, 0)))
    rec.tick()
    rec.watch.got.append((w.clock.now(), "space", (0, 0)))
    rec.tick()
    w.clock.sleep(3)


BACK = ["down"] + ["left"] * 7 + ["up"] * 3


def test_rn149_battles_on_the_way_are_not_part_of_the_trip(world):  # noqa: F811
    bot, w = world
    rec = recorder(bot, w)
    walk(w, rec, OUT[:5])
    fight = Fight(w.clock, w.clock.now() + 0.05)
    w.now.light, bot.walker.quick_battle = fight, fight.quick
    for i in range(55):                                  # luta com as teclas, algumas antes de a janela ser reconhecida
        if i in (1, 8, 15, 22, 30):
            rec.watch.got.append((w.clock.now(), "space" if i == 1 else "1", (0, 0)))
        wait(rec, w, 1)
    assert fight.seen() == 0 and len(rec.trip.places) == 1 and not rec.leg.acts, bot.logs
    walk(w, rec, OUT[5:])
    wait(rec, w, 25)
    walk(w, rec, ["up", "up"])
    counter(rec, w)
    walk(w, rec, ["down"] * 3)
    wait(rec, w, 25)
    walk(w, rec, BACK)
    rec.finish()
    assert rec.trip.problem() == "" and [k.place for k in rec.trip.legs] == [0, 1, 1, 0], bot.logs
    assert [a.key for k in rec.trip.legs for a in k.acts] == ["space"]


def test_rn149_battle_window_does_not_get_into_the_photo(monkeypatch):
    g, w, _, logs = make((3, 6), tps=4)
    a = PhotoMap("x")
    fight = Fight(g.clock, g.clock.now() + 1.5, last=2.0)
    shots, used = {}, []

    def light(img):
        out = fight(img)
        shots[id(out)] = (out, fight.seen())             # guarda a tela: o endereço não pode ser reaproveitado
        return out
    g.light, w.quick_battle = light, fight.quick
    extend = a.extend
    monkeypatch.setattr(a, "extend", lambda img, *k, **kw: used.append(shots[id(img)][1]) or extend(img, *k, **kw))
    rec = MapRecorder(w, a, log=logs.append)
    assert rec._begin(), logs
    rec.begun = True
    for key, until in (("right", fight.a), ("", fight.a + 5), ("up", fight.a + 6)):
        if key:
            g.key_down(key)                              # andando quando ela abre
        while g.clock.now() < until:
            g.clock.sleep(0.06)
            rec.tick()
        if key:
            g.key_up(key)
    assert rec.stop() and len(used) > 10 and max(used) == 0


def test_rn149_enters_running_and_the_steps_still_fall_on_the_tiles(world):  # noqa: F811
    """Não parou nem um instante lá dentro: o lugar novo é visto no meio de um passo."""
    bot, w = world
    rec = recorder(bot, w)
    walk(w, rec, OUT)
    assert w.at == 1
    w.now.x, w.now.y, w.now.visited, w.dark = 1.0, 3.0, [(1, 3)], 0
    w.now.tps = 4
    rec.watch.got.append((w.clock.now(), "right", (0, 0)))
    w.key_down("right")
    for _ in range(18):
        rec.tick()
        w.clock.sleep(0.05)
    seen = len(rec.trip.places)
    w.key_up("right")
    walk(w, rec, ["up", "left"])
    assert seen == 2 and not rec._open, bot.logs
    x, y = rec.at
    assert abs(x - round(x)) < 0.05 and abs(y - round(y)) < 0.05
    # do último tile ao começo, os passos gravados são os mesmos que ela deu
    dx, dy = w.now.here[0] - round(x), w.now.here[1] - round(y)
    steps = [(a + dx, b + dy) for a, b in fill(rec.path)]
    assert steps == w.now.visited[-len(steps):] and len(steps) >= 4


def test_rn149_concluding_right_on_arrival_counts_as_back(world):  # noqa: F811
    bot, w = world
    rec = recorder(bot, w)
    walk(w, rec, OUT)
    wait(rec, w, 25)
    walk(w, rec, ["up", "up"])
    counter(rec, w)
    walk(w, rec, ["down"] * 2)
    w.at, w.now.x, w.now.y, w.now.visited = 0, 15.0, 6.0, [(15, 6)]
    wait(rec, w, 2)                                      # a zona acabou de aparecer
    assert w.at == 0 and rec.leg.place == 1
    rec.finish()
    assert rec.trip.problem() == "" and rec.trip.legs[-1].place == 0, bot.logs


def test_rn149_the_name_on_screen_tells_the_places_apart():
    tags = {}
    for f in ("overworld_1", "overworld_2", "overworld_3", "overworld_route22_edge"):
        img = cv2.imread(str(FX / f"{f}.jpg"))
        hud_scale(img)
        tags[f] = place_tag(img)
    assert same_tag(tags["overworld_1"], tags["overworld_2"]) and same_tag(tags["overworld_1"], tags["overworld_3"])
    assert not same_tag(tags["overworld_1"], tags["overworld_route22_edge"])
    other = tags["overworld_route22_edge"].copy()
    other[:, 240:] = 0                                   # uma letra a menos já é outro lugar
    assert not same_tag(other, tags["overworld_route22_edge"])
    assert place_tag(np.zeros((1080, 1920, 3), np.uint8)) is None


def test_rn111_cave_floor_that_repeats_is_settled_by_the_rocks():
    """Mt. Moon, 27/12: ela ficou 4 minutos parada na zona porque o tile de baixo era quase tão parecido."""
    photo = cv2.imread(str(FX / "caverna_foto.jpg"))
    a = PhotoMap("caverna")
    a.tile, a.resolution, a.image = 70.0, (1920, 1080), photo
    a.known = cv2.erode((photo.max(axis=2) > 12).astype(np.uint8) * 255, np.ones((9, 9), np.uint8))
    a.seen, a._done, a.origin = a.known.copy(), np.zeros_like(a.known), (1216.0, 780.0)
    a.pts, a.desc = np.zeros((0, 2), np.float32), np.zeros((0, 32), np.uint8)
    a._index((0, 0, photo.shape[1], photo.shape[0]))
    img = cv2.imread(str(FX / "caverna_tela.jpg"))
    hud_scale(img)
    fix = a.locate(img, (960, 524))
    assert fix is not None
    x, y = a.world(fix, (960, 524))
    assert abs(x + 1) < 0.1 and abs(y - 4) < 0.1
