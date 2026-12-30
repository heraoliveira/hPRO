import pytest

from hpro.brain import BattleContext, RuleBrain
from hpro.config import Config
from hpro.gamedata import get_data
from hpro.vision.battle import BattleState, MoveSlot


def state(enemy, moves, enemy_hp=1.0, own="pikachu", own_hp=1.0, status="", wild=True):
    d = get_data()
    slots = [MoveSlot(i, n, d.find_move(n), pp, d.find_move(n).pp) for i, (n, pp) in enumerate(moves)]
    return BattleState(True, enemy=enemy, enemy_hp=enemy_hp, own=own, own_hp=own_hp, enemy_status=status,
                       encounter="wild" if wild else "other", panel="attack", moves=slots)


PIKA = [("Thunder Wave", 20), ("Growl", 40), ("Thunder Shock", 30), ("Quick Attack", 30)]


def test_rn010_picks_best_damage():
    a = RuleBrain(Config()).decide(state("rattata", PIKA), BattleContext())
    assert a.kind == "attack" and a.index == 2  # thunder shock com STAB


def test_rn010_avoids_immune():
    a = RuleBrain(Config()).decide(state("sandshrew", PIKA), BattleContext())
    assert a.kind == "attack" and a.index == 3  # quick attack (elétrico não afeta terra)


def test_rn011_skips_zero_pp():
    moves = [("Thunder Wave", 20), ("Growl", 40), ("Thunder Shock", 0), ("Quick Attack", 30)]
    a = RuleBrain(Config()).decide(state("rattata", moves), BattleContext())
    assert a.index == 3


def test_rn011_runs_when_no_damage_left():
    moves = [("Thunder Wave", 20), ("Growl", 40), ("Thunder Shock", 0), ("Tail Whip", 30)]
    b = RuleBrain(Config())
    a = b.decide(state("rattata", moves), BattleContext())
    assert a.kind == "restore_pp" and a.index == 2          # Ether no Thunder Shock
    assert b.decide(state("rattata", moves), BattleContext(no_pp_items=True)).kind == "run"


def test_rn020_catch_flow():
    cfg = Config()
    cfg.catch.targets = ["Ponyta"]
    b, ctx = RuleBrain(cfg), BattleContext()
    a = b.decide(state("ponyta", PIKA, enemy_hp=1.0), ctx)
    assert a.kind == "attack" and a.index == 0          # thunder wave primeiro
    a = b.decide(state("ponyta", PIKA, enemy_hp=1.0, status="par"), ctx)
    assert a.kind == "ball"                             # sem saber os níveis não ataca (test_captura.py)
    a = b.decide(state("ponyta", PIKA, enemy_hp=0.2, status="par"), ctx)
    assert a.kind == "ball" and a.item == ""           # qual bola: o bot escolhe pela mochila


def test_rn023_catch_uncaught_and_run_list():
    cfg = Config()
    cfg.catch.catch_uncaught = True
    cfg.catch.owned = ["Rattata"]
    cfg.battle.run_from = ["Pidgey"]
    b = RuleBrain(cfg)
    assert b.wants_catch("furret") and not b.wants_catch("rattata")
    assert b.decide(state("pidgey", PIKA), BattleContext()).kind == "run"


def test_rn014_rn013_potion_and_trainer_battle():
    cfg = Config()
    b = RuleBrain(cfg)
    a = b.decide(state("rattata", PIKA, own_hp=0.15), BattleContext())
    assert a.kind == "heal"
    # inimigo quase morto e tenho golpe forte: termina em vez de gastar poção
    a = b.decide(state("rattata", PIKA, own_hp=0.15, enemy_hp=0.1), BattleContext())
    assert a.kind == "attack"
    # limite por batalha e mochila vazia
    assert b.decide(state("rattata", PIKA, own_hp=0.15), BattleContext(hp_items_used=2)).kind != "heal"
    assert b.decide(state("rattata", PIKA, own_hp=0.15), BattleContext(no_hp_items=True)).kind != "heal"
    assert b.decide(state("rattata", PIKA, wild=False), BattleContext()).kind == "attack"


def test_rn020_catch_does_not_weaken_with_strong_move():
    cfg = Config()
    cfg.catch.targets = ["Hoothoot"]
    only_strong = [("Thunder Wave", 20), ("Growl", 40), ("Thunder Shock", 30), ("Tail Whip", 30)]
    a = RuleBrain(cfg).decide(state("hoothoot", only_strong, status="par"), BattleContext())
    assert a.kind == "ball"  # thunder shock é super efetivo: arrisca derrubar, então joga a bola


def test_rn012_learn_move_choice():
    from hpro.brain.moves import choose_forget
    cur = ["Thunder Wave", "Growl", "Thunder Shock", "Tail Whip"]
    assert choose_forget("pikachu", cur, "Double Team")[0] is None
    assert choose_forget("pikachu", cur, "Quick Attack")[0] in ("growl", "tail-whip")
    assert choose_forget("pikachu", ["Thunder Wave", "Quick Attack", "Thunder Shock", "Tail Whip"],
                         "Thunderbolt")[0] in ("thunder-shock", "tail-whip")


def test_rn024_shiny_is_always_caught():
    cfg = Config()
    cfg.battle.run_from = ["Rattata"]
    cfg.battle.run_from_all_others = True
    st = state("rattata", PIKA, enemy_hp=0.2, status="par")
    st.shiny = True
    a = RuleBrain(cfg).decide(st, BattleContext())
    assert a.kind == "ball" and a.item == "shiny"      # usa a lista/ordem do shiny


def test_rn021_game_mark_decides_uncaught():
    """RN-021: com 'capturar não-capturados', vale a marca do jogo; a lista 'Já tenho' só sem marca."""
    cfg = Config()
    cfg.catch.catch_uncaught = True
    cfg.catch.owned = ["mankey"]
    b = RuleBrain(cfg)
    assert b.wants_catch("mankey", caught=False)        # o jogo diz que não tem: tenta capturar
    assert not b.wants_catch("poliwag", caught=True)     # o jogo diz que já tem
    assert not b.wants_catch("mankey", caught=None)      # sem marca lida: vale a lista
    assert b.wants_catch("poliwag", caught=None)
    cfg.catch.targets = ["poliwag"]
    assert b.wants_catch("poliwag", caught=True)         # alvo da lista: sempre


def test_rn026_no_ball_in_bag_runs_or_pauses_for_shiny():
    cfg = Config()
    cfg.catch.targets = ["Rattata"]
    st = state("rattata", PIKA, enemy_hp=0.2, status="par")
    assert RuleBrain(cfg).decide(st, BattleContext(no_balls=True)).kind == "run"
    st.shiny = True
    assert RuleBrain(cfg).decide(st, BattleContext(no_balls=True)).kind == "pause"


# ---------------------------------------------------------------- Atk. ou Sp. Atk.
def test_rn012_the_same_move_is_good_for_one_and_bad_for_another():
    from hpro.brain.moves import choose_forget
    cur = ["Karate Chop", "Low Kick", "Rock Tomb", "Strength"]
    assert choose_forget("machop", cur, "Flamethrower")[0] is None             # Atk. 80, Sp. Atk. 35
    assert choose_forget("machop", cur, "Fire Punch")[0] is not None           # mais fraco no papel, mas usa o Atk.
    psychic = ["Psybeam", "Shadow Ball", "Thunder Punch", "Hypnosis"]
    assert choose_forget("abra", psychic, "Energy Ball")[0] == "thunder-punch"


def test_rn012_uses_the_real_stats_of_that_pokemon():
    """A mesma espécie, com outra natureza ou IV, pode preferir o contrário."""
    from hpro.brain.moves import Learner, choose_forget
    cur = ["Thunder Wave", "Feint", "Slam", "Spark"]
    assert choose_forget("raichu", cur, "Discharge", (60, 25))[0] is None
    forget, why = choose_forget("raichu", cur, "Discharge", (25, 60))
    assert forget in ("feint", "slam", "spark") and "Sp. Atk." in why and "60 contra 25" in why
    assert "Atk." in str(Learner.of("raichu", (60, 25))) and str(Learner.of(None)) == "Atk. e Sp. Atk. iguais"


def test_rn012_a_tiny_gain_is_not_worth_it():
    from hpro.brain.moves import choose_forget
    cur = ["Thunder Wave", "Tackle", "Pound", "Scratch"]
    assert choose_forget("rattata", cur, "Pound")[0] is None


def test_rn010_battle_prefers_the_stronger_stat():
    for attack, best in (((60, 20), 1), ((20, 60), 0)):
        st = state("pidgey", [("Ember", 9), ("Fire Fang", 9)], own="ponyta")
        st.own_attack = attack
        assert RuleBrain(Config()).decide(st, BattleContext()).index == best


def test_rn011_a_move_the_game_refuses_is_left_alone(tmp_path):
    """27/12: Last Resort, com 0/5 de PP lido como 1/5, travou uma batalha atrás da outra por 40 minutos."""
    from hpro.brain import Action

    from .test_bot_flow import make_bot
    moves = [("Fire Fang", 11), ("Thunder Fang", 15), ("Body Slam", 5)]
    st, brain = state("clefairy", moves, own="granbull"), RuleBrain(Config())
    bot, _, _ = make_bot(tmp_path, enabled=False)
    try:
        b = bot.battle
        b.start()
        assert brain.decide(st, b.ctx).index == 2
        b._refuse((0, 2))
        assert brain.decide(st, b.ctx).index == 2            # uma vez pode ser o clique
        b._refuse((0, 2))
        assert brain.decide(st, b.ctx).index != 2
        b.ctx.active_slot = 1                                # outro Pokémon: o golpe 3 dele não tem culpa
        assert brain.decide(st, b.ctx).index == 2
        b.start()
        b.ctx.move_now = (0, 0)
        for m in ("The opposing Clefairy attacks Granbull with Sing.", "But it failed!"):
            b._on_message(m)
        assert not b.ctx.refused                             # quem falhou foi o adversário
        for m in ("Granbull attacks Clefairy with Fire Fang.", "But it failed!"):
            b._on_message(m)
        assert b.ctx.refused == {(0, 0): 2} and isinstance(brain.decide(st, b.ctx), Action)
    finally:
        bot.vision.stop()


def test_rn011_last_resort_is_the_last_resort():
    b, c = RuleBrain(Config()), BattleContext()
    moves = [("Fire Fang", 11), ("Last Resort", 5)]
    assert b.decide(state("clefairy", moves, own="granbull"), c).index == 0
    assert b.decide(state("clefairy", moves[1:], own="granbull"), c).kind == "attack"      # não há outro


def test_rn012_last_resort_is_not_learned_and_is_the_first_to_go():
    from hpro.brain.moves import choose_forget
    known = ["fire-fang", "ice-fang", "thunder-fang"]
    assert choose_forget("granbull", [*known, "headbutt"], "last-resort", (93, 51))[0] is None
    assert choose_forget("granbull", [*known, "last-resort"], "headbutt", (93, 51))[0] == "last-resort"


@pytest.mark.parametrize("who, cur, new, out", [
    ("growlithe", ["leer", "flamethrower", "crunch", "close-combat"], "ember", "leer"),        # mesmo por um fraco
    ("raticate", ["crunch", "hyper-fang", "sucker-punch", "tail-whip"], "tackle", "tail-whip"),
    ("scyther", ["false-swipe", "leer", "slash", "x-scissor"], "wing-attack", "leer"),
    ("raticate", ["leer", "crunch", "hyper-fang", "sucker-punch"], "last-resort", None),       # quase nunca funciona
    ("raticate", ["quick-attack", "crunch", "hyper-fang", "sucker-punch"], "leer", None),
    ("raticate", ["quick-attack", "crunch", "hyper-fang", "sucker-punch"], "thunder-wave", "quick-attack"),
    ("raticate", ["leer", "quick-attack", "crunch", "hyper-fang"], "thunder-wave", "leer"),
    ("butterfree", ["sleep-powder", "psybeam", "bug-buzz", "gust"], "air-slash", "gust")])     # o que ajuda fica
def test_rn012_only_a_status_that_helps_to_catch_keeps_a_place(who, cur, new, out):
    from hpro.brain.moves import choose_forget
    assert choose_forget(who, cur, new)[0] == out
