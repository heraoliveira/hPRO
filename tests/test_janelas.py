"""Janelas do jogo (RN-130) e gasto de CPU (RN-129)."""
import time

import cv2
import numpy as np
import pytest

from hpro.brain.moves import worth_forgetting
from hpro.config import Config
from hpro.vision.battle import BattleReader
from hpro.vision.dialogs import LearnMoveDialog, QuestionDialog, maybe_dialog, read_dialog
from hpro.vision.motion import same_picture

from .test_bot_flow import FakeWin

FOUR = {"water-sport": (1, 1), "hypnosis": (2, 2), "water-gun": (3, 3), "pound": (4, 4)}


@pytest.fixture
def bot(tmp_path, monkeypatch):
    from hpro.bot import Bot
    monkeypatch.chdir(tmp_path)
    b = Bot(Config(), log=lambda _m: None, frames_dir=tmp_path)
    b.win, b.lines, b.clicks = FakeWin(), [], []
    b.log = b.lines.append
    b.alarm = b.beep = lambda: None
    b.dialogs._click = lambda pt: b.clicks.append(pt) or True
    monkeypatch.setattr("hpro.bot.time.sleep", lambda _s: None)

    def show(*dialogs):
        seq = [*dialogs, None]
        monkeypatch.setattr("hpro.play.dialogs.read_dialog", lambda _i, *_a: seq.pop(0) if len(seq) > 1 else seq[0])
        b.clicks.clear()
        return b.dialogs.check()
    b.show = show
    return b


@pytest.mark.ocr
def test_rn130_reads_the_forget_confirmation(fx):
    """Tela de 26/12: a janela ficou aberta porque o bot só conhecia a pergunta de “não aprender”."""
    d = read_dialog(fx("aprender_confirmar_esquecer"))
    assert d.confirm and d.forgetting == "water-sport" and d.new_move == "bubble" and d.pokemon == "poliwag"
    assert abs(d.yes[0] - 814) < 8 and abs(d.yes[1] - 477) < 8 and maybe_dialog(fx("aprender_confirmar_esquecer"))


def test_rn130_learns_and_confirms_in_one_go(bot):
    ask = LearnMoveDialog("poliwag", "bubble", dict(FOUR), (5, 5))
    sure = LearnMoveDialog("poliwag", "bubble", {}, None, True, "water-sport", (8, 8), (9, 9))
    assert bot.show(ask, sure) and bot.clicks == [(1, 1), (8, 8)]
    assert len([m for m in bot.lines if "quer aprender" in m]) == 1 and not bot._pause.is_set()
    # interrompido no meio: a confirmação já aberta também tem resposta certa
    assert bot.show(sure) and bot.clicks == [(8, 8)]
    wrong = LearnMoveDialog("poliwag", "bubble", {}, None, True, "hypnosis", (8, 8), (9, 9))
    assert bot.show(wrong) and bot.clicks == [(9, 9)]                 # não esquece um golpe bom


def test_rn130_skip_mode_confirms_not_learning(bot):
    bot.cfg.learn_moves = "skip"
    ask = LearnMoveDialog("poliwag", "bubble", dict(FOUR), (5, 5))
    sure = LearnMoveDialog("poliwag", "bubble", {}, None, True, "", (8, 8), (9, 9))
    assert bot.show(ask, sure) and bot.clicks == [(5, 5), (8, 8)]


def test_rn130_evolution_follows_her_choice(bot):
    q = QuestionDialog("What? Caterpie is evolving!", True, (8, 8), (9, 9))
    assert bot.show(q) and bot.clicks == [(8, 8)]
    bot.cfg.evolve = "no"
    assert bot.show(q) and bot.clicks == [(9, 9)]
    bot.cfg.evolve = "pause"
    bot.show(q)
    assert bot.clicks == [] and bot._pause.is_set() and "evoluir" in bot.alert
    done = QuestionDialog("Metapod has evolved into Butterfree!", True, (7, 7))
    for mode in ("yes", "no", "pause"):                       # o aviso só tem “Ok”
        bot.cfg.evolve = mode
        bot.resume()
        assert bot.show(done) and bot.clicks == [(7, 7)] and not bot._pause.is_set()


@pytest.mark.ocr
def test_rn130_reads_the_real_evolution_screens(fx):
    q = read_dialog(fx("evolucao_pergunta"))
    assert q.evolution and abs(q.yes[0] - 1047) < 10 and abs(q.no[0] - 874) < 10 and abs(q.yes[1] - 703) < 8
    # “Metapod has evolved into Butterfree! [Ok]” por cima do Learn Move do Poliwag
    done = read_dialog(fx("evolucao_aviso"))
    assert done.evolution and done.no is None and abs(done.yes[0] - 1073) < 12 and abs(done.yes[1] - 558) < 10


@pytest.mark.parametrize("text", ["Are you still there?", "Areyoustillthere?", "Please type the code"])
def test_rn171_window_that_asks_something_is_only_identified(bot, text, monkeypatch):
    from types import SimpleNamespace
    from hpro.ai.question import Answer
    asked = []
    monkeypatch.setattr(bot.vision, "submit", lambda kind, _t, _j: asked.append(kind) or True)
    monkeypatch.setattr(bot.vision, "take", lambda _k, _t: SimpleNamespace(ok=True, value=Answer("no", 0.9, "antibot")))
    q = QuestionDialog(text, False, (8, 8), (9, 9))
    for _ in range(15):
        assert bot.show(q, q)
    assert [c.asks for c in bot.contacts.found] in (["resposta"], ["codigo"])
    assert len(asked) == 15


def test_rn130_invites_are_hers_when_she_wants(bot):
    bot.cfg.safety.decline_invites = False
    assert bot.show(QuestionDialog("Do you accept to battle Fulano?", False, (8, 8), (9, 9), invite=True))
    assert bot.clicks == [] and bot._pause.is_set()


ASK = "Do you want to continue?"


@pytest.mark.parametrize("text,reply,clicks", [
    (ASK, ("yes", 0.9), [(8, 8)]), (ASK, ("no", 0.9), [(9, 9)]), (ASK, ("yes", 0.3), [(9, 9)]), (ASK, None, [(9, 9)]),
    ("Do you want to release Pikachu?", ("yes", 1.0), [(9, 9)]), (ASK, ("player", 0.9), [])])
def test_rn138_ai_answers_unknown_windows(bot, monkeypatch, text, reply, clicks):
    from types import SimpleNamespace

    from hpro.ai.question import Answer
    asked = []
    monkeypatch.setattr(bot.vision, "submit", lambda kind, _t, _j: asked.append(kind) or reply is not None)
    monkeypatch.setattr(bot.vision, "take", lambda _k, _t: SimpleNamespace(ok=True, value=Answer(*reply)))
    bot.win.img = np.zeros((819, 1456, 3), np.uint8)
    q = QuestionDialog(text, False, (8, 8), (9, 9))
    assert bot.show(q) and bot.clicks == clicks and asked == ["question"]
    assert not bot._pause.is_set()
    if clicks:
        bot.show(q, q)                                        # a mesma janela ainda aberta: não pergunta de novo
        assert bot.clicks == clicks * 2 and asked == ["question"] * 2


def test_rn130_window_behind_an_old_message(bot, monkeypatch):
    """A mensagem antiga na tela faz a jogada parecer aceita: na segunda vez com ela, procura uma janela."""
    from hpro.vision.battle import BattleState
    from hpro.vision.layout import Anchor
    b, did = bot.battle, []
    st = BattleState(True, anchor=Anchor(400, 200, 1.0), panel="attack", message_visible=True)
    monkeypatch.setattr("hpro.play.battle.read_line", lambda *_a, **_k: "Pidgey fainted!")
    monkeypatch.setattr(b, "_notice", lambda: did.append("olhou") or True)
    monkeypatch.setattr(b, "_take_turn", lambda _s: did.append("jogou"))
    img = np.zeros((819, 1456, 3), np.uint8)
    for _ in range(2):
        for _ in range(3):
            b._read_message(img, st)
        b._msg_since -= 4
        b._read_message(img, st)
    assert did == ["jogou", "olhou"]


@pytest.mark.parametrize("scale", [1.0, 0.8, 1.3])
def test_rn139_sees_the_yes_no_window_by_color(fx, scale):
    from hpro.vision import dialogs as v
    for name, asks in (("convite_batalha", True), ("aprender_confirmar_esquecer", True), ("evolucao_aviso", False),
                       ("overworld_day_grass_1080", False), ("battle_rattata_moves", False), ("overworld_2", False)):
        img = cv2.resize(fx(name), None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        v.zoom(img)                                           # a caça sempre mede o HUD antes
        assert v.asks_yes_no(img) is asks, (name, scale)


def test_rn139_costs_nothing_noticeable(fx):
    from hpro.vision.dialogs import asks_yes_no
    img = fx("overworld_day_grass_1080")
    t0 = time.process_time()
    for _ in range(50):
        asks_yes_no(img)
    assert (time.process_time() - t0) / 50 < 0.004


def test_rn139_stops_walking_and_reads_at_once(bot, fx, monkeypatch):
    img, read = fx("convite_batalha"), []
    from hpro.vision.hud import zoom
    zoom(img)
    monkeypatch.setattr("hpro.play.dialogs.read_dialog", lambda _i, *_a: read.append(1))
    assert bot._interrupted(img) and bot.dialogs.asking(img)
    for _ in range(3):                                        # ainda abrindo: segura e lê de novo
        assert bot.dialogs.check(img) and bot.dialogs.asking(img)
    assert not bot.dialogs.check(img) and len(read) == 4      # não era pergunta: não insiste
    assert not bot.dialogs.asking(img)


def test_rn138_job_builds_and_validates():
    from hpro.ai.question import make_question_job
    from hpro.ai.schemas import InvalidResult

    class Client:
        def __init__(self, d): self.d = d
        def chat(self, *_a, **_k): return self.d
    job = make_question_job(np.zeros((300, 400, 3), np.uint8), ASK)
    assert job(Client({"answer": "no", "confidence": 0.8, "reason": "x"})).answer == "no"
    with pytest.raises(InvalidResult):
        job(Client({"answer": "talvez", "confidence": 0.8}))


@pytest.mark.ocr
def test_rn130_reads_a_battle_invite(fx):
    """27/12: o convite abriu por cima da batalha e a caça ficou parada das 06:16 em diante."""
    q = read_dialog(fx("convite_batalha"))
    assert q.invite and abs(q.no[0] - 988) < 12 and abs(q.no[1] - 649) < 10


@pytest.mark.parametrize("text", ["Do you accept to battle Fulano?", "Fulano wants to trade with you",
                                  "Fulano has invited you to join the guild", "Friend request from Fulano"])
def test_rn130_declines_invites_and_goes_on(bot, text):
    from hpro.vision.dialogs import _INVITE
    assert _INVITE.search(text.replace(" ", "").lower())
    assert bot.show(QuestionDialog(text, False, (8, 8), (9, 9), invite=True))
    assert bot.clicks == [(9, 9)] and not bot._pause.is_set()


def test_rn130_other_questions_are_not_invites():
    from hpro.vision.dialogs import _INVITE
    for t in ("Are you still there?", "Do you want to leave the game?", "Would you like to buy this item?"):
        assert not _INVITE.search(t.replace(" ", "").lower()), t


def test_rn130_invite_in_the_middle_of_a_battle(bot, monkeypatch):
    """A jogada sem reação não conta e faz o bot procurar uma janela por cima."""
    from hpro.brain import Action
    from hpro.vision.battle import BattleState
    from hpro.vision.layout import Anchor
    st = BattleState(True, enemy="noctowl", encounter="wild", anchor=Anchor(400, 200, 1.0), panel="attack")
    b, looked = bot.battle, []
    bot.win.img = np.zeros((819, 1456, 3), np.uint8)
    b.ctx.turns = 2
    for name, value in (("_ready", st), ("_settle_rare", False), ("_apply_triage", None), ("_settle_hp", None),
                        ("_levels", None), ("_see_team", None)):
        monkeypatch.setattr(b, name, lambda _s=None, v=value: v)
    monkeypatch.setattr(b, "_notice", lambda: looked.append(1) or True)
    monkeypatch.setattr(b.brain, "decide", lambda *_a: Action("attack", 1))
    for worked, times in ((True, 0), (False, 1)):
        monkeypatch.setattr(b, "_execute", lambda _a, _s, w=worked: w)
        b._take_turn(st)
        assert len(looked) == times


def test_rn130_window_that_never_closes_calls_her(bot):
    ask = LearnMoveDialog("poliwag", "bubble", dict(FOUR), (5, 5))
    for _ in range(4):
        bot.show(*[ask] * 20)
    assert "não fecha" in bot.alert


@pytest.mark.ocr
def test_rn130_nothing_open_is_nothing(fx):
    assert read_dialog(fx("overworld_1")) is None and not maybe_dialog(fx("overworld_day_grass_1080"))


def test_worth_forgetting():
    assert worth_forgetting("poliwag", "water-sport", "bubble") and not worth_forgetting("poliwag", "bubble", "growl")


def test_missed_click_does_not_count_as_a_turn(bot):
    """26/12: cinco golpes e uma bola “jogados” sem o jogo ter visto nenhum clique."""
    from hpro.brain import Action
    from hpro.vision.battle import BattleState
    from hpro.vision.layout import Anchor
    bot.win.img = np.random.default_rng(1).integers(0, 255, (819, 1456, 3), np.uint8)
    st = BattleState(True, anchor=Anchor(400, 200, 1.0))
    t = [0.0]
    import hpro.bot as mod
    real = mod.time.time
    mod.time.time = lambda: t.__setitem__(0, t[0] + 0.5) or t[0]
    try:
        assert bot.battle._execute(Action("attack", 1), st) is False
    finally:
        mod.time.time = real
    assert bot.battle.ctx.turns == 0 and bot.win.inputs[-1] == ("landed", False)


@pytest.mark.ocr
def test_rn021_mark_is_known_before_the_first_move(bot, fx, monkeypatch):
    """26/12: gastou bola num Snubbull que ela já tinha; a marca só era lida depois do primeiro turno."""
    from hpro.brain import Action
    bot.win.img = fx("battle_snubbull_caught")
    seen = []
    monkeypatch.setattr(bot.battle.brain, "decide", lambda st, _c: seen.append((st.enemy, st.caught)) or Action("wait"))
    bot.battle._take_turn(bot.battle.reader.read(bot.win.img))
    assert seen == [("snubbull", True)] and "snubbull" in bot.cfg.catch.owned


@pytest.mark.ocr
def test_own_hp_bar_is_mirrored(fx):
    """26/12: Pikachu quase desmaiado era lido como 99%: nenhuma poção era usada."""
    r = BattleReader()
    assert r.read(fx("battle_select_pokemon")).own_hp < 0.12
    assert abs(r.read(fx("battle_furret_idle")).own_hp - 0.5) < 0.05


@pytest.mark.ocr
def test_item_window_is_found_wherever_it_opens(bot, fx):
    from hpro.vision.bag import find_select_pokemon
    img = fx("battle_select_pokemon")
    a = bot.battle.reader.finder.find(img)
    w = find_select_pokemon(img, a)
    assert abs(w.slots[0][0] - 800) < 10 and abs(w.slots[5][0] - 1120) < 12 and abs(w.slots[0][1] - 556) < 10
    assert abs(w.close[0] - 1167) < 12 and find_select_pokemon(fx("battle_furret_moves"), a) is None
    bot.win.img = img
    bot.battle.bag.leave(a)                                         # ficou aberta: fecha no X e volta aos golpes
    clicks = [i[1:] for i in bot.win.inputs if i[0] == "click"]
    assert clicks == [w.close, bot.battle.reader.click_point(a, "fight")]


# ---------------------------------------------------------------- CPU
def test_rn129_same_picture():
    a = np.zeros((60, 500, 3), np.uint8)
    b = a.copy()
    assert same_picture(a, b) and not same_picture(None, a)
    cv2.putText(b, "a", (20, 40), 0, 0.7, (255, 255, 255), 1)
    assert not same_picture(a, b)                             # uma letra a mais já conta


@pytest.mark.ocr
def test_rn129_reading_a_battle_message_is_cheap(fx):
    from hpro.vision import layout as L
    from hpro.vision.battle import crop
    from hpro.vision.ocr import read_line
    img = fx("battle_rattata_msg")
    r = BattleReader()
    a = r.finder.find(img)
    box = crop(img, a.rect(L.MESSAGE))
    read_line(box, 2.0, True)
    t0 = time.process_time()
    for i in range(3):
        noisy = box.copy()
        noisy[0, i] = 255                                     # fura a memória de recortes iguais
        assert "Pikachu" in read_line(noisy, 2.0, True)
    assert (time.process_time() - t0) / 3 < 0.35              # eram 0,86 s; hoje ~0,08 s


@pytest.mark.ocr
def test_rn129_labels_rest_while_a_message_is_on_screen(fx, monkeypatch):
    import hpro.vision.battle as mod
    img, seen = fx("battle_rattata_msg"), []
    real = mod.read_line
    monkeypatch.setattr(mod, "read_line", lambda i, *a, **k: seen.append(1) or real(i, *a, **k))
    st = BattleReader().read(img, want_moves=False)
    assert st.message_visible and st.enemy == "rattata" and len(seen) <= 2


def test_rn129_unchanged_chat_is_not_read_again():
    from hpro.chat import ChatReader
    calls = []
    w = ChatReader(ocr=lambda *_a: calls.append(1) or [("[10:00] (All) a: oi", (5, 5))])
    img = np.zeros((1080, 1920, 3), np.uint8)
    assert w.read(img) == w.read(img) and len(calls) == 1
    img[900:930, 1520:1700] = 255
    w.read(img)
    assert len(calls) == 2


def test_rn129_model_leaves_the_gpu_when_idle():
    assert Config().vision.keep_alive == "2m"


def test_rn185_an_invite_is_never_answered_in_the_chat(fx):
    from hpro.answers import IGNORE, Facts, judge
    from hpro.vision.dialogs import read_dialog
    d = read_dialog(fx("convite_batalha"), [])
    from hpro.contact import from_window
    c = from_window(d.text, "Heraoliveira", True, d.invite)
    assert c.who == "jogador" and judge(c, "Heraoliveira", Facts()).result == IGNORE
