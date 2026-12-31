"""Dados de Pokémon, golpes e tabela de tipos (gerados a partir do PokeAPI)."""
from __future__ import annotations

import difflib
import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"

# Golpes que deixam o alvo paralisado/dormindo sem causar dano (úteis para captura).
SLEEP_MOVES = {"spore", "sleep-powder", "hypnosis", "sing", "lovely-kiss", "grass-whistle",
               "dark-void", "yawn"}
PARALYZE_MOVES = {"thunder-wave", "stun-spore", "glare"}
# Habilidades que barram golpes de status, e quais: o jogo diz “Primeape's Vital Spirit activated!” quando uma age.
_POWDER = {"sleep-powder", "spore", "stun-spore"}
_ANY_STATUS = SLEEP_MOVES | PARALYZE_MOVES
STATUS_PROOF = {
    **dict.fromkeys(("vital-spirit", "insomnia", "sweet-veil"), SLEEP_MOVES),
    "limber": PARALYZE_MOVES,
    "overcoat": _POWDER,
    "sap-sipper": _POWDER | {"grass-whistle"},
    "soundproof": {"sing", "grass-whistle"},
    **dict.fromkeys(("lightning-rod", "volt-absorb", "motor-drive"), {"thunder-wave"}),
    **dict.fromkeys(("comatose", "purifying-salt", "shields-down", "leaf-guard", "flower-veil", "good-as-gold",
                     "magic-bounce"), _ANY_STATUS),
}
# Golpes de dano com poder variável (sem número no PokeAPI): estimamos 60.
VARIABLE_POWER_DEFAULT = 60
NO_POWER_ESTIMATE = {"counter", "mirror-coat", "bide", "metal-burst", "comeuppance"}
# Golpes que também servem para andar pelo mapa: cortar árvore, atravessar água, quebrar pedra, iluminar caverna...
FIELD_MOVES = {"cut", "surf", "headbutt", "rock-smash", "strength", "flash", "dig", "dive", "waterfall", "whirlpool",
               "rock-climb"}
# Golpes que nunca derrubam o alvo (deixam com 1 HP).
FALSE_SWIPE_MOVES = {"false-swipe", "hold-back"}


@dataclass(frozen=True)
class Move:
    name: str
    type: str
    power: int
    pp: int
    accuracy: int
    priority: int
    category: str  # physical | special | status

    @property
    def is_damaging(self) -> bool:
        return self.category != "status" and self.power > 0

    @property
    def can_ko(self) -> bool:
        """Serve para vencer uma batalha? False Swipe tira HP, mas nunca derruba: é golpe de captura (RN-157)."""
        return self.is_damaging and self.name not in FALSE_SWIPE_MOVES


def slug(text: str) -> str:
    """'Thunder Shock' -> 'thunder-shock'; "Farfetch'd" -> 'farfetchd'."""
    text = text.strip().lower().replace("♀", "-f").replace("♂", "-m")
    text = re.sub(r"['’.:]", "", text)
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def _compact(s: str) -> str:
    return s.replace("-", "")


class GameData:
    def __init__(self) -> None:
        self.moves: dict[str, dict] = json.loads((DATA_DIR / "moves.json").read_text("utf-8"))
        self.pokemon: dict[str, dict] = json.loads((DATA_DIR / "pokemon.json").read_text("utf-8"))
        t = json.loads((DATA_DIR / "types.json").read_text("utf-8"))
        self.efficacy: dict[str, dict[str, float]] = t["efficacy"]
        # índices "sem hífen" para casar texto de OCR que perde os espaços
        self._moves_compact = {_compact(k): k for k in self.moves}
        self._mons_compact = {_compact(k): k for k in self.pokemon}
        self._asked: dict[tuple, str | None] = {}

    # ---------- busca tolerante a erros de OCR ----------
    def _fuzzy(self, text: str, index: dict[str, str], cutoff: float) -> str | None:
        key = _compact(slug(text))
        if not key:
            return None
        if key in index:
            return index[key]
        ask = (key, id(index), cutoff)
        if ask not in self._asked:                       # a batalha lê os mesmos nomes a cada olhada
            if len(self._asked) >= 1000:
                self._asked.clear()
            hit = difflib.get_close_matches(key, index.keys(), n=1, cutoff=cutoff)
            self._asked[ask] = index[hit[0]] if hit else None
        return self._asked[ask]

    def find_move(self, text: str, cutoff: float = 0.7) -> Move | None:
        name = self._fuzzy(text, self._moves_compact, cutoff)
        if not name:
            return None
        info = dict(self.moves[name])
        if info["category"] != "status" and not info["power"] and name not in NO_POWER_ESTIMATE:
            info["power"] = VARIABLE_POWER_DEFAULT
        return Move(name=name, **info)

    def find_pokemon(self, text: str, cutoff: float = 0.7) -> str | None:
        return self._fuzzy(text, self._mons_compact, cutoff)

    def stopped_by(self, ability: str) -> set[str]:
        """Os golpes de status que esta habilidade barra; vazio = nenhum, ou não se conhece."""
        hit = difflib.get_close_matches(_compact(slug(ability)), [_compact(k) for k in STATUS_PROOF], n=1, cutoff=0.8)
        return next((set(v) for k, v in STATUS_PROOF.items() if hit and _compact(k) == hit[0]), set())

    def status_value(self, move: str, target_types: list[str]) -> float:
        """Quanto este golpe de status ajuda a capturar (0 = nada). Sono multiplica a chance por 2 a 2,5; paralisia, por
        1,5. Entre dois do mesmo tipo, vale o que acerta mais."""
        if move not in SLEEP_MOVES and move not in PARALYZE_MOVES or move not in self.moves:
            return 0.0
        immune = {"thunder-wave": ("ground", "electric"), "stun-spore": ("grass", "electric"), "glare": ("electric",),
                  "sleep-powder": ("grass",), "spore": ("grass",)}.get(move, ())
        if any(t in immune for t in target_types):
            return 0.0
        accuracy = min(100, self.moves[move]["accuracy"] or 100)
        if move == "yawn":                               # só dorme no fim do turno seguinte
            accuracy = 50
        return (200 if move in SLEEP_MOVES else 100) + accuracy

    def types_of(self, pokemon: str | None) -> list[str]:
        if not pokemon or pokemon not in self.pokemon:
            return []
        return list(self.pokemon[pokemon]["types"])

    def effectiveness(self, move_type: str, target_types: list[str]) -> float:
        mult = 1.0
        row = self.efficacy.get(move_type, {})
        for t in target_types:
            mult *= row.get(t, 1.0)
        return mult


@lru_cache(maxsize=1)
def get_data() -> GameData:
    return GameData()
