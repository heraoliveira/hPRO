import pytest

from hpro.ai.schemas import InvalidResult, parse_battle

GOOD_BATTLE = {"species": "Rattata", "shiny": "false", "encounter": "wild", "confidence": 0.9,
               "evidence": "título Wild Rattata", "disagreements": []}


def test_confidence_percent_is_normalized():
    assert parse_battle({**GOOD_BATTLE, "confidence": 85}).confidence == 0.85


def test_battle_ok_and_unknown_species():
    b = parse_battle(GOOD_BATTLE)
    assert b.species == "Rattata" and b.shiny == "false" and b.encounter == "wild"
    assert parse_battle({**GOOD_BATTLE, "species": "unknown"}).species == ""


@pytest.mark.parametrize("patch", [
    {"shiny": "maybe"}, {"shiny": True}, {"encounter": "gym"}, {"confidence": 150}, {"confidence": "alta"},
    {"confidence": True}, {"species": 3}, {"disagreements": "nada"}, {"disagreements": [1]},
])
def test_rn071_battle_invalid(patch):
    with pytest.raises(InvalidResult):
        parse_battle({**GOOD_BATTLE, **patch})


@pytest.mark.parametrize("drop", ["shiny", "encounter", "confidence", "species"])
def test_battle_incomplete(drop):
    d = dict(GOOD_BATTLE)
    del d[drop]
    with pytest.raises(InvalidResult):
        parse_battle(d)


def test_not_object():
    for bad in ([], "x", None, 3):
        with pytest.raises(InvalidResult):
            parse_battle(bad)
