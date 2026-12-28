from pathlib import Path

import pytest

from hpro.vision import layout as L
from hpro.vision.battle import AnchorFinder, BattleReader, crop, hp_ratio, parse_pp, party_slots, status_badge

BATTLES = ["battle_rattata_moves", "battle_ponyta_idle", "battle_furret_idle", "battle_furret_moves",
           "battle_rattata_msg", "battle_ponyta_choose_pokemon", "battle_rattata_lv3_idle"]


@pytest.mark.parametrize("name", ["overworld_1", "overworld_2", "overworld_3"])
def test_no_battle_in_overworld(fx, name):
    assert AnchorFinder().find(fx(name)) is None


@pytest.mark.parametrize("name", BATTLES)
def test_anchor_found(fx, name):
    a = AnchorFinder().find(fx(name))
    assert a is not None and abs(a.scale - 1.0) < 0.03


def test_anchor_other_scale(fx):
    import cv2
    big = cv2.resize(fx("battle_ponyta_idle"), (1920, 1080))
    a = AnchorFinder().find(big)
    assert a is not None and abs(a.scale - 1920 / 1456) < 0.04


def test_hp_and_status(fx):
    f = AnchorFinder()
    img = fx("battle_rattata_moves")
    a = f.find(img)
    assert hp_ratio(crop(img, a.rect(L.ENEMY_HP))) > 0.95
    img = fx("battle_ponyta_idle")
    assert 0.35 < hp_ratio(crop(img, a.rect(L.ENEMY_HP))) < 0.65
    assert status_badge(crop(fx("battle_rattata_moves_pp29"), a.rect(L.ENEMY_STATUS))) == "par"
    assert status_badge(crop(fx("battle_furret_idle"), a.rect(L.ENEMY_STATUS))) == ""


def test_party_slots(fx):
    img = fx("battle_ponyta_choose_pokemon")
    s = party_slots(img, AnchorFinder().find(img))
    assert [x["occupied"] for x in s] == [True, True, False, False, False, False]
    assert s[1]["bright"] and not s[0]["bright"]


def test_parse_pp():
    assert parse_pp("20/20", 20) == (20, 20)
    assert parse_pp("30 130", 30) == (30, 30)
    assert parse_pp("0/20", 20) == (0, 20)
    assert parse_pp("", 40) == (None, 40)


@pytest.mark.ocr
def test_full_read_moves(fx):
    st = BattleReader().read(fx("battle_rattata_moves"))
    assert st.in_battle and st.encounter == "wild" and st.enemy == "rattata"
    assert st.panel == "attack"
    names = [m.move.name for m in st.moves if m.move]
    # capturas em JPEG reduzido: aceitamos 1 golpe não reconhecido; o golpe de dano tem de estar lá
    assert "thunder-shock" in names and len(names) >= 2


@pytest.mark.ocr
@pytest.mark.parametrize("name,enemy,ready", [("battle_ponyta_idle", "ponyta", True),
                                              ("battle_furret_idle", "furret", True),
                                              ("battle_rattata_msg", "rattata", False)])
def test_full_read_states(fx, name, enemy, ready):
    st = BattleReader().read(fx(name), want_moves=False)
    assert st.enemy == enemy
    assert st.buttons_ready is ready


@pytest.mark.ocr
def test_learn_move_dialog(fx):
    from hpro.vision.dialogs import read_dialog
    dlg = read_dialog(fx("overworld_learn_move"))
    assert dlg is not None and dlg.skip is not None
    assert dlg.pokemon == "pikachu" and dlg.new_move == "double-team"
    assert set(dlg.forget) == {"thunder-wave", "growl", "thunder-shock", "tail-whip"}
    x, y = dlg.skip
    assert 950 < x < 1150 and 560 < y < 620  # botão vermelho (1920x1080)
    assert read_dialog(fx("overworld_1")) is None


@pytest.mark.ocr
def test_learn_move_confirm(fx):
    from hpro.vision.dialogs import read_dialog
    dlg = read_dialog(fx("overworld_learn_move_confirm"))
    assert dlg is not None and dlg.confirm and dlg.yes and dlg.no
    assert dlg.yes[0] > dlg.no[0]


@pytest.mark.parametrize("title,enemy,wild", [
    ("Heraoliveira VS. Wild Rattata", "Rattata", True),
    ("Heraoliveira  V.  ild Rattata", "Rattata", True),   # lido assim no jogo real
    ("Heraoliveira VS.WildFurret", "Furret", True),
    ("Heraoliveira VS. Youngster Bill", "Youngster Bill", False),
    ("HeraoliveiraVS.  wild Rattata", "Rattata", True),   # nome colado: quase metade das leituras de 27 e 28/12
    ("Heraoliveira V.wild Mankey", "Mankey", True),
    ("Heraoliveirawild Mankey", "Mankey", True),          # sem o “VS.”
    ("HeraoliveiraVSWild Christmas Natu", "Christmas Natu", True),
])
def test_parse_title(title, enemy, wild):
    from hpro.vision.battle import parse_title
    assert parse_title(title) == (enemy, wild)


def test_rn024_shiny_gold_mark(fx):
    import cv2

    from hpro.vision.battle import AnchorFinder, crop, gold_mark
    from hpro.vision.layout import SHINY_MARK
    img = fx("battle_ponyta_idle")
    a = AnchorFinder().find(img)
    assert not gold_mark(crop(img, a.rect(SHINY_MARK)))
    x, y = a.point((2, 66))
    cv2.putText(img, "S", (x - 2, y + 5), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (40, 200, 240), 2)
    assert gold_mark(crop(img, a.rect(SHINY_MARK)))


CAUGHT = ["battle_poliwag_caught.png", "battle_rattata_moves.jpg", "battle_rattata_lv3_idle.jpg",
          "battle_rattata_msg.jpg", "battle_transition.jpg"]
NOT_CAUGHT = ["battle_mankey_uncaught.png", "battle_furret_idle.jpg", "battle_furret_moves.jpg",
              "battle_ponyta_idle.jpg"]


@pytest.mark.parametrize("name", CAUGHT + NOT_CAUGHT)
def test_rn021_caught_mark_from_game(name):
    """RN-021: a pokébola sob o nível do adversário diz se a espécie já foi capturada.
    Mankey (sem bola, com uma seta vermelha desenhada perto) não pode virar falso positivo."""
    import cv2

    from hpro.vision.battle import caught_mark
    from hpro.vision.layout import CAUGHT_MARK
    img = cv2.imread(str(Path(__file__).parent / "fixtures" / name))
    a = AnchorFinder().find(img)
    assert caught_mark(crop(img, a.rect(CAUGHT_MARK))) is (name in CAUGHT)
