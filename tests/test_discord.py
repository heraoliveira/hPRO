"""O Discord, com um Discord de mentira (RN-168)."""
import base64
import hashlib
import io
import json
import socket
import threading
import time
import urllib.error

import pytest

from hpro import discord, gateway, vault
from hpro.discord import Discord, DiscordError, NotAllowed, find_key, keys_here, markdown
from hpro.messenger import Said
from hpro.remote import Remote
from hpro.remote.words import LOOK

from .test_bot_flow import make_bot
from .test_remoto import App
from .test_ui import needs_display, open_app

KEY = "MTIz" + "NDU2" * 5 + ".Gab_12." + "x-Y9" * 9
HER, ME, DM, GUILD = 77, 500, 900, 40


class Server:
    """O que o Discord responderia."""

    def __init__(self):
        self.calls, self.fail, self.last, self.can, self.channels, self.n = [], [], [], 0, [], 1000
        self.old = []
        self.guilds = {GUILD: ("Hera News", HER), 41: ("De um amigo", 5)}

    def __call__(self, req, timeout=0):
        path, how = req.full_url.removeprefix(discord.API), req.get_method()
        photo = b"payload_json" in (req.data or b"")
        data = json.loads(req.data) if req.data and not photo else req.data
        self.calls.append((how, path, data))
        assert req.get_header("Authorization") == f"Bot {KEY}" and "DiscordBot" in req.get_header("User-agent")
        if self.fail:
            e = self.fail.pop(0)
            if isinstance(e, Exception):
                raise e
            raise urllib.error.HTTPError(req.full_url, e, "x", {}, io.BytesIO(b'{"message":"x","retry_after":7}'))
        self.n += 1
        if path == "/oauth2/applications/@me":
            out = {"id": "499", "name": "app", "bot": {"id": str(ME), "username": "Herazinha"},
                   "owner": {"id": str(HER), "username": "hera"}}
        elif path == "/users/@me/channels":
            assert data == {"recipient_id": str(HER)}
            out = {"id": str(DM)}
        elif path == "/users/@me/guilds":
            out = [{"id": str(g), "name": name, "permissions": str(self.can)} for g, (name, _) in self.guilds.items()]
        elif path.startswith("/guilds/") and path.count("/") == 2:
            out = {"owner_id": str(self.guilds[int(path.rsplit("/", 1)[1])][1])}
        elif path.endswith("/channels") and how == "GET":
            out = self.channels
        elif path.endswith("/channels"):
            out = {**data, "id": str(self.n)}
            self.channels.append(out)
        elif path.endswith("?limit=1"):
            out = self.last
        elif path.endswith("?limit=100"):
            out = self.old
        else:
            out = {"id": str(self.n)}
        r = io.BytesIO(json.dumps(out).encode())
        r.status = 200
        return r


class Vault(dict):
    def read(self, name):
        return self.get(name, "")

    def write(self, name, value):
        self[name] = value
        return True

    def delete(self, name):
        self.pop(name, None)


class Line:
    """A ligação aberta: entrega o que o teste mandou."""
    def __init__(self, key):
        self.key, self.queue, self.open = key, [], True

    def events(self, wait):
        e = self.queue.pop(0) if self.queue else None
        if isinstance(e, Exception):
            raise e
        return [e] if e else []

    def close(self):
        self.open = False


@pytest.fixture
def dc(tmp_path):
    said, server, box = [], Server(), Vault()
    d = Discord(said.append, server, tmp_path / "discord.dat", Line, box)
    d.said, d.web, d.box, d.remake = said, server, box, lambda: Discord(said.append, server, d.path, Line, box)
    return d


def link(d):
    d.connect(f"  {KEY}\n", "oi")
    return d


def wrote(n, text, who=HER, where=DM):
    return "MESSAGE_CREATE", {"id": str(n), "channel_id": str(where), "author": {"id": str(who)}, "content": text}


def tapped(n, what, who=HER, where=DM, kind=3):
    return "INTERACTION_CREATE", {"id": str(n), "token": "tk", "type": kind, "channel_id": str(where),
                                  "user": {"id": str(who)}, "data": {"custom_id": what}, "message": {"id": "50"}}


def until(ok):
    t_end = time.time() + 5
    while not ok() and time.time() < t_end:
        time.sleep(0.01)
    assert ok()


# ---------------------------------------------------------------- ligar
def test_rn168_the_owner_is_who_discord_says_and_the_key_stays_in_windows(dc):
    link(dc)
    assert dc.ready and (dc.chat, dc.owner, dc.me, dc.robot, dc.her) == (DM, HER, ME, "Herazinha", "hera")
    assert dc.web.calls[-1][:2] == ("POST", f"/channels/{DM}/messages")
    assert dc.box == {discord.VAULT: KEY}
    kept = base64.b64decode(dc.path.read_text())
    assert KEY.encode() not in kept and KEY not in "".join(dc.said)
    again = dc.remake()
    assert again.ready and again.key == KEY and again.owner == HER
    again.forget()
    assert not again.ready and not dc.box and not dc.path.exists() and not dc.remake().ready


def test_rn168_without_the_key_it_asks_to_link_again(dc):
    link(dc)
    dc.box.clear()
    assert not dc.remake().ready and "ligue de novo" in dc.said[-1]


def test_rn168_finds_the_key_already_on_this_pc(dc, tmp_path, monkeypatch):
    old = "A" * 24 + ".Gab_12." + "z" * 38
    (tmp_path / ".env").write_text(f"BOT_NAME=x\nDISCORD_BOT_TOKEN={KEY}\nSPOTIFY_CLIENT_SECRET={'a' * 32}\n")
    before = (tmp_path / ".env").read_bytes()
    monkeypatch.setenv("DISCORD_BOT_TOKEN", old)
    monkeypatch.setattr(vault, "named", lambda word: [KEY] if word == "herazinha" else [])
    assert keys_here(tmp_path) == [old, KEY] and (tmp_path / ".env").read_bytes() == before
    tried = []

    def connect(key, hello):
        tried.append(key)
        if key == old:
            raise DiscordError("não vale", 401)
    monkeypatch.setattr(dc, "connect", connect)
    dc.connect_any([old, KEY], "oi")
    assert tried == [old, KEY]
    with pytest.raises(DiscordError, match="já foi trocada"):
        dc.connect_any([old], "oi")
    with pytest.raises(DiscordError, match="não achei a chave"):
        dc.connect_any([], "oi")
    assert not find_key("minha senha") and not find_key(f"x{KEY}yyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyy")


def test_rn168_errors_are_plain_words_without_the_key(dc):
    with pytest.raises(DiscordError, match="não parece"):
        dc.connect("minha senha", "oi")
    assert not dc.web.calls
    for fail, words in ((401, "não vale"), (403, "servidor"), (500, "erro 500"), (OSError(KEY), "internet")):
        dc.web.fail = [fail]
        with pytest.raises(DiscordError, match=words) as e:
            dc.connect(KEY, "oi")
        assert KEY not in repr(e.value) and e.value.__cause__ is None and not dc.ready


def test_rn168_a_team_robot_answers_to_the_team_owner(dc):
    real = dc.web.__class__.__call__

    def call(req, timeout=0):
        r = real(dc.web, req, timeout)
        if not req.full_url.endswith("applications/@me"):
            return r
        app = json.loads(r.read()) | {"owner": {"id": "1", "username": "team1"}, "team": {
            "owner_user_id": str(HER), "members": [{"user": {"id": "3"}}, {"user": {"id": str(HER), "username": "h"}}]}}
        out = io.BytesIO(json.dumps(app).encode())
        out.status = 200
        return out
    dc._open = call
    assert link(dc).owner == HER


# ---------------------------------------------------------------- ouvir
def test_rn168_only_her_private_chat_is_heard(dc):
    link(dc)
    assert dc.hear(0, 0) == (0, [])
    n = len(dc.web.calls)
    dc._line.queue = [wrote(1, "parar", who=5), wrote(2, "parar", where=GUILD), tapped(3, "d:controle:parar", who=5),
                      tapped(4, "d:controle:parar", where=GUILD), ("GUILD_CREATE", {"id": "40"}),
                      wrote(5, "hPRO", who=ME)]
    for _ in range(6):
        assert dc.hear(0, 25) == (0, [])
    assert len(dc.web.calls) == n                                    # ninguém mais recebe resposta
    dc._line.queue = [wrote(6, "status"), tapped(7, "p:menu")]
    assert dc.hear(0, 25)[1] == [Said("status")]
    assert dc.hear(0, 25)[1] == [Said(tap="p:menu", message=50)]
    until(lambda: ("POST", "/interactions/7/tk/callback", {"type": 6}) in dc.web.calls)
    dc._line.queue = [tapped(8, "", kind=2)]                            # “/tocar”, da parte de música
    assert dc.hear(0, 25)[1] == []
    until(lambda: "menu" in str(dc.web.calls[-1][2]))


def test_rn168_what_waited_is_late_and_nothing_comes_twice(dc):
    link(dc)
    dc.web.last = [wrote(10, "parar")[1]]
    r = Remote(App(dc), dc)
    assert r.listen_once(0, False) == (0, True) and r._heard.get_nowait() == (Said("parar"), True)
    dc._line.queue = [wrote(10, "parar"), wrote(11, "parar")]
    r.listen_once(0, True)
    assert r._heard.empty()
    r.listen_once(0, True)
    assert r._heard.get_nowait() == (Said("parar"), False)
    dc.web.last = [wrote(11, "parar")[1]]
    assert dc.hear(0, 0)[1] == []                                       # essa já foi entregue


def test_rn168_a_dropped_line_opens_again(dc):
    link(dc)
    dc.hear(0, 0)
    first = dc._line
    first.queue = [gateway.Closed()]
    with pytest.raises(DiscordError, match="caiu"):
        dc.hear(0, 25)
    assert not first.open and dc._line is None
    dc.hear(0, 0)
    dc._line.queue = [gateway.Closed(4004)]
    with pytest.raises(DiscordError, match="não vale"):
        dc.hear(0, 25)
    dc.hear(0, 0)
    line = dc._line
    dc.rest()
    assert not line.open
    dc.web.fail = [500]
    with pytest.raises(DiscordError):
        dc.hear(0, 0)
    assert dc._line is None


def test_rn168_forgetting_stops_the_ears(dc):
    link(dc)
    dc.hear(0, 0)
    line = dc._line
    real = line.events

    def events(wait):
        dc.forget()
        return real(wait)
    line.events = events
    line.queue = [wrote(9, "parar")]
    assert dc.hear(0, 25) == (0, []) and not line.open


# ---------------------------------------------------------------- painéis
def test_rn168_every_panel_fits_discord(dc, tmp_path, monkeypatch):
    bot, _, _ = make_bot(tmp_path, enabled=False)
    monkeypatch.setattr(type(bot), "running", property(lambda _s: True))
    link(dc)
    try:
        bot.cfg.catch.targets = ["pikachu", "mr-mime", "zubat", "abra", "onix", "gastly", "eevee", "ditto", "mew"]
        bot.cfg.catch.max_balls = 10
        s = bot.cfg.safety
        s.stop_at, s.max_battles, s.max_minutes = "22:00", 5, 5
        bot.stats.exp_by = {"raichu": 10, "arbok": 5}
        r = Remote(App(dc, bot), dc)
        for name in LOOK:
            page = r.pages.page(name)
            assert dc.show(page.text, page.buttons) > 0
            sent = dc.web.calls[-1][2]
            rows = sent["components"]
            assert 1 <= len(rows) <= 5 and all(1 <= len(row["components"]) <= 5 for row in rows), name
            what = [b["custom_id"] for row in rows for b in row["components"]]
            assert len(what) == len(set(what)) == sum(map(len, page.buttons)), name          # nenhum some nem repete
            text = sent["embeds"][0]["description"]
            assert 0 < len(text) <= 4096 and "<b>" not in text and "<pre>" not in text and "&lt;" not in text
    finally:
        bot.vision.stop()


def test_rn168_a_panel_changes_in_place(dc):
    link(dc)
    assert dc.show("a", [], 50) == 50 and dc.web.calls[-1][:2] == ("PATCH", f"/channels/{DM}/messages/50")
    dc.web.fail = [404]                                              # ela apagou a mensagem: manda outra
    assert dc.show("a", [], 50) > 50
    dc.web.fail = [401]
    with pytest.raises(DiscordError):
        dc.show("a", [], 50)


def calls(dc, n=0):
    return [(how, path.removeprefix(f"/channels/{DM}/messages")) for how, path, _ in dc.web.calls[n:]]


def test_rn168_one_menu_always_at_the_bottom(dc):
    link(dc).tidied = True
    r = Remote(App(dc), dc)

    def go(said):
        n = len(dc.web.calls)
        r._heard.put((said, False))
        r.tick()
        while not r._out.empty():
            r._reply(*r._out.get_nowait())
        return calls(dc, n)
    assert go(Said("menu")) == [("POST", "")]
    first = dc.menu
    assert first and dc.remake().menu == first
    assert go(Said(tap="p:caca", message=first)) == [("PATCH", f"/{first}")]       # troca no lugar
    assert go(Said("bolas 7")) == [("POST", ""), ("DELETE", f"/{first}")]           # escreveu: desce
    assert "7 bolas" in dc.web.calls[-2][2]["embeds"][0]["description"]
    second = dc.menu
    assert go(Said("bom dia")) == [("POST", ""), ("POST", ""), ("DELETE", f"/{second}")]    # conversa: o menu embaixo
    assert go(Said(tap="p:caca", message=10)) == [("PATCH", "/10"), ("PATCH", f"/{dc.menu}")]    # um botão antigo
    assert dc.web.calls[-2][2] == {"components": []}
    gone, dc.web.fail = dc.menu, [404]                                  # ela apagou o menu: faz outro
    assert go(Said(tap="p:caca", message=gone))[:2] == [("PATCH", f"/{gone}"), ("POST", "")] and dc.menu != gone


def test_rn168_old_warnings_and_menus_leave_the_private_chat_once(dc):
    link(dc)
    dc.channels = {"raros": 1}
    who = {"me": ME, "her": HER}
    rows = ((1, "me", "✅ hPRO ligado.", []), (2, "me", "", [{"type": 1}]),
            (3, "me", "✨ Apareceu um Christmas: Caterpie", []), (4, "me", "🎉 Caterpie: capturado", []),
            (5, "her", "🎉 oba", []), (6, "me", "", []))
    dc.web.old = [{"id": str(n), "author": {"id": str(who[a])}, "content": text, "components": b}
                  for n, a, text, b in rows]
    n = len(dc.web.calls)
    dc.show("menu", [], 0, True)
    assert [c for c in calls(dc, n) if c[0] == "DELETE"] == [("DELETE", "/2"), ("DELETE", "/3"), ("DELETE", "/4")]
    n = len(dc.web.calls)
    dc.show("menu", [], dc.menu, True)
    assert calls(dc, n) == [("PATCH", f"/{dc.menu}")] and dc.remake().tidied


def test_rn168_she_answers_on_the_warning_itself(dc):
    link(dc)
    dc.web.can = discord.ADMIN
    dc.make_channels()
    dc.hear(0, 0)
    where = dc.channels["avisos"]

    def tap(who):
        kind, d = tapped(9, "p:caca", where=where)
        d["member"] = {"user": {"id": str(who)}}
        del d["user"]
        return kind, d
    dc._line.queue = [tap(5), wrote(10, "parar", where=where), tap(HER)]
    assert dc.hear(0, 25)[1] == [] and dc.hear(0, 25)[1] == []          # um amigo com cargo alto não manda nela
    said, = dc.hear(0, 25)[1]
    assert said == Said(tap="p:caca", message=50)
    menu = dc.menu
    dc.show("a", [], said.message, True)
    assert dc.menu == menu and any(c[:2] == ("PATCH", f"/channels/{where}/messages/50") for c in dc.web.calls)


def test_rn168_names_do_not_become_formatting():
    assert markdown("<b>Oi</b> a_b*c &lt;@1&gt;\n# x") == "**Oi** a\\_b\\*c \\<@1>\n\\# x"
    assert markdown("<pre>a_b `c`</pre>") == "```\na_b 'c'\n```"


def test_rn168_greets_without_touching_the_music_commands(dc):
    link(dc).greet("9.9", "no ar", [], {})
    dc.web.fail = [500]
    with pytest.raises(DiscordError):
        dc.show("menu", [], 0, True)
    assert not dc.remake().greeted                                      # não chegou: diz de novo depois
    dc.show("menu", [], 0, True)
    assert dc.remake().greeted == "9.9"
    assert not any("commands" in path for _, path, _ in dc.web.calls)


# ---------------------------------------------------------------- canais no servidor
def test_rn168_private_channels_only_for_her_and_the_robot(dc):
    link(dc)
    with pytest.raises(NotAllowed) as e:
        dc.make_channels("hera news")
    assert f"client_id={ME}" in e.value.url and f"guild_id={GUILD}" in e.value.url and not dc.web.channels
    dc.web.can = discord.IN_CHANNEL | discord.CHANNELS
    assert dc.make_channels("hera news") == "Hera News" and set(dc.channels) == set(discord.BOARD)
    group, *rest = dc.web.channels
    assert group["type"] == 4 and all(c["parent_id"] == group["id"] for c in rest)
    for c in dc.web.channels:
        who = {o["id"]: o for o in c["permission_overwrites"]}
        assert int(who[str(GUILD)]["deny"]) & discord.SEE and set(who) == {str(GUILD), str(HER), str(ME)}
    n = len(dc.web.channels)
    dc.make_channels()
    assert len(dc.web.channels) == n and dc.remake().channels == dc.channels          # de novo: acha os mesmos
    dc.web.channels[1]["permission_overwrites"] = []                    # alguém abriu esse para todos: faz outro
    dc.make_channels()
    assert len(dc.web.channels) == n + 1 and dc.channels["raros"] == int(dc.web.channels[-1]["id"])
    dc.web.guilds = {41: ("De um amigo", 5)}
    with pytest.raises(DiscordError, match="não achei um servidor"):
        dc.make_channels("hera")
    dc.web.guilds = {40: ("Hera News", HER), 42: ("Hera 2", HER)}
    with pytest.raises(DiscordError, match="mais de um"):
        dc.make_channels("")


def test_rn168_what_goes_to_the_channels(dc, tmp_path):
    link(dc)
    n = len(dc.web.calls)
    dc.pin("raros", "x")                                                # sem canais: não faz nada
    assert len(dc.web.calls) == n
    dc.web.can = discord.ADMIN
    dc.make_channels()
    dc.pin("raros", "✨ <b>Zubat</b>", b"JPG")
    url = f"/channels/{dc.channels['raros']}/messages"
    until(lambda: dc.web.calls[-1][1] == url)
    assert b"JPG" in dc.web.calls[-1][2] and b"attachment://batalha.jpg" in dc.web.calls[-1][2]
    dc.send("⏸ Preciso de você\ndetalhe", to="avisos")
    sent = dc.web.calls[-1][2]
    assert sent["content"] == "⏸ Preciso de você" and sent["embeds"][0]["description"] == "detalhe"
    assert sent["flags"] == 0 and len(sent["components"]) == 2         # toca o celular, e tem botões
    dc.send("oi", to="raros", quiet=True)
    assert dc.web.calls[-1][2]["flags"] == discord.SILENT and not dc.web.calls[-1][2]["components"]
    n = len(dc.web.calls)
    dc.web.fail = [404]                                                 # ela apagou o canal: o aviso não se perde
    dc._pin("avisos", "a &lt; b", None, False)
    assert dc.web.calls[-1][1] == f"/channels/{DM}/messages" and dc.web.calls[-1][2]["content"] == "a < b"
    assert len(dc.web.calls[-1][2]["components"]) == 2
    assert len(dc.web.calls) == n + 2

    bot, _, _ = make_bot(tmp_path, enabled=False)
    pinned = []
    bot._pin = lambda *a: pinned.append(a)
    try:
        bot.attention_pause("sem PP")
        bot.resume()
        for rare, result in ((False, "derrotado"), (False, "capturado"), (True, "fugiu")):
            bot.battle.active, bot.battle.ctx.enemy, bot.battle.ctx.result = True, "zubat", result
            bot.battle.ctx.shiny_alerted = rare
            bot.battle.end()
        bot.stats.encounters = 3
        bot._account()
        assert [w for w, *_ in pinned] == ["avisos", "capturas", "raros", "sessoes"]
        assert "Zubat" in pinned[1][1] and "capturas" in pinned[3][1]
        assert [q for *_, q in pinned] == [True, False, True, False]    # avisos desligados: fica lá sem tocar
        pinned.clear()
        bot.cfg.notify.enabled = True
        bot.battle.active, bot.battle.ctx.enemy, bot.battle.ctx.result = True, "zubat", "capturado"
        bot.battle.ctx.shiny_alerted = True
        bot.battle.end()
        assert [(w, q) for w, *_, q in pinned] == [("raros", False), ("capturas", True)]        # toca uma vez só
    finally:
        bot.vision.stop()


def test_rn168_only_a_caught_rare_calls_everyone(dc):
    link(dc)
    dc.web.can = discord.ADMIN
    dc.make_channels()

    def sent(text, **how):
        dc.send(text, **how)
        return dc.web.calls[-1][2]
    caught = sent("🎉 Zubat: capturado", to="raros")
    assert caught["content"] == "@everyone 🎉 Zubat: capturado"
    assert caught["allowed_mentions"] == {"parse": ["everyone"]}
    for text, how in (("✨ Apareceu um SHINY: Zubat", {"to": "raros"}), ("⚔ Zubat: fugiu", {"to": "raros"}),
                      ("🎉 Zubat: capturado", {"to": "raros", "quiet": True}),
                      ("🎉 Zubat: capturado", {"to": "capturas"}),
                      ("🎉 Zubat: capturado", {}), ("@everyone oi", {"to": "raros"})):
        other = sent(text, **how)
        assert other["allowed_mentions"] == {"parse": []} and not other["content"].startswith("@everyone 🎉"), text
    dc.send_photo(b"JPG", "🎉 Zubat: capturado", to="raros")
    assert b"@everyone" in dc.web.calls[-1][2] and b"JPG" in dc.web.calls[-1][2]


def test_rn168_says_when_everyone_was_not_called(dc):
    said = []
    dc.trace = said.append
    dc._rang({"mention_everyone": True}, True)
    dc._rang({"mention_everyone": False}, False)
    assert not said
    dc._rang({"mention_everyone": False}, True)
    assert "@everyone" in said[0]


# ---------------------------------------------------------------- a linha aberta, de verdade
class Wire:
    """Um WebSocket do lado do Discord, na própria máquina."""

    def __init__(self, talk):
        self.s = socket.create_server(("127.0.0.1", 0))
        self.url, self.talk, self.error = f"ws://127.0.0.1:{self.s.getsockname()[1]}/?v=10", talk, None
        self.t = threading.Thread(target=self._run, daemon=True)
        self.t.start()

    def _run(self):
        try:
            self.c, _ = self.s.accept()
            self.f = self.c.makefile("rb")
            head = b""
            while not head.endswith(b"\r\n\r\n"):
                head += self.f.readline()
            key = next(x.split(b": ")[1].strip() for x in head.split(b"\r\n") if x.startswith(b"Sec-WebSocket-Key"))
            ok = base64.b64encode(hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
            self.c.sendall(b"HTTP/1.1 101 x\r\nUpgrade: websocket\r\nSec-WebSocket-Accept: " + ok + b"\r\n\r\n"
                           + self.frame({"op": 10, "d": {"heartbeat_interval": 200}}))
            self.talk(self)
        except Exception as e:  # noqa: BLE001
            self.error = e
        finally:
            self.s.close()

    @staticmethod
    def frame(data, kind=1, last=True):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        size = bytes([len(body)]) if len(body) < 126 else b"\x7e" + len(body).to_bytes(2, "big") \
            if len(body) < 65536 else b"\x7f" + len(body).to_bytes(8, "big")
        return bytes([128 * last | kind]) + size + body

    def send(self, data, *a):
        self.c.sendall(self.frame(data, *a))

    def got(self):
        kind, size = self.f.read(2)
        assert size & 128                                               # o cliente sempre embaralha
        size &= 127
        if size == 126:
            size = int.from_bytes(self.f.read(2), "big")
        mask, body = self.f.read(4), self.f.read(size)
        body = bytes(c ^ mask[i % 4] for i, c in enumerate(body))
        return kind & 15, json.loads(body) if kind & 15 == 1 else body


def test_rn168_the_line_enters_beats_and_delivers():
    seen = {}

    def talk(w):
        def wait_for(op):
            while True:
                kind, m = w.got()
                if kind == 1 and m["op"] == op:
                    return m
                if kind == 1 and m["op"] == 1:
                    w.send({"op": 11})
        seen["enter"] = wait_for(2)["d"]
        w.send({"op": 0, "s": 1, "t": "READY", "d": {"guilds": ["x" * 70000]}})
        seen["beat"] = wait_for(1)["d"]
        w.send({"op": 11})
        w.send(b"oi", 9)
        while (m := w.got())[0] != 10:
            w.send({"op": 11})
        seen["pong"] = m[1]
        raw = w.frame({"op": 0, "s": 2, "t": "MESSAGE_CREATE", "d": {"content": "olá" * 60}})
        w.c.sendall(raw[:20])                                           # chega aos pedaços
        time.sleep(0.15)
        w.c.sendall(raw[20:])
        body = json.dumps({"op": 0, "s": 3, "t": "OUTRO", "d": {}}).encode()
        w.send(body[:10], 1, False)
        w.send(body[10:], 0)
        w.send((4004).to_bytes(2, "big"), 8)
    w = Wire(talk)
    g = gateway.Gateway(KEY, w.url)
    out = []
    with pytest.raises(gateway.Closed) as e:
        for _ in range(200):
            out += g.events(0.1)
    g.close()
    w.t.join(5)
    assert w.error is None and e.value.code == 4004
    assert seen["enter"]["token"] == KEY and seen["enter"]["intents"] == 1 << 12
    assert seen["enter"]["presence"]["status"] == "invisible"
    assert seen["beat"] == 1 and seen["pong"] == b"oi"
    assert out == [("MESSAGE_CREATE", {"content": "olá" * 60}), ("OUTRO", {})]


def test_rn168_a_silent_line_is_dropped():
    def talk(w):
        while w.got()[1].get("op") != 2:
            pass
        w.send({"op": 0, "s": 1, "t": "READY", "d": {}})
        time.sleep(1.5)                                                 # não responde aos sinais de vida
    w = Wire(talk)
    g = gateway.Gateway(KEY, w.url)
    with pytest.raises(gateway.Closed):
        for _ in range(12):
            g.events(0.1)
    g.close()


# ---------------------------------------------------------------- no Windows e no HUD
@pytest.mark.skipif(vault._api() is None, reason="só no Windows")
def test_rn168_windows_keeps_the_key():
    name = "hPRO teste"
    assert vault.read(name) == ""
    try:
        assert vault.write(name, KEY) and vault.read(name) == KEY and vault.named("PRO TESTE") == [KEY]
    finally:
        vault.delete(name)
    assert vault.read(name) == ""


@needs_display
def test_rn168_card_links_and_makes_the_channels(tmp_path, monkeypatch, dc):
    monkeypatch.chdir(tmp_path)
    from hpro import gui
    from hpro.ui import robot_card
    monkeypatch.setattr(gui, "CFG_PATH", tmp_path / "c.yaml")
    monkeypatch.setattr(gui, "Discord", lambda _trace: dc)
    monkeypatch.setattr(robot_card.discord, "keys_here", lambda _f: [KEY])
    opened = []
    monkeypatch.setattr(robot_card.webbrowser, "open", opened.append)
    app = open_app(gui)
    try:
        monkeypatch.setattr(app, "background", lambda fn: fn())
        card = app.pages.robots[0]
        assert card.entry["show"] == "•" and not card.on.winfo_manager()
        card.connect_here()
        card.refresh()
        assert dc.ready and card.on.winfo_manager() and "@hera" in card.state["text"]
        assert app.fields["notify.enabled"].get() is True
        card.make_channels()
        card.refresh()
        assert "oauth2" in opened[-1] and "autorize" in card.state["text"]
        dc.web.can = discord.ADMIN
        card.make_channels()
        card.refresh()
        assert "Hera News" in card.state["text"] and dc.channels
        sent = []
        app.telegram.post = app.discord.post = lambda *a, **k: sent.append((a, k))
        app.tell_her("oi", b"x")
        assert sent == [(("oi", b"x"), {})]                             # com os canais, o privado fica só para o menu
        dc.channels = {}
        app.tell_her("oi", b"x")
        assert len(sent) == 3
    finally:
        app.destroy()
