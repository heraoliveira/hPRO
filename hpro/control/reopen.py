"""Fecha e abre o jogo de novo (RN-128): depois de horas aberto ele fica lento.

Quem lembra o usuário e a senha é o próprio jogo (“Remember Password”): o bot só clica no botão do
servidor. Se o login não estiver lembrado, avisa e deixa com a jogadora.
"""
from __future__ import annotations

import ctypes
import random
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

from ..vision.hud import party_hp
from ..vision.ocr import read_block

SERVERS = ("gold", "silver")
OPEN_S = 120.0             # do clique no executável até a tela de entrada
LOGIN_S = 180.0            # da tela de entrada até o mapa (pode haver fila)
CLICKS = 4                 # quantas vezes tenta o botão antes de concluir que o login não vai


def login_buttons(img: np.ndarray) -> dict[str, tuple[int, int]]:
    """Botões da tela de entrada: {"gold": (x, y), "silver": (x, y)}. Vazio = não é essa tela."""
    h, w = img.shape[:2]
    x0, y0 = int(0.2 * w), int(0.45 * h)               # com folga: a janela cresce com o GUI Scale
    out = {}
    for text, (x, y) in read_block(img[y0:int(0.97 * h), x0:int(0.8 * w)], 1.0 if w > 1600 else 1.5):
        t = text.lower().replace(" ", "")
        for s in SERVERS:
            if "login" in t and s in t:
                out[s] = (x0 + x, y0 + y)
    return out


def in_world(img: np.ndarray) -> bool:
    """A personagem já está no mapa: a equipe aparece no canto."""
    return any(hp is not None for hp in party_hp(img)[:1])


class Reopener:
    def __init__(self, win, exe: str, server: str, trace=print, stopped=lambda: False, clock=time.time,
                 sleep=time.sleep):
        self.win, self.exe, self.server, self.trace = win, exe, server, trace
        self.stopped, self.clock, self.sleep = stopped, clock, sleep

    def run(self) -> str:
        """"" = jogo reaberto e no mapa; senão, por que não deu ("parado" = mandaram parar)."""
        if not Path(self.exe).is_file():
            return f"não achei o jogo em {self.exe}"
        before = self.win.front_window()
        if not self.win.close_game():
            return "o jogo não fechou"
        self._pause(random.uniform(6, 15))
        if self.stopped():
            return "parado"
        self.launch()
        return self._enter(before)

    def launch(self) -> None:
        kw = {}
        if sys.platform == "win32" and self.win.background:
            kw["startupinfo"] = subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESHOWWINDOW, wShowWindow=4)
        subprocess.Popen([self.exe], cwd=str(Path(self.exe).parent), **kw)

    def _enter(self, before: int) -> str:
        t_end, opened, clicks, next_click, given = self.clock() + OPEN_S, False, 0, 0.0, False
        while self.clock() < t_end:
            if self.stopped():
                return "parado"
            self.sleep(1.0 if given or not self.win.background else 0.2)     # rápido até devolver a janela dela
            if not self.win.find() or self.win.client_rect()[2] < 200:
                continue
            if self.win.background and not given:         # o jogo abre tomando a frente: devolve para onde ela estava
                given = self.win.give_back(before)
            img = self._look()
            if img is None:
                continue
            buttons = login_buttons(img)
            if not buttons:
                if opened and in_world(img):
                    return ""
                continue
            if not opened:
                opened, t_end = True, self.clock() + LOGIN_S
            if self.clock() < next_click:
                continue
            if clicks >= CLICKS:
                return "o jogo não aceitou o login lembrado: entre você na conta"
            if self.server not in buttons:
                continue
            clicks, next_click = clicks + 1, self.clock() + 20
            self.trace(f"entrando no servidor {self.server} (tentativa {clicks})")
            self.sleep(random.uniform(0.6, 1.8))
            self._click(buttons[self.server])
        return "o jogo abriu mas não chegou ao mapa" if opened else "o jogo não abriu a tela de entrada"

    def _look(self) -> np.ndarray | None:
        try:
            return self.win.capture() if self.win.usable() else None
        except Exception as e:  # noqa: BLE001 - janela ainda se montando
            self.trace(f"abrindo: {e!r}")
            return None

    def _click(self, at: tuple[int, int]) -> None:
        from .win import Elsewhere
        try:
            self.win.click(*at)
        except Elsewhere:                        # ela está mexendo no mouse: tenta na próxima olhada
            self.trace("mouse em uso: o clique fica para depois")

    def _pause(self, seconds: float) -> None:
        t_end = self.clock() + seconds
        while self.clock() < t_end and not self.stopped():
            self.sleep(0.2)


def end_process(pid: int, ask, timeout: float = 15.0) -> bool:
    """Pede para fechar (`ask`), espera e, se não fechar, encerra só este processo."""
    k32 = ctypes.windll.kernel32
    k32.OpenProcess.restype = ctypes.c_void_p
    h = ctypes.c_void_p(k32.OpenProcess(0x00100001, False, pid))      # SYNCHRONIZE | TERMINATE
    if not h:
        return False
    try:
        ask()
        if k32.WaitForSingleObject(h, int(timeout * 1000)) == 0:
            return True
        k32.TerminateProcess(h, 1)
        return k32.WaitForSingleObject(h, 5000) == 0
    finally:
        k32.CloseHandle(h)
