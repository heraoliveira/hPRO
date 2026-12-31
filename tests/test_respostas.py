"""RN-185: responder a quem fala com ela, primeiro com as regras e depois com a IA local. Sem jogo e sem Ollama."""
import json
import threading
import time

import numpy as np
import pytest

from hpro.ai.answer import make_answer_job
from hpro.ai.client import OllamaClient, VisionTimeout, VisionUnavailable
from hpro.ai.schemas import InvalidResult
from hpro.answers import ANSWERED, IGNORE, MOST, NEEDS_AI, Facts, judge, problem, typed
from hpro.config import Config
from hpro.contact import from_chat, from_tab, from_window
from hpro.control.win import Elsewhere
from hpro.control.winapi import KEYS
from hpro.play import answers as mod
from hpro.play import greet
from hpro.vision.private import Private

from .test_bot_flow import Resp, make_bot

ME = "Heraoliveira"
IMG = np.zeros((4, 4, 3), np.uint8)
FACTS = Facts(zone="route 22", targets=("dratini", "abra"), encounters=40, caught=3, minutes=95)


def said(text, who="Bob", channel="(All) ", clock="22:19:50"):
    return f"[{clock}] {channel}{who}: {text}"


def verdict(text, facts=FACTS, **k):
    return judge(from_chat(said(text, **k), ME), ME, facts)


# ---------------------------------------------------------------- 1ª camada
@pytest.mark.parametrize("text, answer", [
    ("Heraoliveira what are you hunting?", "dratini, abra"),
    ("heraoliveirawhatareyoulookingfor?", "dratini, abra"),                   # o OCR comeu os espaços
    ("Heraoliveira ta caçando o que?", "dratini, abra"),
    ("Heraoliveira o que você está procurando", "dratini, abra"),
    ("where are you Heraoliveira?", "route 22"), ("Heraoliveira onde vc ta?", "route 22"),
    ("Heraoliveira wyd", "hunting"), ("o que vc ta fazendo Heraoliveira?", "cacando"),
    ("Heraoliveira how many have you caught?", "3 this session"),
    ("Heraoliveira quantos vc ja pegou?", "3 nesta sessao"),
    ("Heraoliveira any shiny?", "none this session"),
    ("Heraoliveira how many encounters?", "40 this session"),
    ("Heraoliveira how long have you been hunting?", "about 95 min this session"),
    ("Heraoliveira há quanto tempo você está caçando?", "uns 95 min nesta sessao"),
    ("hi Heraoliveira!", "hi"), ("oi Heraoliveira", "oi"), ("ty Heraoliveira", "np"), ("gz Heraoliveira", "ty")])
def test_rn185_simple_questions_are_answered_by_the_rules(text, answer):
    v = verdict(text)
    assert (v.result, v.text) == (ANSWERED, answer)


def test_rn185_the_rules_only_say_what_the_bot_knows():
    assert verdict("Heraoliveira what are you hunting?", Facts()).text == "nothing specific"
    assert verdict("Heraoliveira what are you hunting?", Facts(uncaught=True)).text == "anything i dont have yet"
    assert verdict("Heraoliveira wyd", Facts(fishing=True)).text == "fishing"
    assert verdict("Heraoliveira where are you?", Facts()).result == NEEDS_AI         # sem o nome da zona, não inventa
    many = Facts(targets=("a", "b", "c", "d", "e"))
    assert verdict("Heraoliveira what are you hunting?", many).text == "a, b, c and 2 more"


@pytest.mark.parametrize("text", [
    "Heraoliveira is dratini good?", "Heraoliveira how do I evolve haunter", "Heraoliveira porque vc ta caçando isso?",
    "Heraoliveira o que é EV?"])
def test_rn185_other_questions_go_to_the_ai(text):
    assert verdict(text).result == NEEDS_AI


@pytest.mark.parametrize("text", [
    "Heraoliveira are you a bot?", "Heraoliveira r u botting", "Heraoliveira você é um bot?",
    "Heraoliveira are you there?",
    "Heraoliveira are you human?", "Heraoliveira say something", "Heraoliveira what is 2+2?",
    "Heraoliveira quanto é 3 mais 4?",
    "Heraoliveira type the code 44", "Heraoliveira do you use a macro?", "Heraoliveira i will report you",
    "Heraoliveira hello??", "Heraoliveira u real?", "Heraoliveira you awake?",
    "Heraoliveira what color is the sky?", "Heraoliveira why do you walk like that?"])
def test_rn185_verification_stays_with_the_player(text):
    v = verdict(text)
    assert v.result == IGNORE and v.hers and v.why


@pytest.mark.parametrize("text", [
    "Heraoliveira wanna trade?", "Heraoliveira quer trocar?", "Heraoliveira how much for dratini?",
    "Heraoliveira battle me", "Heraoliveira join my guild?", "Heraoliveira can you help me?",
    "Heraoliveira me da um abra?", "Heraoliveira what is your discord?",
    "Heraoliveira where are you from?", "Heraoliveira quantos anos vc tem?"])
def test_rn185_ordinary_requests_and_personal_questions_reach_ai(text):
    assert verdict(text).result == NEEDS_AI


@pytest.mark.parametrize("text", [
    "Heraoliveira stop", "Heraoliveira move", "Heraoliveira come here", "Heraoliveira wait"])
def test_rn185_direct_action_requests_reach_ai_as_conversation(text):
    assert verdict(text).result == NEEDS_AI


@pytest.mark.parametrize("text, who", [
    ("Heraoliveira what are you hunting?", "Eon"),
    ("Heraoliveira is dratini good?", "[GM] Zed"),
    ("Heraoliveira o que é EV?", "[ADM] Alcedo")])
def test_rn187_staff_questions_are_left_to_the_player(text, who):
    v = verdict(text, who=who)
    assert v.result == IGNORE and v.hers


@pytest.mark.parametrize("text", [
    "Heraoliveira are you there?", "Heraoliveira are you a bot?",
    "Heraoliveira type the code 4412", "Heraoliveira prove you are human"])
def test_rn185_staff_verification_is_left_to_the_player(text):
    v = verdict(text, who="[GM] Zed")
    assert v.result == IGNORE and v.hers


def test_rn185_staff_broadcast_is_not_answered():
    v = verdict("hello everyone", who="Eon")
    assert v.result == IGNORE

@pytest.mark.parametrize("who", ["Choicebanned", "Larfleeze", "Eaty", "Epithet"])
def test_rn187_every_staff_role_is_left_to_the_player(who):
    v = verdict("Heraoliveira what are you hunting?", who=who)
    assert v.result == IGNORE and v.hers


@pytest.mark.parametrize("text", ["hera what are you hunting?", "Heraoliveira lol", "Heraoliveira isso ai mesmo",
                                  "Heraoliveira " + "why " * 60 + "?"])
def test_rn185_doubtful_or_pointless_messages_are_left_alone(text):
    v = verdict(text)
    assert v.result == IGNORE and not v.hers


def test_rn185_windows_and_tabs_are_not_conversations():
    for c in (from_window("Bob (Bob77) wants to trade with you", ME, True, True), from_tab("Bob77"),
              from_window("Are you there?", ME, True), from_chat("[10:00:03] System: You have been warned", ME)):
        assert judge(c, ME, FACTS).result == IGNORE


# ---------------------------------------------------------------- o que pode ser escrito
def test_rn185_only_keys_that_exist_are_typed():
    assert typed("Não sei, você sabe?") == "nao sei, voce sabe"
    assert typed("/trade Bob") == typed("a\nb") == typed("👍") == ""
    assert {"space" if c == " " else c for c in "abcdefghijklmnopqrstuvwxyz0123456789 ,."} <= set(KEYS)
    assert KEYS["g"] == (0x47, 0x22, False) and KEYS["z"] == (0x5A, 0x2C, False) and KEYS["p"] == (0x50, 0x19, False)
    assert len({k[:2] for k in KEYS.values()}) == len(KEYS)


@pytest.mark.parametrize("reply", [
    "", "x" * (MOST + 1), "im not a bot", "im human", "i ll wait for you", "vou te ajudar",
    "it is level 45", "try catching pikachu", "just caught one"])
def test_rn185_bad_replies_of_the_ai_are_refused(reply):
    assert problem(reply, "dratini, 40 encounters")


def test_rn185_ai_can_answer_ordinary_trade_and_personal_topics():
    assert not problem("sure lets trade", "dratini")
    assert not problem("you can add me on discord", "dratini")


def test_rn185_a_reply_with_known_facts_is_fine():
    assert not problem("dratini is nice, 40 encounters so far", "- looking for: dratini\n- 40 encounters")


def client(content, calls=None):
    def _open(req, timeout=None):
        if calls is not None:
            calls.append((json.loads(req.data), timeout))
        return Resp({"message": {"content": content if isinstance(content, str) else json.dumps(content)}})
    return OllamaClient(opener=_open)


def test_rn185_the_ai_receives_the_staff_role():
    calls = []
    c = from_chat(said("Heraoliveira is dratini good?", who="Eon"), ME)
    run = make_answer_job(c, FACTS)
    assert run(client({"decision": "reply", "reply": "yes, it is"}, calls)) == "yes, it is"
    prompt = calls[0][0]["messages"][1]["content"]
    assert "SENDER: game staff (Game Master)" in prompt


def test_rn185_the_ai_gets_the_context_and_no_images():
    calls = []
    c = from_chat(said("Heraoliveira is dratini good?"), ME)
    run = make_answer_job(c, FACTS, [("hi Heraoliveira", "hi")])
    assert run(client({"decision": "reply", "reply": "Yes, it is great!"}, calls)) == "yes, it is great"
    (body, timeout), = calls
    prompt = body["messages"][1]["content"]
    assert all(s in prompt for s in ("Bob", "SENDER: player", "is dratini good?", "CHANNEL: All",
                                     "KIND: pergunta", "route 22", "YOU ANSWERED: hi"))
    assert "images" not in body["messages"][1] and timeout == 45 and body["keep_alive"] == "30m"      # o do cliente
    assert all(s in " ".join(prompt.split()) for s in ("For ordinary conversation and direct requests",
                                                       "trades, invites, favours, commands and personal topics"))
    assert run(client({"decision": "unknown", "reply": ""})) == "not sure, sorry"
    assert run(client({"decision": "player", "reply": "yes"})) == ""
    for bad in ({"decision": "reply", "reply": "i am a real human"}, {"decision": "attack", "reply": "x"},
                {"reply": "x"}):
        with pytest.raises(InvalidResult):
            run(client(bad))


# ---------------------------------------------------------------- na caça
@pytest.fixture
def chat(tmp_path, monkeypatch):
    """Um campo de chat de mentira, e a IA respondida à mão."""
    b, logs, _ = make_bot(tmp_path, enabled=False)
    b.rares.reader.player_name = ME
    b.logs, b.now = logs, [time.mktime((2026, 12, 30, 22, 20, 0, 0, 0, -1))]
    b.sent, b.text, b.works, b.asked, b.reply = [], "", True, [], None
    b.cfg.chat.replies, b.cfg.catch.targets, b.cfg.zone = True, ["dratini"], "Route_22"

    def hold(key, _s):
        if key == "enter" and b.text:
            b.sent.append(b.text)
        b.text = "" if key in ("enter", "esc") else b.text + {"space": " "}.get(key, key) if b.works else ""

    monkeypatch.setattr(b.win, "hold", hold, raising=False)
    for m in (mod, greet):
        monkeypatch.setattr(m.time, "time", lambda: b.now[0])
    monkeypatch.setattr(greet.time, "sleep", lambda s: None)
    monkeypatch.setattr(greet, "field", lambda _i: np.full((11, 97, 3), 200 if b.text else 40, np.uint8))
    monkeypatch.setattr(b, "grab", lambda: IMG)
    monkeypatch.setattr(b.contacts, "on_base", lambda _i: True)
    monkeypatch.setattr(b.vision, "submit", lambda kind, token, run: b.asked.append(token) or True)
    monkeypatch.setattr(b.vision, "busy", lambda kind, token: b.reply is None)

    def take(_kind, _token):
        out, b.reply = b.reply, b.reply and None
        return out
    monkeypatch.setattr(b.vision, "take", take)
    yield b
    b.vision.stop()


def outcome(value="", ok=True, error=""):
    from hpro.ai import Outcome
    return Outcome("answer", 1, ok, value, error)


def test_rn185_answers_once_and_without_the_ai(dm):
    hears(dm, "what are you hunting?")
    assert dm.answers.step(IMG) and dm.sent == ["dratini"]
    hears(dm, "whatare you huntlng?")                                                  # a mesma, lida de outro jeito
    dm.now[0] += 4
    assert not any(dm.answers.step(IMG) for _ in range(5)) and len(dm.sent) == 1 and not dm.asked
    assert [c.outcome for c in dm.contacts.found] == ["respondida"] and any("respondi" in x for x in dm.logs)


def test_rn185_off_by_default(dm):
    assert not Config().chat.replies
    dm.cfg.chat.replies = False
    hears(dm, "what are you hunting?")
    assert not dm.answers.step(IMG) and not dm.sent and dm.contacts.found[0].outcome == ""


def test_rn187_a_gm_in_the_open_chat_is_only_reported(chat):
    chat.contacts.chat([said("Heraoliveira is dratini good?", who="Eon")])
    assert not chat.answers.step(IMG) and not chat.asked and not chat.sent and not chat.paused
    assert any("fica para você" in x for x in chat.logs)


def test_rn185_the_ai_thinks_while_the_hunt_goes_on(dm):
    hears(dm, "is dratini good?")
    assert not any(dm.answers.step(IMG) for _ in range(5)) and dm.asked == [1] and not dm.sent       # não segura
    dm.reply = outcome("yes, it is")
    assert dm.answers.step(IMG) and dm.sent == ["yes, it is"]
    assert not dm.answers.step(IMG) and dm.asked == [1]


@pytest.mark.parametrize("out", [outcome(ok=False, error="sem resposta em 45s"), outcome(ok=False, error="inválida: x"),
                                 outcome("")])
def test_rn185_ai_failure_is_silence_and_is_not_repeated(dm, out):
    hears(dm, "is dratini good?")
    dm.answers.step(IMG)
    dm.reply = out
    assert not any(dm.answers.step(IMG) for _ in range(5)) and dm.asked == [1] and not dm.sent


def test_rn185_without_the_ai_unknown_questions_stay_unanswered(dm, monkeypatch):
    dm.cfg.chat.replies_ai = False
    hears(dm, "is dratini good?")
    assert not dm.answers.step(IMG) and not dm.asked
    dm.cfg.chat.replies_ai = True
    monkeypatch.setattr(dm.vision, "submit", lambda *_a: False)                        # fora do ar
    hears(dm, "is abra good?", clock="22:19:55")
    assert not dm.answers.step(IMG) and not dm.sent and all(c.outcome for c in dm.contacts.found)


def test_rn185_late_and_old_messages_are_dropped(dm):
    hears(dm, "what are you hunting?", clock="22:10:00")
    assert not dm.answers.step(IMG) and dm.contacts.found[0].outcome == "antiga"
    hears(dm, "is dratini good?")
    dm.answers.step(IMG)
    dm.now[0] += 130
    dm.reply = outcome("yes")
    assert not dm.answers.step(IMG) and not dm.sent


@pytest.mark.parametrize("line", [said("Heraoliveira what are you hunting?"),
                                  said("Heraoliveira is dratini good?"),
                                  said("Heraoliveira what are you hunting?", channel="(Local) "),
                                  said("Heraoliveira what are you hunting?", channel="(PM) "),
                                  said("Heraoliveira what are you hunting?", channel="(Trade) "),
                                  said("Heraoliveira is dratini good?", channel="(PM) ")])
def test_rn185_no_way_out_means_no_answer(chat, line):
    chat.contacts.chat([line])
    assert not any(chat.answers.step(IMG) for _ in range(3)) and not chat.sent and not chat.asked
    assert all("ainda não sei responder" in c.outcome for c in chat.contacts.found)
    assert any("fica para você" in x for x in chat.logs)


def hears(b, text, who="Bob", clock="22:19:50"):
    """`who` escreve na janela “MSG - Fulano”, que está aberta na tela."""
    w = next((w for w in b.window if w.name == who), None)
    if w is None:
        w = Private(who, [], True, (90, 10), (40, 60))
        b.window.append(w)
    w.lines.append(said(text, who=who, channel="", clock=clock))
    b.contacts.private([w])


@pytest.fixture
def dm(chat, monkeypatch):
    """Só janelas privadas: `dm.window` são as que se veem agora. Começa sem nenhuma."""
    chat.window = []
    monkeypatch.setattr(mod.private, "read", lambda _i: chat.window)
    monkeypatch.setattr(greet, "entry", lambda _i, _at: np.full((9, 60, 3), 200 if chat.text else 40, np.uint8))
    monkeypatch.setattr(chat.contacts, "on_base", lambda _i: False)                    # não depende da aba All
    return chat


@pytest.fixture
def pm(dm):
    """A janela “MSG - Bob” aberta, com uma pergunta."""
    hears(dm, "what are you hunting?")
    return dm


def test_rn185_a_private_message_is_answered_in_its_own_window(pm):
    assert pm.answers.step(IMG) and pm.sent == ["dratini"]                             # sem o nome na frente
    assert ("click", 40, 60) in pm.win.inputs and pm.contacts.found[0].outcome == "respondida"
    pm.contacts.private(pm.window)                                                     # a janela continua aberta
    assert not pm.answers.step(IMG) and len(pm.sent) == 1


def test_rn185_a_private_question_goes_to_the_ai(pm):
    pm.contacts.found.clear()
    pm.window[0].lines = [said("is dratini good?", channel="")]
    pm.contacts.private(pm.window)
    assert not pm.answers.step(IMG) and pm.asked == [1]
    pm.reply = outcome("yes, it is")
    assert pm.answers.step(IMG) and pm.sent == ["yes, it is"]


@pytest.mark.parametrize("text", ["are you a bot?", "are you there?", "type the code 44"])
def test_rn185_a_private_check_on_her_is_left_to_her(pm, text):
    pm.contacts.found.clear()
    pm.window[0].lines = [said(text, channel="", who="Bob")]
    pm.contacts.private(pm.window)
    assert not pm.answers.step(IMG) and not pm.sent and not pm.asked and any("fica para você" in x for x in pm.logs)


def test_rn185_never_writes_in_someone_elses_window(pm):
    seen, pm.window = pm.window, [Private("Ana", [], True, (90, 10), (40, 60)), Private("Bob", [], False, (90, 90))]
    assert not pm.answers.step(IMG) and not pm.sent and not pm.win.inputs              # a do Bob está recolhida
    pm.window = seen
    assert not pm.answers.step(IMG)                                                    # não procura a cada volta
    pm.now[0] += mod.LOOK_S + 1
    assert pm.answers.step(IMG) and pm.sent == ["dratini"]


@pytest.mark.parametrize("text", ["abra", "dratini"])       # até com o texto que ele ia mandar
def test_rn185_when_she_is_already_talking_the_bot_stays_out(pm, text):
    pm.window[0].lines.append(said(text, channel="", who=ME, clock="22:19:55"))
    assert not pm.answers.step(IMG) and not pm.sent and "já respondeu" in pm.contacts.found[0].outcome


def test_rn185_its_own_answer_is_not_taken_for_hers(pm):
    assert pm.answers.step(IMG)
    pm.window[0].lines += [said("dratini", channel="", who=ME, clock="22:20:01"),
                           said("where are you?", channel="", clock="22:20:00")]
    pm.contacts.private(pm.window)
    pm.now[0] += 10
    assert pm.answers.step(IMG) and pm.sent == ["dratini", "route 22"]


def test_rn185_a_private_field_that_does_not_answer_sends_nothing(pm):
    pm.works = False
    assert pm.answers.step(IMG) and not pm.sent and pm.contacts.found[0].outcome == "não enviada"


def test_rn185_a_field_that_does_not_answer_is_not_insisted_on(dm):
    dm.works = False
    for who in ("Ana", "Bia", "Caio", "Duda", "Eva"):
        hears(dm, "what are you hunting?", who=who)
        dm.answers.step(IMG)
        dm.now[0] += 4
    outs = [c.outcome for c in dm.contacts.found]
    assert not dm.sent and outs.count("não enviada") == mod.FAILS


def test_rn185_stopped_while_typing_sends_nothing(dm, monkeypatch):
    hears(dm, "what are you hunting?")
    monkeypatch.setattr(dm, "should_stop", lambda: len(dm.text) > 4)
    assert dm.answers.step(IMG) and not dm.sent and dm.text == ""


def test_rn185_leftover_text_is_erased_and_never_sent(dm, monkeypatch):
    hears(dm, "what are you hunting?")
    hold = dm.win.hold

    def away(key, s):
        if len(dm.text) > 4:
            raise Elsewhere
        hold(key, s)
    monkeypatch.setattr(dm.win, "hold", away)
    with pytest.raises(Elsewhere):
        dm.answers.step(IMG)
    monkeypatch.setattr(dm.win, "hold", hold)
    assert dm.text and dm.greet.step(IMG) and dm.text == ""
    assert not dm.answers.step(IMG) and not dm.sent


@pytest.mark.parametrize("at", range(1, 8))
def test_rn185_stop_at_any_moment_leaves_nothing_in_the_field(dm, monkeypatch, at):
    """Parar trava as teclas (RN-136): só o Esc que apaga o texto ainda passa, e nada é enviado."""
    from hpro.control.win import GameWindow
    win, keys = GameWindow("x"), []
    fake = dm.win.hold

    def key(name, up):
        if not up:
            keys.append(name)
            fake(name, 0)
            if len(keys) == at:
                dm._stop.set()
    monkeypatch.setattr(win, "_key", key)
    monkeypatch.setattr(win, "in_front", lambda: True)
    monkeypatch.setattr(win, "focus", lambda force=False: None)
    monkeypatch.setattr(win, "usable", lambda: True, raising=False)
    monkeypatch.setattr(win, "click", lambda *_a, **_k: None)
    win.halted = dm._stop.is_set
    monkeypatch.setattr(dm, "win", win)
    hears(dm, "what are you hunting?")                                       # “dratini”: 7 teclas antes do Enter
    try:
        dm.answers.step(IMG)
    except Elsewhere:
        pass
    assert dm.text == "" and not dm.sent and keys[-1] == "esc" and not dm.greet._left


def test_rn185_leftover_is_remembered_by_the_next_hunt(chat, tmp_path):
    greet.Greet._left = True
    try:
        assert greet.Greet(chat)._left                                      # cada caça começa com um Bot novo
        assert chat.greet.step(IMG) and not greet.Greet._left
    finally:
        greet.Greet._left = False


def test_rn185_limits_for_each_person_and_for_all(dm):
    asks = ("what are you hunting?", "what are you hunting?", "where are you?", "how many encounters?", "any shiny?")
    for k, text in enumerate(asks):
        hears(dm, text, clock=f"22:19:5{k}")
        dm.answers.step(IMG)
        dm.now[0] += 4
    assert dm.sent == ["dratini", "route 22", "0 this session"]                        # sem repetir, e só três
    for k in range(12):
        hears(dm, "what are you hunting?", who="Ana" + chr(97 + k), clock="22:20:10")
        dm.answers.step(IMG)
        dm.now[0] += 4
    assert len(dm.sent) == dm.cfg.chat.per_hour


@pytest.mark.parametrize("fail", [None, VisionUnavailable("fora"), VisionTimeout("lenta")])
def test_rn185_with_the_real_queue_the_loop_never_waits(tmp_path, monkeypatch, fail):
    b, _, _ = make_bot(tmp_path)
    go, wrote = threading.Event(), []

    def talk(*_a, **_k):
        go.wait(5)
        if fail:
            raise fail
        return {"decision": "reply", "reply": "yes"}
    try:
        b.rares.reader.player_name, b.cfg.chat.replies = ME, True
        monkeypatch.setattr(b.vision.client, "chat", talk)
        b.window = []
        monkeypatch.setattr(mod.private, "read", lambda _i: b.window)
        monkeypatch.setattr(b.greet, "write", lambda _i, text, at=None: wrote.append(text) or True)
        hears(b, "is dratini good?", clock=time.strftime("%H:%M:%S"))
        t0 = time.time()
        assert not b.answers.step(IMG) and not b.answers.step(IMG) and time.time() - t0 < 0.5
        go.set()
        end = time.time() + 3
        while b.contacts.found[0].outcome == "respondendo" and time.time() < end:
            b.answers.step(IMG)
            time.sleep(0.01)
        assert wrote == ([] if fail else ["yes"]) and b.contacts.found[0].outcome != "respondendo"
    finally:
        b.vision.stop()


@pytest.mark.parametrize("who", ["Eon", "Choicebanned", "Larfleeze", "Eaty", "Epithet"])
def test_rn187_a_private_message_of_the_staff_pauses_and_calls_her(pm, monkeypatch, who):
    told = []
    monkeypatch.setattr(pm, "tell", lambda kind, text, picture=None: told.append((kind, text)))
    pm.contacts.found.clear()
    pm.contacts.private([Private(who, [said("what are you hunting?", channel="", who=who)], True, (90, 10), (40, 60))])
    assert pm.answers.step(IMG) and pm.paused and who in pm.alert
    assert not pm.sent and not pm.asked and not pm.win.inputs
    assert [k for k, _ in told] == ["needs"]
    assert not pm.answers.step(IMG) and len(told) == 1                                 # chama uma vez só


def test_rn187_an_old_message_of_the_staff_does_not_pause(pm):
    pm.contacts.found.clear()
    line = said("hello", channel="", who="Eon", clock="22:05:00")
    pm.contacts.private([Private("Eon", [line], True, (90, 10), (40, 60))])
    assert not pm.answers.step(IMG) and not pm.paused and pm.contacts.found[0].outcome


def test_rn187_a_private_check_by_a_player_is_told_to_her(pm, monkeypatch):
    told = []
    monkeypatch.setattr(pm, "tell", lambda kind, text, picture=None: told.append(text))
    pm.contacts.found.clear()
    pm.contacts.private([Private("Bob", [said("are you a bot?", channel="")], True, (90, 10), (40, 60))])
    assert not pm.answers.step(IMG) and not pm.sent and not pm.paused
    assert len(told) == 1 and "are you a bot?" in told[0]


def test_rn185_numbers_in_the_name_tell_two_people_apart(dm):
    dm.window = [Private("Bob77", [], True, (90, 10), (40, 60))]
    hears(dm, "what are you hunting?", who="Bob88")
    him = dm.window.pop()                                                              # só a do Bob77 à vista
    assert not dm.answers.step(IMG) and not dm.sent and not dm.win.inputs
    him.field = (140, 160)
    dm.window.append(him)
    dm.now[0] += mod.LOOK_S + 1
    assert dm.answers.step(IMG) and dm.sent == ["dratini"] and ("click", 140, 160) in dm.win.inputs


@pytest.mark.parametrize("him, other", [("Bob2", "B2ob"), ("Bob_2", "Bob2"), ("Bob77", "Bob88")])
def test_rn185_the_window_of_a_similar_name_is_not_his(dm, him, other):
    hears(dm, "what are you hunting?", who=him)
    dm.window = [Private(other, [], True, (90, 10), (40, 60))]
    assert not dm.answers.step(IMG) and not dm.sent and not dm.win.inputs


def test_rn185_letters_the_ocr_swaps_are_still_the_same_person(dm):
    hears(dm, "what are you hunting?", who="Bobl0")
    dm.window[0].name = "BobIO"
    assert dm.answers.step(IMG) and dm.sent == ["dratini"]


def test_rn185_in_doubt_between_two_windows_it_does_not_write(dm):
    hears(dm, "what are you hunting?", who="Bobl")
    dm.window = [Private("Bob1", [], True, None, (40, 60)), Private("BobI", [], True, None, (140, 160))]
    assert not dm.answers.step(IMG) and not dm.sent and not dm.win.inputs


def test_rn185_a_hidden_window_does_not_hold_the_others(dm):
    hears(dm, "what are you hunting?")
    dm.window[0].open = False                                                          # a do Bob foi recolhida
    hears(dm, "where are you?", who="Ana")
    assert not dm.answers.step(IMG) and not dm.sent
    dm.now[0] += mod.LOOK_S + 1
    assert dm.answers.step(IMG) and dm.sent == ["route 22"]                            # a Ana não esperou
    dm.window[0].open = True
    dm.now[0] += mod.LOOK_S + 1
    assert dm.answers.step(IMG) and dm.sent == ["route 22", "dratini"]
    assert [c.outcome for c in dm.contacts.found] == ["respondida"] * 2


def test_rn185_a_parked_answer_also_expires(dm):
    hears(dm, "what are you hunting?")
    dm.window[0].open = False
    hears(dm, "where are you?", who="Ana")
    dm.answers.step(IMG)
    dm.now[0] += mod.LOOK_S + 1
    assert dm.answers.step(IMG) and len(dm.sent) == 1
    dm.window[0].open = True
    dm.now[0] += mod.FRESH_S
    assert not dm.answers.step(IMG) and len(dm.sent) == 1 and "demorou" in dm.contacts.found[0].outcome


def test_rn185_private_messages_in_portuguese(dm):
    hears(dm, "o que vc ta caçando?")
    assert dm.answers.step(IMG) and dm.sent == ["dratini"]
    dm.now[0] += 4
    hears(dm, "porque vc ta caçando isso?", clock="22:20:02")
    assert not dm.answers.step(IMG) and dm.asked == [1]
    dm.reply = outcome("gosto dele")
    assert dm.answers.step(IMG) and dm.sent == ["dratini", "gosto dele"]


def test_rn185_a_folded_window_is_opened_read_and_answered(dm):
    dm.contacts.private([Private("Bob", [], False, (90, 10))])
    assert dm.contacts.open_private() and ("click", 90, 10) in dm.win.inputs and not dm.sent
    hears(dm, "what are you hunting?")                                                 # abriu: agora dá para ler
    assert dm.answers.step(IMG) and dm.sent == ["dratini"]


def test_rn185_three_windows_each_answer_goes_to_its_own(dm):
    for k, (who, text) in enumerate((("Ana", "what are you hunting?"), ("Bia", "where are you?"), ("Caio", "hi"))):
        hears(dm, text, who=who)
        dm.window[k].field = (100 * (k + 1), 50)
    for _ in range(3):
        assert dm.answers.step(IMG)
        dm.now[0] += 4
    clicks = [i[1] for i in dm.win.inputs if i[0] == "click"]
    assert list(zip(clicks, dm.sent, strict=True)) == [(100, "dratini"), (200, "route 22"), (300, "hi")]


def test_rn185_messages_in_a_row_are_answered_in_order(dm):
    hears(dm, "hi", clock="22:19:50")
    hears(dm, "where are you?", clock="22:19:52")
    for _ in range(2):
        assert dm.answers.step(IMG)
        dm.now[0] += 4
    assert dm.sent == ["hi", "route 22"] and not dm.answers.step(IMG)
