"""O retrato vivo do jogo que fica no lugar dele enquanto a janela desliza para um clique (RN-127).

Sem isto, a cada clique aparecia o que estava atrás do jogo. A janela é do hPRO, não recebe foco nem aparece na barra de
tarefas, e o Windows desenha nela a imagem do jogo ao vivo (a mesma miniatura da barra de tarefas, em tamanho real)."""
from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes

from . import winapi as api

POPUP = 0x80000000                                   # WS_POPUP
QUIET = 0x08000000 | 0x00000080                      # WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW
SHOW, HIDE = 0x0010 | 0x0200 | 0x0040, 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0080


class _Thumbnail(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("flags", wintypes.DWORD), ("to", wintypes.RECT), ("source", wintypes.RECT),
                ("opacity", ctypes.c_ubyte), ("visible", wintypes.BOOL), ("client_only", wintypes.BOOL)]


class Cover:
    """Uma para cada janela de jogo. `hwnd` = 0: este Windows não deu a imagem, e o clique segue sem ela."""

    def __init__(self, game: int):
        self.game, self.hwnd = game, 0
        self._thumb = ctypes.c_ssize_t(0)
        self._size = (0, 0)
        ready = threading.Event()
        # a janela precisa de uma thread que atenda as mensagens dela
        threading.Thread(target=self._live, args=(ready,), daemon=True, name="hpro-retrato").start()
        ready.wait(2)

    def _live(self, ready: threading.Event) -> None:
        dwm = ctypes.windll.dwmapi
        hwnd = api.user32.CreateWindowExW(QUIET, "Static", "", POPUP, 0, 0, 1, 1, None, None, None, None)
        if hwnd and dwm.DwmRegisterThumbnail(wintypes.HWND(hwnd), wintypes.HWND(self.game),
                                             ctypes.byref(self._thumb)) == 0:
            self.hwnd = hwnd
        ready.set()
        msg = wintypes.MSG()
        while self.hwnd and api.user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            api.user32.DispatchMessageW(ctypes.byref(msg))

    def show(self, x: int, y: int, w: int, h: int) -> bool:
        """Aparece logo atrás do jogo, no mesmo lugar; quando ele sai, a imagem continua ali."""
        if not self.hwnd:
            return False
        if self._size != (w, h):
            # destino, opacidade, visível, só a área cliente
            p = _Thumbnail(0x1 | 0x4 | 0x8 | 0x10, wintypes.RECT(0, 0, w, h), wintypes.RECT(), 255, True, True)
            if ctypes.windll.dwmapi.DwmUpdateThumbnailProperties(self._thumb, ctypes.byref(p)) != 0:
                return False
            self._size = (w, h)
        ok = api.user32.SetWindowPos(self.hwnd, self.game, x, y, w, h, SHOW)
        self.painted()
        return bool(ok)

    def hide(self) -> None:
        self.painted()                               # o jogo já está de volta na tela
        api.user32.SetWindowPos(self.hwnd, 0, 0, 0, 0, 0, HIDE)

    @staticmethod
    def painted() -> None:
        """Espera o Windows desenhar o que mudou."""
        ctypes.windll.dwmapi.DwmFlush()

    def close(self) -> None:
        if self.hwnd:
            api.user32.PostMessageW(self.hwnd, 0x10, 0, 0)       # WM_CLOSE
            self.hwnd = 0
