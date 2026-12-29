"""Itens de cura (HP) e de PP: o que cada um faz e qual usar para não desperdiçar."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

# cura de HP: valor fixo, "pct" (fração do HP máximo) ou "full"
HP_ITEMS: dict[str, tuple[str, float]] = {
    "oran berry": ("fixed", 10), "berry juice": ("fixed", 20), "potion": ("fixed", 30),
    "fresh water": ("fixed", 30), "soda pop": ("fixed", 50), "super potion": ("fixed", 60),
    "energy powder": ("fixed", 50), "lemonade": ("fixed", 70), "moomoo milk": ("fixed", 100),
    "hyper potion": ("fixed", 120), "energy root": ("fixed", 200), "sitrus berry": ("pct", 0.25),
    "max potion": ("full", 1.0), "full restore": ("full", 1.0),
}
# PP: (quanto restaura, "one" = um golpe | "all" = todos)
PP_ITEMS: dict[str, tuple[int, str]] = {
    "leppa berry": (10, "one"), "ether": (10, "one"), "max ether": (99, "one"),
    "elixir": (10, "all"), "max elixir": (99, "all"),
}
# status: o que cada um cura ("any" = todos), do mais barato ao mais caro
STATUS_ITEMS: dict[str, str] = {
    "cheri berry": "par", "pecha berry": "psn", "chesto berry": "slp", "rawst berry": "brn", "aspear berry": "frz",
    "antidote": "psn", "paralyze heal": "par", "parlyz heal": "par", "awakening": "slp", "burn heal": "brn",
    "ice heal": "frz", "heal powder": "any", "lava cookie": "any", "lum berry": "any",
    "full heal": "any", "full restore": "any",
}
# ordem de "custo" para desempate (mais barato primeiro)
COST = ["oran berry", "berry juice", "potion", "fresh water", "soda pop", "lemonade", "energy powder",
        "super potion", "moomoo milk", "sitrus berry", "energy root", "hyper potion", "max potion",
        "full restore", "leppa berry", "ether", "elixir", "max ether", "max elixir"]


def norm_item(text: str) -> str:
    t = text.lower().replace("é", "e").replace("-", " ")
    t = re.sub(r"[^a-z ]", "", t)
    return re.sub(r"\s+", " ", t).strip()


def match_item(text: str) -> str | None:
    """'Super Potion' / 'SuperPotion' / 'Pokéball' -> nome canônico (ou None)."""
    import difflib
    t = norm_item(text)
    if not t:
        return None
    keys = list(dict.fromkeys([*HP_ITEMS, *PP_ITEMS, *STATUS_ITEMS]))
    compact = {k.replace(" ", ""): k for k in keys}
    c = t.replace(" ", "")
    if c in compact:
        return compact[c]
    hit = difflib.get_close_matches(c, compact.keys(), n=1, cutoff=0.82)
    return compact[hit[0]] if hit else None


@dataclass
class BagItem:
    name: str          # canônico
    qty: int
    point: tuple[int, int] | None = None


def estimate_max_hp(pokemon: str | None, level: int | None, base_hp: int | None) -> float | None:
    """HP máximo aproximado (IV médio, sem EV) — só para escolher o tamanho da poção."""
    if not level or not base_hp:
        return None
    return (2 * base_hp + 15) * level / 100 + level + 10


def choose_hp_item(bag: list[BagItem], hp_ratio: float, max_hp: float | None) -> BagItem | None:
    """Menor item que cobre o HP que falta; se nenhum cobre, o mais forte que houver."""
    cands = [b for b in bag if b.name in HP_ITEMS and b.qty > 0]
    if not cands:
        return None
    missing_frac = max(0.0, 1.0 - hp_ratio)

    def heal_frac(b: BagItem) -> float:
        kind, val = HP_ITEMS[b.name]
        if kind == "full":
            return 1.0
        if kind == "pct":
            return val
        return val / max_hp if max_hp else val / 40.0   # sem nível: supõe ~40 HP
    cover = [b for b in cands if heal_frac(b) >= missing_frac * 0.9]
    if cover:
        return min(cover, key=lambda b: (heal_frac(b), COST.index(b.name)))
    return max(cands, key=lambda b: (heal_frac(b), -COST.index(b.name)))


def choose_status_item(bag: list[BagItem], status: str) -> BagItem | None:
    """O mais barato que cura este status: o específico antes dos que curam tudo."""
    order = list(STATUS_ITEMS)
    cands = [b for b in bag if b.qty > 0 and STATUS_ITEMS.get(b.name) in (status, "any")]
    return min(cands, key=lambda b: (STATUS_ITEMS[b.name] == "any", order.index(b.name)), default=None)


def choose_pp_item(bag: list[BagItem], empty_moves: int) -> BagItem | None:
    """1 golpe vazio -> Leppa/Ether (um golpe); 2+ vazios -> Elixir se houver."""
    cands = [b for b in bag if b.name in PP_ITEMS and b.qty > 0]
    if not cands:
        return None
    if empty_moves >= 2:
        alls = [b for b in cands if PP_ITEMS[b.name][1] == "all"]
        if alls:
            return min(alls, key=lambda b: COST.index(b.name))
    ones = [b for b in cands if PP_ITEMS[b.name][1] == "one"]
    pool = ones or cands
    return min(pool, key=lambda b: COST.index(b.name))


# ---------------------------------------------------------------- pokébolas do jogo
# Chave = nome compacto (minúsculo, sem espaço/acento); valor = nome como aparece na mochila.
BALLS: dict[str, str] = {
    "pokeball": "Pokéball", "premierball": "Premier Ball", "greatball": "Great Ball", "ultraball": "Ultra Ball",
    "friendball": "Friend Ball", "luxuryball": "Luxury Ball", "levelball": "Level Ball", "lureball": "Lure Ball",
    "moonball": "Moon Ball", "loveball": "Love Ball", "fastball": "Fast Ball", "nestball": "Nest Ball",
    "netball": "Net Ball", "diveball": "Dive Ball", "repeatball": "Repeat Ball", "quickball": "Quick Ball",
    "cherishball": "Cherish Ball", "beastball": "Beast Ball", "masterball": "Master Ball",
}
# do "pior" (mais barato/comum) para o "melhor" (mais valioso): é a ordem de "pior primeiro"
BALL_VALUE = list(BALLS)
# sem bolas marcadas, o bot usa qualquer uma da mochila, menos estas (raras: só se você marcar)
BALLS_ONLY_IF_CHOSEN = {"masterball", "cherishball", "beastball"}
# evoluem COM Moon Stone (os Nidoran evoluem por nível, então não contam)
MOON_STONE = {"nidorina", "nidorino", "clefairy", "jigglypuff", "skitty", "munna"}
ULTRA_BEASTS = {"nihilego", "buzzwole", "pheromosa", "xurkitree", "celesteela", "kartana", "guzzlord",
                "poipole", "naganadel", "stakataka", "blacephalon"}


def ball_key(text: str) -> str | None:
    """'Pokéball' / 'Poke Ball' / 'GreatBall' / OCR com erro leve -> chave da bola (ou None)."""
    import difflib
    c = norm_item(text).replace(" ", "")
    c = re.sub(r"x?\d*$", "", c) or c          # tira quantidade grudada ("pokeballx34")
    if not c or "ball" not in c and not c.startswith("poke"):
        return None
    if c in BALLS:
        return c
    hit = difflib.get_close_matches(c, BALLS.keys(), n=1, cutoff=0.8)
    return hit[0] if hit else None


def ball_name(text: str) -> str:
    """Nome da mochila para mostrar/gravar; desconhecido volta como está."""
    k = ball_key(text)
    return BALLS[k] if k else text.strip()


# o que os Pokémarts e as lojas de departamento do PRO vendem (data/loja.json, da wiki do jogo)
_FOR_SALE = json.loads((Path(__file__).parent / "data" / "loja.json").read_text("utf-8"))["itens"]
SHOP: dict[str, dict[str, str]] = {g: {n: hint for n, _, hint in rows} for g, rows in _FOR_SALE.items()}
PRICES: dict[str, int | None] = {n: price for rows in _FOR_SALE.values() for n, price, _ in rows}


def shop_item(text: str) -> str | None:
    """'Paralyz Heal' / 'UltraBall' -> o nome na lista de compras (ou None)."""
    import difflib
    names = {norm_item(n).replace(" ", ""): n for group in SHOP.values() for n in group}
    names["parlyzheal"] = "Paralyze Heal"
    c = norm_item(text).replace(" ", "")
    if c in names:
        return names[c]
    hit = difflib.get_close_matches(c, names, n=1, cutoff=0.86) if len(c) >= 5 else []
    return names[hit[0]] if hit else None


@dataclass
class BallContext:
    """O que se sabe do encontro para calcular o bônus de cada bola."""
    turn: int = 0                         # 0 = primeira ação da batalha
    enemy: str | None = None
    enemy_types: tuple[str, ...] = ()
    enemy_level: int | None = None
    own_level: int | None = None
    caught: bool | None = None            # marca do jogo (RN-021)


def ball_multiplier(key: str, bc: BallContext) -> float:
    """Multiplicador de captura para esta bola neste encontro (condição desconhecida = 1×)."""
    t = set(bc.enemy_types)
    lv, own = bc.enemy_level, bc.own_level
    if key == "masterball":
        return 255.0
    if key == "greatball":
        return 1.5
    if key == "ultraball":
        return 2.0
    if key == "quickball":
        return 5.0 if bc.turn == 0 else 1.0
    if key == "repeatball":
        return 3.5 if bc.caught else 1.0
    if key == "netball":
        return 3.5 if t & {"bug", "water"} else 1.0
    if key == "lureball":
        return 4.0 if "water" in t else 1.0
    if key == "moonball":
        return 4.0 if bc.enemy in MOON_STONE else 1.0
    if key == "beastball":
        return 5.0 if bc.enemy in ULTRA_BEASTS else 0.1
    if key == "nestball":
        return max(1.0, (41 - lv) / 10) if lv and lv < 30 else 1.0
    if key == "levelball" and lv and own and own > lv:
        return 8.0 if own >= 4 * lv else 4.0 if own >= 2 * lv else 2.0
    # Dive (na água), Fast (velocidade base), Love (gênero): o bot não sabe ler -> 1×
    return 1.0


def choose_ball(bag: list[BagItem], chosen: list[str], order: str, bc: BallContext) -> BagItem | None:
    """Bola a jogar agora.

    chosen: nomes marcados no HUD (vazio = qualquer bola, menos Master/Cherish/Beast).
    order "worst": a de menor valor primeiro (economiza as boas);
    order "best": a de maior chance neste encontro (empate: a de menor valor).
    """
    picked = [c for c in chosen if str(c).strip()]
    allowed = {k for k in (ball_key(c) for c in picked) if k}
    if picked and not allowed:
        return None          # marcou só nomes desconhecidos: não troca por outra bola sem pedir
    have = []
    for b in bag:
        k = ball_key(b.name)
        if k is None or b.qty <= 0 or b.point is None:
            continue
        if allowed and k not in allowed:
            continue
        if not allowed and (k in BALLS_ONLY_IF_CHOSEN and not (k == "beastball" and bc.enemy in ULTRA_BEASTS)):
            continue
        have.append((k, b))
    if not have:
        return None
    if order == "best":
        return max(have, key=lambda kb: (ball_multiplier(kb[0], bc), -BALL_VALUE.index(kb[0])))[1]
    return min(have, key=lambda kb: BALL_VALUE.index(kb[0]))[1]
