"""A linha por onde o Discord entrega, na hora, o que ela escreve ou toca (RN-168).

O Discord não deixa perguntar “tem mensagem nova?”: ele manda por uma ligação sempre aberta (WebSocket). Aqui está só o
que o hPRO usa dela, sem instalar nada: entrar, dar sinal de vida e receber."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import random
import struct
import time
from urllib.parse import urlsplit

from .line import _context, reach

URL = "wss://gateway.discord.gg/?v=10&encoding=json"
PRIVATE = 1 << 12                 # só as mensagens diretas; os botões chegam sempre
HELLO_S = 15                      # quanto espera cada passo da entrada
BIGGEST = 32_000_000


class Closed(OSError):
    """A ligação acabou. `code`: o motivo do Discord (4004 = a chave não vale); 0 = caiu."""

    def __init__(self, code: int = 0):
        super().__init__(f"ligação fechada ({code})")
        self.code = code


class Socket:
    """WebSocket: manda texto e recebe texto. Uma leitura que não terminou no prazo continua na próxima."""

    def __init__(self, url: str = URL):
        to = urlsplit(url)
        raw = reach(to.hostname, to.port or (443 if to.scheme == "wss" else 80))
        try:
            self.sock = _context().wrap_socket(raw, server_hostname=to.hostname) if to.scheme == "wss" else raw
        except OSError:
            raw.close()
            raise
        self._got, self._text = b"", b""
        try:
            self._greet(to)
        except Exception:
            self.sock.close()
            raise

    def _greet(self, to) -> None:
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.settimeout(HELLO_S)
        ask = (f"GET {to.path or '/'}?{to.query} HTTP/1.1", f"Host: {to.netloc}", "Upgrade: websocket",
               "Connection: Upgrade", f"Sec-WebSocket-Key: {key}", "Sec-WebSocket-Version: 13", "", "")
        self.sock.sendall("\r\n".join(ask).encode())
        while b"\r\n\r\n" not in self._got:
            self._more()
        head, _, self._got = self._got.partition(b"\r\n\r\n")
        want = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
        if b" 101 " not in head.split(b"\r\n")[0] or want not in head:
            raise Closed

    def _more(self) -> None:
        data = self.sock.recv(65536)
        if not data:
            raise Closed
        self._got += data

    def _frame(self) -> tuple[bool, int, bytes] | None:
        """O próximo pedaço que já chegou inteiro."""
        b = self._got
        if len(b) < 2:
            return None
        size, at = b[1] & 127, 2
        if size > 125:
            at = 4 if size == 126 else 10
            if len(b) < at:
                return None
            size = int.from_bytes(b[2:at], "big")
        if size > BIGGEST:
            raise Closed
        if len(b) < at + size:
            return None
        self._got = b[at + size:]
        return bool(b[0] & 128), b[0] & 15, b[at:at + size]

    def receive(self, wait: float) -> str | None:
        """A próxima mensagem; None = nada em `wait` segundos. Closed quando a ligação acaba."""
        t_end = time.monotonic() + wait
        while True:
            while (f := self._frame()) is None:
                left = t_end - time.monotonic()
                if left <= 0:
                    return None
                self.sock.settimeout(left)
                try:
                    self._more()
                except TimeoutError:
                    return None
            last, kind, body = f
            if kind == 8:
                raise Closed(int.from_bytes(body[:2], "big"))
            if kind == 9:
                self._send(10, body)
            elif kind in (0, 1):
                self._text += body
                if last:
                    text, self._text = self._text.decode("utf-8", "replace"), b""
                    return text

    def send(self, text: str) -> None:
        self._send(1, text.encode())

    def _send(self, kind: int, body: bytes) -> None:
        size, mask = len(body), os.urandom(4)
        head = bytes([128 | kind, 128 | size]) if size < 126 else bytes([128 | kind, 254]) + struct.pack(">H", size)
        self.sock.settimeout(HELLO_S)
        self.sock.sendall(head + mask + bytes(c ^ mask[i % 4] for i, c in enumerate(body)))

    def close(self) -> None:
        self.sock.close()


class Gateway:
    """Entra com a chave do robô e devolve o que acontece na conversa. Usado por uma thread só."""

    def __init__(self, key: str, url: str = URL):
        self.ws = Socket(url)
        self._seq, self._answered = None, True
        try:
            hello = self._read(HELLO_S)
            if not hello or hello.get("op") != 10:
                raise Closed
            self._every = hello["d"]["heartbeat_interval"] / 1000
            self._beat_at = time.monotonic() + self._every * random.random()
            # invisível: os amigos do servidor não veem a Herazinha ligada e não pedem música a ela
            self.ws.send(json.dumps({"op": 2, "d": {
                "token": key, "intents": PRIVATE, "properties": {"os": "windows", "browser": "hpro", "device": "hpro"},
                "presence": {"status": "invisible", "activities": [], "since": None, "afk": False}}}))
            t_end = time.monotonic() + HELLO_S
            while not any(kind == "READY" for kind, _ in self.events(1)):
                if time.monotonic() > t_end:
                    raise Closed
        except Exception:
            self.close()
            raise

    def _read(self, wait: float) -> dict | None:
        text = self.ws.receive(wait)
        return json.loads(text) if text else None

    def _beat(self) -> None:
        self.ws.send(json.dumps({"op": 1, "d": self._seq}))

    def events(self, wait: float) -> list[tuple[str, dict]]:
        """O primeiro acontecimento de até `wait` segundos, ou nada. No caminho, dá o sinal de vida que ele pede."""
        t_end = time.monotonic() + wait
        while True:
            now = time.monotonic()
            if now >= self._beat_at:
                if not self._answered:               # ele não respondeu ao último: a ligação morreu calada
                    raise Closed
                self._beat()
                self._answered, self._beat_at = False, now + self._every
            m = self._read(max(0.0, min(t_end, self._beat_at) - now))
            if m is None:
                if time.monotonic() >= t_end:
                    return []
                continue
            op = m.get("op")
            if op == 0:
                self._seq = m.get("s")
                return [(m.get("t") or "", m.get("d") or {})]
            if op == 1:
                self._beat()
            elif op == 11:
                self._answered = True
            elif op in (7, 9):                       # ele pediu para entrar de novo
                raise Closed

    def close(self) -> None:
        self.ws.close()
