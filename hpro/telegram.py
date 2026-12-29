"""Avisos no celular pelo Telegram, por um robô que é só dela (RN-145).

Só sai texto curto e, com um raro, a foto da batalha, para a conversa dela com o robô: nunca a tela toda, nem senha.
Na volta, só vale o que ela mesma escreve ou toca nessa conversa (os painéis e as ordens estão em remote/, RN-158).
O hPRO não entra na conta dela: usa a chave do robô, que o BotFather entrega e que só manda no próprio robô. A chave
fica em calib/telegram.dat, cifrada pelo Windows para o usuário dela, e nunca aparece no registro."""
from __future__ import annotations

import json
import re
import secrets
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import calibration
from .line import Line
from .messenger import Messenger, MessengerError, Said, cut, form

API = "https://api.telegram.org"
PAIR_S = 300                      # quanto tempo espera ela tocar em Começar
_KEY = re.compile(r"\d{5,}:[A-Za-z0-9_-]{30,}")


class TelegramError(MessengerError):
    pass


def find_key(text: str) -> str:
    """A chave no meio do que ela colou (pode ser a mensagem inteira do BotFather); '' se não há."""
    m = _KEY.search(text)
    return m[0] if m else ""


class Telegram(Messenger):
    name = "Telegram"

    def __init__(self, trace=print, opener=None, path: Path | None = None):
        self.trace = trace
        self._open = opener or Line().open       # injetável nos testes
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
        self._call(self.key, "sendMessage", chat_id=self.chat, text=text[:3500], **more)

    def send_photo(self, jpg: bytes, caption: str) -> None:
        if not self.ready:
            raise TelegramError("o Telegram ainda não está ligado")
        self._call(self.key, "sendPhoto", _limit=60, _photo=jpg, chat_id=self.chat, caption=caption[:1000])

    def show(self, text: str, buttons: list[list[tuple[str, str]]], at: int = 0,
             panel: bool = False) -> int:
        """Um painel (em HTML): troca o que está na mensagem `at`; se não der, manda outra. Devolve o número dela."""
        if not self.ready:
            raise TelegramError("o Telegram ainda não está ligado")
        rows = [[{"text": label, "callback_data": what} for label, what in row] for row in buttons if row]
        page = {"chat_id": self.chat, "text": cut(text), "parse_mode": "HTML",
                "reply_markup": {"inline_keyboard": rows}}
        if at:
            try:
                self._call(self.key, "editMessageText", message_id=at, **page)
                return at
            except TelegramError as e:
                if e.code != 400:
                    raise
                if "not modified" in e.detail:       # já estava igual
                    return at
        return int((self._call(self.key, "sendMessage", **page) or {}).get("message_id", 0))

    # ------------------------------------------------------------ ouvir
    def hear(self, after: int, wait: int = 0) -> tuple[int, list[Said]]:
        """O que ela escreveu ou tocou desde `after`: (de onde seguir, o quê). Espera até `wait` segundos.

        Mensagem de qualquer outra pessoa ou grupo é jogada fora sem resposta."""
        key, chat, said = self.key, self.chat, []
        for u in self._call(key, "getUpdates", _limit=wait + 15, offset=after, timeout=wait,
                            allowed_updates=["message", "callback_query"]):
            after = max(after, u["update_id"] + 1)
            tap = u.get("callback_query") or {}
            msg = tap.get("message") or u.get("message") or {}
            where, who = msg.get("chat") or {}, (tap or msg).get("from") or {}
            if where.get("type") != "private" or where.get("id") != chat or who.get("id") != chat:
                continue
            if tap:
                said.append(Said(tap=str(tap.get("data", ""))[:64], message=int(msg.get("message_id", 0)),
                                 id=str(tap.get("id", ""))))
            elif msg.get("text"):
                said.append(Said(str(msg["text"])[:500]))
        return (after, said) if key == self.key and chat == self.chat else (0, [])

    def seen(self, tap: str) -> None:
        """Tira o relógio do botão que ela tocou. Um toque antigo o Telegram já não aceita: não faz falta."""
        try:
            self._call(self.key, "answerCallbackQuery", callback_query_id=tap)
        except TelegramError:
            pass

    def greet(self, version: str, text: str, buttons: list[list[str]], commands: dict[str, str]) -> None:
        """Uma vez por versão: diz que está no ar, com os botões e a lista de comandos em dia."""
        self._call(self.key, "setMyCommands", commands=[{"command": k, "description": v} for k, v in commands.items()],
                   scope={"type": "chat", "chat_id": self.chat})
        self.send(text, buttons)
        self.greeted = version
        self._save()

    # ------------------------------------------------------------ por dentro
    def _call(self, key: str, method: str, _limit: int = 20, _photo: bytes = b"", **data):
        """O endereço leva a chave: nenhum erro sai daqui com ele."""
        body, kind = json.dumps(data).encode(), "application/json"
        if _photo:
            body, kind = form({**data}, "photo", _photo)
        req = urllib.request.Request(f"{API}/bot{key}/{method}", body, {"Content-Type": kind})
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
                            float((said.get("parameters") or {}).get("retry_after", 0)),
                            str(said.get("description", "")))

    def _load(self) -> None:
        def take(raw: dict) -> None:
            self.key, self.chat, self.robot = str(raw["key"]), int(raw["chat"]), str(raw["robot"])
            self.greeted = str(raw.get("greeted", ""))
        self._recall(take)

    def _save(self) -> None:
        self._keep({"key": self.key, "chat": self.chat, "robot": self.robot, "greeted": self.greeted})
