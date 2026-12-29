"""Fecha e abre o jogo de novo: depois de horas aberto ele fica lento (RN-128), e às vezes fecha sozinho (RN-153).

Quem lembra o usuário e a senha é o próprio jogo (“Remember Password”): o bot só clica no botão do
servidor.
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
from .winapi import idle_seconds

SERVERS = ("gold", "silver")
OPEN_S = 120.0             # do clique no executável até a tela de entrada
MISSING = "não achei o jogo"
LOGIN_S = 180.0            # da tela de entrada até o mapa (pode haver fila)
ALONE_S = 10.0             # sem ninguém mexer no PC por isso, o jogo pode vir para a frente (cliques reais)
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
        self.hers = False                         # continuou de um jogo que não foi o hPRO que abriu

    def run(self, keep: bool = False, closed_s: float = 0.0, opening=lambda: None) -> str:
        """"" = jogo reaberto e no mapa; senão, por que não deu ("parado" = mandaram parar).

        `keep`: se o jogo já está aberto (ela abriu, ou a reabertura parou no meio), continua dele em vez de fechar.
        `closed_s`: quanto tempo o jogo fica fechado (0 = só o bastante para ele sair). `opening`: avisa que acabou."""
        if not Path(self.exe).is_file():
            return f"{MISSING} em {self.exe}"
        before = self.win.front_window()
        is_open = self.win.find()                 # pode já ter fechado sozinho: aí não há o que fechar
        if keep and (is_open or self._launching()):
            return self._enter(before, joined=True)
        if is_open and not self.win.close_game():
            return "o jogo não fechou"
        if not is_open and self._launching():     # abriu na tentativa anterior e nunca mostrou a janela
            self.win.process.kill()
        self._pause(closed_s or random.uniform(6, 15), bool(closed_s))
        if self.stopped():
            return "parado"
        opening()
        before = self.win.front_window()          # a que ela usa agora, e não a de minutos atrás
        if closed_s and self.win.find():          # ela mesma abriu na espera: uma segunda cópia, nunca
            return self._enter(before, joined=True)
        try:
            self.launch()
        except OSError as e:
            return f"o Windows não abriu o jogo ({e})"
        return self._enter(before)

    def _launching(self) -> bool:
        """O jogo que o bot abriu ainda está rodando?"""
        p = self.win.process
        return p is not None and p.poll() is None

    def launch(self) -> None:
        kw = {}
        if sys.platform == "win32" and self.win.background:
            kw["startupinfo"] = subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESHOWWINDOW, wShowWindow=4)
        self.win.process = subprocess.Popen([self.exe], cwd=str(Path(self.exe).parent), **kw)

    def _enter(self, before: int, joined: bool = False) -> str:
        """Da janela aparecendo até o mapa. `joined`: o jogo já estava aberto, talvez até no mapa."""
        self.hers = joined and not self._launching()
        t_end, opened, clicks, next_click, given = self.clock() + OPEN_S, False, 0, 0.0, joined
        while self.clock() < t_end:
            if self.stopped():
                return "parado"
            self.sleep(1.0 if given or not self.win.background else 0.2)     # rápido até devolver a janela dela
            if not self.win.find() or self.win.client_rect()[2] < 200:
                continue
            if not self.win.background and not self.win.usable() and idle_seconds() >= ALONE_S:
                self.win.focus(force=True)               # cliques reais: atrás de outra janela não há o que ler
            if self.win.background and not given:         # o jogo abre tomando a frente: devolve para onde ela estava
                given = self.win.give_back(before)
            img = self._look()
            if img is None:
                continue
            buttons = login_buttons(img)
            if not buttons:
                if (opened or joined) and in_world(img):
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

    def _pause(self, seconds: float, unless_open: bool = False) -> None:
        """`unless_open`: acaba antes se o jogo aparecer."""
        t_end = self.clock() + seconds
        look = self.clock() + 5                   # logo depois de fechar, a janela antiga ainda pode estar saindo
        while self.clock() < t_end and not self.stopped():
            if unless_open and self.clock() >= look:
                if self.win.find():
                    return
                look = self.clock() + 1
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
