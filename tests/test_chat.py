import numpy as np

from hpro.chat import ChatReader, rare_encounter

ME = "Heraoliveira"


def fake_ocr(lines):
    def ocr(img, scale):
        return [(t, (10, 10 + 20 * i)) for i, t in enumerate(lines)]
    return ocr


def test_chat_is_read_from_time_to_time():
    r = ChatReader(12, ME, ocr=fake_ocr(["(All) a: oi"]))
    assert r.due(0) and r.check(np.zeros((819, 1456, 3), np.uint8), now=1000) == ""
    assert not r.due(1005) and r.due(1013)


def test_wrapped_chat_line_is_joined():
    lines = ["[12:34:40] (All) Steyo: what are the types that counter grass? i", "only know fire and ice"]
    w = ChatReader(12, ME, ocr=fake_ocr(lines))
    assert w.read(np.zeros((819, 1456, 3), np.uint8)) == [" ".join(lines)]


def test_rn024_chat_announces_her_rare_encounter():
    lines = ["[21:03] (All) x: Heraoliveira encountered a Shiny Zubat", "[21:04] Outra encountered a Christmas Pidgey.",
             "[21:05] Heraoliveira encountered a Christmas Dunsparce."]
    assert rare_encounter(lines, ME) == "Christmas Dunsparce"
    assert rare_encounter(lines[:2], ME) == ""                 # conversa e encontro de outra pessoa não contam
    old, new = [lines[1]], [lines[2]]
    w = ChatReader(12, ME, ocr=fake_ocr(new))
    img = np.zeros((819, 1456, 3), np.uint8)
    w.check(img, now=1)
    assert w.rare and w.rare_maybe_old                         # 1ª leitura da sessão: pode ser antigo
    w = ChatReader(12, ME, ocr=fake_ocr(old))
    w.check(img, now=1)
    w._ocr = fake_ocr(new)
    w.check(img + 90, now=2)
    assert w.rare == "Christmas Dunsparce" and not w.rare_maybe_old
    w.check(img, now=3)
    assert w.rare == ""                                        # a mesma linha não vale para a batalha seguinte
    w._ocr = fake_ocr([*new, new[0].replace("21:05", "21:19")])
    w.check(img + 200, now=4)
    assert w.rare == "Christmas Dunsparce"                     # outro encontro igual, mais tarde
