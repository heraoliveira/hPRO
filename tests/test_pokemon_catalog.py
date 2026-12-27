from hpro.gamedata import get_data
from hpro.pokemon_catalog import (
    normalize_selected_pokemon,
    pokemon_catalog,
)
from hpro.ui.fields import pokemon_summary
from hpro.ui.select_dialog import default_match


def test_rn030_catalog_lists_only_species_that_exist_in_pro():
    catalog = dict(pokemon_catalog())
    assert len(catalog) == 809                      # gerações 1–7, sem limite artificial menor
    assert catalog["pikachu"] == "Pikachu" and "melmetal" in catalog
    assert "grookey" not in catalog and "sprigatito" not in catalog   # gerações 8/9 não existem no jogo
    assert len(get_data().pokemon) > 1000           # o OCR continua reconhecendo a base inteira


def test_pokemon_search_is_case_and_punctuation_insensitive():
    assert default_match("PIKA", "pikachu", "Pikachu") and default_match("mr mime", "mr-mime", "Mr. Mime")
    assert default_match("farfetchd", "farfetch-d", "Farfetch'd") and not default_match("zub", "pikachu", "Pikachu")


def test_selected_names_are_canonicalized_and_deduplicated():
    assert normalize_selected_pokemon(["Pikachu", "pikachu", "Mr. Mime"]) == [
        "pikachu", "mr-mime"
    ]


def test_rn031_unknown_legacy_values_are_preserved():
    assert normalize_selected_pokemon(["Legacy Form X"]) == ["Legacy Form X"]


def test_rn032_selection_summary_does_not_truncate_large_lists():
    values = list(get_data().pokemon)
    assert f"{len(values)}" in pokemon_summary(values) or f"+{len(values) - 3}" in pokemon_summary(values)
