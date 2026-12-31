"""O pedaço do Windows que o hPRO usa (ctypes puro): entrada, ponteiro, monitores e tempo sem mexer no PC.

Só declarações e funções soltas; quem conhece a janela do jogo é `win.py` (cliques reais) e `background.py`
(cliques injetados). Fora do Windows o módulo abre, para os testes, mas nada aqui funciona."""
from __future__ import annotations

import ctypes
import sys
import threading
import time
from ctypes import wintypes
from pathlib import PureWindowsPath

IS_WIN = sys.platform == "win32"

if IS_WIN:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # coordenadas em pixels reais
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass
    _HWND, _MSG = wintypes.HWND, wintypes.UINT
    user32.PostMessageW.argtypes = [_HWND, _MSG, ctypes.c_size_t, ctypes.c_ssize_t]
    user32.SendMessageTimeoutW.argtypes = [_HWND, _MSG, ctypes.c_size_t, ctypes.c_ssize_t, _MSG, _MSG,
                                           ctypes.POINTER(ctypes.c_size_t)]
    user32.SetWindowPos.argtypes = [_HWND, _HWND, *[ctypes.c_int] * 4, _MSG]
    user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                       *[ctypes.c_int] * 4, _HWND, wintypes.HMENU, wintypes.HINSTANCE, ctypes.c_void_p]
    user32.CreateWindowExW.restype = _HWND
    user32.GetWindow.argtypes, user32.GetWindow.restype = [_HWND, _MSG], _HWND

# ---------------------------------------------------------------- SendInput
INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_SCANCODE = 0x1, 0x2, 0x8
MOUSEEVENTF_MOVE, MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x1, 0x2, 0x4
MOUSEEVENTF_ABSOLUTE, MOUSEEVENTF_VIRTUALDESK = 0x8000, 0x4000

# tecla -> (virtual key, scan code, estendida)
KEYS = {
    "left": (0x25, 0x4B, True), "up": (0x26, 0x48, True), "right": (0x27, 0x4D, True),
    "down": (0x28, 0x50, True), "enter": (0x0D, 0x1C, False), "esc": (0x1B, 0x01, False),
    "space": (0x20, 0x39, False), "backspace": (0x08, 0x0E, False),
    ",": (0xBC, 0x33, False), ".": (0xBE, 0x34, False),          # as mesmas no teclado americano e no ABNT2
    **{c: (ord(c) - 32, row + i, False)
       for row, letters in ((0x10, "qwertyuiop"), (0x1E, "asdfghjkl"), (0x2C, "zxcvbnm"))
       for i, c in enumerate(letters)},
    **{str(d): (0x30 + d, 0x0B if d == 0 else d + 1, False) for d in range(10)},
}
VK_F = {f"F{i}": 0x6F + i for i in range(1, 13)}

ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _U(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("pad", ctypes.c_byte * 32)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


def send(*inputs: INPUT) -> None:
    arr = (INPUT * len(inputs))(*inputs)
    if user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT)) != len(inputs):
        raise OSError("o Windows recusou o comando de teclado ou mouse")


def wheel_input(amount: int) -> INPUT:
    i = INPUT(type=INPUT_MOUSE)
    i.u.mi = MOUSEINPUT(0, 0, ctypes.c_ulong(amount & 0xFFFFFFFF).value, 0x0800, 0, 0)
    return i


def key_input(vk: int, sc: int, ext: bool, up: bool) -> INPUT:
    flags = KEYEVENTF_SCANCODE | (KEYEVENTF_EXTENDEDKEY if ext else 0) | (KEYEVENTF_KEYUP if up else 0)
    i = INPUT(type=INPUT_KEYBOARD)
    i.u.ki = KEYBDINPUT(vk, sc, flags, 0, 0)
    return i


def mouse_input(x: int, y: int, flags: int) -> INPUT:
    i = INPUT(type=INPUT_MOUSE)
    i.u.mi = MOUSEINPUT(x, y, 0, flags, 0, 0)
    return i


def key_pressed(name: str) -> bool:
    """Tecla de parada (ex.: F8) apertada agora ou desde a última consulta.

    O segundo caso importa: na batalha e na pausa o bot olha a cada 0,25–1 s, e um toque rápido se perdia."""
    if not IS_WIN:
        return False
    vk = VK_F.get(name.upper()) or KEYS.get(name.lower(), (0,))[0]
    return bool(vk and user32.GetAsyncKeyState(vk) & 0x8001)


class InputWatch:
    """Anota as teclas e os cliques que ELA dá, enquanto grava um trajeto: (hora, tecla, ponto na tela do jogo).

    Só olha as teclas pedidas, e só com `inside` (o jogo na frente)."""

    def __init__(self, keys, inside=lambda: None):
        self.keys, self.inside = tuple(keys), inside
        self._got: list[tuple[float, str, tuple[int, int]]] = []
        self._stop = threading.Event()

    def start(self) -> None:
        if IS_WIN:
            self._stop.clear()
            threading.Thread(target=self._run, daemon=True, name="hpro-teclas").start()

    def stop(self) -> None:
        self._stop.set()

    def take(self) -> list[tuple[float, str, tuple[int, int]]]:
        got, self._got = self._got, []
        return got

    def _run(self) -> None:
        codes = {**{k: [KEYS[k][0]] for k in self.keys}, "": [0x01]}    # "" = botão esquerdo
        for k in codes:
            if k.isdigit():
                codes[k].append(0x60 + int(k))                          # o mesmo número no teclado numérico
        down = {k: True for k in codes}
        while not self._stop.is_set():
            for k, vk in codes.items():
                now = any(user32.GetAsyncKeyState(v) & 0x8000 for v in vk)
                if now and not down[k]:
                    rect = self.inside()                                 # (x, y, largura, altura) ou None
                    if rect is not None:
                        px, py = cursor()
                        at = px - rect[0], py - rect[1]
                        if k or (0 <= at[0] < rect[2] and 0 <= at[1] < rect[3]):
                            self._got.append((time.time(), k, at))
                down[k] = now
            time.sleep(0.01)


def idle_seconds() -> float:
    """Há quanto tempo ninguém mexe no teclado ou no mouse (do Windows inteiro)."""
    if not IS_WIN:
        return 0.0

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
    info = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO), 0)
    if not user32.GetLastInputInfo(ctypes.byref(info)):
        return 0.0
    now = ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF
    return ((now - info.dwTime) & 0xFFFFFFFF) / 1000


def program_of(hwnd: int) -> str:
    """O programa dono da janela, em minúsculas e sem “.exe” ('' se o Windows não disser)."""
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    k32 = ctypes.windll.kernel32
    k32.OpenProcess.restype = ctypes.c_void_p
    h = ctypes.c_void_p(k32.OpenProcess(0x1000, False, pid))             # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        size = wintypes.DWORD(1024)
        path = ctypes.create_unicode_buffer(size.value)
        ok = k32.QueryFullProcessImageNameW(h, 0, path, ctypes.byref(size))
    finally:
        k32.CloseHandle(h)
    return PureWindowsPath(path.value).stem.lower() if ok else ""


def screen_locked() -> bool:
    """A tela do Windows está bloqueada (ou é um aviso de administrador)? Aí a imagem do jogo pode parar sozinha."""
    if not IS_WIN:
        return False
    user32.OpenInputDesktop.restype = ctypes.c_void_p
    desk = user32.OpenInputDesktop(0, False, 0x0001)                     # DESKTOP_READOBJECTS
    if not desk:
        return True
    user32.CloseDesktop(ctypes.c_void_p(desk))
    front = user32.GetForegroundWindow()
    return bool(front) and program_of(front) == "lockapp"


def cursor() -> tuple[int, int]:
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def owner_at(x: int, y: int) -> int:
    """A janela (a de fora, inteira) que receberia um clique neste ponto da tela."""
    user32.WindowFromPoint.argtypes, user32.WindowFromPoint.restype = [wintypes.POINT], wintypes.HWND
    user32.GetAncestor.argtypes, user32.GetAncestor.restype = [wintypes.HWND, wintypes.UINT], wintypes.HWND
    hwnd = user32.WindowFromPoint(wintypes.POINT(x, y))
    return (user32.GetAncestor(hwnd, 2) or 0) if hwnd else 0             # GA_ROOT


def keep_awake(system: bool, screen: bool = False) -> None:
    """Pede ao Windows para não dormir (nem apagar a tela) enquanto esta thread viver; False = como era antes."""
    if IS_WIN:
        ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(0x80000000 | system | (2 if screen else 0)))


def on_top(hwnd: int) -> bool:
    """A janela está marcada como “sempre por cima”."""
    return bool(user32.GetWindowLongW(hwnd, -20) & 0x8)      # GWL_EXSTYLE, WS_EX_TOPMOST


def fullscreen_over(hwnd: int) -> bool:
    """A janela ativa ocupa o monitor inteiro (jogo, vídeo) em que `hwnd` está ou apareceria."""
    front = user32.GetForegroundWindow() if IS_WIN else 0
    if not front or front == hwnd:
        return False
    kind = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(front, kind, 64)
    if kind.value in ("Progman", "WorkerW"):                 # a área de trabalho
        return False
    user32.MonitorFromWindow.restype = wintypes.HMONITOR
    here, there = (user32.MonitorFromWindow(wintypes.HWND(h), 2) for h in (hwnd, front))       # o mais próximo
    m, r = MONITORINFO(ctypes.sizeof(MONITORINFO)), wintypes.RECT()
    if here != there or not user32.GetMonitorInfoW(wintypes.HMONITOR(here), ctypes.byref(m)):
        return False
    user32.GetWindowRect(front, ctypes.byref(r))
    s = m.rcMonitor
    return r.left <= s.left and r.top <= s.top and r.right >= s.right and r.bottom >= s.bottom


def flash_taskbar(hwnd: int) -> None:
    """O botão na barra de tarefas pisca até a janela ser aberta."""
    class FLASHWINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("hwnd", wintypes.HWND), ("dwFlags", wintypes.DWORD),
                    ("uCount", ctypes.c_uint), ("dwTimeout", wintypes.DWORD)]
    user32.FlashWindowEx(ctypes.byref(FLASHWINFO(ctypes.sizeof(FLASHWINFO), hwnd, 2 | 12, 0, 0)))


def show_quietly(hwnd: int) -> bool:
    """Desfaz o minimizado e põe por cima das outras, sem ativar. False = não é Windows."""
    if not IS_WIN:
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 4)                           # SW_SHOWNOACTIVATE
    for order in (-1, -2):                                   # “sempre por cima” e de volta: sobe sem precisar do foco
        user32.SetWindowPos(hwnd, order, 0, 0, 0, 0, 0x1 | 0x2 | 0x10)      # NOSIZE, NOMOVE, NOACTIVATE
    return True


def give_focus(hwnd: int) -> None:
    """Devolve a frente a uma janela sem apertar tecla nenhuma (só vale logo depois de tê-la perdido)."""
    front = user32.GetForegroundWindow()
    if not hwnd or front == hwnd or not user32.IsWindow(hwnd):
        return
    me = ctypes.windll.kernel32.GetCurrentThreadId()
    other = user32.GetWindowThreadProcessId(front, None)
    user32.AttachThreadInput(me, other, True)
    try:
        user32.SetForegroundWindow(hwnd)
    finally:
        user32.AttachThreadInput(me, other, False)


def key_lparam(scan: int, ext: bool, up: bool) -> int:
    """Detalhes da tecla no formato do Windows (repetição, código, estendida, solta)."""
    v = 1 | scan << 16 | int(ext) << 24 | (0xC0000000 if up else 0)
    return v - (1 << 32) if v >= 1 << 31 else v


def point_lparam(x: int, y: int) -> int:
    v = (y & 0xFFFF) << 16 | (x & 0xFFFF)
    return v - (1 << 32) if v >= 1 << 31 else v


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD)]


class BitmapHeader(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("w", wintypes.LONG), ("h", wintypes.LONG), ("planes", wintypes.WORD),
                ("bits", wintypes.WORD), ("rest", wintypes.DWORD * 6)]


# ---------------------------------------------------------------- monitores
def monitors() -> list[tuple[int, int, int, int]]:
    """Áreas de trabalho (left, top, right, bottom) de todos os monitores."""
    if not IS_WIN:
        return []
    out: list[tuple[int, int, int, int]] = []

    PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                              ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

    def cb(hmon, _hdc, _rect, _lp):
        mi = MONITORINFO(ctypes.sizeof(MONITORINFO))
        user32.GetMonitorInfoW(hmon, ctypes.byref(mi))
        r = mi.rcWork
        out.append((r.left, r.top, r.right, r.bottom))
        return True

    user32.EnumDisplayMonitors(0, 0, PROC(cb), 0)
    return out


def monitor_of(hwnd: int) -> tuple[int, int, int, int] | None:
    """Monitor (área de trabalho) onde está a maior parte da janela."""
    if not IS_WIN or not hwnd:
        return None
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    cx, cy = (r.left + r.right) // 2, (r.top + r.bottom) // 2
    for m in monitors():
        if m[0] <= cx < m[2] and m[1] <= cy < m[3]:
            return m
    return None
