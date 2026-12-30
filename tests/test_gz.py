"""RN-183: “gz” no chat All para quem encontra um shiny."""
import time

import numpy as np
import pytest

from hpro.chat import shiny_of_others
from hpro.play import greet as mod

from .test_bot_flow import make_bot

ME = "Heraoliveira"


@pytest.mark.parametrize("line, who", [
    ("[22:19:47] Jorge10 encountered a Shiny Unown.", "Jorge10"),
    ("[22:19:47]Jorge10 encountered aShiny Unown.", "Jorge10"),
    ("[22:19:43] A player encountered a Shiny Ekans.", ""),
    ("[22:19:43] Aplayerencountered a ShinyMr. Mime.", ""),
    ("[22:19:43] Bob encountered a Shiny Christmas Ekans.", "Bob")])
def test_rn183_announcements_of_a_shiny(line, who):
    clock, name = shiny_of_others(line, ME)
    assert clock.startswith("2219") and name == who


def test_rn183_clock_without_seconds():
    assert shiny_of_others("[22:19] Bob encountered a Shiny Zubat.", ME) == ("221900", "Bob")


@pytest.mark.parametrize("line", [
    "[22:19:47] Jorge10 encountered a Christmas Unown.", "[22:19:43] A player encountered a Christmas Shinx.",
    "[22:19:47] Heraoliveira encountered a Shiny Unown.", "[22:19:47] (All) Bob: Jorge encountered a Shiny Unown.",
    "[22:19:47] (Trade) Bob: shiny duraludon auction", "Jorge10 encountered a Shiny Unown.", ""])
def test_rn183_events_talk_and_her_own_do_not_count(line):
    assert shiny_of_others(line, ME) == ("", "")


@pytest.fixture
def chat(tmp_path, monkeypatch):
    """Um campo de chat de mentira: Enter abre e envia, letra escreve, Esc limpa."""
    b, logs, _ = make_bot(tmp_path, enabled=False)
    b.rares.reader.player_name = ME
    b.logs, b.now = logs, [time.mktime((2026, 12, 30, 22, 20, 0, 0, 0, -1))]
    b.sent, b.text, b.works, b.keys = [], "", True, []

    def hold(key, _s):
        b.keys.append(key)
        if key == "enter" and b.text:
            b.sent.append(b.text)
        b.text = "" if key in ("enter", "esc") else b.text + key if b.works else ""
    monkeypatch.setattr(b.win, "hold", hold, raising=False)
    monkeypatch.setattr(mod.time, "time", lambda: b.now[0])
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    monkeypatch.setattr(mod, "field", lambda _i: np.full((11, 97, 3), 200 if b.text else 40, np.uint8))
    monkeypatch.setattr(b, "grab", lambda: np.zeros((4, 4, 3), np.uint8))
    monkeypatch.setattr(b.contacts, "on_base", lambda _i: True)
    yield b
    b.vision.stop()


IMG = np.zeros((4, 4, 3), np.uint8)
SHINY = "[22:19:47] Jorge10 encountered a Shiny Unown."


def later(b, s=10):
    b.now[0] += s
    return b.greet.step(IMG)


def test_rn183_one_gz_for_each_announcement(chat):
    chat.greet.heard([SHINY, "[22:19:50] (All) Nox: gz"])
    assert not chat.greet.step(IMG)                                   # não no mesmo instante
    assert later(chat) and chat.sent == ["gz"] and chat.text == ""
    chat.greet.heard([SHINY])                                         # o chat ainda mostra a mesma linha
    assert not later(chat)
    chat.greet.heard([SHINY, "[22:20:15] A player encountered a Shiny Zubat."])
    assert later(chat) and chat.sent == ["gz", "gz"]


def test_rn183_only_with_the_all_tab_and_while_it_is_fresh(chat, monkeypatch):
    monkeypatch.setattr(chat.contacts, "on_base", lambda _i: False)
    chat.greet.heard([SHINY])
    assert not later(chat) and not chat.keys
    monkeypatch.setattr(chat.contacts, "on_base", lambda _i: True)
    assert not later(chat) and not chat.keys                          # o anúncio já tem 33 segundos
    chat.greet.heard(["[22:20:18] Ana encountered a Shiny Zubat."])
    assert later(chat, 9) and chat.sent == ["gz"] and "há 11 s" in chat.logs[-1]      # ainda está em tempo
    chat.keys.clear()
    chat.greet.heard(["[22:19:40] Ana encountered a Shiny Zubat."])    # linha antiga, na primeira leitura
    assert not later(chat) and not chat.keys


def test_rn183_nameless_announcement_of_her_own_shiny(chat):
    chat.greet.heard(["[22:19:47] A player encountered a Shiny Unown."])
    chat.battle.rare_at = chat.now[0] + 5                             # era o que ela encontrou
    assert not later(chat) and not chat.keys
    chat.battle.rare_at = chat.now[0]                                 # lido só depois de a batalha dela acabar
    chat.greet.heard(["[22:20:05] A player encountered a Shiny Unown."])
    assert not later(chat) and not chat.keys
    chat.now[0] += 300
    chat.greet.heard(["[22:25:15] A player encountered a Shiny Zubat."])      # e o de outra pessoa, mais tarde
    assert later(chat) and chat.sent == ["gz"]


def test_rn183_nothing_is_sent_when_the_field_does_not_answer(chat):
    chat.works = False
    for k in range(5):
        chat.greet.heard([f"[22:2{k}:00] Ana encountered a Shiny Zubat."])
        later(chat)
        chat.now[0] += 50
    assert not chat.sent and chat.keys.count("enter") == mod.FAILS     # e para de tentar nesta caça


def test_rn183_can_be_turned_off(chat):
    chat.cfg.chat.gz = False
    chat.greet.heard([SHINY])
    assert not later(chat) and not chat.keys


def test_rn183_the_field_is_found_on_the_real_screen(fx):
    empty = mod.field(fx("chat_na_all"))
    typed = empty.copy()
    typed[:] = np.median(empty, axis=(0, 1))                          # sem o “Press Enter to chat”
    assert mod.differs(empty, typed) and not mod.differs(empty, empty)
