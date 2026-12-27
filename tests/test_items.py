from hpro.items import BagItem, choose_hp_item, choose_pp_item, estimate_max_hp, match_item


def bag(*names):
    return [BagItem(match_item(n) or n.lower(), 3, (0, 0)) for n in names]


def test_max_hp():
    assert 25 < estimate_max_hp("pikachu", 9, 35) < 28


def test_rn014_hp_item_smallest_that_covers():
    b = bag("Potion", "Super Potion", "Hyper Potion")
    assert choose_hp_item(b, 0.4, 27).name == "potion"          # faltam ~16 HP
    assert choose_hp_item(b, 0.5, 120).name == "super potion"   # faltam ~60 HP
    assert choose_hp_item(b, 0.1, 300).name == "hyper potion"
    assert choose_hp_item(bag("Pokeball"), 0.2, 30) is None


def test_rn014_hp_item_berry_and_fallback():
    assert choose_hp_item(bag("Oran Berry", "Super Potion"), 0.5, 20).name == "oran berry"
    assert choose_hp_item(bag("Potion"), 0.05, 300).name == "potion"   # só tem ela


def test_rn011_pp_item():
    b = bag("Ether", "Elixir")
    assert choose_pp_item(b, 1).name == "ether"
    assert choose_pp_item(b, 2).name == "elixir"
    assert choose_pp_item(bag("Potion"), 1) is None


def test_match_item_ocr_noise():
    assert match_item("Super Potlon") == "super potion"
    assert match_item("Pokéball") is None
