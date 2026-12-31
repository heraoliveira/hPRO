"""Quem falou com ela (RN-171), o chat aberto na All (RN-172) e a leitura só das linhas novas (RN-129)."""
from difflib import SequenceMatcher

import cv2
import numpy as np
import pytest

from hpro.chat import ChatReader, chat_crop
from hpro.contact import from_chat, from_tab, from_window, mentions, split, staff_role
from hpro.play import contacts as mod
from hpro.play.greet import differs
from hpro.vision import chat_tabs, private
from hpro.vision.dialogs import QuestionDialog, read_dialog
from hpro.vision.hud import chat_box, hud_scale

from .test_bot_flow import make_bot

ME = "Heraoliveira"


@pytest.fixture
def bot(tmp_path):
    b, _, _ = make_bot(tmp_path, enabled=False)
    b.rares.reader.player_name = ME
    yield b
    b.vision.stop()


@pytest.mark.parametrize("line, who, role, asks, to_her", [
    ("[10:00:01] (All) Eon: hello everyone", "equipe", "Game Master", "", False),
    ("[10:00:01] (All) Eon: Heraoliveira are you there?", "equipe", "Game Master", "resposta", True),
    ("[10:00:02] [GM] Someone: please type the code 4412", "equipe", "GM", "codigo", True),
    ("[10:00:02](All)[ADM]Xyz: oi", "equipe", "ADM", "", False),
    ("[10:00:021（All) Eon: hi", "equipe", "Game Master", "", False),
    ("[10:00:03] System: You have been warned", "jogo", "", "", True),
    ("[10:00:04] Bob77: hey stop", "jogador", "", "acao", True),
    ("[10:00:05] (All) Bob: hera can you help me?", "jogador", "", "pergunta", True),
    ("[10:00:08] (PM) Bob: oi", "jogador", "", "", True),
    ("[10:00:09] From Bob: voce esta ai", "jogador", "", "resposta", True)])
def test_rn171_who_talks_to_her_and_what_they_ask(line, who, role, asks, to_her):
    c = from_chat(line, ME)
    assert (c.who, c.role, c.asks, c.to_her) == (who, role, asks, to_her) and c.clock.startswith("1000")


@pytest.mark.parametrize("line", [
    "[10:00:06] (All) Heraoliveira: oi", "[10:00:07] (All) Bob: gm", "[10:00:11] (All) Zed: gm guys, a mod is here",
    "[10:00:12] System: You are now AFK!", "[00:06:20]System:You arenowAFK!",
    "[09:30:44] System: Youhaveused theOldRod!", "[09:39:03] System: Welcome to Pokemon Revolution!(Gold Server)",
    "[10:01:12] Bob encountered a Shiny Zubat.",
    "[07:54:48] A player encountered a Christmas Caterpie.", "[15:24:43] (All) Nox: gz", "defiant<Annihilape>", ""])
def test_rn171_other_peoples_talk_is_left_alone(line):
    assert from_chat(line, ME) is None


def test_rn171_names_windows_and_tabs():
    assert staff_role("E0n") == "Game Master" and not staff_role("Bob")            # o OCR troca O por 0
    assert mentions("oi hera", ME) and mentions("HERAOLIVEIRA?", ME) and not mentions("there is her", ME)
    assert split("[09:33] (All) Ana: yup (All) Bia: oi") == ["[09:33] (All) Ana: yup", "(All) Bia: oi"]
    w = from_window("[GM] Eon: Type the code 5521", ME, False)
    assert (w.where, w.who, w.role, w.asks) == ("janela", "equipe", "GM", "codigo")
    assert from_window("Hello trainer, gm! Welcome to the lab.", ME, False) is None
    assert from_tab("Bob77").where == "aba" and not from_tab("Bob77").sure and from_tab("Eon").who == "equipe"
    assert not any(map(from_tab, ("Brasi!", "AlI", "AII", "Local", "Trade")))


def test_rn171_an_invite_and_a_check_on_her_are_the_same_old_dialogs(fx):
    heard = []
    d = read_dialog(fx("convite_batalha"), heard)
    c = from_window(d.text, ME, True, d.invite)
    assert heard and c.who == "jogador"
    for text in ("Are you there?", "Please enter the code", "AreyouaBot"):
        assert QuestionDialog(text).personal
    assert not QuestionDialog("Do you want to use the elevator?").personal


def test_rn171_identifies_once_and_keeps_nothing_on_disk(bot, tmp_path):
    c = bot.contacts
    c.chat(["[10:00:02] [GM] Eon: please type the code 4412", "[10:00:05] (All) Bob: gz"])
    c.chat(["[10:00:02] [GM] Eon:pleasetype thecode 4412", "[10:00:09] (PM) Bob: oi"])        # a mesma, lida de novo
    c.window("Are you there?", True)
    c.window("Are you there?", True)
    assert [(x.who, x.name, x.asks) for x in c.found] == [
        ("equipe", "Eon", "codigo"), ("jogador", "Bob", ""), ("jogo", "", "resposta")]
    assert not bot.win.inputs and not bot.paused and not list(tmp_path.rglob("*contato*"))


def test_rn171_a_window_the_bot_reads_is_identified(bot, monkeypatch):
    said = "[ADM] Zed: type the code 9"
    monkeypatch.setattr("hpro.play.dialogs.read_dialog", lambda _i, heard=None: heard.append(said))
    bot.dialogs.check(np.zeros((819, 1456, 3), np.uint8))
    assert [c.role for c in bot.contacts.found] == ["ADM"]


# ---------------------------------------------------------------- mensagem privada
def with_message(fx, at=(700, 300), shut=False):
    """A tela do jogo com a janela “MSG - Hakueternal” por cima, no tamanho do HUD dela."""
    from pathlib import Path
    img = fx("chat_na_all").copy()
    w = cv2.imread(str(Path(__file__).parent / "fixtures" / "mensagem_privada.png"))
    k = hud_scale(img) / 1.844
    w = cv2.resize(w, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    if shut:
        w = w[:int(w.shape[0] * 0.18)]
    img[at[1]:at[1] + w.shape[0], at[0]:at[0] + w.shape[1]] = w
    return img


@pytest.mark.ocr
def test_rn171_private_messages_are_identified_with_the_others(bot, fx):
    for _ in range(2):                                                  # a janela continua aberta: não repete
        bot.contacts.private(private.read(with_message(fx)))
    found = [(c.where, c.who, c.name, c.channel, c.clock) for c in bot.contacts.found]
    assert found == [("privada", "jogador", "Hakueternal", "PM", t) for t in ("221728", "221739", "221818", "221831")]
    assert "dramatic" in bot.contacts.found[1].text and "spot" in bot.contacts.found[2].text      # em duas linhas
    assert not bot.contacts.open_private() and not bot.win.inputs


@pytest.mark.ocr
def test_rn185_the_field_of_the_private_window_is_found(fx):
    img = with_message(fx)
    (w,), k = private.read(img), hud_scale(img) / 1.844
    assert abs(w.field[0] - (700 + 86 * k)) < 12 and abs(w.field[1] - (300 + 272 * k)) < 6
    empty = private.entry(img, w.field)
    typed = np.full_like(empty, np.median(empty, axis=(0, 1)).astype(np.uint8))        # sem o “Click here to chat.”
    assert differs(empty, typed) and not differs(empty, empty)


@pytest.mark.ocr
def test_rn171_folded_private_message_is_opened_to_be_read(bot, fx):
    img = with_message(fx, (200, 100), shut=True)
    for clicks in (1, 2, 2):                                            # não insiste
        bot.contacts.private(private.read(img))
        bot.contacts.open_private()
        assert sum(i[0] == "click" for i in bot.win.inputs) == clicks
    _, x, y = bot.win.inputs[0]
    assert abs(x - (200 + 411 * 0.758)) < 5 and abs(y - (100 + 33 * 0.758)) < 5      # a seta, e não o ✕


def test_rn171_private_messages_never_hold_the_reading_of_the_chat(bot, monkeypatch):
    """O anúncio de raro vem do chat: a leitura dele termina sem esperar a das mensagens."""
    import threading
    go, got = threading.Event(), []
    monkeypatch.setattr("hpro.play.rares.private.read", lambda _i: go.wait(5) and ["janela"])
    monkeypatch.setattr(bot.contacts, "private", got.extend)
    monkeypatch.setattr(bot, "grab", lambda: np.zeros((819, 1456, 3), np.uint8))
    r = bot.rares
    r.read_chat()
    r.finish_reading(2)
    r.check()
    assert r.job is None and r._private is not None and not got
    go.set()
    r._private.result(5)
    r.check()
    assert got == ["janela"] and r._private is None
    bot.battle.active = True                                            # na batalha, só o chat
    r.read_chat()
    r.finish_reading(2)
    r.check()
    assert r._private is None


def test_rn171_without_a_private_message_nothing_is_read(fx):
    for name in ("chat_na_all", "convite_batalha", "mochila_no_mapa", "loja_aberta", "ficha_hud_grande"):
        assert private.read(fx(name), ocr=lambda *_a: 1 / 0) == []


# ---------------------------------------------------------------- abas
def test_rn172_sees_the_tabs_without_reading_them(fx, monkeypatch):
    monkeypatch.setattr("hpro.vision.ocr.read_block", lambda *_a: 1 / 0)
    t = chat_tabs.look(fx("overworld_1"))
    assert t.open and t.local and not t.more
    t = chat_tabs.look(fx("convite_batalha"))
    assert t.open and not t.local                                       # em outra aba
    t = chat_tabs.look(fx("caverna_tela"))
    assert not t.open                                                   # recolhido
    assert chat_tabs.look(fx("evolucao_aviso")) is None                 # sem chat à vista


def test_rn172_opens_the_chat_and_goes_back_to_all(bot, fx, monkeypatch):
    now, reads = [1000.0], []
    monkeypatch.setattr(mod.time, "time", lambda: now[0])
    real = chat_tabs.read
    monkeypatch.setattr(chat_tabs, "read", lambda *a: reads.append(1) or real(*a))

    def look(name):
        now[0] += 6
        n = len(bot.win.inputs)
        bot.contacts.keep_chat_open(fx(name))
        return [i for i in bot.win.inputs[n:] if i[0] == "click"]
    (_, x, y), = look("caverna_tela")
    assert x > 1890 and 1035 < y < 1070                                 # a setinha do canto
    (_, x, y), = look("convite_batalha")
    assert abs(x - 1800) < 12 and abs(y - 815) < 8                      # a aba All
    assert not look("chat_na_all") and not look("chat_na_all") and not look("chat_na_all")
    assert bot.contacts.on_base(fx("chat_na_all")) and not bot.contacts.on_base(fx("convite_batalha"))
    assert len(reads) == 3                                              # só quando as abas mudaram
    clicks = [bool(look("convite_batalha")) for _ in range(6)]
    assert clicks == [True, True, True, False, False, False]            # não adianta insistir


# ---------------------------------------------------------------- custo
@pytest.mark.ocr
def test_rn129_only_the_new_lines_of_the_chat_are_read(fx, monkeypatch):
    img = fx("overworld_route22_edge")
    s = hud_scale(img)
    x1, y1, x2, y2 = chat_box(img.shape, s)
    old, up = img.copy(), round(2 * 12.9 * s)
    old[y1 + up:y2, x1:x2] = img[y1:y2 - up, x1:x2]                     # como estava duas linhas antes
    old[y1:y2, x1:x2] = cv2.add(old[y1:y2, x1:x2], np.full_like(old[y1:y2, x1:x2], 18))     # o cenário mudou
    from hpro.vision.ocr import read_block
    sizes = []

    def ocr(part, scale):
        sizes.append(part.shape[0])
        return read_block(part, scale)
    r = ChatReader(ocr=ocr)
    r.read(old)
    before = len(r.lines)
    r.read(img)
    assert sizes[0] == chat_crop(img).shape[0] and sizes[1] < 0.45 * sizes[0]
    whole = ChatReader().read(img)

    same = SequenceMatcher(None, r.lines[-1].replace(" ", ""), whole[-1].replace(" ", "")).ratio()
    assert len(r.lines) >= before and same > 0.9


def test_rn129_nothing_below_what_was_already_read(fx, monkeypatch):
    """29/12: o fundo mudou e não havia linha nova: sobrava um pedaço vazio, e a leitura falhava."""
    img = fx("overworld_route22_edge")
    r = ChatReader()
    before = r.read(img)
    monkeypatch.setattr("hpro.chat.same_picture", lambda _a, _b: False)
    monkeypatch.setattr("hpro.chat._new_part", lambda _o, new, _s: new.shape[0])
    assert r.read(img.copy()) == before


def test_rn171_a_window_that_does_not_open_does_not_hide_the_others(bot):
    shut = [private.Private("Ana", [], False, (10, 11)), private.Private("Bia", [], False, (20, 21))]
    for _ in range(6):                                                  # nenhuma abre: 2 cliques em cada, e para
        bot.contacts.private(shut)
        bot.contacts.open_private()
    assert [i for i in bot.win.inputs if i[0] == "click"] == [("click", 10, 11)] * 2 + [("click", 20, 21)] * 2
