"""Cliques injetados (RN-127), reabertura do jogo (RN-128) e o desenho do HUD."""
import subprocess
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

from hpro.config import Config
from hpro.control import background, frozen, reopen, win, winapi
from hpro.control.background import BackgroundWindow
from hpro.control.reopen import Reopener, in_world, login_buttons
from hpro.control.win import GameWindow, make_window
from hpro.control.winapi import key_lparam, point_lparam

from .test_bot_flow import FakeWin

LOGIN = cv2.imread(str(Path(__file__).parent / "fixtures" / "login_botoes.png"))
BLACK = np.zeros_like(LOGIN)


@pytest.fixture
def bot(tmp_path, monkeypatch):
    from hpro.bot import Bot
    monkeypatch.chdir(tmp_path)
    b = Bot(Config(), log=lambda _m: None, frames_dir=tmp_path)
    b.win = FakeWin()
    b.win.background = True
    b.lines = []
    b.log = b.lines.append
    b.alarm = lambda: None
    return b


class Desk:
    """O Windows visto de fora: o ponteiro é dela; a janela do jogo é a única coisa que o bot pode mexer."""

    def __init__(self):
        self.pos = (300, 300)
        self.front = 7
        self.corner = (1920, 0)
        self.order = "topo"
        self.sent = []                       # (janela, mensagem, wparam, ponto do jogo debaixo do ponteiro)
        self.places = []
        self.style = 0
        self.stuck = False                   # o jogo não responde: a janela não anda

    def GetForegroundWindow(self):
        return self.front

    def under(self):
        return self.pos[0] - self.corner[0], self.pos[1] - self.corner[1]

    def PostMessageW(self, hwnd, msg, w, lp):
        self.sent.append((hwnd, msg, w, self.under()))
        return 1

    def SendMessageTimeoutW(self, hwnd, msg, *_a):
        self.sent.append((hwnd, msg, None, None))

    def GetWindowRect(self, _h, r):
        r.left, r.top = self.corner
        return 1

    def GetWindow(self, _h, _which):
        return 55

    def GetWindowLongW(self, _h, _i):
        return self.style

    def SetWindowLongW(self, _h, _i, v):
        self.style = v

    def SetLayeredWindowAttributes(self, _h, _key, alpha, _flags):
        self.alpha = alpha

    def SetWindowPos(self, hwnd, after, x, y, _w, _h, flags):
        assert hwnd == 99 and flags & 0x10 and flags & 0x1        # nunca ativa, nunca muda o tamanho
        self.places.append((after, x, y))
        if not self.stuck:
            self.corner, self.order = (x, y), after

    def SetCursorPos(self, *_a):
        raise AssertionError("o ponteiro é dela")

    def IsIconic(self, _h):
        return 0


class FakeCover:
    """O retrato do jogo (cover.py): aqui só importa quando aparece e quando some."""
    works = True

    def __init__(self, game):
        self.game, self.hwnd, self.log = game, 77, []

    def show(self, *rect):
        self.log.append(("mostra", rect))
        return self.works

    def hide(self):
        self.log.append("some")

    def close(self):
        self.log.append("fecha")


@pytest.fixture
def desk(monkeypatch):
    d = Desk()
    monkeypatch.setattr(background, "Cover", FakeCover)
    monkeypatch.setattr(winapi, "user32", d, raising=False)
    monkeypatch.setattr(winapi, "IS_WIN", True)
    monkeypatch.setattr(winapi, "cursor", lambda: d.pos)
    monkeypatch.setattr(background.ctypes, "byref", lambda x: x)
    d.win = BackgroundWindow()
    d.win.hwnd = 99
    d.win.client_rect = lambda: (*d.corner, 1920, 1080)
    d.keys = lambda: [(m, w) for _h, m, w, _p in d.sent if m in (background.WM_KEYDOWN, background.WM_KEYUP)]
    d.clicks = lambda: [p for _h, m, _w, p in d.sent if m in (background.WM_LBUTTONDOWN, background.WM_LBUTTONUP)]
    return d


def test_rn127_she_chooses_between_injected_and_real():
    assert isinstance(make_window("JogoDeTeste", "background"), BackgroundWindow)
    assert type(make_window("JogoDeTeste", "real")) is GameWindow
    assert Config().window.input == "background"


def test_rn127_everything_goes_to_the_game_window_and_never_takes_the_front(desk):
    desk.win.hold("left", 0.01)
    desk.win.click(100, 200, jitter=0)
    assert {h for h, *_ in desk.sent} == {99} and desk.front == 7
    assert desk.keys() == [(background.WM_KEYDOWN, 0x25), (background.WM_KEYUP, 0x25)]


def test_rn127_the_game_slides_under_her_pointer_and_goes_back(desk):
    desk.win.click(100, 200, jitter=0)
    assert desk.clicks() == [(100, 200)] * 2                # o jogo vê o ponteiro no botão
    assert desk.places[0] == (background.HWND_BOTTOM, 200, 100)      # no fundo: o clique dela não cai no jogo
    assert desk.places[-1] == (77, 1920, 0) and desk.pos == (300, 300) and desk.front == 7
    assert desk.win._cover.log == [("mostra", (1920, 0, 1920, 1080)), "some"]      # nada de trás aparece


def test_rn127_without_the_picture_the_click_still_works(desk, monkeypatch):
    monkeypatch.setattr(FakeCover, "works", False)
    desk.win.click(100, 200, jitter=0)
    assert desk.clicks() == [(100, 200)] * 2 and desk.places[-1] == (55, 1920, 0)


def test_rn127_the_picture_never_stays_after_the_game_closes(desk, monkeypatch):
    def gone(*_a):
        raise win.CaptureLost
    monkeypatch.setattr(desk.win, "_back", gone)
    with pytest.raises(win.CaptureLost):
        desk.win.click(100, 200, jitter=0)
    assert desk.win._cover.log[-1] == "some"


def test_rn127_the_game_follows_her_moving_pointer(desk, monkeypatch):
    def moving():
        desk.pos = (desk.pos[0] + 2, desk.pos[1])
        return desk.pos
    monkeypatch.setattr(winapi, "cursor", moving)
    desk.win.click(100, 200, jitter=0)
    assert len(desk.clicks()) == 2 and all(abs(x - 100) <= 6 and y == 200 for x, y in desk.clicks())
    assert desk.corner == (1920, 0)


def test_rn127_no_click_when_the_game_does_not_follow(desk):
    desk.stuck = True
    with pytest.raises(win.Elsewhere):
        desk.win.click(100, 200, jitter=0)
    assert not desk.clicks() and desk.places[-1] == (77, 1920, 0)      # e a volta foi pedida


def test_rn127_wheel_turns_at_the_point_without_the_pointer(desk):
    desk.win.scroll(400, 300, -2)
    assert [p for _h, m, _w, p in desk.sent if m == background.WM_MOUSEWHEEL] == [(400, 300)]


def test_rn127_missed_clicks_get_slower_and_recover(desk):
    desk.win.landed(False)
    slow = desk.win._slow
    for _ in range(9):
        desk.win.landed(True)
    assert slow > 1.5 and desk.win._slow == 1.0


def test_rn132_no_picture_waits_without_counting_as_an_error(bot, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("hpro.bot.time.time", lambda: now[0])
    monkeypatch.setattr("hpro.bot.time.sleep", lambda s: now.__setitem__(0, now[0] + s))
    for _ in range(40):                                     # 20 s de tela bloqueada
        bot._blind()
    assert bot.stats.state == "sem a imagem do jogo" and not bot._errors and not bot._pause.is_set()
    assert len([m for m in bot.lines if "não está mostrando o jogo" in m]) == 1
    assert now[0] - bot.battle.progress_at < 1              # a batalha não conta como travada
    bot._sees_again()
    assert any("apareceu de novo" in m for m in bot.lines) and not bot._blind_since


def test_rn132_the_loop_survives_a_long_blackout(bot, monkeypatch):
    seen = []

    def tick():
        seen.append(1)
        if len(seen) > 12:
            bot.stop("fim")
            return
        raise win.CaptureLost
    monkeypatch.setattr(bot, "_tick", tick)
    monkeypatch.setattr(bot, "_load_zone", lambda: True)
    monkeypatch.setattr("hpro.bot.time.sleep", lambda _s: None)
    bot._run()
    assert len(seen) == 13 and not any("parei" in m for m in bot.lines)


def test_rn127_key_is_pressed_again_when_she_leaves_the_game_window(desk):
    desk.front = 99
    desk.win.key_down("up")
    desk.front = 7
    desk.win._keep_held()
    desk.win._keep_held()
    assert desk.keys() == [(background.WM_KEYDOWN, 0x26)] * 2      # uma vez só


def test_rn127_message_details():
    assert key_lparam(0x4B, True, False) == 0x014B0001
    assert key_lparam(0x4B, True, True) & 0xFFFFFFFF == 0xC14B0001
    assert point_lparam(100, 200) == 200 << 16 | 100
    assert point_lparam(-5, 10) & 0xFFFFFFFF == 0x000AFFFB       # monitor à esquerda


def test_rn127_minimized_game_waits_and_comes_back(bot):
    bot._take_front = False
    bot.win.front = False                       # sem imagem para ler
    assert bot._she_is_busy()
    bot._away_since = time.time() - 5
    assert bot._she_is_busy() and bot.stats.state == "jogo minimizado"
    assert any("minimizado" in m for m in bot.lines)
    bot.win.front = True
    assert not bot._she_is_busy()


# ---------------------------------------------------------------- reabrir
def test_rn128_finds_the_login_buttons():
    b = login_buttons(LOGIN)
    assert abs(b["gold"][0] - 1030) < 12 and abs(b["silver"][0] - 891) < 12 and abs(b["gold"][1] - 759) < 8
    assert login_buttons(BLACK) == {} and not in_world(LOGIN)


def test_rn128_random_moment_between_one_and_two_hours(bot, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("hpro.bot.time.time", lambda: now[0])
    assert not bot._reopen_due() and bot._reopen_at == 0       # desligado por padrão
    bot.cfg.reopen.enabled = True
    seen = set()
    for _ in range(30):
        bot._reopen_at = 0.0
        assert not bot._reopen_due()
        seen.add(round(bot._reopen_at - now[0]))
    assert all(1800 <= s <= 5400 for s in seen) and len(seen) > 20
    now[0] = bot._reopen_at + 1
    assert bot._reopen_due()
    bot.battle.ended_at = now[0] - 1                             # batalha acabando de fechar
    assert not bot._reopen_due()


def test_rn128_never_in_the_middle_of_a_battle(bot, monkeypatch):
    done = []
    monkeypatch.setattr(bot, "reopen_game", lambda *_a, **k: done.append(k["closed_s"]))
    monkeypatch.setattr(bot, "_reopen_due", lambda: True)
    monkeypatch.setattr(bot.rares, "check", lambda: None)
    monkeypatch.setattr(bot.battle.reader.finder, "find", lambda _i: None)
    bot.battle.active, bot.battle.seen_at = True, time.time()
    bot._tick()
    assert not done
    bot.battle.active = False
    for _ in range(60):
        bot._tick()
    assert all(60 <= s <= 300 for s in done) and max(done) - min(done) > 60      # de 1 a 5 min, sorteado de novo


class Client(FakeWin):
    """Um jogo que fecha, abre, mostra a entrada e chega ao mapa depois do clique."""

    def __init__(self, accepts=True, closes=True):
        super().__init__(BLACK)
        self.background, self.accepts, self.closes = True, accepts, closes
        self.open, self.returned = True, []

    def front_window(self):
        return 7

    def give_back(self, h):
        self.returned.append(h)
        return True

    def close_game(self):
        self.open = not self.closes
        return self.closes

    def find(self):
        return self.open

    def client_rect(self):
        return 0, 0, LOGIN.shape[1], LOGIN.shape[0]

    def click(self, x, y, jitter=2):
        super().click(x, y)
        if self.accepts:
            self.img = "mapa"


@pytest.fixture
def client(monkeypatch, tmp_path):
    exe = tmp_path / "JogoDeTeste.exe"
    exe.touch()
    t = [0.0]

    def make(stopped=lambda: False, **kw):
        w = Client(**kw)
        r = Reopener(w, str(exe), "gold", lambda _m: None, stopped, lambda: t[0],
                     lambda s: t.__setitem__(0, t[0] + s))

        def launch():
            w.open, w.img = True, LOGIN
        r.launch = launch
        return w, r
    monkeypatch.setattr(reopen, "login_buttons", lambda i: {"gold": (1030, 759), "silver": (891, 759)}
                        if i is LOGIN else {})
    monkeypatch.setattr(reopen, "in_world", lambda i: isinstance(i, str))
    return make


def test_rn128_closes_opens_enters_and_gives_her_window_back(client):
    w, r = client()
    assert r.run() == ""
    assert w.inputs == [("click", 1030, 759)] and w.returned == [7]


def test_rn128_stays_closed_then_opens_enters_and_goes_on(client):
    w, r = client()
    launch, at, said = r.launch, [], []

    def opened():
        at.append(r.clock())
        launch()
    r.launch = opened
    w.front_window = lambda: 7 if r.clock() < 100 else 9     # ela trocou de janela enquanto o jogo estava fechado
    assert r.run(False, 200.0, lambda: said.append(r.clock())) == ""
    assert 200 <= at[0] < 202 and said == at and w.inputs == [("click", 1030, 759)] and w.img == "mapa"
    assert w.returned == [9]


def test_rn128_while_closed_she_can_open_it_or_stop(client):
    w, r = client()
    r.launch = lambda: pytest.fail("abriu uma segunda cópia")
    sleep = r.sleep

    def she_opens(s):
        sleep(s)
        if r.clock() > 90 and not w.open:
            w.open, w.img = True, LOGIN
    r.sleep = she_opens
    assert r.run(False, 280.0) == "" and r.clock() < 110 and w.inputs == [("click", 1030, 759)]

    w, r = client()
    r.launch = lambda: pytest.fail("abriu depois de parar")
    t0 = r.clock()
    r.stopped = lambda: r.clock() > t0 + 30
    assert r.run(False, 280.0) == "parado" and r.clock() < t0 + 32


def test_rn128_the_whole_cycle_goes_back_to_hunting(client, bot, monkeypatch):
    """Fecha, fica fechado, abre, entra e a caça segue; a próxima reabertura é sorteada de novo."""
    w, r = client()
    states, ticks = [], []
    launch = r.launch

    def opened():
        states.append(bot.stats.state)
        launch()
    r.launch = opened
    sleep = r.sleep

    def resting(s):
        states.append(bot.stats.state)
        sleep(s)
    r.sleep = resting
    bot.win = bot.walker.win = w
    bot.cfg.reopen.enabled = True
    monkeypatch.setattr("hpro.bot.Reopener", lambda *_a: r)
    monkeypatch.setattr(bot, "wait", lambda _s: None)
    monkeypatch.setattr(bot, "_load_zone", lambda: True)
    monkeypatch.setattr(bot.rares, "check", lambda: None)
    monkeypatch.setattr(bot.battle.reader.finder, "find", lambda _i: None)
    monkeypatch.setattr(bot, "_reopen_due", lambda: not ticks and not states)

    def walk():
        ticks.append(bot.out)
        if len(ticks) == 3:
            bot.stop("fim")
    monkeypatch.setattr(bot, "_walk", walk)
    bot._run()
    assert ticks == [False] * 3 and r.clock() >= 60 and not bot._pause.is_set() and not bot.alert
    assert states[0] == "jogo fechado" and states[-1] == "reabrindo o jogo"
    assert any("fica fechado" in m and "abro de novo às" in m for m in bot.lines)
    assert any("voltando a caçar" in m for m in bot.lines)


def test_rn128_forgotten_login_asks_for_her_and_never_types(client):
    w, r = client(accepts=False)
    assert "entre você" in r.run()
    assert len(w.inputs) == reopen.CLICKS and {i[0] for i in w.inputs} == {"click"}


def test_rn128_stop_key_and_failures(client, bot, monkeypatch):
    assert client(stopped=lambda: True)[1].run() == "parado"
    assert client(closes=False)[1].run() == "o jogo não fechou"
    r = client()[1]
    r.exe = "não existe"
    assert "não achei" in r.run()
    monkeypatch.setattr("hpro.bot.Reopener", lambda *_a: r)
    bot.reopen_game("teste")
    assert bot._pause.is_set() and "não achei" in bot.alert and not bot.resume_at


def test_rn128_launch_uses_only_the_configured_game(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(subprocess, "Popen", lambda a, **k: calls.append((a, k["cwd"])))
    exe = str(tmp_path / "JogoDeTeste.exe")
    Reopener(FakeWin(), exe, "gold").launch()
    assert calls == [([exe], str(tmp_path))]


# ---------------------------------------------------------------- o jogo fechou sozinho
@pytest.fixture
def crashed(bot, monkeypatch):
    """A caça com um jogo que cai; cada volta ao jogo dá o próximo resultado de `results`."""
    now = [10000.0]
    monkeypatch.setattr("hpro.bot.time.time", lambda: now[0])
    monkeypatch.setattr("hpro.bot.time.sleep", lambda s: now.__setitem__(0, now[0] + max(s, 0.01)))
    bot.now, bot.results, bot.runs, bot.told = now, [], [], []
    bot.win.alive = True
    bot.win.exists = bot.win.find = lambda: bot.win.alive
    bot.tell = lambda _kind, text: bot.told.append(text)

    class Fake:
        def __init__(self, *_a):
            self.hers = False

        def run(self, keep=False, _closed_s=0.0, _opening=None):
            bot.runs.append((now[0], keep))
            self.hers = getattr(bot, "hers", False)
            why = bot.results.pop(0) if bot.results else ""
            bot.win.alive = not why
            return why
    monkeypatch.setattr("hpro.bot.Reopener", Fake)
    return bot


def test_rn153_opens_the_game_by_itself_even_with_the_option_off(crashed):
    b = crashed
    assert not b.cfg.reopen.enabled and not b._game_out() and not b.runs
    b.battle.active, b.dialogs.due = True, True
    b.win.alive = False
    assert b._game_out() and b.runs == [(10000.0, True)]
    assert not b._pause.is_set() and not b.alert and not b._game_out()
    assert not b.battle.active and not b.dialogs.due and b.stats.defeated == 0


def test_rn153_keeps_trying_less_often_and_tells_her_once(crashed):
    b = crashed
    b.win.alive, b.results = False, ["o jogo não abriu"] * 6
    while b._game_out():
        b.now[0] += 5
        assert not b._pause.is_set() and b.now[0] < 20000
    gaps = [round((y[0] - x[0]) / 60) for x, y in zip(b.runs, b.runs[1:], strict=False)]
    assert gaps == [1, 2, 5, 15, 30, 30] and len(b.told) == 1 and not b.alert


def test_rn153_she_opened_it_while_waiting(crashed, monkeypatch):
    b = crashed
    monkeypatch.setattr("hpro.bot.in_world", lambda _i: True)
    b.win.alive, b.results = False, ["o jogo não abriu"]
    assert b._game_out() and b._game_out() and b.stats.state == "esperando para reabrir"
    b.win.alive = True
    assert b._game_out() and not b._game_out() and len(b.runs) == 1


def test_rn153_goes_on_from_her_login_screen_after_a_failure(crashed, monkeypatch):
    b = crashed
    monkeypatch.setattr("hpro.bot.in_world", lambda _i: False)
    idle = [500.0]
    monkeypatch.setattr("hpro.bot.idle_seconds", lambda: idle[0])
    b.win.alive, b.results = False, ["o jogo não abriu"]
    b.win.hwnd = 0
    b._game_out()
    b.win.alive, b.win.hwnd = True, 22                       # ela abriu e está na tela de entrada
    b.now[0] += 61
    idle[0] = 3.0                                            # mexendo nele: o bot só espera
    assert b._game_out() and len(b.runs) == 1
    idle[0] = 500.0
    assert b._game_out() and b.runs[-1][1] is True           # largou ali: continua daquela janela


def test_rn153_closes_the_window_its_own_attempt_left(crashed, monkeypatch):
    b = crashed
    monkeypatch.setattr("hpro.bot.in_world", lambda _i: False)
    monkeypatch.setattr("hpro.bot.idle_seconds", lambda: 500.0)
    b.win.alive, b.results = False, ["não chegou ao mapa"]
    b._game_out()
    b.win.alive = True                                       # a mesma janela, parada na entrada
    b.now[0] += 61
    assert b._game_out() and b.runs[-1][1] is False


def test_rn163_the_game_she_opened_is_never_closed_by_a_retry(crashed, monkeypatch):
    b = crashed
    monkeypatch.setattr("hpro.bot.in_world", lambda _i: False)
    monkeypatch.setattr("hpro.bot.idle_seconds", lambda: 500.0)
    b.hers = True                                            # ela abriu, e o hPRO não chegou ao mapa a tempo
    b.win.alive, b.results = False, ["não chegou ao mapa"]
    b._game_out()
    b.win.alive = True
    b.now[0] += 61
    assert b._game_out() and b.runs[-1][1] is True           # continua do jogo dela, em vez de fechar


def test_rn163_real_clicks_bring_the_new_game_to_the_front_when_nobody_is_there(tmp_path, monkeypatch):
    from hpro.control import reopen
    exe = tmp_path / "PROClient.exe"
    exe.write_bytes(b"")
    front, idle, t, focused = [False], [0.0], [0.0], []

    class Win:
        background, process, hwnd = False, None, 5
        find = staticmethod(lambda: True)
        front_window = staticmethod(lambda: 7)
        client_rect = staticmethod(lambda: (0, 0, 1920, 1080))
        usable = staticmethod(lambda: front[0])
        capture = staticmethod(lambda: "mapa")

        def focus(self, force=False):
            focused.append((t[0], force))
            front[0] = True
    monkeypatch.setattr(reopen, "idle_seconds", lambda: idle[0])
    monkeypatch.setattr(reopen, "login_buttons", lambda _i: {})
    monkeypatch.setattr(reopen, "in_world", lambda _i: True)

    def sleep(s):
        t[0] += s
        idle[0] = max(0.0, t[0] - 20)                        # ela para de mexer aos 20 s
    r = reopen.Reopener(Win(), str(exe), "gold", lambda _m: None, lambda: False, lambda: t[0], sleep)
    assert r.run(keep=True) == "" and r.hers
    assert len(focused) == 1 and focused[0][1] and 29 <= focused[0][0] <= 33


def test_rn153_falling_right_after_coming_back_waits(crashed):
    b = crashed
    b.win.alive = False
    b._game_out()
    b.now[0] += 60
    b.win.alive = False
    assert b._game_out() and len(b.runs) == 1 and b._again_at > b.now[0]
    b.now[0] += 61
    assert b._game_out() and len(b.runs) == 2
    b.now[0] += 1000                                         # firme por um bom tempo: abre na hora
    b.win.alive = False
    b._game_out()
    assert len(b.runs) == 3


def test_rn153_the_loop_reopens_and_goes_on_but_not_while_paused(crashed, monkeypatch):
    b = crashed
    ticks = []

    def tick():
        ticks.append(1)
        if len(ticks) == 1:
            b.win.alive = False
            raise win.CaptureLost
        b.stop("fim")
    monkeypatch.setattr(b, "_tick", tick)
    monkeypatch.setattr(b, "_load_zone", lambda: True)
    b._run()
    assert len(ticks) == 2 and len(b.runs) == 1 and not b._pause.is_set()

    b._stop.clear()
    b._pause.set()
    b.win.alive, waits = True, []

    def paused():
        b.win.alive = False
        waits.append(1)
        if len(waits) > 5:
            b.stop("fim")
    monkeypatch.setattr(b, "_while_paused", paused)
    b._run()
    assert len(waits) == 6 and len(b.runs) == 1


def test_rn153_a_dead_game_is_opened_without_closing(client):
    w, r = client(closes=False)                              # fechar daria erro: não há janela
    w.open = False
    assert r.run(keep=True) == "" and w.inputs == [("click", 1030, 759)]


def test_rn153_goes_on_from_the_game_she_opened(client):
    w, r = client(closes=False)
    r.launch = lambda: pytest.fail("abriu uma segunda cópia")
    w.img = "mapa"
    assert r.run(keep=True) == "" and not w.inputs and not w.returned
    w.img = LOGIN
    assert r.run(keep=True) == "" and w.inputs == [("click", 1030, 759)]


def test_rn153_never_two_copies_of_the_game(client):
    class Process:
        killed = False

        def poll(self):
            return None

        def kill(self):
            self.killed = True
    w, r = client()
    w.open, w.process = False, Process()                     # abriu, mas a janela nunca apareceu
    assert r.run() == "" and w.process.killed

    def refused():
        raise OSError("acesso negado")
    r.launch = refused
    assert "acesso negado" in r.run()


# ---------------------------------------------------------------- o jogo congelou
@pytest.fixture
def ended(crashed):
    crashed.ended = []

    def end():
        crashed.ended.append(crashed.now[0])
        crashed.win.alive = False
        return True
    crashed.win.end_game = end
    return crashed


def test_rn154_a_window_that_stops_answering_is_closed_and_reopened(ended):
    b = ended
    b.win.hung = lambda: True
    for _ in range(14):                                      # 28 s: ainda pode voltar
        b.frozen.check()
        b.now[0] += 2
    assert not b.ended
    b.win.hung = lambda: False
    b.frozen.check()
    b.win.hung = lambda: True
    for _ in range(17):
        b.frozen.check()
        b.now[0] += 2
    assert len(b.ended) == 1 and any("congelou" in m for m in b.lines)
    b.win.hung = lambda: False
    assert b._game_out() and len(b.runs) == 1 and not b._pause.is_set()


def test_rn154_waits_longer_while_opening_and_never_acts_on_pause_or_after_sleep(ended):
    b = ended
    b.win.hung = lambda: True

    def watch(seconds):
        for _ in range(seconds // 2):
            b.frozen.check()
            b.now[0] += 2
    b._out = True
    watch(80)
    assert not b.ended
    b._out = False
    b._pause.set()
    watch(200)
    assert not b.ended
    b._pause.clear()
    watch(20)
    b.now[0] += 3600                                         # o PC dormiu
    watch(20)
    assert not b.ended


def test_rn154_the_same_picture_for_minutes_is_a_frozen_game(ended, monkeypatch):
    b = ended
    still = np.zeros((40, 40, 3), np.uint8)

    def look(seconds, img):
        for i in range(seconds):
            b.frozen.picture(img(i))
            b.now[0] += 1

    def alive(i):
        a = still.copy()
        a[0, 0] = i // 60 % 250                              # só o relógio muda, de minuto em minuto
        return a
    look(900, alive)
    look(170, lambda _i: still)
    b.now[0] += 60                                           # uma batalha: sem olhar o mapa
    look(170, lambda _i: still)
    assert not b.ended
    look(30, lambda _i: still)
    assert len(b.ended) == 1
    monkeypatch.setattr(winapi, "screen_locked", lambda: True)
    look(400, lambda _i: still)
    assert len(b.ended) == 1                                 # tela bloqueada: não foi o jogo


def test_rn154_the_watch_runs_only_during_the_hunt(bot, monkeypatch):
    seen = []
    monkeypatch.setattr(frozen, "EVERY_S", 0.01)
    monkeypatch.setattr(bot.frozen, "check", lambda: seen.append(1))
    monkeypatch.setattr(bot, "_load_zone", lambda: True)
    monkeypatch.setattr(bot, "_tick", lambda: bot.stop("fim") if len(seen) > 2 else time.sleep(0.01))
    bot._run()
    time.sleep(0.05)
    n = len(seen)
    time.sleep(0.1)
    assert n > 2 and len(seen) == n


# ---------------------------------------------------------------- HUD
def test_card_backgrounds_are_big_and_opaque():
    """Miolo pequeno ou transparente fazia o Tk colar milhares de pedaços: o HUD parava de responder."""
    from hpro.ui.theme import C, plate
    p = plate(1400, 900, 12, C["card"], C["border"], C["panel"])
    assert p.shape == (900, 1400, 3)
    assert (p[14:-14, 14:-14] == p[450, 700]).all()
    assert (p == p[::-1, ::-1]).mean() > 0.999
