"""Avisos no celular pelo Telegram, por um robô que é só dela (RN-145).

Só sai texto curto, para a conversa dela com o robô: nenhuma tela, nenhuma senha. Na volta, só vale o que ela mesma
escreve nessa conversa (os comandos estão em remote.py, RN-158). O hPRO não entra na conta dela:
usa a chave do robô, que o BotFather entrega e que só manda no próprio robô. A chave fica em calib/telegram.dat,
cifrada pelo Windows para o usuário dela, e nunca aparece no registro."""
from __future__ import annotations

import base64
import json
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import calibration
from .files import read_text, write_atomic

API = "https://api.telegram.org"
LONGEST = 3500                    # o Telegram aceita 4096 por mensagem
PAIR_S = 300                      # quanto tempo espera ela tocar em Começar
_KEY = re.compile(r"\d{5,}:[A-Za-z0-9_-]{30,}")


class TelegramError(Exception):
    """O que deu errado, em palavras para ela. Nunca traz a chave."""

    def __init__(self, text: str, code: int = 0, wait: float = 0.0):
        super().__init__(text)
        self.code, self.wait = code, wait


def find_key(text: str) -> str:
    """A chave no meio do que ela colou (pode ser a mensagem inteira do BotFather); '' se não há."""
    m = _KEY.search(text)
    return m[0] if m else ""


class Telegram:
    def __init__(self, trace=print, opener=None, path: Path | None = None):
        self.trace = trace
        self._open = opener or urllib.request.urlopen       # injetável nos testes
        self.path = path or calibration.CALIB_DIR / "telegram.dat"
        self.key, self.chat, self.robot = "", 0, ""
        self.greeted = ""                                    # a versão que já se apresentou na conversa
        self._pending = ("", "", "")                         # (chave, robô, código) à espera do Começar
        self._load()

    @property
    def ready(self) -> bool:
        return bool(self.key and self.chat)

    # ------------------------------------------------------------ ligar ao celular dela
    def connect(self, key: str) -> str:
        """Confere a chave. Devolve o endereço que abre a conversa com o robô; falta ela tocar em Começar."""
        key = find_key(key)
        if not key:
            raise TelegramError("isso não parece a chave do BotFather: ela é assim, 123456789:AAE…")
        me = self._call(key, "getMe")
        self._pending = (key, me.get("username", ""), secrets.token_urlsafe(12))
        return f"https://t.me/{self._pending[1]}?start={self._pending[2]}"

    def wait_start(self, stop=lambda: False) -> None:
        """Espera ela tocar em Começar. O código do endereço garante que é ela, e não alguém que achou o robô."""
        key, robot, code = self._pending
        t_end, after = time.time() + PAIR_S, 0
        while time.time() < t_end and not stop():
            for u in self._call(key, "getUpdates", offset=after, timeout=10, allowed_updates=["message"]):
                after = u["update_id"] + 1
                msg = u.get("message") or {}
                if msg.get("text", "") == f"/start {code}" and msg.get("chat", {}).get("type") == "private":
                    self._call(key, "getUpdates", offset=after, timeout=0)        # dá o recado como recebido
                    self.key, self.chat, self.robot, self.greeted = key, msg["chat"]["id"], robot, ""
                    self._save()
                    return
        raise TelegramError("não vi você tocar em Começar no robô: tente de novo")

    def forget(self) -> None:
        self.key, self.chat, self.robot, self.greeted = "", 0, "", ""
        self.path.unlink(missing_ok=True)

    # ------------------------------------------------------------ avisar
    def send(self, text: str, buttons: list[list[str]] | None = None) -> None:
        """Manda agora. TelegramError se não der."""
        if not self.ready:
            raise TelegramError("o Telegram ainda não está ligado")
        more = {}
        if buttons:
            more["reply_markup"] = {"keyboard": buttons, "resize_keyboard": True, "is_persistent": True}
        self._call(self.key, "sendMessage", chat_id=self.chat, text=text[:LONGEST], **more)

    def post(self, text: str) -> None:
        """Manda sem fazer a caça esperar; sem internet, tenta mais duas vezes."""
        if self.ready:
            threading.Thread(target=self._post, args=(text,), daemon=True, name="hpro-telegram").start()

    def _post(self, text: str) -> None:
        for wait in (5.0, 30.0, 0.0):
            try:
                self.send(text)
                return
            except TelegramError as e:
                if not wait or e.code in (400, 401, 403, 404):      # insistir não resolve
                    self.trace(f"⚠ o aviso não chegou ao Telegram: {e}")
                    return
                time.sleep(max(wait, min(e.wait, 60.0)))

    # ------------------------------------------------------------ ouvir
    def hear(self, after: int, wait: int = 0) -> tuple[int, list[str]]:
        """O que ela escreveu desde `after`: (de onde seguir, textos). Espera até `wait` segundos.

        Mensagem de qualquer outra pessoa ou grupo é jogada fora sem resposta."""
        key, chat, said = self.key, self.chat, []
        for u in self._call(key, "getUpdates", _limit=wait + 15, offset=after, timeout=wait,
                            allowed_updates=["message"]):
            after = max(after, u["update_id"] + 1)
            msg = u.get("message") or {}
            where, who = msg.get("chat") or {}, msg.get("from") or {}
            if where.get("type") == "private" and where.get("id") == chat == who.get("id") and msg.get("text"):
                said.append(str(msg["text"])[:200])
        return (after, said) if key == self.key and chat == self.chat else (0, [])

    def greet(self, version: str, text: str, buttons: list[list[str]], commands: dict[str, str]) -> None:
        """Uma vez por versão: diz que está no ar, com os botões e a lista de comandos em dia."""
        self._call(self.key, "setMyCommands", commands=[{"command": k, "description": v} for k, v in commands.items()],
                   scope={"type": "chat", "chat_id": self.chat})
        self.send(text, buttons)
        self.greeted = version
        self._save()

    # ------------------------------------------------------------ por dentro
    def _call(self, key: str, method: str, _limit: int = 20, **data):
        """O endereço leva a chave: nenhum erro sai daqui com ele."""
        body = json.dumps(data).encode()
        req = urllib.request.Request(f"{API}/bot{key}/{method}", body, {"Content-Type": "application/json"})
        said, code = {}, 0
        try:
            with self._open(req, timeout=_limit) as r:
                said = json.loads(r.read())
        except urllib.error.HTTPError as e:
            code = e.code
            try:
                said = json.loads(e.read())
            except ValueError:
                pass
        except (OSError, ValueError):
            raise TelegramError("não consegui falar com o Telegram: confira a internet") from None
        if said.get("ok"):
            return said["result"]
        code = said.get("error_code", code)
        why = {401: "a chave não vale: copie de novo no BotFather", 404: "a chave não vale: copie de novo no BotFather",
               403: "o robô está bloqueado no seu Telegram: desbloqueie ou ligue de novo",
               400: "a conversa com o robô não existe mais: ligue de novo",
               409: "este robô já está em uso em outro programa: crie um só para o hPRO"}
        raise TelegramError(why.get(code, f"o Telegram recusou (erro {code})"), code,
                            float((said.get("parameters") or {}).get("retry_after", 0)))

    def _load(self) -> None:
        try:
            raw = json.loads(_unlock(base64.b64decode(read_text(self.path))))
            self.key, self.chat, self.robot = str(raw["key"]), int(raw["chat"]), str(raw["robot"])
            self.greeted = str(raw.get("greeted", ""))
        except FileNotFoundError:
            pass
        except Exception:  # noqa: BLE001 - de outro PC ou estragado: é só ligar de novo
            self.trace("⚠ não consegui abrir a ligação com o Telegram: ligue de novo em Avisos")

    def _save(self) -> None:
        raw = json.dumps({"key": self.key, "chat": self.chat, "robot": self.robot,
                          "greeted": self.greeted}).encode()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(self.path, base64.b64encode(_lock(raw)))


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
