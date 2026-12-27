"""Triagem de batalha: consolidação OCR + IA, shiny, espécie registrada e capturas reais sem shiny."""
import pytest

from hpro.ai.battle import battle_images, merge
from hpro.ai.schemas import BattleVision
from hpro.gamedata import get_data
from hpro.vision.battle import AnchorFinder, BattleState, crop, gold_mark
from hpro.vision.layout import SHINY_MARK

D = get_data()


def st(enemy="rattata", shiny=False, encounter="wild", title="Hera VS. Wild Rattata"):
    return BattleState(True, enemy=enemy, shiny=shiny, encounter=encounter,
                       title=title)


def vis(species="Rattata", shiny="false", encounter="wild", conf=0.9, dis=()):
    return BattleVision(species, shiny, encounter, conf, "", list(dis))


def test_rn071_agreement():
    t = merge(st(), vis(), D.find_pokemon)
    assert t.species == "rattata" and t.species_source == "ocr+ia" and t.shiny is False


def test_rn071_ai_fills_unread_name_only_when_confident():
    t = merge(st(enemy=None, encounter="unknown", title=""), vis("Furret"), D.find_pokemon)
    assert t.species == "furret" and t.species_source == "ia" and t.encounter == "wild"
    t = merge(st(enemy=None, encounter="unknown", title=""), vis("Furret", conf=0.2), D.find_pokemon)
    assert t.species is None and t.encounter == "unknown"


def test_rn071_conflict_is_uncertain_and_logged():
    t = merge(st(), vis("Pidgey"), D.find_pokemon)
    assert t.species == "rattata" and t.species_source == "conflito"
    assert any("espécie" in d for d in t.divergences)


def test_rn024_shiny_rules():
    assert merge(st(shiny=True), vis(shiny="true"), D.find_pokemon).shiny is True
    t = merge(st(shiny=True), vis(shiny="false"), D.find_pokemon)
    assert t.shiny is True and t.divergences                   # "não" da IA não apaga o selo dourado
    t = merge(st(shiny=False), vis(shiny="true"), D.find_pokemon)
    assert t.shiny is True and t.shiny_source == "IA"
    t = merge(st(shiny=False), vis(shiny="true", conf=0.3), D.find_pokemon)
    assert t.shiny is None                                       # incerto, não "falso"
    assert merge(st(shiny=False), vis(shiny="unknown"), D.find_pokemon).shiny is False
    assert merge(st(shiny=False), None, D.find_pokemon).shiny is False   # sem IA: só a cor


def test_encounter_divergence():
    t = merge(st(), vis(encounter="trainer"), D.find_pokemon)
    assert t.encounter == "wild" and any("encontro" in d for d in t.divergences)
    t = merge(st(enemy=None, encounter="other", title="Hera VS. Youngster Joey"), vis(encounter="wild"),
              D.find_pokemon)
    assert t.encounter == "other"                               # o título vence; divergência registrada


def test_rn025_ambiguous_title_is_not_wild():
    from hpro.vision.battle import parse_title
    raw, wild = parse_title("")
    assert raw == "" and not wild


REAL = ["battle_rattata_moves", "battle_ponyta_idle", "battle_furret_idle", "battle_furret_moves",
        "battle_rattata_msg", "battle_rattata_lv3_idle", "battle_furret_go", "battle_rattata_moves_pp29"]


@pytest.mark.parametrize("name", REAL)
def test_real_non_shiny_have_no_gold_mark(fx, name):
    """Capturas reais (todas sem shiny): o detetor de cor não pode dar falso positivo."""
    img = fx(name)
    a = AnchorFinder().find(img)
    assert a is not None
    assert not gold_mark(crop(img, a.rect(SHINY_MARK)))


def test_battle_crops_from_real_capture(fx):
    img = fx("battle_furret_idle")
    s = BattleState(True, anchor=AnchorFinder().find(img))
    window, label = battle_images(img, s)
    assert window.shape[0] > 300 and window.shape[1] > 500
    assert label.shape[1] > 3 * 100                              # ampliado 3x para o selo/nome


@pytest.mark.ocr
def test_reader_encounter_on_real_capture(fx):
    from hpro.vision.battle import BattleReader
    s = BattleReader().read(fx("battle_ponyta_idle"), want_moves=False)
    assert s.encounter == "wild"
