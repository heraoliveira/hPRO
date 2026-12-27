"""Catálogo e utilitários de seleção de Pokémon usados pela interface.

A fonte local é a mesma base de espécies que o hPRO utiliza para reconhecer Pokémon,
tipos e dados de batalha. Os valores persistidos continuam sendo os slugs canônicos
esperados por RuleBrain e BattleReader.
"""
from __future__ import annotations

from collections.abc import Iterable
from functools import lru_cache

from .gamedata import get_data, slug

_SPECIAL_NAMES = {
    "farfetchd": "Farfetch'd",
    "mr-mime": "Mr. Mime",
    "mime-jr": "Mime Jr.",
    "type-null": "Type: Null",
    "ho-oh": "Ho-Oh",
    "jangmo-o": "Jangmo-o",
    "hakamo-o": "Hakamo-o",
    "kommo-o": "Kommo-o",
}


def display_pokemon_name(canonical: str) -> str:
    """Converte o identificador interno em um nome legível para a interface."""
    if canonical in _SPECIAL_NAMES:
        return _SPECIAL_NAMES[canonical]
    return " ".join(part.capitalize() for part in canonical.split("-"))


# O jogo tem espécies das gerações 1 a 7 (Pokédex nacional 1–809); as gerações 8 e 9 não existem
# no jogo e só poluiriam o seletor. O reconhecimento por OCR continua usando a base inteira.
PRO_MAX_DEX = 809


@lru_cache(maxsize=1)
def pokemon_catalog() -> tuple[tuple[str, str], ...]:
    """Espécies que existem no jogo (Pokédex 1–809), em ordem alfabética, sem outro limite."""
    names = get_data().pokemon
    return tuple(sorted(
        ((canonical, display_pokemon_name(canonical)) for canonical, info in names.items()
         if int(info.get("id", 0)) <= PRO_MAX_DEX),
        key=lambda item: item[1].casefold(),
    ))


def normalize_selected_pokemon(values: Iterable[str]) -> list[str]:
    """Normaliza nomes conhecidos, remove duplicatas e preserva valores legados desconhecidos."""
    data = get_data()
    result: list[str] = []
    seen: set[str] = set()
    for raw in values:
        original = str(raw).strip()
        if not original:
            continue
        match = data.find_pokemon(original, cutoff=0.8)
        candidate = match or slug(original)
        # Não descarta configurações antigas ainda não reconhecidas: o usuário poderá removê-las
        # pelo seletor, mas não devem desaparecer silenciosamente durante a migração.
        value = candidate if candidate in data.pokemon else original
        key = value.casefold()
        if key not in seen:
            seen.add(key)
            result.append(value)
    return result
