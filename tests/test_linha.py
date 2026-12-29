"""A linha com o Telegram não espera um endereço morto e fica aberta (RN-160)."""
import http.server
import json
import socket
import threading
import urllib.request

import pytest

from hpro import line
from hpro.remote import Remote
from hpro.telegram import Said, Telegram, TelegramError

from .test_remoto import App, says, taps
from .test_telegram import pair, tg  # noqa: F401


@pytest.fixture
def server(monkeypatch):
    """Um Telegram de mentira na própria máquina. `.seen`: (porta de quem ligou, caminho)."""
    seen = []

    class H(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.client_address[1], self.path))
            bad = data.get("chat_id") == 0
            said = {"ok": not bad, "result": data, "error_code": 400, "description": "x not modified"}
            body = json.dumps(said).encode()
            self.send_response(400 if bad else 200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            if self.path.endswith("tchau"):
                self.close_connection = True         # fecha sem avisar, como uma ligação que caiu parada

        def log_message(self, *_a):
            pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setattr(urllib.request, "getproxies", dict)
    s.seen, s.url = seen, f"http://127.0.0.1:{s.server_address[1]}"
    yield s
    s.shutdown()
    s.server_close()


def test_rn160_ipv4_first_and_a_dead_address_costs_little(monkeypatch):
    tried = []

    class Sock:
        def __init__(self, family, *_a):
            self.family = family

        def settimeout(self, s):
            self.wait = s

        def connect(self, at):
            tried.append((at[0], self.wait))
            if at[0] != "bom":
                raise TimeoutError

        def setsockopt(self, *_a):
            pass

        def close(self):
            pass
    six, four = socket.AF_INET6, socket.AF_INET
    found = [(six, 1, 6, "", ("morto6", 443)), (four, 1, 6, "", ("morto4", 443)), (four, 1, 6, "", ("bom", 443))]
    monkeypatch.setattr(line.socket, "getaddrinfo", lambda *_a, **_k: found)
    monkeypatch.setattr(line.socket, "socket", Sock)
    assert line.reach("api.telegram.org", 443).family == four
    assert [a for a, _ in tried] == ["morto4", "bom"] and all(w <= 5 for _, w in tried)
    found[2] = (six, 1, 6, "", ("bom", 443))                            # só o IPv6 responde: também serve
    assert line.reach("api.telegram.org", 443).family == six


def test_rn160_the_line_stays_open_and_comes_back(server, monkeypatch, tmp_path):
    monkeypatch.setattr("hpro.telegram.API", server.url)
    t = Telegram(print, path=tmp_path / "t.dat")
    for name in ("um", "dois", "tchau", "tres"):
        assert t._call("chave", name, chat_id=7) == {"chat_id": 7}
    ports = [p for p, _ in server.seen]
    assert ports[0] == ports[1] == ports[2] != ports[3]                 # a que caiu foi trocada, sem ela perceber
    assert [p.rsplit("/", 1)[1] for _, p in server.seen] == ["um", "dois", "tchau", "tres"]        # nada duas vezes
    with pytest.raises(TelegramError) as e:
        t._call("chave", "editMessageText", chat_id=0)
    assert e.value.code == 400 and "not modified" in e.value.detail and "chave" not in str(e.value).split()
    monkeypatch.setattr(line, "IDLE_S", 0)
    t._call("chave", "quatro", chat_id=7)
    assert server.seen[-1][0] != server.seen[-2][0]                     # parada há muito tempo: abre outra
    server.shutdown()
    server.server_close()
    with pytest.raises(TelegramError, match="internet"):
        t._call("chave", "cinco", chat_id=7)


def test_rn160_opening_a_panel_waits_for_nothing(tg):  # noqa: F811
    pair(tg)
    app = App(tg)
    r, at_ack = Remote(app), []
    real = tg.hear

    def hear(after, wait=0):
        if after:
            at_ack.append(r._heard.qsize())
        return real(after, wait)
    tg.hear = hear
    taps(tg, 10, "p:menu")
    says(tg, 11, "status")
    r.listen_once(0, True)
    assert at_ack == [2]                                                # já estavam a caminho antes do “recebido”
    r.tick()
    n = len(tg.server.calls)
    r._reply(*r._out.get_nowait())
    assert [m for m, _ in tg.server.calls[n:]] == ["editMessageText", "answerCallbackQuery"]      # o painel vem antes
    assert any("respondi em" in line for line in app.said)
    at_ack.clear()
    says(tg, 12, "/pausar")
    taps(tg, 13, "p:menu")
    r.listen_once(12, True)
    assert at_ack[-1] == 0 and r._heard.qsize() == 2                    # ordem espera; o que vem depois, também


def test_rn160_an_unknown_tap_still_frees_the_button(tg):  # noqa: F811
    pair(tg)
    r = Remote(App(tg))
    r._heard.put((Said(tap="p:nada", id="q1"), False))
    r.tick()
    r._reply(*r._out.get_nowait())
    assert tg.server.calls[-1] == ("answerCallbackQuery", {"callback_query_id": "q1"})
