"""Janela do Windows que se comporta como o jogo (roda num processo à parte; ver test_windows.py).

`python janela_de_teste.py TITULO x y largura altura [cor]`: a cada quadro (16 ms) atende as mensagens e pergunta ao
Windows onde está o ponteiro, como o Unity faz. Cada clique sai na tela como `clique X Y`, com o ponto visto **pelo
ponteiro**, não o que veio na mensagem; tecla sai como `tecla N`, rodinha como `roda X Y` e ganhar a frente como
`ativa`. A tecla F12 a congela: ela para de atender o Windows, como um jogo travado."""
import ctypes
import sys
import time
from ctypes import wintypes

user32 = ctypes.WinDLL("user32")
ctypes.windll.shcore.SetProcessDpiAwareness(2)
PROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t)
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                   *[ctypes.c_int] * 4, wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE,
                                   ctypes.c_void_p]


class WNDCLASS(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("proc", PROC), ("cls", ctypes.c_int), ("wnd", ctypes.c_int),
                ("inst", wintypes.HINSTANCE), ("icon", wintypes.HANDLE), ("cursor", wintypes.HANDLE),
                ("brush", wintypes.HANDLE), ("menu", wintypes.LPCWSTR), ("name", wintypes.LPCWSTR)]


pressed: list[str] = []


def handle(hwnd, msg, w, lp):
    if msg == 0x201:
        pressed.append("desce")
    elif msg == 0x202:
        pressed.append("sobe")
    elif msg == 0x20A:
        pressed.append("roda")
    elif msg == 0x100:
        print("tecla", w, flush=True)
        if w == 0x7B:
            time.sleep(600)
    elif msg == 0x02:
        sys.exit(0)
    return user32.DefWindowProcW(hwnd, msg, w, lp)


def main() -> None:
    title, (x, y, w, h) = sys.argv[1], map(int, sys.argv[2:6])
    color = int(sys.argv[6]) if len(sys.argv) > 6 else 6         # 6 = branca, 9 = preta
    proc = PROC(handle)
    cls = WNDCLASS(proc=proc, name="UnityWndClass" if title == "JogoDeTeste" else "OutraJanela", brush=color)
    user32.RegisterClassW(ctypes.byref(cls))
    hwnd = user32.CreateWindowExW(0, cls.name, title, 0x94000000, x, y, w, h, None, None, None, None)
    print("janela", hwnd, flush=True)
    msg, pt, down, front = wintypes.MSG(), wintypes.POINT(), None, False
    while True:
        while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        user32.GetCursorPos(ctypes.byref(pt))
        user32.ScreenToClient(wintypes.HWND(hwnd), ctypes.byref(pt))
        for what in pressed:
            if what == "desce":
                down = pt.x, pt.y
            elif what == "sobe" and down:
                print("clique", *down, pt.x, pt.y, flush=True)
            elif what == "roda":
                print("roda", pt.x, pt.y, flush=True)
        pressed.clear()
        if front != (user32.GetForegroundWindow() == hwnd):
            front = not front
            print("ativa" if front else "inativa", flush=True)
        time.sleep(0.016)


if __name__ == "__main__":
    main()
