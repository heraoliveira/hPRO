"""Painéis, ordens e conversa pelo celular (RN-158, RN-159), limites (RN-063) e achados (RN-146)."""
import json
import re
import time

import cv2
import numpy as np
import pytest

from hpro.ai.client import OllamaClient, VisionUnavailable
from hpro.bot import next_time
from hpro.messenger import LONGEST, Said
from hpro.messenger import cut as _cut
from hpro.play.ledger import Finds
from hpro.remote import Remote, chat, link
from hpro.remote.pages import FIXED, MENU, Page
from hpro.remote.words import LOOK, ORDERS, PANELS, VIEWS, clock, parse, says_yes
from hpro.telegram import TelegramError

from .test_bot_flow import Resp, make_bot
from .test_telegram import pair, tg  # noqa: F401
from .test_ui import needs_display, open_app


def says(t, n, text, chat=77, who=None, kind="private"):
    t.server.updates.append({"update_id": n, "message": {
        "text": text, "chat": {"id": chat, "type": kind}, "from": {"id": who or chat}}})


def taps(t, n, what, at=50, chat=77, who=None):
    t.server.updates.append({"update_id": n, "callback_query": {
        "id": f"q{n}", "data": what, "from": {"id": who or chat},
        "message": {"message_id": at, "chat": {"id": chat, "type": "private"}}}})


class Field:
    def __init__(self, cfg, key):
        self.at, _, self.name = key.partition(".")
        self.at = getattr(cfg, self.at)

    def get(self):
        return getattr(self.at, self.name)

    def set(self, v):
        setattr(self.at, self.name, v)


class App:
    """O HUD, sem janelas."""

    def __init__(self, t, bot=None):
        from hpro.config import Config
        self.telegram, self.bot, self.said = t, bot, []
        self.cfg = bot.cfg if bot else Config()
        self.log = self.trace = self.said.append
        self.recent = ["[10:00:00] <oi> & tchau"]
        self.update_button = type("B", (), {"found": "", "busy": "", "ready": False})()
        self.fields = {k: Field(self.cfg, k) for k in ("catch.max_balls", "catch.targets", "catch.catch_uncaught",
                                                       "safety.max_battles", "safety.max_minutes", "safety.stop_at",
                                                       "notify.rare", "notify.photo", "notify.needs")}

    def _values(self):
        return self.fields

    def save(self):
        return True


@pytest.fixture
def hunt(tmp_path, monkeypatch, tg):  # noqa: F811
    """(remoto, caça “andando”)"""
    bot, _, _ = make_bot(tmp_path, enabled=False)
    monkeypatch.setattr(type(bot), "running", property(lambda _s: True))
    pair(tg)
    r = Remote(App(tg, bot))
    yield r, bot
    bot.vision.stop()


def ask(r, text, late=False):
    page = r.answer(Said(text), late)
    return page.text if page else ""


def tap(r, what, late=False):
    return r.answer(Said(tap=what, message=50), late)


def outs(r):
    """[(página, mensagem a trocar)]"""
    out = []
    while not r._out.empty():
        page, said = r._out.get_nowait()
        out.append((page, said.message))
    return out


# ---------------------------------------------------------------- entender
def test_rn158_words_become_panels_and_orders():
    for label in (b for row in FIXED for b in row):
        assert parse(label)[0], label
    for name in PANELS:
        assert parse(f"/{name}") == (name, "") and re.fullmatch(r"[a-z0-9_]{1,32}", name)      # regra do Telegram
    assert parse("/status@hera_bot") == ("caca", "") and parse("Iniciar") == ("continuar", "")
    assert parse("não capturar Mr. Mime") == ("naocapturar", "mr. mime")
    assert parse("/capturar  pikachu") == ("capturar", "pikachu") and parse("Bolas 10!") == ("bolas", "10")


@pytest.mark.parametrize("text", ["bom dia", "👍", "continuar é seguro?", "status da caça foi bom?", "bolas acabaram?",
                                  "parar de caçar seria ruim?", "capturas de hoje foram boas"])
def test_rn159_a_sentence_is_never_an_order(text):
    assert parse(text) == ("", "")


def test_rn063_hours_as_she_writes_them():
    noon = time.mktime((2026, 12, 28, 12, 0, 0, 0, 0, -1))
    for said, want in (("as 22h", "22:00"), ("22:30", "22:30"), ("as 22h30", "22:30"), ("as 7", "07:00"),
                       ("em 2h", "14:00"), ("em 90 min", "13:30"), ("em 1h30", "13:30"), ("daqui a 2 horas", "14:00"),
                       ("em 1 hora e 15 minutos", "13:15"), ("em 2", ""), ("as 25h", ""), ("as 10:75", ""),
                       ("em 30h", ""), ("de cacar", ""), ("em", "")):
        assert clock(said, noon) == want, said
    assert next_time("22:30", noon) - noon == 10.5 * 3600 and next_time("11:00", noon) - noon == 23 * 3600
    assert next_time("", noon) == next_time("lixo", noon) == 0


# ---------------------------------------------------------------- escutar
def test_rn158_only_her_private_chat_is_heard(tg):  # noqa: F811
    pair(tg)
    n = len(tg.server.calls)
    says(tg, 10, "/parar", chat=5)
    says(tg, 11, "/parar", chat=77, who=5)
    says(tg, 12, "/parar", chat=77, kind="group")
    taps(tg, 13, "d:controle:parar", who=5)
    assert tg.hear(4) == (14, [])
    assert all(m == "getUpdates" for m, _ in tg.server.calls[n:])       # ninguém mais recebe resposta
    says(tg, 14, "/status")
    taps(tg, 15, "p:menu")
    assert tg.hear(14) == (16, [Said("/status"), Said(tap="p:menu", message=50, id="q15")])


def test_rn158_an_order_is_obeyed_once_and_never_late(hunt):
    r, bot = hunt
    says(r.tg, 10, "/pausar")                                           # chegou com o hPRO fechado
    taps(r.tg, 11, "d:controle:pausar")
    says(r.tg, 12, "/registro")
    after, live = r.listen_once(0, False)
    r.tick()
    late, tapped, log = (p.text for p, _ in outs(r))
    assert (after, live) == (13, True) and "não fiz" in late and "não fiz" in tapped and not bot.paused
    assert "&lt;oi&gt; &amp; tchau" in log                              # nada do registro vira formatação
    assert r.tg.server.calls[-1][1]["offset"] == 13                     # recebido: não volta na próxima abertura
    says(r.tg, 13, "/pausar")
    after, live = r.listen_once(after, live)
    r.tick()
    assert bot.paused and "Pausei" in outs(r)[0][0].text and "📱 pelo celular: pausar" in r.app.said
    r.listen_once(after, live)
    r.tick()
    assert not outs(r)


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


def test_rn158_what_she_sends_after_the_greeting_is_fresh(tg):  # noqa: F811
    pair(tg)
    r, greeted = Remote(App(tg)), []
    says(tg, 10, "/pausar")

    def greet(*_a):
        greeted.append(r._heard.qsize())
        says(tg, 11, "/parar")
        r.close()
    tg.greet = greet
    r._listen()
    assert greeted == [1]
    assert [(s.text, late) for s, late in (r._heard.get_nowait() for _ in range(2))] == [("/pausar", True),
                                                                                       ("/parar", False)]


def test_rn158_greets_once_per_version_and_an_error_never_shows_the_key(tg, tmp_path):  # noqa: F811
    from hpro.telegram import Telegram
    pair(tg)
    tg.greet("1.0", "oi", FIXED, PANELS)
    menu, hello = tg.server.calls[-2:]
    assert menu[0] == "setMyCommands" and menu[1]["scope"]["chat_id"] == 77
    assert hello[1]["reply_markup"]["keyboard"] == FIXED
    assert Telegram(print, tg.server, tmp_path / "telegram.dat").greeted == "1.0"
    tg.server.fail = [409]
    with pytest.raises(TelegramError, match="outro programa"):
        tg.hear(0)


# ---------------------------------------------------------------- painéis
def everything(r):
    """Todos os painéis a que se chega tocando, a partir do menu."""
    seen, todo = {}, ["menu"]
    while todo:
        name = todo.pop()
        if name not in seen:
            seen[name] = r.pages.page(name)
            todo += [w[2:] for row in seen[name].buttons for _, w in row if w.startswith("p:")]
    return seen


def test_rn158_every_panel_is_reached_from_the_menu_and_every_button_works(hunt):
    r, bot = hunt
    bot.cfg.catch.targets = ["mr-mime", "nidoran-f", "abra"]
    bot.cfg.safety.stop_at, bot.cfg.safety.max_battles, bot.cfg.safety.max_minutes = "22:00", 900, 60
    bot.stats.exp_by, bot.stats.last_enemy = {"raichu": 1200, "xatu": 90}, "zubat"
    pages = everything(r)
    assert {*PANELS, *VIEWS} == LOOK and set(pages) == LOOK
    orders = {k for group in ORDERS.values() for k in group}
    for name, p in pages.items():
        assert p.text.count("<b>") == p.text.count("</b>") and len(p.text) < LONGEST
        assert name == "menu" or any(w == "p:menu" for row in p.buttons for _, w in row), name      # sempre há volta
        for label, what in (b for row in p.buttons for b in row):
            assert len(what.encode()) <= 64 and len(label) <= 45, what                          # limite do Telegram
            kind, page, *more = what.split(":", 2)
            assert page in LOOK
            if kind == "d":
                assert parse("/" + more[0])[0] in orders, what
            elif kind == "t":
                assert more[0] in r.app.fields
    assert pages["menu"].buttons == MENU


def test_rn158_tapping_changes_the_same_message(hunt):
    r, bot = hunt
    taps(r.tg, 10, "d:controle:pausar", at=123)
    r.listen_once(0, True)
    r.tick()
    (page, at), = outs(r)
    assert bot.paused and at == 123 and "Pausei" in page.text and "⏸ <b>Pausado</b>" in page.text
    assert ("▶ Continuar", "d:controle:continuar") in page.buttons[0]    # o botão já é o outro
    r._show(page, at)
    method, data = r.tg.server.calls[-1]
    assert method == "editMessageText" and data["message_id"] == 123 and data["parse_mode"] == "HTML"
    first = data["reply_markup"]["inline_keyboard"][0][0]
    assert first == {"text": "▶ Continuar", "callback_data": "d:controle:continuar"}
    r.tg.server.fail = [400]                                            # a mensagem foi apagada: manda outra
    r._show(page, at)
    assert [m for m, _ in r.tg.server.calls[-2:]] == ["editMessageText", "sendMessage"]


def test_rn158_a_long_page_is_cut_without_breaking_it():
    text = _cut("<b>a</b>\n" + "x\n" * 1700 + "<pre>" + "y\n" * 900 + "</pre>")
    assert len(text) <= LONGEST + 2 and "<pre>" not in text and text.endswith("…")


def test_rn158_unknown_taps_do_nothing(hunt):
    r, bot = hunt
    for what in ("x", "p:", "p:nada", "d:menu:status", "d:menu:rm", "t:avisos:notify.commands",
                 "t:avisos:window.input"):
        page = tap(r, what)
        assert page is None or "Avisos" in page.text
    assert bot.cfg.notify.commands and bot.cfg.window.input == "background" and not bot.paused


# ---------------------------------------------------------------- ordens
def test_rn158_orders_to_the_hunt(hunt):
    r, bot = hunt
    bot.cfg.zone, bot.stats.state, bot.stats.last_enemy = "Route 3", "caçando", "nidoran-f"
    said = ask(r, "status")
    assert "🟢 <b>Caçando</b> em Route 3" in said and "Nidoran F" in said
    assert "Já estou" in ask(r, "continuar")
    bot.attention_pause("sem PP")
    assert all(w in ask(r, "status") for w in ("Preciso de você", "sem PP", "Volto sozinho"))
    assert "Pausei" in ask(r, "⏸ Pausar") and bot.paused and not bot.resume_at            # não volta sozinho
    assert "Voltei" in ask(r, "continuar") and not bot.paused and not bot.alert
    assert "não há trajeto" in ask(r, "curar")
    bot.trips._known["pokecenter"] = object()
    bot.trips._not_before["pokecenter"] = 9e12                          # acabou de ir: ela manda mesmo assim
    assert "Vou ao Pokécenter" in ask(r, "curar") and bot.trips._want == "pokecenter"
    assert "já estou a caminho" in ask(r, "curar")
    bot.battle.ended_at = 0.0
    bot.trips.trip, bot.dialogs.due = None, False
    assert not bot._reopen_due()
    assert "Fecho e abro" in ask(r, "reabrir") and bot._reopen_due()
    assert "Parei" in ask(r, "parar") and bot.stopping
    assert "Ainda estou parando" in ask(r, "continuar")
    bot.cfg.notify.commands = False
    assert ask(r, "status") == ""


def test_rn063_limits_from_the_phone(hunt):
    r, bot = hunt
    c = bot.cfg
    assert "Até 10 bolas" in ask(r, "bolas 10") and c.catch.max_balls == 10
    assert "Até 11 bolas" in tap(r, "d:captura:bolas 11").text and c.catch.max_balls == 11
    assert "número de 1 a 99" in ask(r, "/bolas 0") and "número" in ask(r, "/bolas") and c.catch.max_balls == 11
    bot.stats.encounters = 60
    assert "pararia agora" in ask(r, "batalhas 50") and c.safety.max_battles == 0
    assert "160 batalhas" in tap(r, "d:limites:batalhas 160").text and c.safety.max_battles == 160
    assert "Sem limite" in ask(r, "batalhas 0") and c.safety.max_battles == 0
    assert "Paro" in ask(r, "parar às 22h30") and c.safety.stop_at == "22:30" and not bot.stopping
    assert "Paro às 22:30" in ask(r, "status")
    assert "não mexi" in ask(r, "/parar amanhã cedo") and c.safety.stop_at == "22:30" and not bot.stopping
    assert "Sem hora" in tap(r, "d:limites:parar nunca").text and c.safety.stop_at == ""
    page = tap(r, "t:avisos:notify.photo")
    assert not c.notify.photo and page.buttons[1][0][0].startswith("⬜")


def test_rn063_stops_once_at_the_hour_even_when_paused(tmp_path, monkeypatch):
    bot, logs, _ = make_bot(tmp_path, enabled=False)
    sent = []
    bot._tell, bot.cfg.notify.enabled = sent.append, True
    monkeypatch.setattr(bot, "_load_zone", lambda: True)
    monkeypatch.setattr(bot.frozen, "start", lambda: None)
    monkeypatch.setattr(bot, "_while_paused", lambda: None)
    monkeypatch.setattr("hpro.bot.next_time", lambda clock: time.time() + 0.6 if clock else 0.0)
    bot.cfg.safety.stop_at = "22:00"
    bot.start()
    bot.pause("teste")
    bot.join(10)
    assert not bot.running and bot.stop_spent and "chegou a hora" in sent[0]
    assert any("22:00" in line for line in logs)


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


# ---------------------------------------------------------------- achados e foto
def test_rn146_finds_are_remembered(hunt, tmp_path):
    r, bot = hunt
    assert "Nenhum raro" in ask(r, "raros") and "Nenhuma captura" in ask(r, "capturas")
    b = bot.battle
    for enemy, rare, result in (("zubat", "", "derrotado"), ("arbok", "Christmas", "derrotado"),
                                ("mankey", "", "capturado")):
        b.start()
        b.ctx.enemy, b.ctx.level, b.ctx.result = enemy, 14, result
        b.ctx.shiny_alerted, b.ctx.rare_kind = bool(rare), rare
        b.end()
    b.start()
    b.ctx.enemy, b.ctx.shiny_alerted, b.ctx.rare_kind = "abra", True, "Shiny"
    b.drop()
    rare = ask(r, "raros").splitlines()
    assert "Shiny Abra</b>: o jogo fechou" in rare[-2] and "Christmas Arbok</b> Lv14: derrotado" in rare[-1]
    got = ask(r, "capturas")
    assert "Mankey</b> Lv14" in got and "Arbok" not in got and "Zubat" not in got
    assert "Hoje: 2 raros e 1 captura." in ask(r, "achados")
    (tmp_path / "x.csv").write_bytes(b"\xff\xfelixo")
    assert Finds(tmp_path / "x.csv").rows() == []


def test_rn145_photo_of_the_rare_when_it_appears_and_at_the_end(tmp_path, fx, monkeypatch):
    bot, _, _ = make_bot(tmp_path, enabled=False)
    sent = []
    bot._tell, bot.cfg.notify.enabled = lambda *a: sent.append(a), True
    img = fx("battle_furret_idle")
    monkeypatch.setattr(bot, "grab", lambda: img)
    monkeypatch.setattr("hpro.play.battle.time.sleep", lambda _s: None)
    b = bot.battle
    try:
        b.start()
        st = b.reader.read(img, want_moves=False)
        st.form = "Christmas"
        b._celebrate(st)
        text, jpg = sent[0]
        seen = cv2.imdecode(np.frombuffer(jpg, np.uint8), 1)
        assert "Christmas" in text
        assert seen.shape[1] < img.shape[1] / 2 and seen.shape[0] < img.shape[0] / 2     # sem o chat
        b.ctx.enemy, b.ctx.result = "furret", "capturado"
        b.end()
        assert "capturado" in sent[1][0] and len(sent[1]) == 2
        bot.cfg.notify.photo = False
        b.start()
        b._celebrate(st)
        assert len(sent[2]) == 1                                        # ela desligou a foto: só o texto
    finally:
        bot.vision.stop()


def test_rn145_photo_goes_as_a_file_and_without_it_the_text_still_goes(tg):  # noqa: F811
    pair(tg)
    got = []

    def server(req, timeout=0):
        got.append((req.full_url.rsplit("/", 1)[1], req.data, req.get_header("Content-type")))
        return Resp({"ok": True, "result": {}})
    real, tg._open = tg._open, server
    tg._post("✨ raro", b"\xff\xd8foto")
    (method, body, kind), = got
    assert method == "sendPhoto" and kind.startswith("multipart/form-data; boundary=")
    mark = kind.split("=")[1].encode()
    assert body.count(b"--" + mark) == 4
    assert all(part in body for part in (b"\xff\xd8foto", "✨ raro".encode(), b"\r\n77\r\n"))
    tg._open = real
    tg.send_photo = lambda *_a: (_ for _ in ()).throw(TelegramError("não", 413))
    tg._post("✨ raro", b"x")
    assert tg.server.calls[-1][0] == "sendMessage"


# ---------------------------------------------------------------- conversar
def brain(answers, asked):
    def _open(req, timeout=None):
        body = json.loads(req.data)
        asked.append(body)
        out = answers.pop(0)
        if isinstance(out, Exception):
            raise out
        return Resp({"message": {"content": json.dumps(out)}})
    return OllamaClient(opener=_open)


def talk(r, text):
    """Pergunta e espera a resposta: a última página que apareceu."""
    shown = []
    r.chat.show = lambda page, at=0: shown.append((page, at)) or 9
    assert r.answer(Said(text)) is None
    t_end = time.time() + 5
    while r.chat.busy or len(shown) < 2:
        assert time.time() < t_end
        time.sleep(0.01)
    assert "Pensando" in shown[0][0].text and shown[1][1] == 9           # no lugar do “pensando”
    return shown[1][0]


def test_rn159_talks_with_the_local_ai_and_only_suggests(hunt, monkeypatch):
    r, bot = hunt
    monkeypatch.setattr(chat, "start_ollama", lambda _log: False)
    assert "ligue a IA local" in ask(r, "como foi a tarde?")             # desligada: diz o que fazer
    bot.cfg.vision.enabled = True
    bot.stats.encounters, asked = 42, []
    bot.battle.album.folder.mkdir(parents=True)
    bot.battle.album.finish({"quando": "20261228-150000", "especie": "nidoran-f"}, "derrotado")
    r.chat.client = brain([{"reply": "Foi boa <3", "command": "nenhum", "arg": ""},
                           {"reply": "Posso parar às 22h.", "command": "parar", "arg": "às 22:00"},
                           {"reply": "Olha:", "command": "raros", "arg": ""},
                           {"reply": "x", "command": "formatar", "arg": ""},
                           VisionUnavailable("fora")], asked)
    assert talk(r, "como foi a tarde?") == Page("Foi boa &lt;3")
    prompt = asked[0]["messages"][1]["content"]
    assert "42 encontros" in prompt and "28/12 à tarde: 1 encontros (Nidoran F 1)" in prompt and "<b>" not in prompt
    assert "&lt;oi" not in prompt and "tchau" not in prompt              # o registro pode ter frase de outro jogador
    page = talk(r, "descansa de noite, tá?")
    assert "como foi a tarde?" in asked[1]["messages"][1]["content"]     # lembra da conversa
    assert "Quer que eu faça" in page.text and bot.cfg.safety.stop_at == ""      # sozinha ela não faz nada
    assert "Paro" in ask(r, "sim") and bot.cfg.safety.stop_at == "22:00"
    bot.cfg.safety.stop_at, yes = "", page.buttons[0][0][1]
    assert "venceu" in tap(r, yes).text and bot.cfg.safety.stop_at == ""         # um sim vale uma vez
    for age, token, want in ((0, yes, "22:00"), (chat.PROPOSAL_S + 1, yes, ""), (0, "y:caca:outra", "")):
        bot.cfg.safety.stop_at = ""
        r.chat._order = ("parar às 22:00", yes.rpartition(":")[2], time.time() - age)
        tap(r, token)
        assert bot.cfg.safety.stop_at == want
    assert talk(r, "e os raros?").buttons == [[("👀 Ver no painel", "p:raros")]]
    assert "Me enrolei" in talk(r, "formata o pc").text                  # ordem que não existe
    assert "não respondeu" in talk(r, "oi").text


def test_rn159_waits_for_the_battle_and_answers_one_at_a_time(hunt, monkeypatch):
    r, bot = hunt
    bot.cfg.vision.enabled, asked = True, []
    monkeypatch.setattr(chat, "QUIET_S", 0)
    bot.battle.active = True
    r.chat.client = brain([], asked)
    assert "batalha longa" in talk(r, "oi").text and not asked           # a placa de vídeo é da caça
    r.chat.busy = True
    assert "Ainda estou pensando" in ask(r, "e aí?")


def test_rn159_what_the_ai_reads_fits_its_memory(hunt):
    from hpro.ai import talk as t
    r, bot = hunt
    asked = []
    t.ask(brain([{"reply": "oi", "command": "nenhum", "arg": ""}], asked), "x" * 900, "f" * 20000, chat.COMMANDS,
          [("q" * 900, "a" * 900)] * 9)
    assert len(asked[0]["messages"][1]["content"]) < 11000


def test_rn159_yes():
    assert says_yes("Sim!") and says_yes("pode fazer") and not says_yes("sim mas só amanhã de manhã")
    assert not says_yes("não") and not says_yes("")


# ---------------------------------------------------------------- no HUD de verdade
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
        r = app.remotes[0]
        assert len(everything(r)) == len(LOOK)
        assert "zona" in ask(r, "iniciar") and "Ainda não cacei" in ask(r, "status")
        assert "Pikachu" in ask(r, "capturar pikachu") and app.cfg.catch.targets == ["pikachu"]
        assert "pikachu" in (tmp_path / "c.yaml").read_text("utf-8")
        assert "já está" in ask(r, "capturar pikachu") and "Não conheço" in ask(r, "capturar xyzxyz")
        assert "Desmarquei" in ask(r, "não capturar pikachu") and app.cfg.catch.targets == []
        tap(r, "t:avisos:notify.rare")
        assert ask(r, "bolas 7") and app.cfg.catch.max_balls == 7 and not app.cfg.notify.rare
        ask(r, "parar às 23h")
        assert app.fields["safety.stop_at"].get() == app.cfg.safety.stop_at == "23:00"
        app.fields["safety.stop_at"].var.set("23:")                     # ela deixou pela metade no PC
        assert "pela metade" in ask(r, "bolas 8")
        app.fields["safety.stop_at"].var.set("7:05")
        assert app.fields["safety.stop_at"].get() == "07:05"
        monkeypatch.setattr(app, "background", lambda fn: fn())
        sent = []
        app.telegram.post = sent.append
        monkeypatch.setattr(app.update_button.updater, "install", lambda: app.update_button.updater.running)
        assert "Procurando" in ask(r, "atualizar")
        app.update_button.refresh()
        assert "mais nova" in sent[0] and app.update_button.answer is None
        monkeypatch.setattr(r, "answer", boom)
        r._heard.put((Said("status"), False))
        r.tick()                                                        # um erro não derruba o HUD
        assert "Algo deu errado" in outs(r)[-1][0].text and link.WAIT_S < 50
    finally:
        app.destroy()
