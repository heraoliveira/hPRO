"""No Windows de verdade: a janela de teste lê o ponteiro como o jogo, e nada de quem usa o PC pode mudar (RN-127)."""
import ctypes
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="só no Windows")
SCRIPT = Path(__file__).with_name("janela_de_teste.py")


class Window:
    def __init__(self, title, *rect):
        self.lines = []
        self.p = subprocess.Popen([sys.executable, str(SCRIPT), title, *map(str, rect)], stdout=subprocess.PIPE,
                                  text=True)
        self.hwnd = int(self.p.stdout.readline().split()[1])
        threading.Thread(target=lambda: self.lines.extend(iter(self.p.stdout.readline, "")), daemon=True).start()

    def got(self, word):
        return [tuple(map(int, x.split()[1:])) for x in list(self.lines) if x.split()[0] == word]


@pytest.fixture(autouse=True)
def as_the_game(monkeypatch):
    """A janela de teste é de um python.exe: aqui ela passa pelo programa do jogo."""
    from hpro.control import winapi as api
    real = api.program_of
    monkeypatch.setattr(api, "program_of", lambda _h: "jogodeteste")
    return real


def test_rn144_a_window_of_another_program_is_never_the_game(scene, as_the_game, monkeypatch):
    """Uma pasta ou página com o nome do jogo no título: nem clicada, nem fechada."""
    from hpro.control.win import GameWindow
    win, game, _hers, api = scene
    monkeypatch.setattr(api, "program_of", as_the_game)
    assert api.program_of(game.hwnd).startswith("python")
    assert not GameWindow("JogoDeTeste").find()


def covering(api, hwnd):
    """Janelas visíveis e comuns por cima desta, da mais próxima para a mais alta."""
    out = []
    while hwnd := api.user32.GetWindow(hwnd, 3):
        if api.user32.IsWindowVisible(hwnd) and not api.on_top(hwnd):
            out.append(hwnd)
    return out


@pytest.fixture
def scene():
    """O jogo atrás e a janela dela na frente, com o ponteiro sobre a dela."""
    from hpro.control import winapi as api
    from hpro.control.background import BackgroundWindow
    game, hers = Window("JogoDeTeste", 300, 100, 640, 480), Window("trabalho", 0, 0, 280, 400)
    time.sleep(0.5)
    api.user32.SetForegroundWindow(hers.hwnd)
    api.user32.SetCursorPos(120, 150)
    time.sleep(0.3)
    win = BackgroundWindow("JogoDeTeste")
    assert win.find() and win.hwnd == game.hwnd
    game.lines.clear()                       # ao nascer, a janela ganhou a frente
    yield win, game, hers, api
    for w in (game, hers):
        w.p.kill()
        w.p.wait()


def test_rn127_click_reaches_the_button_without_touching_pointer_or_focus(scene):
    win, game, hers, api = scene
    front, home, order = api.user32.GetForegroundWindow(), win._corner(), covering(api, win.hwnd)
    points, seen, stop = [(400, 300), (20, 20), (600, 450)], set(), threading.Event()

    def watch():
        while not stop.is_set():
            seen.add((api.cursor(), api.user32.GetForegroundWindow()))
            time.sleep(0.001)
    t = threading.Thread(target=watch)
    t.start()
    for x, y in points:
        win.click(x, y, jitter=0)
        time.sleep(0.15)
    stop.set()
    t.join()
    clicks = game.got("clique")
    assert len(clicks) == 3
    for (x, y), c in zip(points, clicks, strict=True):
        assert max(abs(c[0] - x), abs(c[1] - y), abs(c[2] - x), abs(c[3] - y)) <= win.TOLERANCE
    assert seen == {((120, 150), front)}                    # nem um milissegundo fora do lugar
    assert not game.got("ativa") and win._corner() == home and covering(api, win.hwnd) == order


@pytest.mark.parametrize("covered", [True, False])
def test_rn127_nothing_behind_the_game_shows_up_during_a_click(covered, monkeypatch):
    """26/12: a cada clique aparecia o Gerenciador de Tarefas, que estava atrás do jogo."""
    from hpro.control import winapi as api
    from hpro.control.background import BackgroundWindow
    windows = [Window("atras", 300, 100, 640, 480, 9), Window("JogoDeTeste", 300, 100, 640, 480),
               Window("trabalho", 0, 0, 280, 400)]
    try:
        time.sleep(0.5)
        api.user32.SetForegroundWindow(windows[2].hwnd)
        api.user32.SetCursorPos(120, 150)
        time.sleep(0.3)
        win = BackgroundWindow("JogoDeTeste")
        assert win.find()
        if not covered:                                     # prova que a medida enxerga a piscada
            monkeypatch.setattr(win, "_cover_for", lambda *_a: None)
        order, seen, stop = covering(api, win.hwnd), [], threading.Event()
        api.user32.GetDC.restype = ctypes.c_void_p
        dc = ctypes.c_void_p(api.user32.GetDC(None))

        def watch():
            while not stop.is_set():
                seen.append(tuple(ctypes.windll.gdi32.GetPixel(dc, x, y) for x, y in ((900, 500), (500, 500))))
        t = threading.Thread(target=watch)
        t.start()
        for _ in range(6):
            win.click(400, 300, jitter=0)
            time.sleep(0.15)
        stop.set()
        t.join()
        assert len(windows[1].got("clique")) == 6 and len(seen) > 20
        assert ({c for s in seen for c in s} == {0xFFFFFF}) is covered
        assert covering(api, win.hwnd) == order and not api.on_top(win.hwnd)
    finally:
        for w in windows:
            w.p.kill()
            w.p.wait()


@pytest.mark.parametrize("veiled", [True, False])
def test_rn127_the_game_is_not_seen_crossing_the_screen(scene, veiled, monkeypatch):
    """27/12: a cada clique o jogo aparecia por um instante onde a área de trabalho dela estava à mostra."""
    win, game, _hers, api = scene
    if not veiled:                                          # prova que a medida enxerga a passagem
        monkeypatch.setattr(win, "_veil", lambda _on: None)
    api.user32.GetDC.restype = ctypes.c_void_p
    dc, seen, stop = ctypes.c_void_p(api.user32.GetDC(None)), [], threading.Event()

    def watch():
        while not stop.is_set():
            seen.append(ctypes.windll.gdi32.GetPixel(dc, 320, 50))      # nada aqui; o jogo parado começa em 300,100
    t = threading.Thread(target=watch)
    t.start()
    time.sleep(0.2)
    for _ in range(4):
        win.click(400, 300, jitter=0)
        time.sleep(0.15)
    stop.set()
    t.join()
    assert len(game.got("clique")) == 4 and len(seen) > 20
    if not veiled and len(set(seen)) == 1:
        pytest.skip("máquina lenta: nenhuma olhada caiu durante a travessia")
    assert (len(set(seen)) == 1) is veiled, set(seen)
    win.release_all()
    assert not api.user32.GetWindowLongW(win.hwnd, -20) & 0x80000


def test_rn055_full_screen_game_is_not_covered_by_the_hud(scene):
    win, _game, hers, api = scene
    if api.user32.GetForegroundWindow() != hers.hwnd:
        pytest.skip("este Windows não deu a frente à janela de teste")
    assert not api.fullscreen_over(win.hwnd)
    w, h = api.user32.GetSystemMetrics(0), api.user32.GetSystemMetrics(1)
    api.user32.SetWindowPos(hers.hwnd, 0, 0, 0, w, h, 0x10)
    time.sleep(0.2)
    assert api.fullscreen_over(win.hwnd) and not api.fullscreen_over(hers.hwnd)
    api.flash_taskbar(win.hwnd)
    assert api.user32.GetForegroundWindow() == hers.hwnd


def test_rn127_game_on_top_of_everything_goes_back_to_the_top(scene):
    win, game, hers, api = scene
    for active in (hers.hwnd, game.hwnd):                   # à mostra no outro monitor, ou com ela no jogo
        api.show_quietly(game.hwnd)
        api.user32.SetForegroundWindow(active)
        time.sleep(0.2)
        front, order = api.user32.GetForegroundWindow(), covering(api, win.hwnd)
        game.lines.clear()
        win.click(400, 300, jitter=0)
        time.sleep(0.2)
        assert game.got("clique") == [(400, 300, 400, 300)]
        assert api.user32.GetForegroundWindow() == front and covering(api, win.hwnd) == order
        assert not api.on_top(win.hwnd) and not game.got("inativa")


def test_rn055_warning_shows_the_hud_without_taking_the_focus(scene):
    win, _game, hers, api = scene
    front = api.user32.GetForegroundWindow()
    api.user32.ShowWindow(win.hwnd, 7)                      # SW_SHOWMINNOACTIVE
    assert win.is_minimized() and api.show_quietly(win.hwnd)
    time.sleep(0.2)
    assert not win.is_minimized() and api.user32.GetForegroundWindow() == front
    assert not covering(api, win.hwnd) and not api.on_top(win.hwnd)


def test_rn127_her_own_click_during_the_slide_stays_in_her_window(scene):
    win, game, hers, api = scene
    if api.user32.GetForegroundWindow() != hers.hwnd:
        pytest.skip("este Windows não deu a frente à janela de teste")
    stop = threading.Event()

    def clicking():
        while not stop.is_set():
            api.send(api.mouse_input(0, 0, 0x2))
            time.sleep(0.004)
            api.send(api.mouse_input(0, 0, 0x4))
            time.sleep(0.004)
    t = threading.Thread(target=clicking)
    t.start()
    for _ in range(5):
        win.click(400, 300, jitter=0)
        time.sleep(0.1)
    stop.set()
    t.join()
    time.sleep(0.2)
    assert len(game.got("clique")) == 5 and not game.got("ativa")
    assert len(hers.got("clique")) > 10


def test_rn127_click_follows_a_moving_pointer(scene):
    win, game, _hers, api = scene
    stop = threading.Event()

    def moving():
        x, step = 40, 3
        while not stop.is_set():
            x += step
            step = -step if not 40 <= x <= 240 else step
            api.user32.SetCursorPos(x, 150)
            time.sleep(0.008)
    t = threading.Thread(target=moving)
    t.start()
    for _ in range(5):
        win.click(400, 300, jitter=0)
        time.sleep(0.1)
    stop.set()
    t.join()
    clicks = game.got("clique")
    assert len(clicks) == 5 and all(max(abs(c[0] - 400), abs(c[2] - 400)) < 25 for c in clicks)


def test_rn127_keys_and_wheel_reach_the_covered_game(scene):
    win, game, _hers, _api = scene
    win.hold("left", 0.05)
    win.scroll(200, 100, -2)
    time.sleep(0.2)
    assert game.got("tecla") == [(0x25,)] and game.got("roda") == [(200, 100)] and not game.got("ativa")


def test_rn129_capture_of_a_closed_game_is_not_a_crash(scene):
    from hpro.control.win import CaptureLost
    win, game, _hers, _api = scene
    assert win.capture().shape == (480, 640, 3)
    game.p.kill()
    game.p.wait()
    time.sleep(0.3)
    with pytest.raises(CaptureLost):
        win.capture()


def test_rn135_notes_the_keys_and_clicks_she_makes(scene):
    win, game, hers, api = scene
    watch = api.InputWatch(("space", "w", "5"), lambda: (100, 100, 200, 200))
    watch.start()
    time.sleep(0.2)
    for key in ("space", "5"):
        vk, sc, ext = api.KEYS[key]
        for up in (False, True):
            api.send(api.key_input(vk, sc, ext, up))
            time.sleep(0.06)
    for flag in (api.MOUSEEVENTF_LEFTDOWN, api.MOUSEEVENTF_LEFTUP):
        api.send(api.mouse_input(0, 0, flag))
        time.sleep(0.06)
    watch.stop()
    got = watch.take()
    assert [k for _, k, _ in got] == ["space", "5", ""] and got[-1][2] == (20, 50) and watch.take() == []


def test_rn015_drag_leaves_the_pointer_alone(scene):
    win, game, hers, api = scene
    before = api.cursor()
    win.drag((80, 300), (90, 60))
    time.sleep(0.3)
    (x0, y0, x1, y1), = game.got("clique")            # onde apertou e onde soltou
    assert max(abs(x0 - 80), abs(y0 - 300), abs(x1 - 90), abs(y1 - 60)) <= 4, game.lines
    assert api.cursor() == before


def test_rn154_a_really_frozen_window_is_noticed_and_closed(scene):
    """Congelada de verdade: o Windows acusa, a janela continua sendo achada e o programa é encerrado."""
    win, game, _hers, api = scene
    assert not win.hung() and not api.screen_locked()
    api.user32.PostMessageW(win.hwnd, 0x100, 0x7B, 0)        # F12: para de atender o Windows
    t_end = time.time() + 20
    while not win.hung() and time.time() < t_end:
        time.sleep(0.2)
    assert win.hung() and win.find() and win.hwnd == game.hwnd
    reading = threading.Thread(target=win._print, daemon=True)       # ler a tela dela pode prender quem pediu
    reading.start()
    assert win.end_game()
    reading.join(10)
    assert not reading.is_alive() and not win.exists() and not win.find()


# ---------------------------------------------------------------- cliques reais
@pytest.fixture
def real(scene):
    from hpro.control.win import GameWindow
    _, game, hers, api = scene
    win = GameWindow("JogoDeTeste")
    assert win.find()
    win.focus(force=True)
    time.sleep(0.3)
    assert win.in_front()
    game.lines.clear()
    yield win, game, hers, api
    win.release_all()


def test_rn163_real_clicks_keys_wheel_and_drag_land_where_they_should(real):
    win, game, hers, _ = real
    points = [(20, 20), (320, 240), (600, 450), (5, 470), (633, 8)]
    for at in points:
        win.click(*at, jitter=0)
        time.sleep(0.1)
    win.drag((100, 100), (300, 260))
    win.hold("1", 0.07)
    win.scroll(320, 240, -2)
    time.sleep(0.3)
    clicks = game.got("clique")
    assert len(clicks) == 6
    for (x, y), c in zip(points, clicks, strict=False):
        assert max(abs(c[0] - x), abs(c[1] - y), abs(c[2] - x), abs(c[3] - y)) <= 1
    assert max(abs(a - b) for a, b in zip(clicks[5], (100, 100, 300, 260), strict=True)) <= 1
    assert (0x31,) in game.got("tecla") and game.got("roda") and not hers.got("clique")


def test_rn163_something_always_on_top_changes_neither_reading_nor_clicks(real):
    """O teclado virtual e os avisos do Windows ficam por cima até do jogo que está na frente."""
    win, game, _, api = real
    clean = win.capture()
    notice = Window("aviso", 400, 200, 300, 200, 9)
    try:
        time.sleep(0.4)
        api.user32.SetWindowPos(notice.hwnd, -1, 0, 0, 0, 0, 0x0013)
        win.focus(force=True)
        time.sleep(0.3)
        assert api.owner_at(500, 300) == notice.hwnd and win.in_front()
        assert (win.capture() == clean).all()
        win.click(200, 200, jitter=0)
        time.sleep(0.2)
        assert game.got("clique") and not notice.got("clique")
        win.release_all()
        assert not api.on_top(win.hwnd)
    finally:
        notice.p.kill()
        notice.p.wait()


def test_rn163_she_goes_to_another_window_and_the_game_waits(real):
    from hpro.control.win import Elsewhere
    win, game, hers, api = real
    win.shy = True
    api.user32.SetForegroundWindow(hers.hwnd)
    time.sleep(0.3)
    for act in (lambda: win.click(100, 100), lambda: win.hold("1", 0.05), lambda: win.drag((10, 10), (50, 50))):
        with pytest.raises(Elsewhere):
            act()
    assert not game.got("clique") and not hers.got("clique") and api.user32.GetForegroundWindow() == hers.hwnd
    api.keep_awake(True, screen=True)
    api.keep_awake(False)
