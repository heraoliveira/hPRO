"""Captura calculada (RN-020), equipe conhecida (RN-134), golpes por conjunto (RN-012) e tamanho do HUD (RN-133)."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from hpro.brain import BattleContext, RuleBrain
from hpro.brain.moves import choose_forget, worth_forgetting
from hpro.config import Config
from hpro.play.team import Team, _same
from hpro.vision import hud
from hpro.vision.battle import BattleReader
from hpro.vision.summary import Summary, read_summary

from .test_bot_flow import make_bot
from .test_brain import state

FIX = Path(__file__).parent / "fixtures"
SPARK = [("Thunder Wave", 18), ("Spark", 16)]


def pic(name):
    return cv2.imread(str(FIX / name))


# ---------------------------------------------------------------- captura
def catch(moves=SPARK, own=("pikachu", 20), enemy=("pidgey", 5), ctx=None, shiny=False, form="", encounter="wild",
          **kw):
    cfg = Config()
    cfg.catch.targets = [enemy[0]]
    st = state(enemy[0], moves, **kw)
    st.own, st.own_level, st.enemy_level, st.shiny = *own, enemy[1], shiny
    st.form, st.encounter = form, encounter
    return RuleBrain(cfg).decide(st, ctx or BattleContext())


def test_rn020_a_capture_never_uses_a_damaging_move():
    """28/12, Route 4: Butterfree 42 lida como 4, “tira ~12%”, e nove Ekans derrubados em vez de adormecidos."""
    moves = [("Air Slash", 20), ("Bug Buzz", 10), ("Sleep Powder", 12), ("Silver Wind", 5)]
    asleep = [("Air Slash", 20), ("Bug Buzz", 10), ("Sleep Powder", 0), ("Silver Wind", 5)]
    for level in (1, 4, 15, 42, None):
        for foe in (("ekans", 15), ("snorlax", 60), ("ekans", None)):
            for hp in (1.0, 0.5, None):
                how = {"own": ("butterfree", level), "enemy": foe, "enemy_hp": hp}
                act = catch(moves, **how)
                assert act.kind == "attack" and act.index == 2, how         # primeiro o sono
                assert catch(moves, status="slp", **how).kind == "ball"
                assert catch(asleep, **how).kind == "ball"                  # sem PP no sono: bola, nunca ataque


def test_rn020_rare_is_never_hit_whatever_the_levels_say():
    """28/12, 15:25: Xatu 41 lido como 4, “tira ~13%”, e o Arbok de Natal foi derrubado com o primeiro golpe."""
    moves = [("Stored Power", 10), ("Psychic", 0), ("Peck", 35), ("Air Slash", 6)]
    for level in (4, 41, None):
        for how in ({"shiny": True}, {"form": "Christmas"}, {"form": "Christmas", "encounter": "unknown"}):
            c = BattleContext(team=[0.9, 0.9], helpers={1: ["sleep-powder"]})
            act = catch(moves, own=("xatu", level), enemy=("arbok", 14), ctx=c, **how)
            assert act.kind == "switch" and act.index == 1, (level, how)
            alone = catch(moves, own=("xatu", level), enemy=("arbok", 14), ctx=BattleContext(team=[0.9]), **how)
            assert alone.kind == "ball" and alone.item == "shiny", (level, how)
    act = catch([("False Swipe", 30), ("Air Slash", 6)], own=("xatu", 41), enemy=("arbok", 14), shiny=True)
    assert act.kind == "attack" and act.index == 0


def test_rn020_a_full_capture_of_a_rare_has_no_damaging_move():
    """Do começo ao fim, com quem entra para adormecer: só status e bola."""
    ctx = BattleContext(team=[0.9, 0.9], helpers={1: ["sleep-powder"]})
    ctx.active_slot = 1
    moves = [("Sleep Powder", 10), ("Bug Buzz", 10), ("Nuzzle", 10)]
    for status in ("", "", "slp", "slp", "", "par"):
        act = catch(moves, own=("butterfree", 4), enemy=("arbok", 14), ctx=ctx, form="Christmas", status=status)
        assert act.kind == "ball" or act.kind == "attack" and act.index == 0


def test_rn020_sleep_is_chosen_apart_for_rares_and_for_the_others():
    moves = [("Sleep Powder", 10), ("Air Slash", 10)]
    for normal in (True, False):
        for rares in (True, False):
            cfg = Config()
            cfg.catch.targets, cfg.catch.use_status, cfg.shiny.use_status = ["ekans"], normal, rares
            for shiny, form in ((False, ""), (True, ""), (False, "Christmas")):
                st = state("ekans", moves)
                st.shiny, st.form = shiny, form
                want = "attack" if (rares if shiny or form else normal) else "ball"
                for mine in (moves, [("Air Slash", 10)]):           # com quem está em campo, ou trocando
                    st.moves = state("ekans", mine).moves
                    act = RuleBrain(cfg).decide(st, BattleContext(team=[0.9, 0.9], helpers={1: ["sleep-powder"]}))
                    assert (act.kind == "ball") is (want == "ball"), (normal, rares, shiny, form, act)


def test_rn134_who_puts_to_sleep_enters_for_the_capture():
    team = {"team": [0.9, 0.8, 0.9, 0.9], "helpers": {1: ["hypnosis"], 3: ["stun-spore"]}}
    act = catch(ctx=BattleContext(**team))
    assert act.kind == "switch" and act.index == 1 and "sono" in act.reason
    assert catch(ctx=BattleContext(**{**team, "left": {1}})).kind == "attack"      # não dá: paralisa com o ativo
    assert catch(ctx=BattleContext(**{**team, "team": [0.9, 0.1, 0.9, 0.9]})).kind == "attack"      # fraco demais
    there = BattleContext(**team, active_slot=1)
    assert catch([("Bubble", 20), ("Hypnosis", 20)], own=("poliwag", 17), ctx=there).index == 1
    assert catch([("Bubble", 20), ("Hypnosis", 20)], own=("poliwag", 17), ctx=there, status="slp").kind == "ball"


def test_rn134_sleep_powder_does_nothing_to_grass():
    team = {"team": [0.9, 0.8, 0.9], "helpers": {1: ["hypnosis"], 2: ["sleep-powder"]}}
    assert catch(ctx=BattleContext(**team)).index == 2                              # acerta mais
    assert catch(enemy=("oddish", 5), ctx=BattleContext(**team)).index == 1


# ---------------------------------------------------------------- golpes
def test_rn012_one_status_and_three_attacks():
    cur = ["Thunder Shock", "Quick Attack", "Growl", "Tail Whip"]
    assert choose_forget("pikachu", cur, "Thunder Wave")[0] in ("growl", "tail-whip")
    full = ["Thunder Wave", "Quick Attack", "Spark", "Feint"]
    assert choose_forget("pikachu", full, "Double Team")[0] is None
    assert choose_forget("pikachu", full, "Thunderbolt")[0] not in (None, "thunder-wave")   # o status fica
    two = ["Hypnosis", "Bubble", "Mud Shot", "Pound"]
    assert choose_forget("poliwag", two, "Stun Spore")[0] is None                           # no máximo um
    assert choose_forget("poliwag", ["Stun Spore", *two[1:]], "Hypnosis")[0] == "stun-spore"        # fica o melhor
    assert choose_forget("ponyta", ["Growl", "Tackle", "Ember", "Flame Charge"], "Stomp")[0] == "growl"


def test_rn012_confirming_keeps_the_same_idea():
    assert worth_forgetting("pikachu", "Growl", "Spark") and worth_forgetting("poliwag", "Growl", "Hypnosis")
    assert not worth_forgetting("pikachu", "Thunder Wave", "Spark")
    assert not worth_forgetting("pikachu", "Spark", "Growl")


def test_rn170_between_two_alike_the_one_with_more_pp_stays():
    three = ["Psychic", "Ice Beam", "Thunder Wave"]
    forget, why = choose_forget("starmie", ["Hydro Pump", *three], "Surf")              # 88 contra 90, 5 PP contra 15
    assert forget == "hydro-pump" and "mais PP" in why
    assert choose_forget("starmie", ["Surf", *three], "Hydro Pump")[0] is None
    sea = ["Earthquake", "Bounce", "Thunder Wave"]
    assert choose_forget("gyarados", ["Aqua Tail", *sea], "Waterfall")[0] == "aqua-tail"
    assert choose_forget("gyarados", ["Waterfall", *sea], "Aqua Tail")[0] is None       # um pouco mais forte, menos PP
    assert choose_forget("starmie", ["Surf", *three], "Water Gun")[0] is None           # mais PP, mas bem mais fraco
    assert choose_forget("starmie", ["Water Gun", *three], "Surf")[0] == "water-gun"
    assert worth_forgetting("gyarados", "Aqua Tail", "Waterfall")                       # a confirmação pensa igual
    assert not worth_forgetting("gyarados", "Waterfall", "Aqua Tail")


# ---------------------------------------------------------------- tamanho do HUD
@pytest.mark.parametrize("name, times", [("hud_100.png", 1.0), ("hud_131.png", 1.315), ("hud_176.png", 1.757)])
def test_rn133_finds_the_hud_size_by_itself(name, times):
    hud._known.clear()
    img = pic(name)
    assert hud.zoom(img) == pytest.approx(times, rel=0.02)
    hp = hud.party_hp(img)
    assert all(h is not None and h > 0.6 for h in hp) and hp[0] == min(hp)


def test_rn133_scenery_is_not_taken_for_the_hud():
    hud._known.clear()
    wall = np.full((1080, 1920, 3), (40, 60, 110), np.uint8)
    cv2.line(wall, (0, 40), (400, 40), (30, 170, 210), 5)
    assert hud.hud_scale(wall) is None and hud.zoom(wall) == 1.0


def test_rn133_reads_a_battle_with_a_big_hud():
    hud._known.clear()
    st = BattleReader().read(pic("battle_pidgey_dormindo_hud_grande.jpg"))
    assert st.anchor.scale == pytest.approx(2.317, abs=0.02)
    assert (st.enemy, st.enemy_level, st.enemy_status, st.own_level) == ("pidgey", 7, "slp", 15)
    assert [(m.move.name, m.pp) for m in st.moves] == [("sleep-powder", 14), ("tackle", 35), ("stun-spore", 30),
                                                      ("gust", 34)]


# ---------------------------------------------------------------- equipe
@pytest.mark.parametrize("name, moves, close", [
    ("ficha_hud_pequeno.jpg", {"thunder-wave": 19, "feint": 0, "spark": 17, "electro-ball": 0}, (962, 213)),
    ("ficha_hud_grande.jpg", {"fire-fang": 15, "ice-fang": 13, "thunder-fang": 15, "bite": 25}, (788, 42))])
def test_rn134_reads_the_summary_window(name, moves, close):
    hud._known.clear()
    img = pic(name)
    hud.hud_scale(img)
    card = read_summary(img)
    assert card.moves == moves and np.hypot(*np.subtract(card.close, close)) < 5
    assert read_summary(img, card.at).moves == moves                               # e olhando só onde ela abriu
    assert read_summary(pic("hud_100.png")) is None


@pytest.fixture
def bot(tmp_path, monkeypatch):
    b, logs, _ = make_bot(tmp_path, enabled=False)
    b.logs, b.clicked, b.dragged = logs, [], []
    b.cfg.battle.use_hp_items = b.cfg.battle.use_pp_items = False
    monkeypatch.setattr("hpro.play.team.time.sleep", lambda _s: None)
    monkeypatch.setattr(b.win, "click", lambda x, y, *_a: b.clicked.append((x, y)), raising=False)
    monkeypatch.setattr(b.win, "drag", lambda a, z: b.dragged.append((a, z)), raising=False)
    hud._known.clear()
    yield b
    b.vision.stop()


CARDS = [{"thunder-wave": 18, "spark": 0}, {"bubble": 28, "hypnosis": 20}, {"tackle": 35}, {"bite": 5}, {"peck": 0},
         {"ember": 25}]


def study(bot, monkeypatch):
    img, turn = pic("hud_176.png"), iter(CARDS)
    monkeypatch.setattr(bot.team, "_card", lambda opened: Summary(next(turn), (5, 5), (0, 0)) if opened else None)
    monkeypatch.setattr(bot, "grab", lambda: img)
    assert bot.team.due(img)
    bot.team.study(img)
    return img


def test_rn134_learns_the_team_once_and_again_when_it_changes(bot, monkeypatch):
    img = study(bot, monkeypatch)
    assert bot.team.helpers() == {0: ["thunder-wave"], 1: ["hypnosis"]} and bot.team.drained == {0, 4}
    assert len(bot.clicked) == 12 and any("2º, com Hypnosis" in t for t in bot.logs)
    assert not bot.team.due(img)
    other = img.copy()
    x1, y1, x2, y2 = hud.name_box(1, hud.hud_scale(img))
    a, b = hud.name_box(3, hud.hud_scale(img))[:2]
    other[y1:y2, x1:x2] = img[b:b + y2 - y1, a:a + x2 - x1]
    assert not bot.team.due(other) and bot.team.due(other)                         # uma olhada só pode ser engano
    bot.team.forget()
    assert bot.team.due(img)


def test_rn015_the_front_is_fixed_on_the_map(bot, monkeypatch):
    img = study(bot, monkeypatch)
    hps = hud.party_hp(img)
    best = bot.team.leader(hps)
    assert best not in (0, 1, 4) and hps[best] == max(h for i, h in enumerate(hps) if i not in (0, 1, 4))
    # o jogo troca os dois de lugar: a tela seguinte mostra o nome dele em cima
    s, after = hud.hud_scale(img), img.copy()
    (ax1, ay1, ax2, ay2), (bx1, by1, *_) = hud.name_box(0, s), hud.name_box(best, s)
    after[ay1:ay2, ax1:ax2] = img[by1:by1 + ay2 - ay1, bx1:bx1 + ax2 - ax1]
    monkeypatch.setattr(bot, "grab", lambda: after)
    assert bot.team.arrange(img) and len(bot.dragged) == 1
    assert bot.dragged[0][0][1] > bot.dragged[0][1][1]
    assert bot.team.moves[0] == CARDS[best] and bot.team.drained == {best, 4}
    assert not bot.team.arrange(after)                                             # quem está na frente serve


def test_rn015_front_stays_when_the_drag_does_not_work(bot, monkeypatch):
    img = study(bot, monkeypatch)
    assert not bot.team.arrange(img) and not bot.team.arrange(img)
    assert len(bot.dragged) == 1 and bot.team.drained == {0, 4}                    # não fica insistindo


def test_rn015_sleeper_is_kept_for_captures(bot, monkeypatch):
    study(bot, monkeypatch)
    assert bot.team.leader([0.9, 1.0, 0.4, None, None, None]) == 2
    assert bot.team.leader([0.9, 1.0, 0.1, None, None, None]) == 1                 # só sobrou ele
    bot.cfg.battle.switch_weak = False
    assert bot.team.leader([0.9, 1.0, 0.4, None, None, None]) is None


def test_rn134_status_move_does_not_mean_the_pp_is_back(bot):
    bot.team.moves[0], bot.team.drained = {"thunder-wave": 3, "spark": 0}, {0, 3}
    bot.team.attacked(1)
    assert bot.team.drained == {0, 3}
    bot.team.attacked(0)
    assert not bot.team.drained and bot.team.due(pic("hud_176.png"))


def test_rn133_message_box_is_seen_at_sunset():
    """A luz do pôr do sol passava pela caixa e o bot deixava de ler as mensagens."""
    img = pic("battle_mensagem_por_do_sol.jpg").astype(np.float32)
    for red in (1.0, 1.1):
        warm = np.clip(img * (1 / red, 1.0, red), 0, 255).astype(np.uint8)
        assert BattleReader().read(warm).message_visible, red


def test_rn015_names_are_recognized_in_another_row():
    """27/12: a troca de ordem dava certo, mas o nome caía meio ponto fora na outra linha e o bot achava que não."""
    names = []
    for name in ("equipe_antes.png", "equipe_depois.png"):
        hud._known.clear()
        names.append(Team._panel(None, pic(name)))
    where = [[i for i, b in enumerate(names[0]) if _same(a, b)] for a in names[1]]
    assert where == [[4], [1], [2], [3], [0], [5]]


@pytest.mark.parametrize("name, who, attack", [("ficha_hud_pequeno.jpg", "pikachu", (33, 29)),
                                              ("ficha_hud_grande.jpg", "snubbull", (32, 20))])
def test_rn134_reads_the_attack_stats_on_the_card(name, who, attack):
    from hpro.vision.summary import read_attack
    hud._known.clear()
    img = pic(name)
    hud.hud_scale(img)
    assert read_attack(img, read_summary(img)) == (who, attack)


def test_rn134_knows_which_of_two_equal_ones(bot):
    t = bot.team
    t.attack[1], t.attack[4] = ("pikachu", (30, 20)), ("pikachu", (20, 30))
    t.moves[1], t.moves[4] = {"spark": 3}, {"thunderbolt": 3, "feint": 1}
    assert t.attack_of("pikachu", ["thunderbolt"]) == (20, 30) and t.attack_of("pikachu", ["spark"]) == (30, 20)
    assert t.attack_of("natu", []) is None


# ---------------------------------------------------------------- status que não funciona
def told(tmp_path, *messages):
    """O que a batalha aprende com estas mensagens do jogo."""
    bot, logs, _ = make_bot(tmp_path, enabled=False)
    bot.battle.start()
    bot.battle.ctx.enemy = "primeape"
    for m in messages:
        bot.battle._on_message(m)
    bot.vision.stop()
    return bot.battle.ctx, logs


POWDER = "Butterfree attacks Primeape with Sleep Powder."
FLY = {"own": ("butterfree", 42), "enemy": ("primeape", 25)}


def test_rn186_an_ability_that_stops_sleep_ends_the_sleep_moves(tmp_path):
    """31/12, 12:30: três Sleep Powder num Primeape com Vital Spirit, sem jogar a bola."""
    ctx, logs = told(tmp_path, POWDER, "Primeape's Vital Spirit activated!", "It doesn't affect the Primeape...")
    assert {"sleep-powder", "hypnosis"} <= ctx.blocked and not ctx.blocked & {"thunder-wave", "stun-spore"}
    assert sum("não funciona" in m for m in logs) == 1
    assert catch([("Sleep Powder", 10)], ctx=ctx, **FLY).kind == "ball"
    both = catch([("Sleep Powder", 10), ("Stun Spore", 20)], ctx=ctx, **FLY)
    assert both.kind == "attack" and both.index == 1                        # a paralisia ainda ajuda
    ctx.team, ctx.helpers = [0.9, 0.9, 0.9], {1: ["hypnosis"], 2: ["thunder-wave"]}
    swap = catch([("Sleep Powder", 10)], ctx=ctx, **FLY)
    assert swap.kind == "switch" and swap.index == 2 and "paralisia" in swap.reason


def test_rn186_a_miss_is_only_bad_luck(tmp_path):
    ctx, _ = told(tmp_path, POWDER, "The attack missed.")
    assert not ctx.blocked and catch([("Sleep Powder", 10)], ctx=ctx, **FLY).kind == "attack"


@pytest.mark.parametrize("said, blocked", [
    ((POWDER, "It doesn'taffect the Primeape.."), {"sleep-powder"}),                         # sem dizer por quê
    ((POWDER, "Primeape'sVitalSpirit activated!"), None), ((POWDER, "Primeape's Vltal Spirit activated!"), None),
    ((POWDER, "Primeape's Cute Charm activated!"), set()),
    (("Butterfree attacks Primeape with Bug Buzz.", "It doesn't affect the Primeape..."), set()),
    ((POWDER, "The opposing Primeape attacks Butterfree with Pursuit.", "It doesn't affect the Butterfree..."), set())])
def test_rn186_only_what_the_game_says_about_my_status_move(tmp_path, said, blocked):
    ctx, _ = told(tmp_path, *said)
    assert ctx.blocked == blocked if blocked is not None else "hypnosis" in ctx.blocked


def test_rn186_the_next_battle_starts_clean(tmp_path):
    """Nem todo Primeape tem Vital Spirit."""
    bot, _, _ = make_bot(tmp_path, enabled=False)
    bot.battle.start()
    bot.battle.ctx.blocked = {"sleep-powder"}
    bot.battle.start()
    bot.vision.stop()
    assert not bot.battle.ctx.blocked
