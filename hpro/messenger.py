"""O que o Telegram e o Discord têm em comum: avisar sem segurar a caça e guardar a chave do robô cifrada."""
from __future__ import annotations

import base64
import json
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .files import read_text, write_atomic

LONGEST = 3500                    # os dois aceitam 4096 por mensagem ou painel


class MessengerError(Exception):
    """O que deu errado, em palavras para ela. Nunca traz a chave."""

    def __init__(self, text: str, code: int = 0, wait: float = 0.0, detail: str = ""):
        super().__init__(text)
        self.code, self.wait, self.detail = code, wait, detail      # `detail`: as palavras do próprio serviço


@dataclass
class Said:
    """Uma mensagem dela, ou um toque num botão de um painel."""
    text: str = ""
    tap: str = ""
    message: int = 0                                 # a mensagem em que está o botão
    id: str = ""                                     # o toque, para tirar o relógio do botão (`seen`)
    at: float = field(default_factory=time.monotonic, compare=False)


class Messenger:
    """Uma conversa particular dela com um robô. Quem herda sabe falar com o serviço."""
    name = ""
    trace: Callable
    path: Path
    ready = False
    keeps_menu = False                               # um painel só, sempre embaixo de tudo na conversa

    def send(self, text: str) -> None:
        raise NotImplementedError

    def send_photo(self, jpg: bytes, caption: str) -> None:
        raise NotImplementedError

    def rest(self) -> None:
        """Ninguém está ouvindo agora: fecha o que estiver aberto para isso."""

    def post(self, text: str, photo: bytes | None = None, **to) -> None:
        """Manda sem fazer a caça esperar; sem internet, tenta mais duas vezes."""
        if self.ready:
            threading.Thread(target=self._post, args=(text, photo), kwargs=to, daemon=True, name="hpro-aviso").start()

    def _post(self, text: str, photo: bytes | None = None, **to) -> bool:
        """True = chegou."""
        if photo:
            try:
                self.send_photo(photo, text, **to)
                return True
            except MessengerError as e:               # o aviso vale mais que a foto: vai sem ela
                self.trace(f"⚠ a foto não foi para o {self.name}: {e}")
        for wait in (5.0, 30.0, 0.0):
            try:
                self.send(text, **to)
                return True
            except MessengerError as e:
                if not wait or e.code in (400, 401, 403, 404):      # insistir não resolve
                    self.trace(f"⚠ o aviso não chegou ao {self.name}: {e}")
                    return False
                time.sleep(max(wait, min(e.wait, 60.0)))
        return False

    # ------------------------------------------------------------ guardar
    def _recall(self, take: Callable[[dict], None]) -> None:
        try:
            take(json.loads(_unlock(base64.b64decode(read_text(self.path)))))
        except FileNotFoundError:
            pass
        except Exception:  # noqa: BLE001 - de outro PC ou estragado: é só ligar de novo
            self.trace(f"⚠ não consegui abrir a ligação com o {self.name}: ligue de novo em Avisos")

    def _keep(self, what: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(self.path, base64.b64encode(_lock(json.dumps(what).encode())))


def cut(text: str) -> str:
    """No tamanho que os dois aceitam, sem partir uma marca do HTML: corta no fim de uma linha sem marcas abertas."""
    if len(text) <= LONGEST:
        return text
    out = text[:LONGEST].rpartition("\n")[0]
    while out and any(out.count(f"<{t}>") != out.count(f"</{t}>") for t in ("b", "pre")):
        out = out.rpartition("\n")[0]
    return out + "\n…"


def form(data: dict, name: str, photo: bytes) -> tuple[bytes, str]:
    """Um formulário com a foto: é como os dois recebem arquivos."""
    mark = "hpro" + secrets.token_hex(12)
    out = b""
    for k, v in data.items():
        out += f'--{mark}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    out += (f'--{mark}\r\nContent-Disposition: form-data; name="{name}"; filename="batalha.jpg"\r\n'
            "Content-Type: image/jpeg\r\n\r\n").encode() + photo + f"\r\n--{mark}--\r\n".encode()
    return out, f"multipart/form-data; boundary={mark}"


def _lock(raw: bytes) -> bytes:
    return _dpapi(raw, "CryptProtectData")


def _unlock(raw: bytes) -> bytes:
    return _dpapi(raw, "CryptUnprotectData")


def _dpapi(raw: bytes, name: str) -> bytes:
    """A cifra do próprio Windows: só abre neste PC, com o usuário dela. Fora do Windows (testes), passa direto."""
    import ctypes
    if not hasattr(ctypes, "windll"):
        return raw

    class Blob(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]
    buf = ctypes.create_string_buffer(raw, len(raw))
    given, got = Blob(len(raw), ctypes.cast(buf, ctypes.c_void_p)), Blob()
    if not getattr(ctypes.windll.crypt32, name)(ctypes.byref(given), None, None, None, None, 1, ctypes.byref(got)):
        raise OSError("o Windows não abriu a chave")
    try:
        return ctypes.string_at(got.data, got.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(got.data))
