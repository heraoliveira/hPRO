"""RN-026/027: pokébolas do jogo, escolha da bola e leitura da mochila."""
from pathlib import Path

import pytest

from hpro.config import Config
from hpro.items import BALLS, BagItem, BallContext, ball_key, ball_multiplier, ball_name, choose_ball

FIX = Path(__file__).parent / "fixtures"


def bag(*names):
    return [BagItem(n, 5, (10, 10 + i)) for i, n in enumerate(names)]


def test_rn026_only_pro_balls_with_game_names():
    assert len(BALLS) == 19 and BALLS["pokeball"] == "Pokéball"
    for gone in ("Dusk Ball", "Timer Ball", "Heal Ball", "Safari Ball", "Sport Ball", "Heavy Ball"):
        assert ball_key(gone) is None or BALLS.get(ball_key(gone)) != gone   # não existem no jogo
    assert ball_key("Poke Ball") == ball_key("Pokéball") == ball_key("pokeballx34") == "pokeball"
    assert ball_name("great ball") == "Great Ball" and ball_key("Super Potion") is None


def test_rn026_worst_first_saves_good_balls():
    b = bag("Ultra Ball", "Great Ball", "Pokéball", "Quick Ball", "Master Ball")
    assert choose_ball(b, [], "worst", BallContext()).name == "Pokéball"
    assert choose_ball(b, ["Ultra Ball", "Great Ball"], "worst", BallContext()).name == "Great Ball"


def test_rn026_best_first_uses_encounter_bonus():
    b = bag("Pokéball", "Great Ball", "Ultra Ball", "Quick Ball", "Net Ball", "Repeat Ball", "Master Ball")
    assert choose_ball(b, [], "best", BallContext(turn=0)).name == "Quick Ball"           # 5× no 1º turno
    assert choose_ball(b, [], "best", BallContext(turn=3, enemy_types=("water",))).name == "Net Ball"
    assert choose_ball(b, [], "best", BallContext(turn=3, caught=True)).name == "Repeat Ball"
    assert choose_ball(b, [], "best", BallContext(turn=3)).name == "Ultra Ball"            # sem bônus: a de 2×
    # Master Ball só quando marcada
    assert choose_ball(b, ["Master Ball", "Ultra Ball"], "best", BallContext(turn=3)).name == "Master Ball"


def test_rn026_none_allowed_returns_none():
    assert choose_ball(bag("Potion", "Master Ball"), [], "worst", BallContext()) is None
    assert choose_ball(bag("Pokéball"), ["Ultra Ball"], "best", BallContext()) is None
    # só nomes desconhecidos marcados: continua restrito (não vira "qualquer bola")
    assert choose_ball(bag("Pokéball", "Ultra Ball"), ["Bola Antiga"], "worst", BallContext()) is None


@pytest.mark.parametrize("key,bc,mult", [
    ("nestball", BallContext(enemy_level=5), 3.6), ("nestball", BallContext(enemy_level=35), 1.0),
    ("levelball", BallContext(enemy_level=5, own_level=11), 4.0), ("levelball", BallContext(enemy_level=5,
                                                                                            own_level=4), 1.0),
    ("lureball", BallContext(enemy_types=("water",)), 4.0), ("moonball", BallContext(enemy="clefairy"), 4.0),
    ("moonball", BallContext(enemy="nidoran-f"), 1.0), ("moonball", BallContext(enemy="nidorino"), 4.0),
    ("beastball", BallContext(enemy="rattata"), 0.1), ("masterball", BallContext(), 255.0),
])
def test_rn026_pro_multipliers(key, bc, mult):
    assert ball_multiplier(key, bc) == pytest.approx(mult)


def test_rn026_ball_names_are_the_ones_in_the_bag(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("catch:\n  balls: [great ball, Great Ball]\n  ball_order: qualquer\n", "utf-8")
    c = Config.load(p)
    assert c.catch.balls == ["Great Ball"] and c.catch.ball_order == "worst"


def test_rn027_bag_reads_first_row_pokeball():
    """A 1ª linha da lista (Pokéball x34) era cortada pelo recorte e a bola 'não existia'."""
    cv2 = pytest.importorskip("cv2")
    from hpro.vision.bag import read_bag
    from hpro.vision.battle import BattleReader
    img = cv2.imread(str(FIX / "battle_bag_pokeball.png"))
    items = read_bag(img, BattleReader().read(img).anchor)
    names = [b.name for b in items]
    assert names[0] == "Pokéball" and items[0].qty == 34
    assert "potion" in names and "super potion" in names
    pick = choose_ball(items, [], "worst", BallContext())
    assert pick is not None and pick.name == "Pokéball"
