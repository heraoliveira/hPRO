"""Aviso no celular pelo Telegram (RN-145), com um Telegram de mentira."""
import io
import json
import urllib.error

import pytest

from hpro import telegram
from hpro.config import Config
from hpro.telegram import Telegram, TelegramError, find_key

from .test_bot_flow import make_bot
from .test_ui import needs_display, open_app

KEY = "123456789:" + "AAE_x-" * 6


class Server:
    """O que o Telegram responderia."""

    def __init__(self):
        self.calls, self.updates, self.fail = [], [], []

    def __call__(self, req, timeout=0):
        method, data = req.full_url.rsplit("/", 1)[1], json.loads(req.data)
        self.calls.append((method, data))
        if self.fail:
            e = self.fail.pop(0)
            if isinstance(e, Exception):
                raise e
            body = {"ok": False, "error_code": e, "parameters": {"retry_after": 7} if e == 429 else {}}
            raise urllib.error.HTTPError(req.full_url, e, "x", {}, io.BytesIO(json.dumps(body).encode()))
        result = {"getMe": {"username": "hera_bot"}, "sendMessage": {}}.get(method)
        if method == "getUpdates":
            result = [u for u in self.updates if u["update_id"] >= data["offset"]]
        return io.BytesIO(json.dumps({"ok": True, "result": result}).encode())

    def says(self, n, text, chat=77, kind="private"):
        self.updates.append({"update_id": n, "message": {"text": text, "chat": {"id": chat, "type": kind}}})


@pytest.fixture
def tg(tmp_path, monkeypatch):
    said, server = [], Server()
    t = Telegram(said.append, server, tmp_path / "telegram.dat")
    t.said, t.server = said, server
    clock = [1000.0]
    monkeypatch.setattr(telegram.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    t.clock = clock
    return t


def pair(t):
    url = t.connect(f"Done! Use this token:\n{KEY}\nKeep it safe")
    t.server.says(1, "/start outra-coisa", chat=5)                     # alguém que achou o robô antes dela
    t.server.says(2, "/start " + url.split("start=")[1], chat=6, kind="group")
    t.server.says(3, "/start " + url.split("start=")[1])
    t.wait_start()
    return url


def test_rn145_key_is_found_in_whatever_she_pastes():
    assert find_key(f"  {KEY}\n") == KEY == find_key(f"HTTP API:\n{KEY}\nKeep") and not find_key("hera_bot 12345")


def test_rn145_only_she_can_pair_and_it_is_remembered(tg, tmp_path):
    url = pair(tg)
    assert url.startswith("https://t.me/hera_bot?start=") and tg.ready and tg.chat == 77
    tg.send("oi")
    assert tg.server.calls[-1] == ("sendMessage", {"chat_id": 77, "text": "oi"})
    again = Telegram(tg.said.append, tg.server, tmp_path / "telegram.dat")
    assert again.ready and (again.key, again.chat, again.robot) == (KEY, 77, "hera_bot")
    again.forget()
    assert not again.ready and not (tmp_path / "telegram.dat").exists()


def test_rn145_gives_up_waiting_when_the_hud_closes(tg):
    tg.connect(KEY)
    with pytest.raises(TelegramError, match="Começar"):
        tg.wait_start(lambda: True)
    assert not tg.ready


def test_rn145_errors_are_plain_words_without_the_key(tg):
    with pytest.raises(TelegramError, match="não parece a chave"):
        tg.connect("minha senha")
    assert not tg.server.calls                                         # nada do que ela digitou errado sai do PC
    for fail, words in ((401, "não vale"), (403, "bloqueado"), (500, "erro 500"),
                        (urllib.error.URLError(f"https://api.telegram.org/bot{KEY}/getMe"), "internet")):
        tg.server.fail = [fail]
        with pytest.raises(TelegramError, match=words) as e:
            tg.connect(KEY)
        assert KEY not in str(e.value) and KEY not in repr(e.value) and e.value.__cause__ is None


def test_rn145_without_internet_tries_three_times_and_the_hunt_goes_on(tg):
    pair(tg)
    n = len(tg.server.calls)
    tg.server.fail = [OSError(), 429]
    tg._post("raro!")
    assert len(tg.server.calls) == n + 3 and not tg.said and tg.clock[0] == 1035
    tg.server.fail = [OSError(), OSError(), OSError()]
    tg._post("raro!")
    assert "não chegou" in tg.said[-1] and KEY not in "".join(tg.said)
    n, tg.server.fail = len(tg.server.calls), [403]
    tg._post("raro!")
    assert len(tg.server.calls) == n + 1                               # bloqueado: insistir não resolve


def test_rn145_damaged_file_only_asks_to_connect_again(tmp_path):
    said = []
    (tmp_path / "t.dat").write_text("lixo", "utf-8")
    assert not Telegram(said.append, None, tmp_path / "t.dat").ready and "ligue de novo" in said[0]


def test_rn145_what_is_told_and_when(tmp_path):
    c = Config().notify
    assert not c.enabled and c.rare and c.needs                        # desligado por padrão
    bot, _, _ = make_bot(tmp_path, enabled=False)
    sent = []
    bot._tell = sent.append
    try:
        bot.attention_pause("sem PP")
        assert not sent
        bot.cfg.notify.enabled = True
        bot.resume()
        bot.attention_pause("sem PP")
        assert len(sent) == 1 and "sem PP" in sent[0] and "Volto sozinho em 30 min" in sent[0]
        bot.resume()
        bot.cfg.notify.needs = False
        bot.attention_pause("sem PP", resume=False)
        assert len(sent) == 1
        bot.battle.active, bot.battle.ctx.enemy, bot.battle.ctx.result = True, "zubat", "capturado"
        bot.battle.end()
        assert len(sent) == 1                                          # batalha comum não avisa
        bot.battle.active, bot.battle.ctx.shiny_alerted = True, True
        bot.battle.end()
        assert "Zubat: capturado" in sent[1]
    finally:
        bot.vision.stop()


def test_rn145_the_key_is_not_in_the_settings_file(tmp_path):
    Config().save(tmp_path / "c.yaml")
    text = (tmp_path / "c.yaml").read_text("utf-8")
    assert "notify" in text and "key:" not in text.replace("hotkey_stop:", "") and "token" not in text


@needs_display
def test_rn145_card_walks_her_through(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    from hpro import gui
    from hpro.ui import telegram_card
    monkeypatch.setattr(gui, "CFG_PATH", tmp_path / "c.yaml")
    opened = []
    monkeypatch.setattr(telegram_card.webbrowser, "open", opened.append)
    app = open_app(gui)
    try:
        monkeypatch.setattr(app, "background", lambda fn: fn())
        card, tg, server = app.pages.telegram, app.telegram, Server()
        tg._open, tg.path = server, tmp_path / "t.dat"
        assert card.entry["show"] == "•" and card.steps.winfo_manager() and not card.on.winfo_manager()
        card.key.set("errada")
        card.connect()
        assert "não parece a chave" in card.state["text"] and not card.busy
        monkeypatch.setattr(telegram.secrets, "token_urlsafe", lambda _n: "abc")
        server.says(1, "/start abc")
        assert app.fields["notify.enabled"].get() is False
        card.key.set(KEY)
        card.connect()
        card.refresh()
        assert opened == ["https://t.me/hera_bot?start=abc"] and tg.ready and card.key.get() == ""
        assert app.fields["notify.enabled"].get() is True
        assert card.on.winfo_manager() and not card.line.winfo_manager() and "Ligado" in card.state["text"]
        card.disconnect()
        assert not tg.ready and card.line.winfo_manager()
    finally:
        app.destroy()
