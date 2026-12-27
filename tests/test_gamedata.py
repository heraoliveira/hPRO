from hpro.gamedata import get_data, slug


def test_slug():
    assert slug("Thunder Shock") == "thunder-shock"
    assert slug("Farfetch'd") == "farfetchd"


def test_fuzzy_move_and_pokemon():
    d = get_data()
    assert d.find_move("ThunderWave").name == "thunder-wave"
    assert d.find_move("Thunder Shock").power == 40
    assert d.find_move("Tailwhip").name == "tail-whip"
    assert d.find_pokemon("Rattata") == "rattata"
    assert d.find_pokemon("Ratata") == "rattata"
    assert d.find_pokemon("xyzxyz") is None


def test_effectiveness():
    d = get_data()
    assert d.effectiveness("electric", ["water", "flying"]) == 4.0
    assert d.effectiveness("electric", ["ground"]) == 0.0
    assert d.types_of("ponyta") == ["fire"]
