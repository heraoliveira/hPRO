"""Entradas íntegras (RN-136) e batalha pelo teclado (RN-137), sem jogo e sem mouse de verdade."""
import re
from pathlib import Path

import cv2
import numpy as np
import pytest

from hpro.control import win, winapi
from hpro.control.win import Elsewhere, GameWindow
from hpro.vision import layout as L
from hpro.vision.battle import BattleReader, panel_open

from .test_background import FakeCover, desk  # noqa: F401 - a janela injetada de mentira
from .test_bot_flow import make_bot

HPRO = Path(__file__).parents[1] / "hpro"
FIX = Path(__file__).parent / "fixtures"


# ---------------------------------------------------------------- RN-136, cliques reais
class User32:
    """O Windows, sem Windows: anota o que foi apertado."""
    def __init__(self):
        self.front, self.sent, self.refuse, self.allow_front = 99, [], False, True
        self.over, self.order = 0, []                # janela por cima do ponto clicado; para onde o jogo foi

    def SetWindowPos(self, _h, after, *_a):
        self.order.append(after)
        if after == -1 and self.over != 666:         # 666 = nem assim o jogo passa por cima
            self.over = 0

    def GetForegroundWindow(self):
        return self.front

    def SetForegroundWindow(self, h):
        self.front = h if self.allow_front else self.front

    def IsIconic(self, _h):
        return 0

    def GetSystemMetrics(self, i):
        return {76: 0, 77: 0, 78: 3840, 79: 1080}[i]

    def SetCursorPos(self, *_a):
        self.sent.append("ponteiro")


@pytest.fixture
def real(monkeypatch):
    u = User32()
    monkeypatch.setattr(winapi, "user32", u, raising=False)
    monkeypatch.setattr(winapi, "IS_WIN", True)
    monkeypatch.setattr(win.time, "sleep", lambda _s: None)
    monkeypatch.setattr(winapi, "owner_at", lambda _x, _y: u.over or 99)

    def send(i):
        if u.refuse:
            raise OSError("recusado")
        if i.type == winapi.INPUT_KEYBOARD:
            u.sent.append(("solta" if i.u.ki.dwFlags & 2 else "aperta", i.u.ki.wVk))
        elif i.u.mi.dwFlags & 0x6:
            u.sent.append("botão aperta" if i.u.mi.dwFlags & 2 else "botão solta")
    monkeypatch.setattr(winapi, "send", send)
    w = GameWindow("jogo")
    w.hwnd, w.shy, w.u = 99, True, u
    w.client_rect = lambda: (1920, 0, 800, 600)
    return w


def test_rn136_everything_pressed_is_released(real):
    real.hold("left", 0.1)
    real.click(100, 100)
    real.drag((10, 300), (10, 50))
    assert real.u.sent == [("aperta", 0x25), ("solta", 0x25), *["botão aperta", "botão solta"] * 2]
    assert not real._down and not real._button


def test_rn125_when_windows_refuses_it_tries_the_other_ways(real, monkeypatch):
    tried = []
    real.u.front, real.u.allow_front = 5, False                        # outro programa na frente, e o Windows recusa
    monkeypatch.setattr(winapi, "give_focus", lambda h: tried.append(("junto", h)))

    def show(h, how):
        tried.append((how, h))
        if how == 9:
            real.u.front = h
    real.u.ShowWindow = show
    with pytest.raises(win.Elsewhere):
        real.focus()                                                    # no meio de uma jogada: não insiste
    assert not tried
    real.focus(force=True)
    assert real.in_front() and tried == [("junto", 99), (6, 99), (9, 99)]


def test_rn136_an_error_in_the_middle_still_releases(real, monkeypatch):
    calls = []

    def broken(_s):
        calls.append(1)
        if real._button or real._down:
            raise RuntimeError("algo quebrou")
    monkeypatch.setattr(win.time, "sleep", broken)
    for act in (lambda: real.click(100, 100), lambda: real.drag((10, 300), (10, 50)), lambda: real.hold("up", 1)):
        with pytest.raises(RuntimeError):
            act()
    assert [str(s) for s in real.u.sent if "solta" in str(s)] == ["botão solta", "botão solta", "('solta', 38)"]


def test_rn136_release_all_never_fails(real):
    real.key_down("up")
    real.key_down("left")
    real.u.refuse = True                             # o jogo fechou
    real.release_all()
    assert not real._down
    real.release_all()


def test_rn136_nothing_is_pressed_after_stop(real, desk):  # noqa: F811
    for w in (real, desk.win):
        w.halted = lambda: True
        for act in (lambda w=w: w.click(10, 10), lambda w=w: w.key_down("up"), lambda w=w: w.scroll(10, 10, 1),
                    lambda w=w: w.drag((1, 1), (5, 5))):
            with pytest.raises(Elsewhere):
                act()
    assert not real.u.sent and not desk.sent and not desk.places


def test_rn136_stop_in_the_middle_of_a_slide(desk):  # noqa: F811
    looks = iter([False, *[True] * 999])             # Parar logo depois de começar, com o jogo ainda a caminho
    desk.win.halted = lambda: next(looks)
    with pytest.raises(Elsewhere):
        desk.win.click(100, 200, jitter=0)
    assert not desk.clicks() and desk.corner == (1920, 0) and desk.win._cover.log[-1] == "some"


def test_rn136_points_outside_the_window_are_refused(real):
    for at in ((-5, 100), (900, 100), (100, 700)):
        with pytest.raises(Elsewhere, match="fora da janela"):
            real.click(*at, jitter=0)
        with pytest.raises(Elsewhere, match="fora da janela"):
            real.scroll(*at, 1)
    assert not real.u.sent


def test_rn136_points_outside_are_refused_in_the_background_too(desk):  # noqa: F811
    for at in ((-5, 100), (2000, 100)):
        with pytest.raises(Elsewhere, match="fora da janela"):
            desk.win.click(*at, jitter=0)
    assert not desk.clicks() and not desk.places


def test_rn136_her_window_never_gets_the_click(real, monkeypatch):
    def she_switches(_s):
        real.u.front = 7
    monkeypatch.setattr(win.time, "sleep", she_switches)
    with pytest.raises(Elsewhere):
        real.click(100, 100)
    assert "botão aperta" not in real.u.sent


def test_rn163_a_window_on_top_never_gets_the_click(real):
    real.click(100, 100)
    assert not real.u.order                          # nada por cima: não mexe na ordem das janelas
    real.u.over = 5                                  # o teclado virtual, um aviso
    real.click(100, 100)
    assert real.u.order == [-1] and real.u.sent.count("botão aperta") == 2
    real.release_all()
    real.release_all()
    assert real.u.order == [-1, -2]                  # parou: volta a ser uma janela comum, uma vez só
    real.u.over = 666
    with pytest.raises(Elsewhere, match="por cima"):
        real.click(100, 100)
    with pytest.raises(Elsewhere, match="por cima"):
        real.scroll(100, 100, 1)
    assert real.u.sent.count("botão aperta") == 2 and "ponteiro" not in real.u.sent


def test_rn136_windows_may_refuse_the_focus(real):
    real.shy, real.u.front, real.u.allow_front = False, 7, False
    with pytest.raises(Elsewhere, match="frente"):
        real.key_down("up")
    assert ("aperta", 0x26) not in real.u.sent and not real._down


def test_rn136_only_the_control_layer_talks_to_windows():
    raw = re.compile(r"SendInput|PostMessageW|SetCursorPos|api\.send|winapi\.send|mouse_event|keybd_event")
    found = {p.relative_to(HPRO).as_posix() for p in HPRO.rglob("*.py") if raw.search(p.read_text("utf-8"))}
    assert found == {f"control/{n}.py" for n in ("win", "background", "winapi", "cover")}


def test_rn136_the_bot_releases_everything_when_it_ends(tmp_path):
    bot, _logs, _ = make_bot(tmp_path, enabled=False)
    bot.win.find = lambda: False
    bot._run()
    assert bot.win.inputs[-1] == ("release_all",)


# ---------------------------------------------------------------- RN-127, sem aparecer
def test_rn127_the_game_crosses_the_screen_transparent(desk):  # noqa: F811
    alpha = []
    desk.SetLayeredWindowAttributes = lambda _h, _k, a, _f: alpha.append((a, desk.corner))
    moved = desk.SetWindowPos
    seen = []

    def place(hwnd, after, x, y, w, h, flags):
        seen.append(alpha[-1][0] if alpha else 255)
        moved(hwnd, after, x, y, w, h, flags)
    desk.SetWindowPos = place
    desk.win.click(100, 200, jitter=0)
    assert set(seen) == {0}                          # todo movimento, de ida e de volta, foi transparente
    assert alpha[-1] == (255, (1920, 0)) and desk.win._cover.log[-1] == "some"      # e só reaparece já no lugar
    desk.win.release_all()
    assert desk.style == 0 and not desk.win._layered


def test_rn127_without_the_picture_the_game_is_not_hidden(desk, monkeypatch):  # noqa: F811
    monkeypatch.setattr(FakeCover, "works", False)
    desk.SetLayeredWindowAttributes = lambda *_a: pytest.fail("ficaria um buraco no lugar do jogo")
    desk.win.click(100, 200, jitter=0)


# ---------------------------------------------------------------- RN-137
def test_rn137_knows_when_the_panel_is_open():
    r = BattleReader()
    for name, is_open in (("battle_pidgey_dormindo_hud_grande.jpg", True), ("battle_rattata_choose_pokemon.jpg", True),
                          ("battle_bag_pokeball.png", True), ("battle_rattata_msg.jpg", False),
                          ("battle_poliwag_caught.png", False)):
        img = cv2.imread(str(FIX / name))
        assert panel_open(img, r.finder.find(img)) is is_open, name


@pytest.fixture
def fight(tmp_path, monkeypatch):
    """Uma batalha que obedece ao teclado como o jogo."""
    bot, _logs, _ = make_bot(tmp_path, enabled=False)
    b, a = bot.battle, L.Anchor(0, 0, 1.0)
    b.panel, b.did, b.deaf_keys, b.over = "", [], False, False
    menu = {"1": "attack", "2": "pokemon", "3": "items"}

    def hold(key, _s):
        b.did.append(key)
        if b.deaf_keys:
            return
        if b.panel:
            b.panel = "" if key == "7" else b.panel
        else:
            b.panel = menu.get(key, "")
        b.reacted = True

    def grab():
        img = np.full((400, 700, 3), 30, np.uint8)
        if b.panel:
            x1, y1, x2, y2 = L.BAG
            img[y1 + 10:y1 + 40, x1 + 10:x2 - 10] = 220
        return img
    monkeypatch.setattr(bot.win, "background", True, raising=False)
    monkeypatch.setattr(bot.win, "hold", hold)
    monkeypatch.setattr(bot, "grab", grab)
    monkeypatch.setattr(b.reader.finder, "quick", lambda _i: not b.over)

    def reacts(act, _a):
        b.reacted = False
        act()
        return b.reacted
    monkeypatch.setattr(b, "_reacts", reacts)
    monkeypatch.setattr(b, "press", lambda pt, _a: b.did.append(("clique", pt)) or True)
    b.a = a
    yield b
    bot.vision.stop()


@pytest.mark.parametrize("panel, what, index, keys", [
    ("", "fight", 0, ["1"]), ("attack", "move", 2, ["3"]), ("attack", "run", 0, ["7", "4"]), ("", "run", 0, ["4"]),
    ("attack", "pokemon", 0, ["7", "2"]), ("pokemon", "party", 4, ["5"]), ("attack", "items", 0, ["7", "3"]),
    ("items", "fight", 0, ["7", "1"])])
def test_rn137_same_number_means_different_things(fight, panel, what, index, keys):
    fight.panel = panel
    assert fight.choose(what, fight.a, index) and fight.did == keys


def test_rn137_a_move_is_never_typed_with_the_panel_closed(fight):
    """Com o painel fechado, 4 é fugir: o golpe 4 vira clique."""
    fight.choose("move", fight.a, 3)
    assert fight.did == [("clique", fight.reader.click_point(fight.a, "move", 3))]


def test_rn137_falls_back_to_clicks(fight):
    fight.deaf_keys = True
    for _ in range(5):
        fight.did.clear()
        assert fight.choose("run", fight.a)
    assert fight.did == [("clique", fight.reader.click_point(fight.a, "run"))]      # já nem tenta a tecla


def test_rn137_battle_that_closed_gets_no_click(fight):
    fight.deaf_keys = fight.over = True
    assert not fight.choose("fight", fight.a) and fight.did == ["1"] and not fight._deaf


def test_rn137_real_clicks_stay_clicks(fight):
    fight.bot.win.background = False
    fight.choose("run", fight.a)
    assert fight.did == [("clique", fight.reader.click_point(fight.a, "run"))]
