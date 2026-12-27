"""Foto da zona: posição, arquivos e gravação com a jogadora andando."""
import cv2
import numpy as np
import pytest

from hpro.control.photomap import BLOCK, WALK, PhotoMap, list_areas, slug
from hpro.control.recorder import MapRecorder, fill

from .test_walker import make


def where(w, a, g):
    """Tile em que a foto diz que ela está, sem saber nada de antes."""
    img = g.capture()
    pos = w.find_player(img, near=False)
    fix = a.locate(img, pos)
    return None if fix is None else a.world(fix, pos)


# ---------------------------------------------------------------- posição
def test_rn111_position_comes_from_the_photo_wherever_she_is():
    g, w, a, _ = make((5, 5))
    for x, y in [(5, 5), (9, 6), (2, 2), (12, 1)]:
        g.x, g.y = float(x), float(y)
        wx, wy = where(w, a, g)
        assert (round(wx), round(wy)) == (x - 5, y - 5) and abs(wx - round(wx)) < 0.1


def test_rn111_unknown_or_repeated_scenery_is_not_guessed():
    _, _, a, _ = make()
    noise = np.random.default_rng(0).integers(0, 255, (1080, 1920, 3), np.uint8)
    assert a.locate(noise, None) is None
    tile = np.random.default_rng(1).integers(0, 255, (70, 70, 3), np.uint8)
    same = np.tile(tile, (16, 28, 1))[:1080, :1920].copy()          # tudo igual: 1 tile para o lado é idêntico
    r = PhotoMap("igual")
    r.begin(same, (960, 525), 70)
    for shift in (0, 70, 140, 210):
        assert r.locate(np.roll(same, shift, 1), (960, 525)) is None


def test_rn111_every_tile_around_is_recognized():
    """Perto de paredes repetidas, alguns tiles ficavam sem posição (e o bot pausava ali)."""
    g, w, a, _ = make((12, 6))
    for x in range(8, 18):
        for y in (1, 2, 5, 6, 7):
            g.x, g.y = float(x), float(y)
            got = where(w, a, g)
            assert got is not None and (round(got[0]), round(got[1])) == (x - 12, y - 6), (x, y)


def test_rn111_photo_built_step_by_step_is_as_good_as_a_single_one():
    """Andando devagar a foto cresce em faixas estreitas: elas também precisam dar pontos marcantes."""
    g, w, a, _ = make((3, 6))
    n = len(a.pts)
    for i in range(1, 61):
        g.x = 3 + i * 0.2
        img = g.capture()
        pos = w.find_player(img, near=False)
        a.extend(img, pos, a.locate(img, pos))
    strip = len(a.pts) - n
    g.x = 15.0
    img = g.capture()
    one = PhotoMap("so uma")
    one.begin(img, w.find_player(img, near=False), 70)
    in_new = int((one.pts[:, 0] > 256 + 1920 - 12 * 70).sum())       # pontos da mesma faixa, vista de uma vez
    assert strip > 0.8 * in_new


# ---------------------------------------------------------------- arquivos
def test_rn112_map_survives_disk_and_lists_by_name():
    g, w, a, _ = make()
    a.name = "Route 2 – grama (cima)"
    a.cells = {(0, 0): WALK, (-1, 2): BLOCK}
    a.save()
    assert list_areas() == {slug(a.name): a.name}
    b = PhotoMap.load(slug(a.name))
    assert b.cells == a.cells
    wx, wy = where(w, b, g)
    assert (round(wx), round(wy)) == (0, 0)
    assert slug("../../x") == "x" and slug("") == "mapa"


def test_rn112_broken_files_say_so():
    _, _, a, _ = make()
    a.save()
    (a.path / "pontos.npz").write_bytes(b"pela metade")
    with pytest.raises(ValueError, match="estragados"):
        PhotoMap.load(a.slug)


# ---------------------------------------------------------------- gravar andando
def test_rn124_marking_by_walking_paints_where_she_went_and_grows_the_photo():
    g, w, _, logs = make((3, 6), tps=4)
    a = PhotoMap("rota")
    rec = MapRecorder(w, a, log=logs.append, paint=True, new=True)
    assert rec._begin(), logs
    rec.begun = True
    size = cv2.countNonZero(a.known)

    def walk(key, tiles):
        g.key_down(key)
        for _ in range(int(tiles / 4 / 0.1)):
            g.clock.sleep(0.06)
            rec.tick()
        g.key_up(key)
        rec.tick()
    walk("right", 12)
    walk("up", 4)
    assert rec.stop() and cv2.countNonZero(a.known) > size * 1.15
    assert rec.finish() == len(a.cells)
    # o modo de andar do simulador anota cada tile pisado: é exatamente o que ficou verde
    assert {(x + 3, y + 6) for x, y in a.cells} == set(g.visited) and set(a.cells.values()) == {WALK}


def test_rn124_photographing_only_does_not_paint():
    _, w, _, logs = make((3, 6))
    a = PhotoMap("x")
    rec = MapRecorder(w, a, log=logs.append)
    assert rec._begin()
    rec.tick()
    assert rec.finish() == 0 and a.cells == {}
    assert fill([(0, 0), (3, 0), (3, 1)]) == [(0, 0), (1, 0), (2, 0), (3, 0), (3, 1)]


def test_rn124_other_window_in_front_is_never_photographed():
    g, w, _, logs = make((3, 6), tps=4)
    a = PhotoMap("x")
    rec = MapRecorder(w, a, log=logs.append)
    assert rec._begin()
    rec.tick()
    before = a.known.copy()
    g.in_front = lambda: False
    g.x = 14.0
    rec.tick()
    assert np.array_equal(before, a.known) and rec.path == [(0, 0)]
