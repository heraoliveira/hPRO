"""Controla o jogo atrás de outras janelas, sem encostar no mouse, no teclado nem no foco de quem usa o PC.

O teclado do jogo aceita comandos mandados só à janela dele. O clique não: a cada quadro o jogo pergunta ao Windows
onde está o ponteiro e converte para dentro da própria janela. Levar o ponteiro ao botão resolvia, mas ela perdia o
mouse por um instante e o clique dela podia cair no jogo. Aqui é o contrário: o ponteiro fica onde está e a janela do
jogo, transparente e no fundo de todas as outras, desliza por um instante até o botão ficar debaixo dele e volta
(RN-127). Nas batalhas nem isso: elas se jogam pelo teclado (RN-137)."""
from __future__ import annotations

import ctypes
import random
import time
from ctypes import wintypes

import cv2
import numpy as np

from . import winapi as api
from .cover import Cover
from .win import CaptureLost, Elsewhere, GameWindow

WM_KEYDOWN, WM_KEYUP, WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_MOUSEWHEEL = (
    0x100, 0x101, 0x200, 0x201, 0x202, 0x20A)
# “você está ativa”: o jogo ignora o teclado enquanto acha que não é a janela da frente
AWAKE = ((0x1C, 1), (0x86, 1), (0x06, 1), (0x07, 0))       # ACTIVATEAPP, NCACTIVATE, ACTIVATE, SETFOCUS
HWND_BOTTOM, HWND_TOPMOST, HWND_NOTOPMOST = 1, -1, -2
LAYERED = 0x00080000                                 # janela que aceita transparência
# só posição e ordem: sem mudar tamanho, sem ativar, sem mexer nas janelas-mãe e sem esperar o jogo responder
MOVE = 0x0001 | 0x0010 | 0x0200 | 0x0400 | 0x4000


class BackgroundWindow(GameWindow):
    background = True
    TOLERANCE = 6                                    # px entre o ponteiro e o ponto pedido (cabe folgado num botão)

    def __init__(self, title: str = ""):
        super().__init__(title)
        self._awake_at = 0.0
        self._was_front = False
        self._layered = False                        # o jogo está pronto para ficar transparente durante um clique
        self._cover: Cover | None = None             # o retrato do jogo que fica no lugar dele (cover.py)
        self._slow = 1.0                             # cliques que não pegam (jogo lento) ficam mais demorados

    def landed(self, ok: bool) -> None:
        self._slow = max(1.0, self._slow * 0.9) if ok else min(4.0, self._slow * 1.6)

    def usable(self) -> bool:
        return not self.is_minimized()

    def focus(self, force: bool = False) -> None:
        """Nunca toma a frente; só desfaz o minimizado, sem ativar."""
        if force and self.is_minimized():
            api.user32.ShowWindow(self.hwnd, 4)      # SW_SHOWNOACTIVATE

    def capture(self) -> np.ndarray:
        self._keep_held()
        img = self._print()
        if img is None:
            raise CaptureLost
        return img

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

    # ------------------------------------------------------------ comandos
    def _post(self, msg: int, wparam: int, lparam: int) -> None:
        if not api.user32.PostMessageW(self.hwnd, msg, wparam, lparam):
            raise OSError("a janela do jogo não aceitou o comando")

    def _awaken(self) -> None:
        if self.in_front():
            self._was_front = True
            return
        if self._was_front or time.time() - self._awake_at > 2.0:
            out = ctypes.c_size_t()
            for msg, on in AWAKE:                    # com prazo: se o jogo travar, o bot não trava junto
                api.user32.SendMessageTimeoutW(self.hwnd, msg, on, 0, 2, 500, ctypes.byref(out))
            self._was_front, self._awake_at = False, time.time()

    def _keep_held(self) -> None:
        """Ela saiu da janela do jogo no meio de um passo: o jogo soltou a tecla sozinho; aperta de novo."""
        if self._down and self._was_front and not self.in_front():
            self._awaken()
            for key in tuple(self._down):
                self._key(key, False)

    def _ready(self) -> None:
        if self.halted():
            raise Elsewhere
        self._awaken()

    def _key(self, key: str, up: bool) -> None:
        vk, sc, ext = api.KEYS[key]
        self._post(WM_KEYUP if up else WM_KEYDOWN, vk, api.key_lparam(sc, ext, up))

    # ------------------------------------------------------------ mouse
    def click(self, cx: int, cy: int, jitter: int = 2) -> None:
        cx += random.randint(-jitter, jitter)
        cy += random.randint(-jitter, jitter)
        at = api.point_lparam(cx, cy)

        def press(stay):
            self._post(WM_MOUSEMOVE, 0, at)
            stay(random.uniform(0.022, 0.030))
            self._post(WM_LBUTTONDOWN, 1, at)
            try:
                stay(random.uniform(0.028, 0.038))
            finally:
                self._post(WM_LBUTTONUP, 0, at)      # nunca deixa o botão apertado dentro do jogo
        self._slide(cx, cy, press)

    def drag(self, start: tuple[int, int], end: tuple[int, int]) -> None:
        """Arrasta de um ponto do jogo a outro: quem anda debaixo do ponteiro parado é a janela."""
        aim = list(start)

        def pull(stay):
            self._post(WM_MOUSEMOVE, 0, api.point_lparam(*aim))
            stay(0.04)
            self._post(WM_LBUTTONDOWN, 1, api.point_lparam(*aim))
            try:
                stay(0.10)
                for i in range(1, 9):
                    aim[:] = (round(start[k] + (end[k] - start[k]) * i / 8) for k in (0, 1))
                    self._post(WM_MOUSEMOVE, 1, api.point_lparam(*aim))
                    stay(0.03)
                stay(0.12)
            finally:
                self._post(WM_LBUTTONUP, 0, api.point_lparam(*aim))
        self._slide(*start, pull, aim)

    def scroll(self, cx: int, cy: int, notches: int) -> None:
        def turn(stay):
            self._post(WM_MOUSEMOVE, 0, api.point_lparam(cx, cy))
            stay(0.025)
            self._post(WM_MOUSEWHEEL, ((120 * notches) & 0xFFFF) << 16, api.point_lparam(*api.cursor()))
        self._slide(cx, cy, turn)

    def _slide(self, cx: int, cy: int, act, aim: list[int] | None = None) -> None:
        """Põe o ponto (cx, cy) do jogo debaixo do ponteiro dela, age e devolve a janela ao lugar e à ordem de antes.

        `aim`: o ponto muda durante a ação (arrastar)."""
        aim = aim or [cx, cy]
        self._ready()
        home = self._corner()
        x, y, w, h = self.client_rect()
        self._inside(cx, cy, w, h)
        edge = x - home[0], y - home[1]              # borda da janela, se houver
        above = api.user32.GetWindow(self.hwnd, 3)   # GW_HWNDPREV: quem estava logo acima
        top = api.on_top(self.hwnd)

        def follow() -> bool:
            """A janela acompanha o ponteiro; True = o ponto já está debaixo dele."""
            px, py = api.cursor()
            want = px - aim[0] - edge[0], py - aim[1] - edge[1]
            now = self._corner()
            if now != want:
                self._place(HWND_BOTTOM, *want)
            return max(abs(now[0] - want[0]), abs(now[1] - want[1])) <= self.TOLERANCE

        def stay(seconds: float) -> None:
            t_end = time.perf_counter() + seconds * self._slow
            while time.perf_counter() < t_end:
                if self.halted():                    # Parar no meio: o que está apertado é solto e o resto não sai
                    raise Elsewhere
                follow()
                time.sleep(0.002)
        cover = self._cover_for(x, y, w, h)
        try:
            if cover:
                self._veil(True)                     # o retrato já está no lugar: ninguém vê o jogo atravessar a tela
            self._settle(follow)
            act(stay)
            stay(0.022)                              # o jogo lê o ponteiro uma vez por quadro
        finally:
            if cover and not top:                    # logo atrás do retrato: o lugar exato de antes
                self._place(cover.hwnd, *home)
            elif top or not above or api.on_top(above):  # não havia janela comum por cima: volta a ser a primeira
                self._place(HWND_TOPMOST, *home)
                if not top:
                    self._place(HWND_NOTOPMOST, *home)
            else:
                self._place(above, *home)
            if cover:
                try:
                    self._back(home)
                finally:
                    self._veil(False)
                    cover.hide()                     # mesmo com o jogo fechado: o retrato não pode ficar na tela

    def _veil(self, on: bool) -> None:
        """Deixa a janela do jogo transparente (ou de volta ao normal). O retrato e a leitura da tela não mudam."""
        if on and not self._layered:
            old = api.user32.GetWindowLongW(self.hwnd, -20)              # GWL_EXSTYLE
            api.user32.SetWindowLongW(self.hwnd, -20, old | LAYERED)
            self._layered = True
        if self._layered:
            api.user32.SetLayeredWindowAttributes(self.hwnd, 0, 0 if on else 255, 2)     # LWA_ALPHA

    def release_all(self) -> None:
        super().release_all()
        if self._layered:                            # a caça acabou: o jogo volta a ser uma janela comum
            self._veil(False)
            self._layered = False
            old = api.user32.GetWindowLongW(self.hwnd, -20)
            api.user32.SetWindowLongW(self.hwnd, -20, old & ~LAYERED)

    def find(self) -> bool:
        before = self.hwnd
        found = super().find()
        if self.hwnd != before:                      # o jogo foi reaberto: é outra janela
            self._layered = False
        return found

    def _cover_for(self, x: int, y: int, w: int, h: int) -> Cover | None:
        """Deixa o retrato no lugar do jogo. None = não deu (o clique segue, com uma piscada)."""
        if self._cover is None or self._cover.game != self.hwnd:
            if self._cover:
                self._cover.close()
            self._cover = Cover(self.hwnd)
        return self._cover if self._cover.show(x, y, w, h) else None

    def _back(self, home: tuple[int, int], limit: float = 0.3) -> None:
        """Espera o jogo chegar de volta: só então o retrato pode sair."""
        t_end = time.perf_counter() + limit
        while self._corner() != home and time.perf_counter() < t_end:
            time.sleep(0.002)

    @staticmethod
    def _settle(follow, limit: float = 1.5) -> None:
        """Espera a janela alcançar o ponteiro. Com o mouse voando pela tela, desiste e tenta na próxima olhada."""
        t_end = time.perf_counter() + limit
        while not follow():
            if time.perf_counter() > t_end:
                raise Elsewhere
            time.sleep(0.002)

    def _corner(self) -> tuple[int, int]:
        r = wintypes.RECT()
        if not api.user32.GetWindowRect(self.hwnd, ctypes.byref(r)):
            raise CaptureLost
        return r.left, r.top

    def _place(self, after: int, x: int, y: int) -> None:
        api.user32.SetWindowPos(self.hwnd, after, x, y, 0, 0, MOVE)
