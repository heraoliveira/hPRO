"""Formatos de resposta da IA visual e a validação local de cada um.

O Ollama recebe o JSON Schema (campo `format`), mas o modelo ainda pode errar: tudo é conferido
aqui. Resposta fora do formato vira InvalidResult e não autoriza nenhuma ação.
A confiança declarada pelo modelo é só mais um sinal, não uma probabilidade calibrada.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class InvalidResult(ValueError):
    pass


# ---------------------------------------------------------------- utilitários
def _obj(d: Any) -> dict:
    if not isinstance(d, dict):
        raise InvalidResult("resposta não é um objeto JSON")
    return d


def _str(d: dict, key: str, max_len: int = 300, required: bool = True) -> str:
    v = d.get(key)
    if v is None and not required:
        return ""
    if not isinstance(v, str):
        raise InvalidResult(f"'{key}' deveria ser texto")
    return v.strip()[:max_len]


def _enum(d: dict, key: str, allowed: tuple[str, ...]) -> str:
    v = _str(d, key, 40).lower()
    if v not in allowed:
        raise InvalidResult(f"'{key}'={v!r} fora de {allowed}")
    return v


def _conf(d: dict, key: str = "confidence") -> float:
    v = d.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise InvalidResult(f"'{key}' deveria ser número")
    v = float(v)
    if 1.0 < v <= 100.0:
        v /= 100.0          # o modelo às vezes responde em porcentagem (o Ollama não força min/max do schema)
    if not 0.0 <= v <= 1.0:
        raise InvalidResult(f"'{key}'={v} fora de 0..1")
    return v


def _str_list(d: dict, key: str, max_items: int = 8) -> list[str]:
    v = d.get(key, [])
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise InvalidResult(f"'{key}' deveria ser lista de textos")
    return [x.strip()[:200] for x in v[:max_items]]


# ================================================================ triagem de batalha
TRI = ("true", "false", "unknown")
ENCOUNTERS = ("wild", "trainer", "player", "unknown")

BATTLE_SCHEMA = {
    "type": "object",
    "properties": {
        "species": {"type": "string", "description": "nome do Pokémon adversário ou 'unknown'"},
        "shiny": {"type": "string", "enum": list(TRI)},
        "encounter": {"type": "string", "enum": list(ENCOUNTERS)},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "evidence": {"type": "string"},
        "disagreements": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["species", "shiny", "encounter", "confidence", "evidence", "disagreements"],
}


@dataclass
class BattleVision:
    species: str              # texto do modelo ('' = unknown); a espécie oficial é resolvida pelo bot
    shiny: str                # true | false | unknown
    encounter: str            # wild | trainer | player | unknown
    confidence: float
    evidence: str = ""
    disagreements: list[str] = field(default_factory=list)


def parse_battle(d: Any) -> BattleVision:
    d = _obj(d)
    species = _str(d, "species", 40)
    if species.lower() in ("unknown", "?", "none", "n/a"):
        species = ""
    return BattleVision(species, _enum(d, "shiny", TRI), _enum(d, "encounter", ENCOUNTERS), _conf(d),
                        _str(d, "evidence", 300, required=False), _str_list(d, "disagreements"))
