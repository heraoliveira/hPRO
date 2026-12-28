"""Quanto um golpe vai tirar, antes de usar: é o que evita derrubar quem é para capturar (RN-020).

A conta é a dos jogos (nível, atributos de base, tipo e STAB). O que não aparece na tela (IV, EV, natureza) entra pelo
pior caso: `most` supõe a dela forte e o selvagem fraco; `least`, o contrário."""
from __future__ import annotations

from dataclasses import dataclass

from ..gamedata import GameData, Move

# Quanto vale um golpe que atrapalha (recuo, desmaio, turno de carga). 0 = só funciona numa condição que a caça não
# cumpre: “Last Resort” falha enquanto os outros golpes não tiverem sido usados.
PENALTY = {"self-destruct": 0.1, "explosion": 0.1, "hyper-beam": 0.5, "giga-impact": 0.5,
           "solar-beam": 0.6, "sky-attack": 0.5, "focus-punch": 0.4, "dream-eater": 0.3,
           "double-edge": 0.8, "take-down": 0.85, "submission": 0.8, "struggle": 0.0,
           "last-resort": 0.0, "belch": 0.0, "snore": 0.0, "shell-trap": 0.0, "synchronoise": 0.1,
           "fake-out": 0.3, "first-impression": 0.3, "steel-beam": 0.4}
HITS = {**dict.fromkeys(("fury-attack", "double-slap", "comet-punch", "pin-missile", "bullet-seed", "rock-blast",
                         "icicle-spear", "fury-swipes", "spike-cannon", "barrage", "arm-thrust", "bone-rush",
                         "tail-slap", "water-shuriken"), (2, 5)),
        **dict.fromkeys(("double-kick", "bonemerang", "double-hit", "dual-chop", "gear-grind", "twineedle"), (2, 2)),
        "triple-kick": (1, 6)}
FATAL = {"guillotine", "horn-drill", "fissure", "sheer-cold", "explosion", "self-destruct", "final-gambit"}
CRITICAL = 1.5
# golpes que usam outro atributo que não o da sua categoria: (de quem bate, de quem apanha); foe = o Atk. do adversário
ODD = {**dict.fromkeys(("psyshock", "psystrike", "secret-sword"), ("spa", "def")),
       "body-press": ("def", "def"), "foul-play": ("foe", "def")}


def attack_guard(move: Move) -> tuple[str, str]:
    """Que atributo o golpe usa e que defesa enfrenta."""
    return ODD.get(move.name) or (("atk", "def") if move.category == "physical" else ("spa", "spd"))


@dataclass(frozen=True)
class Damage:
    """Parte do HP cheio do adversário que o golpe tira."""
    least: float
    most: float


def _stat(base: int, level: int, iv: int, ev: int, nature: float) -> int:
    return int(((2 * base + iv + ev // 4) * level // 100 + 5) * nature)


def fitness(data: GameData, move: Move, own: str | None, attack: tuple[int, int] | None, enemy: str | None) -> float:
    """Quanto o golpe combina com quem bate e com quem apanha: 1 = tanto faz físico ou especial; mais = usa o atributo
    forte dele, ou pega a defesa fraca do outro. `attack`: (Atk., Sp. Atk.) da ficha; sem ela, a média da espécie."""
    def ratio(hit: str, guard: str) -> float:
        a, b = data.pokemon.get(own or "", {}), data.pokemon.get(enemy or "", {})
        if hit == "foe":                                 # usa o Atk. de quem apanha
            mine = 2 * b.get("atk", 50) + 31
        else:
            mine = attack[hit == "spa"] if attack and hit != "def" else 2 * a.get(hit, 50) + 31
        return mine / (2 * b.get(guard, 50) + 31)
    middle = (ratio("atk", "def") * ratio("spa", "spd")) ** 0.5
    return ratio(*attack_guard(move)) / middle


def damage(data: GameData, move: Move, own: str | None, own_level: int | None, enemy: str | None,
           enemy_level: int | None) -> Damage | None:
    """None = falta saber alguma coisa (espécie ou nível): não dá para garantir nada."""
    a, b = data.pokemon.get(own or ""), data.pokemon.get(enemy or "")
    if not a or not b or not own_level or not enemy_level or "atk" not in a or "atk" not in b:
        return None
    if move.name in FATAL:
        return Damage(1.0, 99.0)
    eff = data.effectiveness(move.type, b["types"])
    if not move.is_damaging or eff == 0:
        return Damage(0.0, 0.0)

    def full_hp(iv: int) -> int:
        return (2 * b["hp"] + iv) * enemy_level // 100 + enemy_level + 10
    fixed = {"seismic-toss": own_level, "night-shade": own_level, "sonic-boom": 20, "dragon-rage": 40}.get(move.name)
    if fixed is not None:
        return Damage(fixed / full_hp(31), fixed / full_hp(0))
    if move.name in ("super-fang", "natures-madness"):
        return Damage(0.25, 0.5)
    hit, guard = attack_guard(move)
    strong = b["atk"] if hit == "foe" else a[hit]
    varies = not data.moves[move.name]["power"]          # poder que depende da situação (Electro Ball, Gyro Ball...)
    few, many = HITS.get(move.name, (1, 1))

    def one(power: int, iv: int, ev: int, enemy_iv: int, nature: float, luck: float) -> float:
        base = (2 * own_level // 5 + 2) * power * _stat(strong, own_level, iv, ev, nature) \
            / _stat(b[guard], enemy_level, enemy_iv, 0, 2 - nature) / 50 + 2
        return base * (1.5 if move.type in a["types"] else 1.0) * eff * luck / full_hp(enemy_iv)
    return Damage(few * one(20 if varies else move.power, 8, 0, 31, 0.9, 0.85),
                  many * one(150 if varies else move.power, 31, 252, 0, 1.1, 1.0))
