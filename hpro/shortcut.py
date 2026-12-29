"""O hPRO como programa do Windows: ícone próprio, atalho no menu Iniciar e uma janela só (RN-161).

O atalho abre o `pythonw` desta pasta. A “identidade” (APP_ID) é a mesma no atalho e na janela: é por ela que o Windows
junta os dois na barra de tarefas e deixa fixar. `python -m hpro.shortcut` cria o atalho (o instalar.bat faz isso)."""
from __future__ import annotations

import ctypes
import os
import sys
import time
import uuid
from pathlib import Path

from . import calibration
from .files import read_text, write_atomic

IS_WIN = sys.platform == "win32"
APP_ID = "heraoliveira.hPRO"
ROOT = Path(__file__).resolve().parent.parent
ICON = Path(__file__).resolve().parent / "assets" / "hpro.ico"
WAIT_S = 20.0                     # o que fechou para atualizar ainda pode estar saindo
_mutex = None


def claim_taskbar() -> None:
    """Sem isto, a barra de tarefas mostra o hPRO como “Python”."""
    if IS_WIN:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)


# ---------------------------------------------------------------- uma janela só
def only_one(name: str = APP_ID, wait: float = WAIT_S) -> bool:
    """False = já há um hPRO aberto, e a janela dele foi para a frente."""
    global _mutex
    if not IS_WIN:
        return True
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.restype, k.CreateMutexW.argtypes = ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    t_end = time.time() + wait
    while True:
        h = k.CreateMutexW(None, 0, name)
        if h and ctypes.get_last_error() != 183:     # 183 = já existe
            _mutex = h
            return True
        if h:
            k.CloseHandle(h)
        if _show_open_one():
            return False
        if time.time() > t_end:                      # preso sem janela: não impede de abrir
            return True
        time.sleep(0.3)


def leave() -> None:
    """Deixa o próximo abrir."""
    global _mutex
    if _mutex:
        k = ctypes.WinDLL("kernel32")
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        k.CloseHandle(_mutex)
        _mutex = None


def _show_open_one() -> bool:
    from ctypes import wintypes
    u, found = ctypes.WinDLL("user32"), []
    u.IsWindowVisible.argtypes = u.IsIconic.argtypes = u.SetForegroundWindow.argtypes = [wintypes.HWND]
    u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    u.GetWindowTextW.argtypes = u.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]

    @ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HWND, wintypes.LPARAM)
    def look(hwnd, _):
        title, kind = ctypes.create_unicode_buffer(80), ctypes.create_unicode_buffer(80)
        u.GetWindowTextW(hwnd, title, 80)
        u.GetClassNameW(hwnd, kind, 80)
        if title.value.startswith("hPRO ") and kind.value == "TkTopLevel" and u.IsWindowVisible(hwnd):
            found.append(hwnd)
        return 1
    u.EnumWindows(look, 0)
    if found:
        if u.IsIconic(found[0]):
            u.ShowWindow(found[0], 9)                # SW_RESTORE
        u.SetForegroundWindow(found[0])
    return bool(found)


# ---------------------------------------------------------------- o atalho
def place() -> Path:
    return Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/hPRO.lnk"


def keep(trace=print, lnk: Path | None = None) -> bool:
    """Deixa o atalho no menu Iniciar. Só escreve se ele sumiu ou se a pasta mudou. True = escreveu."""
    if not IS_WIN:
        return False
    try:
        lnk = lnk or place()
        exe = Path(sys.executable).with_name("pythonw.exe")
        want = "\n".join(map(str, (exe, ROOT, ICON, APP_ID)))
        mark = calibration.CALIB_DIR / "atalho.txt"
        if lnk.exists() and mark.exists() and read_text(mark) == want:
            return False
        write(lnk, exe, "-m hpro", ROOT, ICON, APP_ID)
        mark.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(mark, want)
        trace(f"📌 atalho do hPRO no menu Iniciar: {lnk}")
        return True
    except Exception as e:  # noqa: BLE001 - sem atalho o hPRO funciona igual
        trace(f"⚠ não consegui criar o atalho no menu Iniciar: {e!r}")
        return False


class _Guid(ctypes.Structure):
    _fields_ = [("raw", ctypes.c_ubyte * 16)]

    def __init__(self, text: str):
        super().__init__((ctypes.c_ubyte * 16)(*uuid.UUID(text).bytes_le))


class _Key(ctypes.Structure):
    _fields_ = [("group", _Guid), ("number", ctypes.c_uint32)]


class _Text(ctypes.Structure):
    """PROPVARIANT com um texto (VT_LPWSTR)."""
    _fields_ = [("kind", ctypes.c_ushort), ("pad", ctypes.c_ushort * 3), ("text", ctypes.c_wchar_p),
                ("more", ctypes.c_void_p)]


def _call(obj, slot: int, *args) -> None:
    """Chama o método `slot` de um objeto COM. OSError se ele recusar."""
    table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    kinds = [type(a) for a in args]
    ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *kinds)(table[slot])(obj, *args)


def _release(obj) -> None:
    table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(obj)


def write(lnk: Path, exe: Path, args: str, folder: Path, icon: Path, app_id: str) -> None:
    """Grava o .lnk pelas interfaces do próprio Windows (IShellLink, IPropertyStore, IPersistFile)."""
    ole, ref, text = ctypes.OleDLL("ole32"), ctypes.byref, ctypes.c_wchar_p
    link, store, file = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    ole.CoInitializeEx(None, 2)
    try:
        ole.CoCreateInstance(ref(_Guid("00021401-0000-0000-C000-000000000046")), None, 1,
                             ref(_Guid("000214F9-0000-0000-C000-000000000046")), ref(link))
        _call(link, 20, text(str(exe)))
        _call(link, 11, text(args))
        _call(link, 9, text(str(folder)))
        _call(link, 7, text("Caçador automático de Pokémon"))
        _call(link, 17, text(str(icon)), ctypes.c_int(0))
        for guid, out in (("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99", store),
                          ("0000010B-0000-0000-C000-000000000046", file)):
            _call(link, 0, ctypes.pointer(_Guid(guid)), ctypes.pointer(out))
        key = _Key(_Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), 5)         # System.AppUserModel.ID
        _call(store, 6, ctypes.pointer(key), ctypes.pointer(_Text(31, text=app_id)))
        _call(store, 7)
        lnk.parent.mkdir(parents=True, exist_ok=True)
        _call(file, 6, text(str(lnk)), ctypes.c_int(1))
    finally:
        for obj in (file, store, link):
            if obj:
                _release(obj)
        ole.CoUninitialize()


if __name__ == "__main__":
    keep()
