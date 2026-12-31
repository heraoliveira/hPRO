"""Fluxos do bot com janela, chat e Ollama simulados (sem jogo e sem GPU)."""
import json
import socket
import time
import urllib.error
from pathlib import Path

import numpy as np
import pytest

from hpro.ai import VisionService
from hpro.ai.client import OllamaClient
from hpro.bot import Bot
from hpro.config import Config
from hpro.control.photomap import PhotoMap
from hpro.vision.battle import AnchorFinder, BattleState

from .sim_world import FakeGame, battle_frame


@pytest.fixture(autouse=True)
def _ask_right_away(monkeypatch):
    """O tempo antes de perguntar à IA tem um teste só dele."""
    monkeypatch.setattr("hpro.play.recovery.ASK_AFTER_S", 0)


class FakeWin:
    def __init__(self, img=None):
        self.img = img if img is not None else np.zeros((819, 1456, 3), np.uint8)
        self.inputs = []

    def find(self):
        return True

    def is_minimized(self):
        return False

    def capture(self):
        return self.img

    def hold(self, key, s):
        self.inputs.append(("hold", key))

    def escape(self):
        self.hold("esc", 0)

    def lower(self):
        pass

    def release_all(self):
        self.inputs.append(("release_all",))

    def click(self, x, y, jitter=2):
        self.inputs.append(("click", x, y))

    front, background, process, hwnd = True, False, None, 1

    def hung(self):
        return False

    def exists(self):
        return True

    def landed(self, ok):
        self.inputs.append(("landed", ok))

    def usable(self):
        return self.front

    def focus(self, force=False):
        self.front = True

    def in_front(self):
        return self.front

    def hud_in_front(self):
        return False

    def key_down(self, k):
        self.inputs.append(("down", k))

    def key_up(self, k):
        self.inputs.append(("up", k))


class Resp:
    def __init__(self, body):
        self.body, self.status = json.dumps(body).encode(), 200

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def ollama(answers, delay=0.0, fail=None, calls=None):
    """Ollama falso: /api/tags lista o modelo; /api/chat devolve `answers[tarefa]`."""
    def _open(req, timeout=None):
        if req.full_url.endswith("/api/tags"):
            return Resp({"models": [{"name": "qwen3-vl:8b-instruct"}]})
        if req.full_url.endswith("/api/ps"):
            return Resp({"models": [{"name": "qwen3-vl:8b-instruct", "size": 6e9, "size_vram": 6e9}]})
        if req.full_url.endswith("/api/generate"):          # descarregar o modelo
            return Resp({"done": True})
        body = json.loads(req.data)
        if calls is not None:
            calls.append(body)
        time.sleep(delay)
        if fail is not None:
            raise fail
        props = body["format"]["properties"]
        kind = "battle" if "species" in props else "rescue"
        return Resp({"message": {"role": "assistant", "content": json.dumps(answers[kind])}})
    return _open


BATTLE_SHINY = {"species": "Furret", "shiny": "true", "encounter": "wild", "confidence": 0.9,
                "evidence": "S dourado", "disagreements": ["shiny"]}


def make_bot(tmp_path, answers=None, delay=0.0, fail=None, calls=None, battle_wait_s=8.0, **vision):
    cfg = Config()
    cfg.vision.battle_wait_s = battle_wait_s                 # constante no código; aqui o teste encurta
    cfg.vision.enabled = True
    for k, v in vision.items():
        setattr(cfg.vision, k, v)
    path = tmp_path / "config.yaml"
    logs = []
    client = OllamaClient(timeout=2, opener=ollama(answers or {}, delay, fail, calls))
    svc = VisionService(cfg.vision, logs.append, client=client)
    bot = Bot(cfg, log=logs.append, frames_dir=tmp_path / "frames", persist=lambda: cfg.save(path), vision=svc)
    bot.win = FakeWin()
    bot.walker.win = bot.win
    bot.rares.reader._ocr = lambda img, s: []
    bot.beep = lambda: None
    bot.alarm = lambda: None
    bot.vision.start()
    return bot, logs, path


def battle_state(fx, name="battle_furret_idle"):
    img = fx(name)
    st = BattleState(True, anchor=AnchorFinder().find(img), title="Heraoliveira VS. Wild Furret", enemy="furret",
                     encounter="wild")
    return img, st


def unread(fx):
    """Batalha em que o OCR não entendeu a espécie: é quando a IA é chamada."""
    st = battle_state(fx)[1]
    st.enemy = None
    return st


def test_rn072_ai_is_asked_only_when_in_doubt_and_once(tmp_path, fx):
    calls = []
    bot, logs, _ = make_bot(tmp_path, {"battle": BATTLE_SHINY}, calls=calls)
    try:
        bot.battle.start()
        bot.battle._apply_triage(battle_state(fx)[1])       # tudo lido: não gasta tempo com a IA
        assert calls == []
        st = unread(fx)
        bot.battle._apply_triage(st)
        assert len(calls) == 1 and st.enemy == "furret"
        assert st.shiny is True                      # e ela viu o "S" que a cor não pegou
        bot.battle.ctx.turns = 3
        st2 = unread(fx)
        bot.battle._apply_triage(st2)
        assert len(calls) == 1 and st2.enemy == "furret"        # vale para os turnos seguintes
    finally:
        bot.vision.stop()


def test_rn072_late_result_not_applied_to_next_battle(tmp_path, fx):
    bot, logs, _ = make_bot(tmp_path, {"battle": BATTLE_SHINY}, delay=0.4, battle_wait_s=0.05)
    try:
        bot.battle.start()
        bot.battle._apply_triage(unread(fx))
        bot.battle.end()
        bot.battle.start()                          # outro encontro começou antes da resposta
        time.sleep(0.6)
        st2 = unread(fx)
        bot.battle.ctx.triage_requested = True               # pedido do encontro novo ainda sem resposta
        bot.battle._apply_triage(st2)
        assert st2.shiny is False and st2.enemy is None
    finally:
        bot.vision.stop()


def test_rn073_timeout_falls_back_to_rules_without_hanging(tmp_path, fx):
    bot, logs, _ = make_bot(tmp_path, fail=socket.timeout("timed out"), battle_wait_s=1.0)
    try:
        st = unread(fx)
        bot.battle.start()
        t0 = time.time()
        bot.battle._apply_triage(st)
        assert time.time() - t0 < 2.5 and st.shiny is False
        assert bot.battle.brain.decide(st, bot.battle.ctx).kind in ("wait", "attack", "run", "ball")
    finally:
        bot.vision.stop()


def test_rn073_ollama_down_or_slow_to_open_does_not_hold_the_bot(tmp_path, fx):
    err = urllib.error.URLError(ConnectionRefusedError(10061, "refused"))
    bot, logs, _ = make_bot(tmp_path, fail=err)
    try:
        bot.battle.start()
        bot.battle._apply_triage(unread(fx))
        assert not bot.vision.active                    # espera um pouco antes de tentar de novo
        assert any("indisponível" in m for m in logs)
    finally:
        bot.vision.stop()
    slow = VisionService(bot.cfg.vision, logs.append, client=bot.vision.client)
    slow._models_or_start_ollama = lambda: time.sleep(0.5) or ["qwen3-vl:8b-instruct"]
    t0 = time.time()
    slow.start_async()
    assert time.time() - t0 < 0.2 and not slow.active
    slow.stop()                                         # parou antes de o Ollama abrir: não liga depois
    time.sleep(0.7)
    assert not slow.started


# ---------------------------------------------------------------- shiny
@pytest.mark.parametrize(("marks", "title", "chat", "rare"), [
    ([False, False], "", "", False), ([False, True], "", "", False), ([True, True], "", "", True),
    ([False, False], "Christmas", "", True), ([False, False], "", "Christmas Furret", True),
    ([False, False], "", "Shiny Furret", True), ([False, False], "", "Shiny Zubat", True)])
def test_rn024_nothing_attacks_before_every_shiny_sign_is_checked(tmp_path, fx, marks, title, chat, rare):
    """[False, True]: um “S” visto uma vez só, que não está mais lá quando ele olha de novo."""
    bot, logs, _ = make_bot(tmp_path, enabled=False)
    st = battle_state(fx)[1]
    bot.win.img = fx("battle_furret_idle")
    bot.battle.reader.confirms_form = lambda _img, form: form == title
    bot.battle.start()
    st.buttons_ready, st.shiny, st.form = True, marks[0], title
    bot.battle._rare_vote(st)
    st.shiny, bot.battle.ctx.announced = marks[1], chat
    assert not bot.battle._settle_rare(st)
    assert (st.shiny or bool(st.form)) is rare
    bot.cfg.battle.run_from = ["furret"]
    act = bot.battle.brain.decide(st, bot.battle.ctx)
    assert (act.item == "shiny") is rare and (rare or act.kind == "run")
    bot.vision.stop()


@pytest.mark.parametrize(("raw", "name", "form"), [
    ("Christmas Zubat", "Zubat", "Christmas"), ("Shiny Pidgey", "Pidgey", "Shiny"), ("Zubat", "Zubat", ""),
    ("Mr. Mime", "Mr. Mime", ""), ("Tapu Koko", "Tapu Koko", ""), ("ii Zubat", "ii Zubat", ""),
    ("Youngster Joey", "Youngster Joey", "")])
def test_rn024_special_form_comes_from_the_title(raw, name, form):
    from hpro.gamedata import get_data
    from hpro.vision.battle import split_form
    assert split_form(raw, get_data().find_pokemon) == (name, form)


@pytest.mark.parametrize(("msgs", "result"), [
    (["Success! You", "Success! You caught Furret!"], "capturado"), (["Success!"], "capturado"),
    (["The opposing Furret fainted!"], "derrotado"), (["You got away safely!"], "fugiu")])
def test_rn022_end_of_battle_is_read_from_the_message(tmp_path, msgs, result):
    bot, _, _ = make_bot(tmp_path, enabled=False)
    bot.battle.start()
    for m in msgs:
        bot.battle._on_message(m)
    assert bot.battle.ctx.result == result
    bot.vision.stop()


def test_rn024_announcement_read_before_the_battle_window_still_counts(tmp_path):
    bot, _, _ = make_bot(tmp_path, enabled=False)
    bot.rares.reader.rare = "Shiny Furret"
    bot.rares._announced()                                       # o chat foi lido antes de a janela ser reconhecida
    bot.rares.reader.rare = ""
    bot.battle.start()
    assert bot.battle.ctx.announced == "Shiny Furret"
    bot.battle.end()
    bot.battle.start()
    assert bot.battle.ctx.announced == ""                         # e só vale para esse encontro
    bot.vision.stop()


@pytest.mark.parametrize(("said", "enemy", "rare"), [
    ("Shiny Furret", "furret", True), ("Shiny Zubat", "furret", False), ("Shiny Zubat", None, False)])
def test_rn024_first_announcement_of_the_session_needs_the_same_species(tmp_path, fx, said, enemy, rare):
    """Ligar o bot com a batalha rara já aberta: o anúncio conta; o de um encontro anterior, não."""
    bot, _, _ = make_bot(tmp_path, enabled=False)
    bot.rares.reader._ocr = lambda img, s: [(f"[21:05] Heraoliveira encountered a {said}", (5, 5))]
    bot.rares.reader.player_name = "Heraoliveira"
    bot.battle.start()
    st = battle_state(fx)[1]
    st.enemy = enemy
    assert not bot.battle._settle_rare(st)
    assert st.shiny is rare
    bot.vision.stop()


def test_rn024_unsure_ai_still_counts_as_shiny(tmp_path, fx):
    bot, _, _ = make_bot(tmp_path, {"battle": {**BATTLE_SHINY, "confidence": 0.3}})
    bot.battle.start()
    st = unread(fx)
    bot.battle._apply_triage(st)
    assert st.shiny is True
    bot.vision.stop()


def test_whole_turn_on_real_captures(tmp_path, fx):
    """Do laço principal ao clique, com telas reais: vê a batalha, abre os golpes e ataca."""
    bot, logs, _ = make_bot(tmp_path, enabled=False)
    idle, moves = fx("battle_furret_idle"), fx("battle_furret_moves")
    bot.win.img = idle

    def click(x, y, jitter=2):
        bot.win.inputs.append((x, y))
        bot.win.img = moves if bot.win.img is idle else idle      # Fight abre os golpes; o golpe fecha o painel
    bot.win.click = click
    for _ in range(12):
        bot._tick()
        if bot.battle.ctx.turns:
            break
    assert bot.battle.ctx.turns == 1 and bot.battle.ctx.enemy == "furret", logs
    assert len([i for i in bot.win.inputs if i[0] != "landed"]) == 2 and ("landed", False) not in bot.win.inputs
    assert not bot.battle.ctx.shiny_alerted and not bot._pause.is_set() and bot.stats.encounters == 1
    bot.vision.stop()


# ---------------------------------------------------------------- avisos
def test_rn061_auto_resume_after_timeout_and_manual_resume(tmp_path):
    bot, logs, _ = make_bot(tmp_path)
    bot.attention_pause("teste", np.zeros((10, 10, 3), np.uint8))
    bot._while_paused()
    assert bot._pause.is_set()                             # ainda não deu o tempo
    bot._alert_at -= 60 * bot.cfg.safety.attention_resume_min
    bot._while_paused()
    assert not bot._pause.is_set() and bot.alert == ""
    bot.attention_pause("de novo", np.zeros((10, 10, 3), np.uint8))
    bot.resume()                                           # retomada explícita
    assert not bot._pause.is_set() and bot.resume_at == 0
    bot.cfg.safety.attention_resume_min = 0
    bot.attention_pause("sem volta automática", np.zeros((10, 10, 3), np.uint8))
    assert bot.resume_at == 0
    bot.vision.stop()


def test_rn022_owned_persisted_immediately(tmp_path):
    bot, logs, path = make_bot(tmp_path)
    bot.battle.start()
    bot.battle.ctx.enemy, bot.battle.ctx.result = "furret", "capturado"
    bot.battle.end()
    assert "furret" in Config.load(path).catch.owned       # gravado na hora, não só ao fechar o HUD
    bot.battle.start()
    bot.battle.ctx.enemy, bot.battle.ctx.balls_thrown = "pidgey", 1
    bot.battle._on_message("The opposing Pidgey fainted!")         # bola falhou e o golpe derrubou
    bot.battle.end()
    assert "pidgey" not in Config.load(path).catch.owned
    bot.vision.stop()


def test_rn074_stop_unloads_model(tmp_path):
    calls = []
    bot, logs, _ = make_bot(tmp_path, calls=calls)
    unloads = []
    bot.vision.client.unload = lambda timeout=5.0: unloads.append(1)
    bot.vision.stop()
    assert unloads == [1] and any("descarregado" in m for m in logs)


def test_rn021_mark_needs_a_ready_screen_and_repeated_reads(tmp_path):
    """Ao vivo, a marca lida com a janela ainda abrindo tirava da lista espécies já capturadas."""
    bot, logs, path = make_bot(tmp_path, enabled=False)
    bot.cfg.catch.owned = ["mankey"]

    def st(caught, ready=True):
        return BattleState(True, enemy="mankey", encounter="wild", caught=caught, buttons_ready=ready)
    bot.battle.start()
    for s in (st(False, ready=False), st(False, ready=False)):      # janela abrindo: não conta
        bot.battle._stable_mark(s)
        bot.battle._sync_owned_mark(s)
        assert s.caught is None
    for caught in (True, False, True):                               # leituras que discordam: nada muda
        s = st(caught)
        bot.battle._stable_mark(s)
        bot.battle._sync_owned_mark(s)
    assert "mankey" in bot.cfg.catch.owned
    for _ in range(3):                                               # 3 "não capturado" seguidas: sai
        s = st(False)
        bot.battle._stable_mark(s)
        bot.battle._sync_owned_mark(s)
    assert "mankey" not in bot.cfg.catch.owned
    bot.battle.start()
    for _ in range(2):                                               # 2 "capturado" seguidas: entra
        s = st(True)
        bot.battle._stable_mark(s)
        bot.battle._sync_owned_mark(s)
    assert "mankey" in bot.cfg.catch.owned
    bot.vision.stop()


# ---------------------------------------------------------------- caminhada e resgate
ROOM = ["####################",
        "#..................#",
        "#..GGGGGGGGGG......#",
        "#..GGGGGGGGGG......#",
        "#..................#",
        "####################"]


def sim_bot(tmp_path, answers=None, start=(4, 2), layout=ROOM, green=None, enabled=False, **kw):
    """Bot inteiro sobre o jogo simulado, com a zona já fotografada e pintada."""
    bot, logs, path = make_bot(tmp_path, answers, enabled=enabled)
    g = FakeGame(layout, start, tps=6, **kw)
    g.battle_img = battle_frame(Path(__file__).parent / "fixtures")
    bot.win = bot.walker.win = g
    bot.walker.clock, bot.walker.sleep, bot.walker.budget_s = g.clock.now, g.clock.sleep, 3.0
    bot.calib.tile, bot.calib.resolution = 70, (1920, 1080)
    bot.calib.set_sprites(g.sprite_crops())
    bot.calib.save = lambda folder=None: None
    img = g.capture()
    a = PhotoMap("sala")
    a.begin(img, bot.walker.find_player(img, near=False), 70)
    a.cells = {c: "walk" for c in (green or [(x, y) for x in range(8) for y in range(2)])}
    a.save()
    bot.cfg.zone = a.slug
    assert bot._load_zone(), logs
    bot.dialogs.check = lambda img=None: False
    bot._team_down = lambda img: False
    bot.wait = lambda s: None
    g.sent = []
    g.hold = lambda key, s: g.sent.append(key)
    return bot, logs, g


def test_hunt_battle_hunt_flow(tmp_path):
    bot, logs, g = sim_bot(tmp_path, battle_every=6)
    for _ in range(8):
        bot._walk()
        if g.in_battle:
            break
    assert g.in_battle and g.key is None                    # soltou a tecla quando a batalha abriu
    bot.battle.start()
    assert bot.stats.state == "batalha" and bot.battle.encounter_id == 1
    g.end_battle()
    bot.battle.end()
    n, g.battle_every = len(g.visited), 0
    bot._walk()
    assert len(g.visited) > n and bot.stats.state == "caçando" and not bot._pause.is_set()


def test_rn102_stop_hotkey_stops_walking_at_once(tmp_path, monkeypatch):
    from hpro import bot as botmod
    bot, logs, g = sim_bot(tmp_path)
    bot.walker.budget_s = 10
    t0 = g.clock.now()
    monkeypatch.setattr(botmod, "key_pressed", lambda k: g.clock.now() >= t0 + 0.6)
    bot._walk()
    assert g.clock.now() - t0 < 1.5 and bot._stop.is_set() and g.key is None   # parou em ~0,6 s


def injected(monkeypatch, g):
    """A janela dos cliques injetados, no lugar da do Windows."""
    from hpro import bot as botmod

    class Behind:
        background, shy, process, halted, hwnd = True, True, None, staticmethod(lambda: False), 0

        def __getattr__(self, name):
            return getattr(g, name)

        def usable(self):
            return True
    monkeypatch.setattr(botmod, "make_window", lambda _t, mode: Behind() if mode == "background" else g)


def test_rn163_real_touches_that_do_not_arrive_become_injected(tmp_path, monkeypatch):
    """29/12: algo por cima do jogo barrava tudo, o jogo não vinha para a frente, e a caça ficou 3 horas parada."""
    from hpro import bot as botmod
    bot, logs, g = sim_bot(tmp_path)
    injected(monkeypatch, g)
    clock, idle = [5000.0], [99.0]
    monkeypatch.setattr(botmod.time, "time", lambda: clock[0])
    monkeypatch.setattr(botmod, "idle_seconds", lambda: idle[0])
    assert not bot._she_is_busy()
    g.front = False
    monkeypatch.setattr(g, "focus", lambda force=False: None)             # o Windows não deixa
    for _ in range(3):
        bot._she_is_busy()
        clock[0] += 5
    assert bot.win.background and bot.walker.win is bot.win and not bot._she_is_busy()
    assert sum("cliques injetados" in m for m in logs) == 1 and not bot.inject("de novo")


def test_rn163_stuck_or_refused_at_the_door_also_changes(tmp_path, monkeypatch):
    bot, logs, g = sim_bot(tmp_path)
    injected(monkeypatch, g)
    monkeypatch.setattr(bot, "wait", lambda _s: None)
    monkeypatch.setattr(bot.dialogs, "check", lambda *_a: False)
    for _ in range(3):
        assert not bot.win.background
        bot.recovery.handle("stuck")
    assert bot.win.background
    bot, logs, g = sim_bot(tmp_path / "b")
    g.hwnd = 1
    injected(monkeypatch, g)
    from hpro import bot as botmod
    monkeypatch.setattr(botmod.Reopener, "run", lambda *_a: "o jogo não aceitou o login lembrado: entre você na conta")
    bot.reopen_game("abrindo")
    assert bot.win.background and bot.win.hwnd == 1 and bot._again_at > 0


def test_rn125_waits_while_she_uses_another_window(tmp_path, monkeypatch):
    from hpro import bot as botmod
    bot, logs, g = sim_bot(tmp_path)
    clock, idle = [5000.0], [0.0]
    monkeypatch.setattr(botmod.time, "time", lambda: clock[0])
    monkeypatch.setattr(botmod, "idle_seconds", lambda: idle[0])
    assert not bot._she_is_busy()             # começou: o jogo vai para a frente
    g.front = False                                          # abriu o Discord
    g.keys.clear()
    assert bot._she_is_busy() and not any("outra janela" in m for m in logs)
    bot._walk()
    assert g.keys == [] and g.key is None                    # nenhuma tecla cai na janela dela
    clock[0] += 5
    assert bot._she_is_busy() and not g.front
    assert bot.stats.state == "esperando você" and sum("outra janela" in m for m in logs) == 1
    idle[0] = 31
    bot._she_is_busy()
    assert g.front and not bot._she_is_busy()                # parou de mexer: volta a caçar
    assert "de volta" in logs[-1]
    bot.cfg.window.share_wait_s, idle[0], g.front = 0, 999, False
    bot._she_is_busy()
    clock[0] += 60
    assert bot._she_is_busy() and not g.front                # 0 = só quando ela voltar


def covered(g):
    """Uma tela que não é do mapa (menu, texto...) até alguém apertar a tecla certa."""
    real, scene = g.capture, np.random.default_rng(5).integers(0, 255, (1080, 1920, 3), np.uint8)
    g.covered = True
    g.capture = lambda: scene if g.covered else real()


def rescue_says(situation, conf=0.9):
    return {"rescue": {"situation": situation, "confidence": conf, "evidence": "vi na tela"}}


@pytest.mark.parametrize(("situation", "key"), [("game_menu", "esc"), ("choice", "esc"), ("npc_text", "space")])
def test_rn114_ai_says_what_covers_the_screen_and_the_bot_gets_back_to_hunting(tmp_path, situation, key):
    """A pausa de 25/12 (“não reconheço esta tela no mapa”) não existe mais: ele resolve e continua."""
    bot, logs, g = sim_bot(tmp_path, rescue_says(situation), enabled=True)
    covered(g)

    def hold(k, s):
        g.sent.append(k)
        g.covered = k != key
    g.hold = hold
    try:
        for _ in range(12):
            bot._walk()
            time.sleep(0.05)
            if not g.covered:
                break
        assert g.sent == [key]
        n = len(g.visited)
        bot._walk()
        assert len(g.visited) > n and not bot._pause.is_set() and bot.recovery.since == 0
        assert not any("⏸" in m for m in logs)
    finally:
        bot.vision.stop()


@pytest.mark.parametrize(("situation", "conf", "paused"), [
    ("disconnected", 0.9, True), ("input", 0.9, True),
    ("overworld", 0.9, False), ("npc_text", 0.3, False), ("unknown", 0.9, False)])
def test_rn076_rescue_never_answers_people_and_never_guesses(tmp_path, situation, conf, paused):
    bot, logs, g = sim_bot(tmp_path, rescue_says(situation, conf), enabled=True)
    covered(g)
    try:
        for _ in range(8):
            if bot._pause.is_set():
                break
            bot._walk()
            time.sleep(0.05)
        assert bot._pause.is_set() is paused and g.sent == []         # nenhuma tecla
    finally:
        bot.vision.stop()


def test_rn114_keeps_trying_without_ai_warns_and_comes_back_alone(tmp_path, monkeypatch):
    from hpro.play import recovery as botmod
    bot, logs, g = sim_bot(tmp_path)
    covered(g)
    for _ in range(5):
        bot._walk()
    assert not bot._pause.is_set() and bot.alert == "" and bot.stats.state == "me localizando"
    monkeypatch.setattr(botmod, "WARN_AFTER_S", 0)
    bot._walk()
    assert not bot._pause.is_set() and "zona de caça" in bot.alert        # avisa, mas continua tentando
    g.covered = False
    bot._walk()
    assert bot.alert == "" and bot.recovery.since == 0 and any("me achei" in m for m in logs)


def test_rn114_what_only_she_can_fix_is_explained(tmp_path):
    bot, logs, g = sim_bot(tmp_path)
    bot.recovery.handle("size")
    assert bot._pause.is_set() and "tamanho" in bot.alert
    bot.resume()
    for _ in range(4):
        bot.recovery.handle("no_path")
    assert bot._pause.is_set() and "verde" in bot.alert


def test_rn113_bot_says_why_it_cannot_start_without_a_zone(tmp_path):
    bot, logs, _ = make_bot(tmp_path, enabled=False)
    assert not bot._load_zone() and "zona de caça" in logs[-1]
    bot.cfg.zone = "nao_existe"
    assert not bot._load_zone() and logs[-1].startswith("❌")
    bot.vision.stop()


def test_rn063_session_limit_waits_for_the_battle_to_end(tmp_path):
    bot, logs, _ = make_bot(tmp_path, enabled=False)
    bot.cfg.safety.max_battles = 3
    bot.stats.encounters = 3                                # a terceira acabou de começar
    bot.battle.active = True
    assert not bot._limits_reached()
    bot.battle.active = False
    assert bot._limits_reached() and any("limite de batalhas" in m for m in logs)
    bot.cfg.safety.max_battles, bot.cfg.safety.max_minutes = 0, 10
    assert not bot._limits_reached()
    bot.stats.started -= 601
    assert bot._limits_reached() and any("limite de tempo" in m for m in logs)
    bot.vision.stop()


def test_rn131_unknown_battle_screen_waits_then_looks(tmp_path, monkeypatch):
    from hpro.play import battle as mod
    from hpro.vision.layout import Anchor
    bot, _logs, _ = make_bot(tmp_path, enabled=False)
    now, left, looked = [1000.0], [], []
    monkeypatch.setattr(mod.time, "time", lambda: now[0])
    monkeypatch.setattr(mod.time, "sleep", lambda _s: None)
    monkeypatch.setattr(bot.battle.bag, "leave", lambda _a: left.append(now[0]))
    monkeypatch.setattr(bot.dialogs, "check", lambda *_a: looked.append(now[0]))
    img = bot.win.img
    st = BattleState(True, anchor=Anchor(0, 0, 1.0), panel="items")
    for _ in range(4):
        bot.battle._wait_animation(img, st)
        now[0] += 1.2
    assert left == [pytest.approx(1003.6)]                                 # a mochila ficou aberta
    st.panel = "pokemon"
    for _ in range(10):
        bot.battle._wait_animation(img, st)
        now[0] += 1
    assert looked[0] < left[0] and looked[1] - left[0] > 6 and not bot._pause.is_set()
    bot.vision.stop()


def test_rn127_gray_buttons_are_not_a_slow_click(tmp_path, monkeypatch):
    """26/12: na abertura da batalha o Fight ainda não responde, e cada tentativa deixava os cliques mais demorados."""
    from hpro.play import battle as mod
    from hpro.vision.layout import Anchor
    bot, _logs, _ = make_bot(tmp_path, enabled=False)
    now = [1000.0]
    monkeypatch.setattr(mod.time, "time", lambda: now[0])
    monkeypatch.setattr(mod.time, "sleep", lambda _s: None)
    monkeypatch.setattr(bot.battle, "_reread", lambda **_k: None)
    st = BattleState(True, anchor=Anchor(0, 0, 1.0))
    assert not bot.battle._my_turn(st)
    now[0] += 2
    assert not bot.battle._my_turn(st)
    now[0] += 1.5
    assert bot.battle._my_turn(st) and bot.battle._ready(st) is None
    assert not [i for i in bot.win.inputs if i[0] == "landed"]
    st.buttons_ready = True
    assert bot.battle._my_turn(st) and bot.battle._ready(st) is None
    assert ("landed", False) in bot.win.inputs
    bot.vision.stop()
