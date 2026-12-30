"""O ciclo do programa: abrir, começar, tropeçar, parar e guardar, sem o jogo."""
import sys
import time
from types import SimpleNamespace

import numpy as np
import pytest

from hpro import files
from hpro.ai import VisionService
from hpro.ai.client import CallStats, ModelMissing, VisionUnavailable
from hpro.ai.selftest import run_selftest
from hpro.brain import Action
from hpro.config import Config
from hpro.control.win import CaptureLost
from hpro.items import BagItem
from hpro.vision.battle import MoveSlot
from hpro.vision.layout import Anchor

from .test_bot_flow import make_bot
from .test_mochila import bag, state  # noqa: F401 - bag é a mochila de mentira de lá
from .test_ui import needs_display, open_app


# ------------------------------------------------------------ a sessão
@pytest.fixture
def bot(tmp_path, monkeypatch):
    b, logs, _ = make_bot(tmp_path, enabled=False)
    b.logs = logs
    monkeypatch.setattr(b, "_load_zone", lambda: True)
    monkeypatch.setattr("hpro.bot.time.sleep", lambda s: None)
    yield b
    b.stop("fim do teste")
    b.join(5)
    b.vision.stop()


def run(bot, tick, seconds=5.0):
    bot._tick = tick
    bot.start()
    bot.join(seconds)
    assert not bot.running, "o bot não parou"


def test_rn136_stopping_releases_everything_and_says_why(bot):
    run(bot, lambda: bot.stop("teste"))
    assert ("release_all",) in bot.win.inputs and bot.stats.state == "parado" and bot.stats.ended
    assert any("parando: teste" in x for x in bot.logs) and "parado — 0 encontros" in bot.logs[-1]


@pytest.mark.parametrize("limit", ["battles", "minutes"])
def test_rn063_session_ends_by_itself_after_the_battle(bot, limit):
    bot.cfg.safety.max_battles, bot.cfg.safety.max_minutes = (2, 0) if limit == "battles" else (0, 1)
    seen = []

    def tick():
        seen.append(1)
        bot.stats.encounters, bot.stats.started = 2, time.time() - 61
        bot.battle.active = len(seen) < 3                      # no meio de uma batalha não para
    run(bot, tick)
    assert len(seen) == 3 and any("limite de" in x for x in bot.logs)


def test_rn118_one_stumble_goes_on_five_in_a_minute_stop(bot):
    seen = []

    def tick():
        seen.append(1)
        raise ValueError("tropeço")
    run(bot, tick)
    assert len(seen) == 5 and any("5 erros em menos de um minuto" in x for x in bot.logs)


def test_rn132_no_image_is_not_an_error(bot, monkeypatch):
    seen = []

    def tick():
        seen.append(1)
        if len(seen) > 8:
            bot.stop("chega")
            return
        raise CaptureLost
    run(bot, tick)
    assert len(seen) == 9 and not bot._errors and not bot.paused


# ------------------------------------------------------------ mochila na batalha
def test_rn027_long_bag_is_scrolled_until_nothing_new(monkeypatch, tmp_path):
    b, _, _ = make_bot(tmp_path, enabled=False)
    pages, at = [["Pokéball", "potion"], ["potion", "ether"], ["ether", "Great Ball"]], [0]
    part = b.battle.bag
    monkeypatch.setattr("hpro.play.bag.time.sleep", lambda _s: None)
    monkeypatch.setattr(b.battle, "choose", lambda *_a: True)
    monkeypatch.setattr("hpro.play.bag.read_line", lambda *_a, **_k: "Choose Item")
    monkeypatch.setattr("hpro.play.bag.read_bag", lambda *_a: [BagItem(n, 1, (at[0], i))
                                                               for i, n in enumerate(pages[min(at[0], 2)])])
    b.win.scroll = lambda *_a: at.__setitem__(0, at[0] + 1)
    try:
        assert [i.name for i in part._open(Anchor(400, 200, 1.0))] == ["Pokéball", "potion", "ether", "Great Ball"]
        monkeypatch.setattr("hpro.play.bag.read_line", lambda *_a, **_k: "Choose Attack")
        assert part._open(Anchor(400, 200, 1.0)) is None                 # a lista não abriu: não é mochila vazia
    finally:
        b.vision.stop()


def test_rn011_pp_item_goes_to_the_move_that_ran_out(bag, monkeypatch):  # noqa: F811
    data = bag.reader.data
    st = state(moves=[MoveSlot(0, "Growl", data.find_move("growl"), 40, 40),
                      MoveSlot(1, "Thunder Shock", data.find_move("thunder-shock"), 0, 30)])
    asked = []
    monkeypatch.setattr("hpro.play.bag.find_move_in_popup", lambda _i, _a, want: asked.append(want) or (55, 66))
    bag.items = [BagItem("ether", 2, (3, 3))]
    bag.use(Action("restore_pp", index=1), st)
    assert asked == ["Thunder Shock"] and bag.clicks[-1] == (55, 66) and bag.stats.items == {"ether": 1}

    clock = iter(range(0, 9999, 1))                                       # a lista de golpes não abre
    monkeypatch.setattr("hpro.play.bag.time.time", lambda: next(clock))
    monkeypatch.setattr("hpro.play.bag.find_move_in_popup", lambda *_a: None)
    bag.use(Action("restore_pp", index=1), st)
    assert bag.ctx.no_pp_items and bag.stats.items == {"ether": 1} and bag.clicks[-1] == (9, 9)       # fechou


# ------------------------------------------------------------ mensagens da batalha
@pytest.mark.parametrize("msg,result", [("Success! You caught Metapod!", "capturado"),
                                        ("The opposing Pidgey fainted!", "derrotado"),
                                        ("You got away safely!", "fugiu"), ("Natu has fainted!", ""),
                                        ("Pidgey attacks Natu with Tackle.", "")])
def test_rn022_what_the_game_says_is_the_result(tmp_path, msg, result):
    b, _, _ = make_bot(tmp_path, enabled=False)
    try:
        b.battle._on_message(msg)
        assert b.battle.ctx.result == result
    finally:
        b.vision.stop()


def test_rn015_messages_teach_who_is_fighting_and_what_hits(tmp_path):
    b, _, _ = make_bot(tmp_path, enabled=False)
    c = b.battle.ctx
    try:
        b.battle._on_message("Go Natu!")
        b.battle._on_message("Wild Geodude appeared!")
        b.battle._on_message("The opposing Geodude attacks Natu with Rock Throw.")
        b.battle._on_message("The opposing Geodude attacks Natu with Defense Curl.")
        assert (c.own, c.enemy, c.enemy_hits) == ("natu", "geodude", {"rock"})
        c.hp_items_used = 1
        b.battle._on_message("It won't have any effect.")
        assert c.no_hp_items
    finally:
        b.vision.stop()


def test_rn022_unread_ending_counts_as_caught_only_after_a_ball(tmp_path):
    b, _, path = make_bot(tmp_path, enabled=False)
    try:
        for balls, enemy, owned in ((0, "pidgey", False), (1, "zubat", True)):
            b.battle.active, b.battle.ctx.enemy, b.battle.ctx.balls_thrown = True, enemy, balls
            b.battle.end()
            assert (enemy in b.cfg.catch.owned) is owned
        assert Config.load(path).catch.owned == ["zubat"]                 # gravado na hora
    finally:
        b.vision.stop()


# ------------------------------------------------------------ equipe
def test_rn134_card_that_does_not_open_does_not_stop_the_hunt(tmp_path, monkeypatch):
    b, _, _ = make_bot(tmp_path, enabled=False)
    monkeypatch.setattr("hpro.play.team.time.sleep", lambda _s: None)
    monkeypatch.setattr("hpro.play.team.read_summary", lambda *_a: None)
    monkeypatch.setattr("hpro.play.team.hud_scale", lambda _i: 1.0)
    monkeypatch.setattr("hpro.play.team.party_hp", lambda _i: [1.0, 0.5, None, None, None, None])
    try:
        b.team.study(np.zeros((819, 1456, 3), np.uint8))
        assert sum(i[0] == "click" for i in b.win.inputs) == 4 and not b.team.helpers()      # 2 tentativas cada
        assert not b.team.due(np.zeros((819, 1456, 3), np.uint8))         # espera uns segundos
    finally:
        b.vision.stop()


@pytest.fixture
def cards(tmp_path, monkeypatch):
    """Um bot no mapa com 3 na equipe. `shut`: {lugar: quantas vezes a ficha dele ainda não abre}."""
    b, logs, _ = make_bot(tmp_path, enabled=False)
    now, blank = [1000.0], np.zeros((1080, 1920, 3), np.uint8)
    it = SimpleNamespace(bot=b, logs=logs, now=now, shut={}, read=[], away=lambda: False)
    monkeypatch.setattr("hpro.play.team.time", SimpleNamespace(
        time=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s)))
    monkeypatch.setattr("hpro.play.team.hud_scale", lambda _i: 1.0)
    monkeypatch.setattr("hpro.play.team.party_hp", lambda _i: [1.0, 1.0, 1.0, None, None, None])
    monkeypatch.setattr("hpro.play.team.slot_box", lambda i, _s: (0, 100 * i, 10, 100 * i + 10))
    monkeypatch.setattr(b.team, "_panel", lambda _i: [np.full((26, 120), k % 2, np.uint8) for k in range(3)])
    monkeypatch.setattr(b.team, "arrange", lambda _i: False)
    monkeypatch.setattr(b, "should_stop", lambda: it.away())
    b.win.capture = lambda: blank

    def card(opened):
        i = b.win.inputs[-1][2] // 100
        if not opened:
            return None
        if it.shut.get(i, 0) > 0:
            it.shut[i] -= 1
            return None
        it.read.append(i)
        return SimpleNamespace(moves={"tackle": 30 + i}, pokemon="pidgey", attack=(10, 10), close=(0, 100 * i))
    monkeypatch.setattr(b.team, "_card", card)
    it.img = blank
    yield it
    b.vision.stop()


@pytest.mark.parametrize("fishing", [False, True])
def test_rn134_every_kind_of_hunt_reads_the_whole_team_before_starting(cards, monkeypatch, fishing):
    b, hunted = cards.bot, []
    step = SimpleNamespace(moved=1, battle=False, trouble="", state="")
    monkeypatch.setattr(b.walker, "step", lambda: hunted.append(sorted(cards.read)) or step)
    monkeypatch.setattr(b.fishing, "step", lambda: hunted.append(sorted(cards.read)) or step)
    monkeypatch.setattr(type(b.fishing), "on", property(lambda _s: fishing))
    monkeypatch.setattr("hpro.bot.maybe_dialog", lambda _i: False)
    for part, name in ((b.dialogs, "asking"), (b.dialogs, "check"), (b.trips, "step"), (b.cure, "look"),
                       (b.stock, "look"), (b, "_team_down"), (b.contacts, "keep_chat_open")):
        monkeypatch.setattr(part, name, lambda *_a: False)
    cards.shut = {0: 2}                                                   # como em 30/12: a do 1º não abriu
    for _ in range(60):
        b._walk()
        if hunted:
            break
    assert hunted == [[0, 1, 2]] and b.team.moves[0] == {"tackle": 30} and cards.now[0] - 1000 < 15


def test_rn134_only_the_missing_cards_are_read_again(cards):
    t = cards.bot.team
    cards.shut = {1: 4}                                                   # duas leituras sem abrir
    while t.look(cards.img):
        pass
    assert cards.read == [0, 2, 1] and not t._unread


def test_rn134_interrupted_reading_goes_on_as_soon_as_possible(cards):
    t = cards.bot.team
    cards.away = lambda: bool(cards.read)                                 # ela foi para outra janela depois da 1ª
    t.study(cards.img)
    assert cards.read == [0] and t.due(cards.img)
    cards.away = lambda: False
    t.study(cards.img)
    assert cards.read == [0, 1, 2]


def test_rn134_team_changed_while_a_card_is_missing_is_read_at_once(cards, monkeypatch):
    t = cards.bot.team
    cards.shut = {2: 10 ** 6}
    while t.look(cards.img):
        pass
    assert t._not_before > cards.now[0] and not t.due(cards.img)
    monkeypatch.setattr(t, "_panel", lambda _i: [np.full((26, 120), (k + 1) % 2, np.uint8) for k in range(3)])
    assert [t.due(cards.img) for _ in range(2)] == [False, True]


def test_rn134_card_that_never_opens_does_not_hold_the_hunt_forever(cards):
    t = cards.bot.team
    cards.shut = {2: 10 ** 6}
    t0 = cards.now[0]
    while t.look(cards.img):
        assert cards.now[0] - t0 < 60
    assert t.moves[0] and any("não consegui ler a ficha de 1" in x for x in cards.logs)
    cards.shut, cards.now[0] = {}, cards.now[0] + 700
    assert t.look(cards.img) and not t._unread                            # e continua tentando


def test_rn134_everyone_full_at_once_means_the_team_was_healed(tmp_path, monkeypatch):
    b, _, _ = make_bot(tmp_path, enabled=False)
    t, hps, now = b.team, [[0.4, 1.0]], [1000.0]
    monkeypatch.setattr("hpro.play.team.time", SimpleNamespace(time=lambda: now[0], sleep=lambda _s: None))
    monkeypatch.setattr("hpro.play.team.party_hp", lambda _i: hps[0])
    monkeypatch.setattr(t, "due", lambda _i: False)
    monkeypatch.setattr(t, "arrange", lambda _i: False)
    try:
        for hp, forgot in (([0.4, 1.0], False), ([0.95, 1.0], False), ([0.5, 1.0], False), ([1.0, 0.99], True)):
            hps[0], t._names, now[0] = hp, ["lidos"], now[0] + 5
            t.look(None)
            assert (t._names is None) is forgot, hp
    finally:
        b.vision.stop()


def test_rn135_only_the_sleeper_left_is_time_for_the_pokecenter(tmp_path):
    b, _, _ = make_bot(tmp_path, enabled=False)
    b.battle.no_items_until["hp"] = time.time() + 60
    b.team.moves[2] = {"hypnosis": 20}
    try:
        assert b.team.tired([0.1, 0.2, 1.0]) and not b.team.tired([0.1, 0.9, 1.0]) and not b.team.tired([0.9, 0.1, 1.0])
    finally:
        b.vision.stop()


# ------------------------------------------------------------ arquivos
def test_rn120_file_in_use_is_tried_again(tmp_path, monkeypatch):
    real, fails = files.os.replace, [PermissionError(), PermissionError()]

    def busy(a, b):
        if fails:
            raise fails.pop()
        real(a, b)
    monkeypatch.setattr(files.os, "replace", busy)
    monkeypatch.setattr(files.time, "sleep", lambda _s: None)
    files.write_atomic(tmp_path / "a.txt", "olá")
    assert files.read_text(tmp_path / "a.txt") == "olá" and not list(tmp_path.glob("*.tmp"))
    fails.extend([PermissionError()] * 5)
    with pytest.raises(PermissionError):
        files.write_atomic(tmp_path / "a.txt", "outro")
    assert files.read_text(tmp_path / "a.txt") == "olá"                   # o antigo continua inteiro


# ------------------------------------------------------------ IA
class Client:
    url, model, metrics = "http://x", "m", SimpleNamespace(calls=0, last=CallStats("teste", True, 1.0))

    def __init__(self, models=("m",), answer=None, error=None):
        self.models, self.answer, self.error, self.unloaded = list(models), answer, error, 0

    def installed_models(self, timeout=0):
        if self.error:
            raise self.error
        return self.models

    def has_model(self, models=None):
        return self.model in (models or self.models)

    def memory_split(self):
        return 3.0, 2.0

    def unload(self):
        self.unloaded += 1

    def chat(self, *_a, **_k):
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def test_rn070_ai_test_only_passes_when_the_image_was_read(monkeypatch):
    monkeypatch.setattr("hpro.ai.selftest.random.randint", lambda *_a: 42)
    monkeypatch.setattr("hpro.ai.selftest.random.choice", lambda _x: "red")
    said = []
    assert run_selftest(Client(answer={"code": "hp 42", "color": "red", "confidence": 0.9}), said.append)
    assert not run_selftest(Client(answer={"code": "HP43", "color": "red", "confidence": 0.9}), said.append)
    assert not run_selftest(Client(answer={"code": "HP42"}), said.append)
    assert not run_selftest(Client(models=[]), said.append) and "ollama pull m" in said[-1]
    assert not run_selftest(Client(error=VisionUnavailable("fechado")), said.append)


@pytest.mark.parametrize("client,ready,words", [
    (Client(), True, "pronta"), (Client(models=[]), False, "ollama pull"),
    (Client(error=VisionUnavailable("fechado")), False, "sigo sem ela")])
def test_rn073_starting_the_ai_never_stops_the_hunt(client, ready, words, monkeypatch):
    monkeypatch.setattr("hpro.ai.start_ollama", lambda _log: False)
    cfg, said = Config().vision, []
    cfg.enabled, cfg.model = True, "m"
    s = VisionService(cfg, said.append, client=client)
    try:
        assert s.start() is ready and s.active is ready and words in said[-1]
    finally:
        s.stop()
    assert client.unloaded == (0 if words == "ollama pull" else 1)         # RN-074: a memória volta


def test_rn070_model_that_vanishes_turns_the_ai_off_for_the_session():
    from hpro.ai.worker import Job
    s = VisionService(SimpleNamespace(enabled=True, model="m"), lambda _t: None, client=Client())
    s.worker._execute(Job("battle", 1, lambda _c: (_ for _ in ()).throw(ModelMissing("sumiu"))))
    assert "sumiu" in s.worker.disabled_reason and not s.worker.available


# ------------------------------------------------------------ linha de comando
def test_command_line_opens_the_hud_with_the_chosen_file(monkeypatch):
    from hpro import __main__ as cli
    opened = []
    monkeypatch.setitem(sys.modules, "hpro.gui", SimpleNamespace(main=opened.append))
    monkeypatch.delenv("HPRO_CONFIG", raising=False)
    for args, hunt in ((["--config", "c.yaml", "--hunt"], True), ([], False)):
        monkeypatch.setattr(sys, "argv", ["hpro", *args])
        cli.main()
        assert opened[-1] is hunt
    import os
    assert os.environ.pop("HPRO_CONFIG") == "c.yaml"


def test_rn022_terminal_mode_also_saves_captures(tmp_path, monkeypatch):
    from hpro import __main__ as cli
    path, made = tmp_path / "c.yaml", []
    path.write_text("zone: x\nbattle:\n  potion_hp: muito\n", "utf-8")

    class Fake:
        running = False

        def __init__(self, cfg, persist):
            made.append(cfg)
            self.persist = persist

        def start(self):
            made[0].catch.owned.append("zubat")
            self.persist()
    monkeypatch.setattr("hpro.bot.Bot", Fake)
    monkeypatch.setattr(sys, "argv", ["hpro", "--nogui", "--config", str(path)])
    cli.main()
    saved = Config.load(path)
    assert saved.catch.owned == ["zubat"] and saved.zone == "x" and saved.battle.potion_hp == 0.35


# ------------------------------------------------------------ HUD
@needs_display
def test_rn120_half_typed_number_is_not_saved_nor_scolded(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    from hpro import gui
    monkeypatch.setattr(gui, "CFG_PATH", tmp_path / "c.yaml")
    errors = []
    monkeypatch.setattr(gui.messagebox, "showerror", lambda *a, **_k: errors.append(a))
    app = open_app(gui)
    try:
        app.fields["catch.max_balls"].var.set("1x")
        app._typed = 0.0
        app._autosave()
        assert not errors and not (tmp_path / "c.yaml").exists()
        app.start()                                                      # aí sim: não dá para começar assim
        assert errors and app.bot is None
        app.fields["catch.max_balls"].var.set("12")
        app._autosave()
        assert Config.load(tmp_path / "c.yaml").catch.max_balls == 12
    finally:
        app.destroy()


@needs_display
def test_rn061_alert_bar_shows_the_reason_and_leaves_when_it_is_over(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    from hpro import gui
    monkeypatch.setattr(gui, "CFG_PATH", tmp_path / "c.yaml")
    app = open_app(gui)
    try:
        monkeypatch.setattr(app, "_come_up", lambda: None)
        app.bot = SimpleNamespace(resume_at=time.time() + 60, running=True, paused=True, alert="sem PP",
                                  stats=SimpleNamespace(state="pausado"))
        app._show_alert("sem PP")
        app._update_pill()
        assert "sem PP" in app.alert_lbl["text"] and "volta sozinho" in app.alert_lbl["text"]
        assert "precisa de você" in app.pill["text"] and "Retomar" in app.btn_start["text"]
        app._show_alert("")
        assert not app.alert.winfo_manager()
        app.bot = None
    finally:
        app.destroy()
