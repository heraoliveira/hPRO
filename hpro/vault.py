"""As chaves guardadas no próprio Windows (Gerenciador de Credenciais, em “Credenciais do Windows”).

Cada uma só abre neste PC, com o usuário dela. Fora do Windows (testes) nada é guardado."""
from __future__ import annotations

import ctypes

GENERIC, THIS_PC = 1, 2


class _Time(ctypes.Structure):
    _fields_ = [("low", ctypes.c_uint32), ("high", ctypes.c_uint32)]


class _Cred(ctypes.Structure):
    _fields_ = [("flags", ctypes.c_uint32), ("type", ctypes.c_uint32), ("name", ctypes.c_wchar_p),
                ("comment", ctypes.c_wchar_p), ("written", _Time), ("size", ctypes.c_uint32),
                ("blob", ctypes.c_void_p), ("persist", ctypes.c_uint32), ("attrs", ctypes.c_uint32),
                ("attr", ctypes.c_void_p), ("alias", ctypes.c_wchar_p), ("user", ctypes.c_wchar_p)]


def _api():
    """advapi32, com os tipos certos; None fora do Windows."""
    if not hasattr(ctypes, "windll"):
        return None
    api = ctypes.WinDLL("advapi32", use_last_error=True)
    api.CredReadW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
    api.CredWriteW.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    api.CredDeleteW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32]
    api.CredEnumerateW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p]
    api.CredFree.argtypes = [ctypes.c_void_p]
    return api


def _text(c: _Cred) -> str:
    raw = ctypes.string_at(c.blob, c.size) if c.blob and c.size else b""
    wide = len(raw) > 1 and raw[1] == 0              # o Windows grava em UTF-16; outros programas, em UTF-8
    return raw.decode("utf-16-le" if wide else "utf-8", "ignore").strip("\0 \r\n")


def read(name: str) -> str:
    """'' = não há."""
    api, p = _api(), ctypes.POINTER(_Cred)()
    if api is None or not api.CredReadW(name, GENERIC, 0, ctypes.byref(p)):
        return ""
    try:
        return _text(p.contents)
    finally:
        api.CredFree(p)


def write(name: str, value: str, user: str = "hPRO") -> bool:
    api, raw = _api(), value.encode("utf-16-le")
    if api is None:
        return False
    buf = ctypes.create_string_buffer(raw, len(raw))
    c = _Cred(type=GENERIC, name=name, size=len(raw), blob=ctypes.cast(buf, ctypes.c_void_p), persist=THIS_PC,
              user=user)
    return bool(api.CredWriteW(ctypes.byref(c), 0))


def delete(name: str) -> None:
    if api := _api():
        api.CredDeleteW(name, GENERIC, 0)


def named(word: str) -> list[str]:
    """O que está guardado com `word` no nome. As outras chaves dela não são abertas."""
    api, n, p = _api(), ctypes.c_uint32(), ctypes.POINTER(ctypes.POINTER(_Cred))()
    if api is None or not api.CredEnumerateW(None, 0, ctypes.byref(n), ctypes.byref(p)):
        return []
    try:
        return [_text(p[i].contents) for i in range(n.value) if word.lower() in (p[i].contents.name or "").lower()]
    finally:
        api.CredFree(p)
