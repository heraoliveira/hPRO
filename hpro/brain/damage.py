"""O que muda o valor de um golpe além do poder: desvantagens, quantas vezes acerta e que atributos usa (RN-010)."""
from __future__ import annotations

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
# golpes que usam outro atributo que não o da sua categoria: (de quem bate, de quem apanha); foe = o Atk. do adversário
ODD = {**dict.fromkeys(("psyshock", "psystrike", "secret-sword"), ("spa", "def")),
       "body-press": ("def", "def"), "foul-play": ("foe", "def")}


def attack_guard(move: Move) -> tuple[str, str]:
    """Que atributo o golpe usa e que defesa enfrenta."""
    return ODD.get(move.name) or (("atk", "def") if move.category == "physical" else ("spa", "spd"))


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
