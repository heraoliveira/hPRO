"""A janela do jogo: achar, capturar, teclado e mouse.

É a única porta de saída das entradas: quem decide (batalha, caminhada, trajetos) chama `key_down`, `hold`, `click`,
`drag` ou `scroll`, e só aqui e em background.py se fala com o Windows. Tudo o que é apertado é solto, mesmo com erro no
meio, e nada é apertado depois de Parar nem fora da janela do jogo (RN-136).

Dois jeitos de jogar (RN-127), com os mesmos métodos: `GameWindow` usa o teclado e o mouse de verdade, que só chegam à
janela ativa; `BackgroundWindow` (background.py) manda os comandos só para a janela do jogo, mesmo coberta."""
from __future__ import annotations

import ctypes
import os
import random
import threading
import time
from ctypes import wintypes

import cv2
import numpy as np

from . import winapi as api
from .keytimer import KeyTimer


class Elsewhere(Exception):
    """Não é hora de apertar nada: a jogadora está em outra janela, mandou parar, ou o ponto não está no jogo."""


class CaptureLost(Exception):
    """O Windows não entregou a imagem do jogo (jogo fechado, tela bloqueada, aviso de administrador)."""


class GameWindow:
    background = False
    process = None                           # o jogo, quando foi o hPRO que abriu

    def __init__(self, title: str = ""):
        self.title = title
        self.hwnd = 0
        self.shy = False                     # True: nunca toma o lugar da janela que ela está usando
        self.halted = lambda: False          # o bot diz se a jogadora mandou parar
        self._timer = KeyTimer(self._time_up)
        self._down: set[str] = set()         # teclas que o hPRO está segurando
        self._button = False                 # ... e o botão do mouse
        self._lifted = False                 # o jogo está por cima de tudo, porque algo o cobria
        self._shots = threading.local()      # uma captura (mss) por thread — ver capture()

    def find(self) -> bool:
        if not api.IS_WIN:
            return False
        found: list[int] = []
        name = self.title.lower()
        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def cb(hwnd, _):
            if api.user32.IsWindowVisible(hwnd):
                n = api.user32.GetWindowTextLengthW(hwnd)
                buf = ctypes.create_unicode_buffer(n + 1)
                api.user32.GetWindowTextW(hwnd, buf, n + 1)
                # o título não basta: uma pasta ou página com o nome do jogo seria clicada, ou fechada, no lugar dele
                if name in buf.value.lower() and api.program_of(hwnd) == name:
                    found.append(hwnd)
            return True

        api.user32.EnumWindows(WNDENUMPROC(cb), 0)
        # congelada, o Windows põe uma cópia no lugar e esconde a verdadeira: continua sendo ela
        # com duas cópias abertas, continua na que já usava: a outra pode estar parada na entrada
        self.hwnd = self.hwnd if self.hwnd in found else found[0] if found else self.hwnd if self.hung() else 0
        return bool(self.hwnd)

    def client_rect(self) -> tuple[int, int, int, int]:
        """(left, top, width, height) da área cliente em coordenadas de tela."""
        r = wintypes.RECT()
        api.user32.GetClientRect(self.hwnd, ctypes.byref(r))
        pt = wintypes.POINT(0, 0)
        api.user32.ClientToScreen(self.hwnd, ctypes.byref(pt))
        return pt.x, pt.y, r.right - r.left, r.bottom - r.top

    def exists(self) -> bool:
        return not api.IS_WIN or bool(api.user32.IsWindow(self.hwnd))

    def hung(self) -> bool:
        """O Windows considera que a janela parou de responder?"""
        return api.IS_WIN and bool(self.hwnd) and bool(api.user32.IsHungAppWindow(self.hwnd))

    def is_minimized(self) -> bool:
        return bool(api.user32.IsIconic(self.hwnd))

    def _print(self) -> np.ndarray | None:
        """A imagem que a janela desenhou, mesmo com outras por cima (PrintWindow)."""
        gdi = ctypes.windll.gdi32
        ptr = ctypes.c_void_p
        for f in (api.user32.GetDC, gdi.CreateCompatibleDC, gdi.CreateCompatibleBitmap, gdi.SelectObject):
            f.restype = ptr
        _, _, w, h = self.client_rect()
        w, h = max(w, 1), max(h, 1)
        hwnd = ptr(self.hwnd)
        dc = ptr(api.user32.GetDC(hwnd))
        mem = ptr(gdi.CreateCompatibleDC(dc))
        bmp = ptr(gdi.CreateCompatibleBitmap(dc, w, h))
        try:
            old = ptr(gdi.SelectObject(mem, bmp))
            ok = api.user32.PrintWindow(hwnd, mem, 3)    # só a área cliente, com o que a placa de vídeo desenhou
            gdi.SelectObject(mem, old)
            head = api.BitmapHeader(ctypes.sizeof(api.BitmapHeader), w, -h, 1, 32)
            buf = np.empty((h, w, 4), np.uint8)
            rows = gdi.GetDIBits(mem, bmp, 0, h, buf.ctypes.data_as(ptr), ctypes.byref(head), 0)
        finally:
            gdi.DeleteObject(bmp)
            gdi.DeleteDC(mem)
            api.user32.ReleaseDC(hwnd, dc)
        return cv2.cvtColor(buf, cv2.COLOR_BGRA2BGR) if ok and rows == h else None

    def capture(self) -> np.ndarray:
        """A imagem BGR da área cliente (a janela não pode estar minimizada).

        Pedida à própria janela: um aviso do Windows ou o teclado virtual por cima não entram na leitura (RN-163)."""
        img = self._print()
        return img if img is not None and img.any() else self._photograph()

    def _photograph(self) -> np.ndarray:
        """O que está na tela, naquele lugar: para quando a janela não entrega a imagem dela."""
        import mss
        # no Windows a captura usa um recurso (DC) que morre com a thread que o criou: guardada numa thread
        # e usada em outra, falhava calada
        sct = getattr(self._shots, "sct", None)
        if sct is None:
            sct = self._shots.sct = mss.mss()
        x, y, w, h = self.client_rect()
        area = {"left": x, "top": y, "width": max(w, 1), "height": max(h, 1)}
        try:
            shot = sct.grab(area)
        except mss.ScreenShotError:              # bloqueio de tela, aviso do Windows: o recurso morre; pega outro
            time.sleep(0.1)
            sct = self._shots.sct = mss.mss()
            try:
                shot = sct.grab(area)
            except mss.ScreenShotError as e:
                raise CaptureLost from e
        return cv2.cvtColor(np.asarray(shot), cv2.COLOR_BGRA2BGR)

    def in_front(self) -> bool:
        """O jogo é a janela ativa (nada do Windows por cima dele na captura)."""
        return not api.IS_WIN or api.user32.GetForegroundWindow() == self.hwnd

    def usable(self) -> bool:
        """Dá para ler a tela e jogar agora."""
        return self.in_front()

    def front_window(self) -> int:
        """A janela que ela está usando agora."""
        return api.user32.GetForegroundWindow() if api.IS_WIN else 0

    def give_back(self, hwnd: int) -> bool:
        """O jogo acabou de tomar a frente: devolve a ela a janela que estava usando. True = devolveu."""
        if not self.in_front():
            return False
        api.give_focus(hwnd)
        return not self.in_front()

    def close_game(self) -> bool:
        """Fecha o jogo como quem clica no X; só encerra à força se ele não responder."""
        done = self.end_game()
        if done:
            self.hwnd = 0
        return done

    def end_game(self) -> bool:
        """O mesmo, sem esquecer a janela: pode ser chamado de outra thread, com o bot no meio de uma leitura."""
        from .reopen import end_process
        pid = wintypes.DWORD()
        api.user32.GetWindowThreadProcessId(self.hwnd, ctypes.byref(pid))
        hwnd = self.hwnd
        return bool(pid.value) and end_process(pid.value, lambda: api.user32.PostMessageW(hwnd, 0x10, 0, 0))

    def landed(self, ok: bool) -> None:
        """O bot conta se o último clique teve efeito no jogo."""

    def hud_in_front(self) -> bool:
        """A janela ativa é do próprio hPRO."""
        if not api.IS_WIN:
            return False
        pid = wintypes.DWORD()
        api.user32.GetWindowThreadProcessId(api.user32.GetForegroundWindow(), ctypes.byref(pid))
        return pid.value == os.getpid()

    def focus(self, force: bool = False) -> None:
        if api.user32.GetForegroundWindow() != self.hwnd:
            if self.shy and not force:
                raise Elsewhere
            if self.is_minimized():
                api.user32.ShowWindow(self.hwnd, 9)      # SW_RESTORE
            # truque do ALT para o Windows permitir trocar o foco
            api.send(api.key_input(0x12, 0x38, False, False))
            try:
                api.user32.SetForegroundWindow(self.hwnd)
            finally:
                api.send(api.key_input(0x12, 0x38, False, True))
            time.sleep(0.08)
            if force and not self.in_front():        # o Discord aberto na frente fazia o Windows recusar
                api.give_focus(self.hwnd)
                time.sleep(0.08)
            if force and not self.in_front():        # como ela faria pela barra de tarefas: minimiza e abre
                api.user32.ShowWindow(self.hwnd, 6)
                api.user32.ShowWindow(self.hwnd, 9)
                time.sleep(0.3)
            if not force and not self.in_front():
                raise Elsewhere("o Windows não deixou o jogo vir para a frente")

    def _ready(self) -> None:
        """Antes de apertar qualquer coisa: ninguém mandou parar, e o jogo está em condições de receber."""
        if self.halted():
            raise Elsewhere
        self.focus()

    # ------------------------------------------------------------ teclado
    def key_down(self, key: str) -> None:
        self._ready()
        self._timer.cancel()
        self._key(key, False)
        self._down.add(key)

    def key_until(self, key: str, t: float) -> None:
        """Solta `key` na hora `t` (time.time()), aconteça o que acontecer: a captura seguinte pode demorar."""
        self._timer.at(t, key)

    def key_up(self, key: str) -> None:
        self._timer.cancel()
        self._down.discard(key)
        try:
            self._key(key, True)
        except OSError:                      # o jogo fechou: não há onde soltar, e o erro que importa é outro
            pass

    def _time_up(self, key: str) -> None:
        self._down.discard(key)
        try:
            self._key(key, True)
        except OSError:
            pass

    def _key(self, key: str, up: bool) -> None:
        vk, sc, ext = api.KEYS[key]
        api.send(api.key_input(vk, sc, ext, up))

    def release_all(self) -> None:
        """Solta o que o hPRO estiver segurando. Para as paradas; nunca dá erro."""
        for key in tuple(self._down):
            self.key_up(key)
        if self._button:
            self._button_up()
        self.lower()

    def hold(self, key: str, seconds: float) -> None:
        self.key_down(key)
        try:
            time.sleep(seconds)
        finally:
            self.key_up(key)

    def escape(self) -> None:
        """Esc para largar o que o bot deixou escrito: a única tecla que ainda sai depois de Parar (RN-136).

        Não toma a frente: se ela está em outra janela, Elsewhere."""
        halted, self.halted = self.halted, lambda: False
        try:
            self.hold("esc", 0.06)
        finally:
            self.halted = halted

    # ------------------------------------------------------------ mouse
    def scroll(self, cx: int, cy: int, notches: int) -> None:
        """Roda a rodinha do mouse sobre um ponto da área cliente (negativo = para baixo)."""
        self._ready()
        x, y, w, h = self.client_rect()
        self._inside(cx, cy, w, h)
        self._uncover(x + cx, y + cy)
        api.user32.SetCursorPos(x + cx, y + cy)
        time.sleep(0.05)
        api.send(api.wheel_input(120 * notches))

    def click(self, cx: int, cy: int, jitter: int = 2) -> None:
        """Clique em coordenadas da área cliente (pixels da captura)."""
        cx += random.randint(-jitter, jitter)
        cy += random.randint(-jitter, jitter)
        self._ready()
        self._mouse(cx, cy)
        time.sleep(random.uniform(0.03, 0.06))
        self._button_down(cx, cy)
        try:
            time.sleep(random.uniform(0.04, 0.08))
            self._mouse(cx, cy)
        finally:
            self._button_up()

    def drag(self, start: tuple[int, int], end: tuple[int, int]) -> None:
        """Arrasta de um ponto da área cliente a outro."""
        self._ready()
        self._mouse(*start)
        time.sleep(0.05)
        self._button_down(*start)
        try:
            time.sleep(0.1)
            for i in range(1, 9):
                self._mouse(*(round(start[k] + (end[k] - start[k]) * i / 8) for k in (0, 1)))
                time.sleep(0.03)
            time.sleep(0.12)
        finally:
            self._button_up()                # interrompido no meio, solta onde está, e não no destino

    def _button_down(self, cx: int, cy: int) -> None:
        # mandou parar, ou trocou de janela enquanto o ponteiro ia (o clique cairia na dela)
        if self.halted() or not self.in_front():
            raise Elsewhere
        x, y, _, _ = self.client_rect()
        self._uncover(x + cx, y + cy)
        self._mouse(cx, cy, api.MOUSEEVENTF_LEFTDOWN)
        self._button = True

    def _button_up(self) -> None:
        self._button = False
        try:
            api.send(api.mouse_input(0, 0, api.MOUSEEVENTF_LEFTUP))
        except OSError:                      # como em key_up: soltar nunca esconde o erro que importa
            pass

    def _uncover(self, x: int, y: int) -> None:
        """Uma janela que fica “sempre por cima” (aviso, teclado virtual) cobre este ponto? O clique cairia nela, mesmo
        com o jogo na frente. O jogo passa por cima de todas enquanto ela não usar outra coisa (RN-163)."""
        if api.owner_at(x, y) == self.hwnd:
            return
        self._lifted = True
        api.user32.SetWindowPos(self.hwnd, -1, 0, 0, 0, 0, 0x0013)       # TOPMOST, sem mover nem ativar
        time.sleep(0.05)
        if api.owner_at(x, y) != self.hwnd:
            raise Elsewhere("há outra janela por cima do jogo neste ponto: não cliquei")

    def lower(self) -> None:
        """O jogo volta a ser uma janela comum."""
        if self._lifted:
            self._lifted = False
            api.user32.SetWindowPos(self.hwnd, -2, 0, 0, 0, 0, 0x0013)       # NOTOPMOST

    @staticmethod
    def _inside(cx: int, cy: int, w: int, h: int) -> None:
        """O ponto está na janela do jogo como ela é agora? Fora dela, o clique cairia em outro programa."""
        if not (0 <= cx < w and 0 <= cy < h):
            raise Elsewhere(f"ponto {cx},{cy} fora da janela do jogo ({w}x{h}): não cliquei")

    def _mouse(self, cx: int, cy: int, button: int = 0) -> None:
        """Leva o ponteiro ao ponto e, com `button`, aperta, nas coordenadas de todos os monitores."""
        x, y, w, h = self.client_rect()
        self._inside(cx, cy, w, h)
        vx, vy = api.user32.GetSystemMetrics(76), api.user32.GetSystemMetrics(77)
        vw, vh = api.user32.GetSystemMetrics(78), api.user32.GetSystemMetrics(79)
        nx = int((x + cx - vx) * 65535 / max(vw - 1, 1))
        ny = int((y + cy - vy) * 65535 / max(vh - 1, 1))
        flags = api.MOUSEEVENTF_MOVE | api.MOUSEEVENTF_ABSOLUTE | api.MOUSEEVENTF_VIRTUALDESK
        api.send(api.mouse_input(nx, ny, flags | button))


def make_window(title: str, mode: str) -> GameWindow:
    from .background import BackgroundWindow
    return BackgroundWindow(title) if mode == "background" else GameWindow(title)


def other_monitor(title: str) -> tuple[int, int, int, int] | None:
    """Um monitor diferente do que tem a janela do jogo (para o HUD não cobrir a captura)."""
    w = GameWindow(title)
    game = api.monitor_of(w.hwnd) if w.find() else None
    mons = api.monitors()
    others = [m for m in mons if m != game]
    return others[0] if others and game else None
