"""Decide o que fazer quando um Pokémon quer aprender um golpe novo (RN-012).

Avalia os 5 golpes (4 atuais + o novo) e mantém os 4 melhores para caçar **para aquele Pokémon**: um de status que ajude
na captura (sono, ou paralisia) e três de ataque. Sem um desses, quatro de ataque: status que não ajuda a capturar
(Leer, Growl...) dá lugar a qualquer ataque. False Swipe fica fora dessa conta: entra sempre, nunca sai e não tira
o lugar do status (RN-157). A força de um ataque é o dano que ele tira, em média, de todas as
espécies: conta o atributo que ele usa (Atk. ou Sp. Atk.) e a defesa que ele enfrenta. Entre dois quase iguais, do
mesmo tipo, fica o de mais PP: dura mais até o Pokécenter e gasta menos Ether (RN-170). Os de locomoção ficam com quem
é o mais forte da equipe entre os que os têm (RN-184).
"""
from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from functools import lru_cache
from itertools import combinations

import numpy as np

from ..gamedata import FALSE_SWIPE_MOVES, Move, get_data
from .damage import HITS, PENALTY, attack_guard

RESERVE = (1.0, 0.15, 0.05)      # contra cada espécie vale o melhor golpe; o 2º e o 3º contam um pouco (PP, variedade)
WORTH = 1.03                     # trocar um golpe por menos de 3% de ganho não vale
USELESS = 0.2                    # ataque que quase nunca funciona ou derruba quem usa: não ocupa o lugar de um status
ALIKE = 0.85                     # dois do mesmo tipo são “quase iguais” se o mais fraco tem ao menos isto do outro


@dataclass(frozen=True)
class Learner:
    """Quem vai aprender: os tipos e os dois atributos de ataque."""
    types: tuple[str, ...] = ()
    atk: float = 1.0
    spa: float = 1.0
    real: bool = False               # lidos na ficha dele (já com natureza, IV e EV), e não a média da espécie

    @classmethod
    def of(cls, pokemon: str | None, attack: tuple[int, int] | None = None) -> Learner:
        d = get_data()
        base = d.pokemon.get(pokemon or "", {})
        if attack and min(attack) > 0:
            return cls(tuple(d.types_of(pokemon)), *map(float, attack), True)
        # na média, cada um tem 2 × base + 31 de IV: a mesma conta do jogo, sem o nível, que não muda a comparação
        atk, spa = (2 * base.get(k, 0) + 31 for k in ("atk", "spa"))
        return cls(tuple(d.types_of(pokemon)), float(atk), float(spa))

    def __str__(self) -> str:
        if self.atk == self.spa:
            return "Atk. e Sp. Atk. iguais"
        best = "Atk." if self.atk > self.spa else "Sp. Atk."
        return f"melhor em {best}" + (f" ({max(self.atk, self.spa):.0f} contra {min(self.atk, self.spa):.0f})"
                                      if self.real else "")


@lru_cache(maxsize=1)
def _targets() -> tuple[np.ndarray, np.ndarray, np.ndarray, list[list[str]]]:
    """Todas as espécies, com 31 de IV: (HP, Def, Sp. Def, tipos)."""
    mons = [p for p in get_data().pokemon.values() if "def" in p]
    hp, dfn, spd = (np.array([2.0 * p[k] + 31 for p in mons]) for k in ("hp", "def", "spd"))
    return hp + 110, dfn, spd, [p["types"] for p in mons]          # + 110: a parte do HP que não depende da base


@lru_cache(maxsize=64)
def _effect(move_type: str) -> np.ndarray:
    d = get_data()
    return np.array([d.effectiveness(move_type, t) for t in _targets()[3]])


def strength(m: Move, who: Learner) -> np.ndarray:
    """O dano esperado do golpe contra cada espécie, numa mesma escala para golpes físicos e especiais."""
    hp, dfn, spd, _ = _targets()
    if not m.is_damaging:
        return np.zeros(len(hp))
    hit, guard = attack_guard(m)
    power = m.power * sum(HITS.get(m.name, (1, 1))) / 2 * (m.accuracy / 100) * PENALTY.get(m.name, 1.0)
    power *= (1.5 if m.type in who.types else 1.0) * (1.1 if m.priority > 0 else 1.0)
    effect = _effect(m.type)
    # Foul Play usa o Atk. do adversário: para quem aprende, vale um meio-termo
    mine = {"spa": who.spa, "foe": (who.atk * who.spa) ** 0.5}.get(hit, who.atk)
    return power * mine / (dfn if guard == "def" else spd) * effect / hp


def _spares(name: str) -> int:
    """False Swipe acima de tudo; Hold Back faz o mesmo e só vale na falta dele."""
    return 2 if name == "false-swipe" else int(name in FALSE_SWIPE_MOVES)


def set_value(moves: list[Move], who: Learner) -> tuple[float, ...]:
    """Compara nesta ordem: False Swipe, ataques (até três), o melhor status para captura, quantos ataques ao todo (o 4º
    vale mais que um status que não ajuda a capturar) e o dano médio do conjunto.
    Com False Swipe, o status vem antes dos ataques, que são dois: é a dupla das capturas."""
    spares = max((_spares(m.name) for m in moves), default=0)
    attacks = [m for m in moves if m.can_ko]
    status = max((get_data().status_value(m.name, []) for m in moves if not m.is_damaging), default=0.0)
    count = sum(PENALTY.get(m.name, 1.0) > USELESS for m in attacks)
    total = 0.0
    if attacks:
        best = -np.sort(-np.stack([strength(m, who) for m in attacks]), axis=0)
        total = sum(w * float(row.mean()) for w, row in zip(RESERVE, best, strict=False))
    if spares:
        return spares, status, min(2, len(attacks)), count, total
    return spares, min(3, len(attacks)), status, count, total


def alike(a: Move, b: Move, who: Learner) -> bool:
    """Dois ataques do mesmo tipo e de força parecida naquele Pokémon: tanto faz qual, a não ser pelo PP."""
    if a.type != b.type or not (a.can_ko and b.can_ko):
        return False
    low, high = sorted(float(strength(m, who).mean()) for m in (a, b))
    return low >= ALIKE * high > 0


def worth_forgetting(pokemon: str | None, old: str, new: str, attack: tuple[int, int] | None = None,
                     locked: Collection[str] = ()) -> bool:
    """O golpe novo vale mais que o que vai embora? (os outros três não estão à vista). `locked`: os que ficam."""
    d = get_data()
    a, b = d.find_move(old), d.find_move(new)
    if a is None or b is None or a.name in locked:
        return False
    if _spares(a.name) or _spares(b.name):               # False Swipe nunca sai; e entra, menos no lugar do status
        return _spares(b.name) > _spares(a.name) and not d.status_value(a.name, [])
    who = Learner.of(pokemon, attack)
    if a.pp != b.pp and alike(a, b, who):
        return b.pp > a.pp
    if a.is_damaging and b.is_damaging:
        return float(strength(b, who).mean()) > WORTH * float(strength(a, who).mean())
    helps = [d.status_value(m.name, []) for m in (a, b)]
    if a.is_damaging:                                    # não troca um ataque por um status
        return False
    return b.is_damaging and not helps[0] or helps[1] > helps[0]


def choose_forget(pokemon: str | None, current: list[str], new: str,
                  attack: tuple[int, int] | None = None, locked: Collection[str] = ()) -> tuple[str | None, str]:
    """Retorna (golpe a esquecer ou None p/ não aprender, explicação). `attack`: (Atk., Sp. Atk.) da ficha dele.
    `locked`: golpes atuais que ficam, como os de locomoção que só ele tem (RN-184)."""
    d = get_data()
    cur = [d.find_move(x) for x in current]
    nm = d.find_move(new)
    if nm is not None and _spares(nm.name) == 2:         # este entra mesmo que algum dos atuais não tenha sido lido
        cur = [c for c in cur if c is not None]
    if nm is None or not cur or any(c is None for c in cur):
        return None, "não reconheci todos os golpes — mantendo os atuais"
    who = Learner.of(pokemon, attack)
    pool, n = cur + [nm], len(cur)
    stay = {i for i, c in enumerate(cur) if c.name in locked}
    if len(stay) == n:
        return None, f"os golpes atuais são de locomoção e ficam: {', '.join(c.name for c in cur)}"
    values = {keep: set_value([pool[i] for i in keep], who) for keep in combinations(range(n + 1), n)
              if stay <= set(keep)}
    now = values[tuple(range(n))]
    keep = max(values, key=lambda k: values[k])
    best = values[keep]
    kind = {"physical": " (usa Atk.)", "special": " (usa Sp. Atk.)"}.get(nm.category, "")
    if n in keep and _spares(nm.name) > now[0]:
        out = next(i for i in range(n) if i not in keep)
        return cur[out].name, f"{nm.name} entra sempre: sai {cur[out].name}"
    twins = [c for c in cur if c.name not in locked and c.pp != nm.pp and alike(c, nm, who)]
    drop = cur[next((i for i in range(n) if i not in keep), 0)]
    if n not in keep or drop in twins:                   # entrar por outro lugar, com os dois no conjunto, é melhor
        worse = min(twins, key=lambda c: c.pp, default=nm)
        if worse.pp < nm.pp:
            return worse.name, f"troca {worse.name} por {nm.name}: quase iguais, mais PP ({nm.pp} contra {worse.pp})"
        if drop in twins and n in keep:
            return None, f"{nm.name} é quase igual a {drop.name}, que tem mais PP ({drop.pp} contra {nm.pp})"
    if n not in keep or best[:-1] == now[:-1] and best[-1] < WORTH * now[-1]:
        kept = f"; {', '.join(cur[i].name for i in sorted(stay))} fica (locomoção)" if stay else ""
        return None, f"{nm.name}{kind} não melhora o conjunto; {who}{kept}"
    return drop.name, f"troca {drop.name} por {nm.name}{kind}; {who}"
