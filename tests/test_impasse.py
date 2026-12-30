"""Batalha que não anda (RN-141) e o Pokémon que desmaia (RN-015)."""
import time
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from hpro.ai.impasse import Advice, make_impasse_job
from hpro.vision.battle import BattleState
from hpro.vision.hud import hud_scale
from hpro.vision.layout import Anchor

from .test_bot_flow import make_bot


@pytest.fixture
def bot(tmp_path, monkeypatch):
    b, b.logs_, _ = make_bot(tmp_path, enabled=False)
    b.battle.start()
    b.keys = []
    monkeypatch.setattr(b.battle, "choose", lambda what, _a, i=0: b.keys.append((what, i)) or True)
    monkeypatch.setattr("hpro.play.impasse.time.sleep", lambda _s: None)
    b.alarm = b.beep = lambda: None
    yield b
    b.vision.stop()


@pytest.mark.ocr
def test_rn015_fainted_is_replaced_with_the_message_still_there(bot, fx):
    """27/12: “Natu has fainted!” ficou na tela com a lista aberta, e a caça parou por 45 minutos."""
    img = fx("batalha_desmaiou")
    hud_scale(img)
    for _ in range(4):
        bot.battle.step(img)
        if bot.keys:
            break
    assert bot.keys == [("party", 1)] and bot.battle.ctx.active_slot == 1        # Poliwag, 94% de HP
    assert not bot._pause.is_set() and bot.battle.ctx.last_msg.endswith("fainted!")


def test_a_message_that_was_already_there_is_not_an_answer(tmp_path, monkeypatch):
    from hpro.vision import layout as L
    b, _, _ = make_bot(tmp_path, enabled=False)
    a, t = Anchor(400, 200, 1.0), [0.0]
    img = np.full((819, 1456, 3), (40, 160, 60), np.uint8)
    x1, y1, x2, y2 = a.rect(L.MESSAGE)
    img[y1:y2, x1:x2] = 30
    monkeypatch.setattr("hpro.play.battle.time.sleep", lambda _s: None)
    monkeypatch.setattr("hpro.play.battle.time.time", lambda: t.__setitem__(0, t[0] + 0.3) or t[0])
    shown = [img]
    monkeypatch.setattr(b, "grab", lambda: shown[0])
    assert not b.battle._reacts(lambda: None, a)

    def new_message():
        shown[0] = img.copy()
        cv2.putText(shown[0], "Go, Poliwag!", (x1 + 10, y1 + 30), 0, 1.0, (255, 255, 255), 2)
    assert b.battle._reacts(new_message, a)
    b.vision.stop()


def stuck(bot, monkeypatch, said, **kw):
    bot.battle.progress_at = time.time() - 60
    monkeypatch.setattr(bot.vision, "submit", lambda *_a: said is not None)
    monkeypatch.setattr(bot.vision, "take", lambda *_a: SimpleNamespace(ok=True, value=said))
    st = BattleState(True, anchor=Anchor(0, 0, 1.0), **kw)
    bot.battle.impasse.solve(np.zeros((819, 1456, 3), np.uint8), st)
    return bot.keys


def test_rn141_ai_chooses_the_next_step(bot, monkeypatch):
    assert stuck(bot, monkeypatch, Advice("run", 0.9, "sem saída"), own_hp=0.8) == [("run", 0)]
    assert any("batalha parada: fugi (sem saída)" in m for m in bot.logs_) and not bot._pause.is_set()


def test_rn141_impossible_or_unsure_answers_are_not_followed(bot, monkeypatch):
    replaced = []
    monkeypatch.setattr("hpro.play.impasse.party_slots", lambda *_a: [{"occupied": True}])
    monkeypatch.setattr(bot.battle, "replace", lambda *_a: replaced.append(1))
    stuck(bot, monkeypatch, Advice("fight", 0.9), own_hp=0.0, panel="pokemon")           # desmaiado não ataca
    assert replaced == [1]
    bot.battle.impasse.over()
    bot.battle.ctx.shiny_alerted = True
    assert stuck(bot, monkeypatch, Advice("run", 1.0), own_hp=0.9) == []                 # raro não é abandonado


def test_rn141_without_ai_tries_everything_then_calls_her(bot, monkeypatch):
    looked = []
    monkeypatch.setattr(bot.dialogs, "check", lambda *_a: looked.append(1))
    monkeypatch.setattr(bot.battle, "replace", lambda *_a: None)
    for _ in range(6):
        stuck(bot, monkeypatch, None, own_hp=0.8)
    assert looked and [k for k, _ in bot.keys] == ["fight", "pokemon", "run"] and not bot._pause.is_set()
    stuck(bot, monkeypatch, None, own_hp=0.8)
    assert bot._pause.is_set() and bot.resume_at > 0 and "não anda" in bot.alert           # e volta sozinho


def test_rn141_team_list_that_does_not_open_is_not_an_empty_team(bot, monkeypatch):
    monkeypatch.setattr(bot.battle, "choose", lambda *_a: False)
    stuck(bot, monkeypatch, Advice("switch", 0.9), own_hp=None)
    monkeypatch.setattr(bot.battle, "choose", lambda *_a: True)
    stuck(bot, monkeypatch, Advice("wait", 0.9), own_hp=None)
    assert not bot._pause.is_set() and bot.battle.impasse.tried == ["switch", "wait"]


def test_rn141_what_is_for_her_stays_with_her(bot, monkeypatch):
    assert stuck(bot, monkeypatch, Advice("player", 0.9, "perguntam algo"), own_hp=0.8) == []
    assert bot._pause.is_set() and "perguntam algo" in bot.alert


def test_rn141_starts_after_20_seconds_and_lets_the_battle_go_on_between_tries(bot):
    i = bot.battle.impasse
    bot.battle.progress_at = time.time() - 10
    assert not i.due()
    bot.battle.progress_at = time.time() - 25
    assert i.due()
    i._next = time.time() + 5
    assert i.stuck() and not i.due()


def test_rn141_job_validates_the_answer():
    client = SimpleNamespace(chat=lambda _k, prompt, *_a, **_kw: seen.append(prompt) or
                             {"action": "switch", "confidence": 0.8, "reason": "desmaiou"})
    seen = []
    job = make_impasse_job(np.zeros((9, 9, 3), np.uint8), 30, "Natu has fainted!", 0.0, "pokemon", ["fight"])
    assert job(client).action == "switch" and "HP do meu Pokémon: 0%" in seen[0] and "- fight:" not in seen[0]


def test_rn141_a_clear_screen_never_goes_to_the_ai(bot, monkeypatch):
    """27/12: golpes abertos, Granbull de pé com Fire Fang 10/15, e a IA respondia “o Pokémon desmaiou”."""
    turns, asked = [], []
    monkeypatch.setattr(bot.dialogs, "check", lambda *_a: False)
    monkeypatch.setattr(bot.battle, "_take_turn", lambda st: turns.append(st.panel))
    monkeypatch.setattr(bot.battle.impasse, "ask_ai", lambda *_a: asked.append(1))
    bot.battle.progress_at = time.time() - 60
    img = np.zeros((819, 1456, 3), np.uint8)
    for kw in ({"panel": "attack"}, {"panel": "", "buttons_ready": True}, {"panel": "attack"}):
        bot.battle.impasse.solve(img, BattleState(True, anchor=Anchor(0, 0, 1.0), own_hp=0.67, **kw))
    assert turns == ["attack", "", "attack"] and not asked and not bot.battle.impasse.tried
    bot.battle.impasse.solve(img, BattleState(True, anchor=Anchor(0, 0, 1.0), own_hp=0.67, panel="attack"))
    assert asked                                             # três vezes sem efeito: aí sim


def test_rn141_an_answer_that_contradicts_the_screen_is_dropped(bot, monkeypatch):
    turns = []
    monkeypatch.setattr(bot.dialogs, "check", lambda *_a: False)
    monkeypatch.setattr(bot.battle, "_take_turn", lambda st: turns.append(1))
    i = bot.battle.impasse
    i._by_rules, i.tried = 3, ["window"]
    stuck(bot, monkeypatch, Advice("switch", 1.0, "o Pokémon desmaiou"), own_hp=0.67, panel="attack")
    assert turns == [1] and i.tried == ["window", "fight"] and not any("desmaiou" in m for m in bot.logs_)


@pytest.mark.ocr
def test_rn141_the_granbull_screen_ends_in_fire_fang(bot, fx, monkeypatch):
    img = fx("batalha_golpes_apagados")
    hud_scale(img)
    st = bot.battle.reader.read(img, want_moves=True)
    assert [m.pp for m in st.moves] == [10, 0, 15, 0] and st.own_hp > 0.5
    act = bot.battle.brain.decide(st, bot.battle.ctx)
    assert (act.kind, act.index) == ("attack", 0)            # Thunder Fang não afeta o Onix


@pytest.mark.ocr
def test_rn141_the_ai_knows_which_moves_ran_out(bot, fx, monkeypatch):
    img = fx("batalha_golpes_apagados")
    hud_scale(img)
    st = bot.battle.reader.read(img, want_moves=False)
    assert [pp for _name, pp in bot.battle.impasse._moves(img, st)] == [10, 0, 15, 0]
    seen = []
    client = SimpleNamespace(chat=lambda _k, prompt, *_a, **_kw: seen.append(prompt) or
                             {"action": "fight", "confidence": 0.9, "reason": "há golpes com PP"})
    make_impasse_job(img, 30, "", st.own_hp, st.panel, [], bot.battle.impasse._moves(img, st))(client)
    assert "last-resort 0 (acabou)" in seen[0].lower().replace("last resort", "last-resort")


def test_the_wait_covers_loading_the_model():
    """29/12: a 7B levou 25,7 s com a carga, e a resposta chegava depois de o bot desistir dela."""
    from hpro.config import Config
    from hpro.play.part import AI_WAIT_S
    assert 30 < AI_WAIT_S < Config().vision.timeout_s
