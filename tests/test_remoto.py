"""Comandos pelo celular (RN-158) e o que ele tem para contar (RN-146)."""
import pytest

from hpro import remote
from hpro.play.ledger import Finds
from hpro.remote import BUTTONS, MENU, Remote, parse
from hpro.telegram import TelegramError

from .test_bot_flow import make_bot
from .test_telegram import pair, tg  # noqa: F401
from .test_ui import needs_display, open_app


def says(t, n, text, chat=77, who=None, kind="private"):
    t.server.updates.append({"update_id": n, "message": {
        "text": text, "chat": {"id": chat, "type": kind}, "from": {"id": who or chat}}})


class App:
    def __init__(self, t):
        from hpro.config import Config
        self.telegram, self.cfg, self.bot, self.said = t, Config(), None, []
        self.log = self.trace = self.said.append
        self.recent = ["[10:00:00] oi"]


def test_rn158_every_button_and_command_is_understood():
    for label in (b for row in BUTTONS for b in row):
        assert parse(label)[0], label
    for name in MENU:
        assert parse(f"/{name}")[0] == name and hasattr(Remote, f"_{name}")
        assert name.isalpha() and len(MENU[name]) <= 256                # regras do Telegram para o menu
    assert parse("/status@hera_bot") == ("status", "") and parse("Iniciar") == ("continuar", "")
    assert parse("não capturar Mr. Mime") == ("naocapturar", "mr. mime")
    assert parse("/capturar  pikachu") == ("capturar", "pikachu")
    assert parse("bom dia")[0] == "" == parse("👍")[0]


def test_rn158_only_her_private_chat_is_heard(tg):  # noqa: F811
    pair(tg)
    n = len(tg.server.calls)
    says(tg, 10, "/parar", chat=5)
    says(tg, 11, "/parar", chat=77, who=5)
    says(tg, 12, "/parar", chat=77, kind="group")
    says(tg, 13, "/status")
    assert tg.hear(4) == (14, ["/status"])
    assert all(m == "getUpdates" for m, _ in tg.server.calls[n:])       # ninguém mais recebe resposta


def test_rn158_an_order_is_obeyed_once_and_never_late(tg):  # noqa: F811
    pair(tg)
    app = App(tg)
    r, sent = Remote(app), []
    tg.post = sent.append
    says(tg, 10, "/pausar")                                             # chegou com o hPRO fechado
    says(tg, 11, "/ultimas")
    after, live = r.listen_once(0, False)
    r.tick()
    assert (after, live) == (12, True) and "não fiz" in sent[0] and "oi" in sent[1]
    assert tg.server.calls[-1][1]["offset"] == 12                       # recebido: não volta na próxima abertura
    says(tg, 12, "/pausar")
    after, live = r.listen_once(after, live)
    r.tick()
    assert "já está parada" in sent[2] and "📱 pelo Telegram: pausar" in app.said
    r.listen_once(after, live)
    r.tick()
    assert len(sent) == 3


def test_rn158_what_she_sends_after_the_greeting_is_fresh(tg):  # noqa: F811
    pair(tg)
    app = App(tg)
    r, greeted = Remote(app), []
    says(tg, 10, "/pausar")

    def greet(*_a):
        greeted.append(r._heard.qsize())
        says(tg, 11, "/parar")
        r.close()
    tg.greet = greet
    r._listen()
    assert greeted == [1] and [r._heard.get_nowait() for _ in range(2)] == [("/pausar", True), ("/parar", False)]


def test_rn158_forgotten_robot_is_not_obeyed(tg):  # noqa: F811
    pair(tg)
    says(tg, 10, "/parar")
    real = tg._call

    def forgets(*a, **k):
        out = real(*a, **k)
        tg.key = ""
        return out
    tg._call = forgets
    assert tg.hear(4) == (0, [])


def test_rn158_greets_once_per_version_and_an_error_never_shows_the_key(tg, tmp_path):  # noqa: F811
    from hpro.telegram import Telegram
    pair(tg)
    tg.greet("1.0", "oi", BUTTONS, MENU)
    menu, hello = tg.server.calls[-2:]
    assert menu[0] == "setMyCommands" and menu[1]["scope"]["chat_id"] == 77
    assert hello[1]["reply_markup"]["keyboard"] == BUTTONS
    assert Telegram(print, tg.server, tmp_path / "telegram.dat").greeted == "1.0"
    tg.server.fail = [409]
    with pytest.raises(TelegramError, match="outro programa"):
        tg.hear(0)


def test_rn158_orders_to_the_hunt(tmp_path, monkeypatch, tg):  # noqa: F811
    bot, logs, _ = make_bot(tmp_path, enabled=False)
    app = App(tg)
    app.bot, app.cfg = bot, bot.cfg
    r = Remote(app)
    try:
        assert "Parado" in r.answer("status")
        monkeypatch.setattr(type(bot), "running", property(lambda _s: True))
        bot.cfg.zone, bot.stats.state, bot.stats.last_enemy = "Route 3", "caçando", "nidoran-f"
        said = r.answer("status")
        assert "🟢 Caçando" in said and "Route 3" in said and "Nidoran F" in said
        assert "Já estou" in r.answer("continuar")
        bot.attention_pause("sem PP")
        assert "Preciso de você: sem PP" in r.answer("status") and "Volto sozinho" in r.answer("status")
        assert "Pausado" in r.answer("⏸ Pausar") and bot.paused and not bot.resume_at     # não volta sozinho
        assert "Voltando" in r.answer("continuar") and not bot.paused and not bot.alert
        assert "não há trajeto" in r.answer("curar")
        bot.trips._known["pokecenter"] = object()
        bot.trips._not_before["pokecenter"] = 9e12                      # acabou de ir: ela manda mesmo assim
        assert "Vou ao Pokécenter" in r.answer("curar") and bot.trips._want == "pokecenter"
        assert "já estou a caminho" in r.answer("curar")
        bot.battle.ended_at = 0.0
        bot.trips.trip, bot.dialogs.due = None, False
        assert not bot._reopen_due()
        assert "Fecho e abro" in r.answer("reabrir") and bot._reopen_due()
        assert "Parado" in r.answer("parar") and bot.stopping
        assert "Ainda estou parando" in r.answer("continuar")
        assert "Não entendi" in r.answer("oi")
        bot.cfg.notify.commands = False
        assert r.answer("status") == ""
    finally:
        bot.vision.stop()


def test_rn158_starting_from_afar_opens_the_closed_game(tmp_path, monkeypatch):
    bot, logs, _ = make_bot(tmp_path, enabled=False)
    monkeypatch.setattr(bot.win, "find", lambda: False, raising=False)
    monkeypatch.setattr(bot, "_load_zone", lambda: True)
    monkeypatch.setattr(bot.frozen, "start", lambda: None)
    asked = []

    def reopen(why, **kw):
        asked.append((why, kw))
        bot._stop.set()
    monkeypatch.setattr(bot, "reopen_game", reopen)
    bot.start()
    bot.join(10)
    assert not asked and any("não encontrada" in line for line in logs)  # pelo botão do HUD, só avisa
    bot.start(open_game=True)
    bot.join(10)
    assert asked and asked[0][1]["keep"]


def test_rn146_finds_are_remembered(tmp_path, monkeypatch, tg):  # noqa: F811
    bot, _, _ = make_bot(tmp_path, enabled=False)
    app = App(tg)
    app.bot = bot
    r = Remote(app)
    try:
        assert "Nenhum raro" in r.answer("raros") and "Nenhuma captura" in r.answer("capturas")
        for enemy, rare, result in (("zubat", "", "derrotado"), ("arbok", "Christmas", "derrotado"),
                                    ("mankey", "", "capturado")):
            b = bot.battle
            b.start()
            b.ctx.enemy, b.ctx.level, b.ctx.result = enemy, 14, result
            b.ctx.shiny_alerted, b.ctx.rare_kind = bool(rare), rare
            b.end()
        b.start()
        b.ctx.enemy, b.ctx.shiny_alerted, b.ctx.rare_kind = "abra", True, "Shiny"
        b.drop()
        rare = r.answer("raros").splitlines()
        assert len(rare) == 3 and "Shiny Abra: o jogo fechou" in rare[1]
        assert "Christmas Arbok Lv14: derrotado" in rare[2]
        got = r.answer("capturas")
        assert "Hoje: 1" in got and "Mankey Lv14" in got and "Arbok" not in got and "Zubat" not in got
    finally:
        bot.vision.stop()
    (tmp_path / "x.csv").write_bytes(b"\xff\xfelixo")
    assert Finds(tmp_path / "x.csv").rows() == []


@needs_display
def test_rn158_the_hud_obeys_without_opening_windows(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    from hpro import gui
    monkeypatch.setattr(gui, "CFG_PATH", tmp_path / "c.yaml")

    def boom(*_a, **_k):
        raise AssertionError("abriu uma janela com ela longe")
    monkeypatch.setattr("tkinter.messagebox.showerror", boom)
    monkeypatch.setattr("tkinter.messagebox.showinfo", boom)
    app = open_app(gui)
    try:
        r = app.remote
        assert "zona" in r.answer("iniciar") and "Ainda não cacei" in r.answer("status")
        assert "Pikachu" in r.answer("capturar pikachu") and app.cfg.catch.targets == ["pikachu"]
        assert "pikachu" in (tmp_path / "c.yaml").read_text("utf-8")
        assert "já está" in r.answer("capturar pikachu") and "Não conheço" in r.answer("capturar xyzxyz")
        assert "Desmarcado" in r.answer("não capturar pikachu") and app.cfg.catch.targets == []
        assert "pelo Telegram" in r.answer("últimas")
        monkeypatch.setattr(app, "background", lambda fn: fn())
        sent = []
        app.telegram.post = sent.append
        monkeypatch.setattr(app.update_button.updater, "install", lambda: app.update_button.updater.running)
        assert "Procurando" in r.answer("atualizar")
        assert "mais nova" in sent[0] and app.update_button.answer is None
        monkeypatch.setattr(r, "answer", boom)
        r._heard.put(("status", False))
        r.tick()                                                        # um erro não derruba o HUD
        assert "Algo deu errado" in sent[-1]
        assert remote.WAIT_S < 50
    finally:
        app.destroy()
