"""A linha com o Telegram e o Discord: rápida mesmo quando o IPv6 da casa não responde (RN-160).

O `urlopen` tenta os endereços na ordem do Windows, em geral o IPv6 primeiro, e espera o prazo inteiro em cada um: com
um IPv6 que não responde, cada chamada levava 20 s ou mais. Aqui o IPv4 vai primeiro, com prazo curto, e a ligação
fica aberta entre uma chamada e outra."""
from __future__ import annotations

import http.client
import io
import socket
import ssl
import threading
import time
import urllib.request
from urllib.parse import urlsplit

CONNECT_S = 4.0                   # por endereço
IDLE_S = 45.0                     # parada há mais que isso, o outro lado pode ter fechado: abre outra


def reach(host: str, port: int) -> socket.socket:
    """Liga no primeiro endereço que responder: os IPv4, depois os outros."""
    found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    error: OSError = OSError("nenhum endereço")
    for family, kind, proto, _, at in sorted(found, key=lambda f: f[0] != socket.AF_INET):
        s = socket.socket(family, kind, proto)
        try:
            s.settimeout(CONNECT_S)
            s.connect(at)
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            return s
        except OSError as e:
            s.close()
            error = e
    raise error


class _Plain(http.client.HTTPConnection):
    def connect(self) -> None:
        self.sock = reach(self.host, self.port)


class _Secure(http.client.HTTPConnection):
    default_port = 443

    def connect(self) -> None:
        raw = reach(self.host, self.port)
        try:
            self.sock = _context().wrap_socket(raw, server_hostname=self.host)
        except OSError:
            raw.close()
            raise


_ctx: ssl.SSLContext | None = None


def _context() -> ssl.SSLContext:
    global _ctx
    if _ctx is None:                                 # ler os certificados do Windows demora: uma vez só
        _ctx = ssl.create_default_context()
    return _ctx


class Answer(io.BytesIO):
    status = 200


class Line:
    """No lugar do `urlopen`: cada thread tem a sua ligação, que fica aberta. Resposta de erro (4xx) também volta."""

    def __init__(self):
        self._mine = threading.local()

    def open(self, req: urllib.request.Request, timeout: float = 20.0) -> io.BytesIO:
        if "https" in urllib.request.getproxies():   # a rede dela exige um intermediário: o urlopen sabe usar
            return urllib.request.urlopen(req, timeout=timeout)
        to = urlsplit(req.full_url)
        place = (to.scheme, to.netloc)
        conn, at, used = getattr(self._mine, "conn", (None, None, 0.0))
        old = conn is not None and at == place and time.monotonic() - used < IDLE_S
        if conn is not None and not old:
            conn.close()
        for again in ((True, False) if old else (False,)):
            if not again:
                conn = (_Secure if to.scheme == "https" else _Plain)(to.netloc)
            try:
                return self._ask(conn, place, req, to.path + f"?{to.query}" * bool(to.query), timeout)
            except (http.client.RemoteDisconnected, ConnectionError, http.client.CannotSendRequest):
                self._drop(conn)
                if not again:                        # a que estava aberta caiu parada: tenta uma vez numa nova
                    raise
            except http.client.HTTPException as e:
                self._drop(conn)
                raise OSError(str(e)) from None
            except OSError:
                self._drop(conn)
                raise
        raise OSError("sem ligação")

    def _ask(self, conn, place, req, path: str, timeout: float) -> io.BytesIO:
        if conn.sock is None:
            conn.connect()
        conn.sock.settimeout(timeout)
        conn.request(req.get_method(), path, req.data, dict(req.header_items()))
        with conn.getresponse() as r:
            body = Answer(r.read())
            body.status = r.status
            keep = not r.will_close
        if keep:
            self._mine.conn = (conn, place, time.monotonic())
        else:
            self._drop(conn)
        return body

    def _drop(self, conn) -> None:
        conn.close()
        self._mine.conn = (None, None, 0.0)
