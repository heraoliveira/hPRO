"""Opções fechadas do HUD (sem tkinter): rótulos legíveis <-> valores gravados no config."""
from __future__ import annotations

from collections.abc import Iterable

from ..items import BALLS as _BALLS

# Pokébolas do jogo (nomes como aparecem na mochila) — fonte única em items.BALLS.
BALLS: tuple[str, ...] = tuple(_BALLS.values())

BALL_HINTS: dict[str, str] = {
    "Pokéball": "1× — básica (200)",
    "Premier Ball": "1×",
    "Great Ball": "1,5× (600)",
    "Ultra Ball": "2× (1.200)",
    "Friend Ball": "1× — amizade 200",
    "Luxury Ball": "1× — amizade em dobro",
    "Level Ball": "até 8× se o seu nível for bem maior",
    "Lure Ball": "4× em tipo Água",
    "Moon Ball": "4× em quem evolui com Moon Stone",
    "Love Ball": "8× gênero oposto (o bot não lê: conta 1×)",
    "Fast Ball": "4× velocidade base ≥100 (o bot não lê: conta 1×)",
    "Nest Ball": "até 4× em nível baixo",
    "Net Ball": "3,5× em Inseto/Água",
    "Dive Ball": "3,5× na água (o bot não lê: conta 1×)",
    "Repeat Ball": "3,5× em espécie já capturada",
    "Quick Ball": "5× no 1º turno",
    "Cherish Ball": "1× — rara (só se marcada)",
    "Beast Ball": "5× em Ultra Beast, 0,1× nos outros",
    "Master Ball": "nunca falha — só se marcada",
}

HUNT_MODES = {"walk": "🚶  Andando", "surf": "🌊  Surfando", "fish": "🎣  Pescando"}

BALL_ORDER = {
    "worst": "Pior primeiro (guarda as boas)",
    "best": "Melhor primeiro (maior chance agora)",
}

INPUT_MODES = {
    "background": "Cliques injetados (só na janela do jogo)",
    "real": "Cliques reais (o jogo fica na frente)",
}

SERVERS = {"gold": "Gold", "silver": "Silver"}

LEARN_MOVES = {
    "smart": "Decidir pelos dados (troca o golpe mais fraco)",
    "skip": "Nunca aprender",
    "pause": "Pausar para eu decidir",
}

EVOLVE = {"yes": "Deixar evoluir", "no": "Não deixar", "pause": "Pausar para eu decidir"}

VISION_MODELS = ("qwen3-vl:8b-instruct", "qwen2.5vl:7b", "qwen2.5vl:3b")

def label_for(options: dict[str, str], value: str) -> str:
    """Rótulo de um valor; valores desconhecidos (config antigo) aparecem como estão."""
    return options.get(value, value)


def value_for(options: dict[str, str], label: str) -> str:
    """Valor gravado a partir do rótulo escolhido (ou do texto digitado, se não for um rótulo)."""
    for k, v in options.items():
        if v == label:
            return k
    return label.strip()


def ball_options() -> list[tuple[str, str]]:
    """(valor, rótulo) das bolas para o seletor."""
    return [(b, f"{b}  —  {BALL_HINTS[b]}" if b in BALL_HINTS else b) for b in BALLS]


def percent(value: float) -> int:
    """0.35 -> 35 (campos 0–1 aparecem em % no HUD)."""
    return int(round(max(0.0, min(1.0, float(value))) * 100))


def from_percent(text: str | int | float) -> float:
    """'35' / '35%' / '0,35' -> 0.35. Aceita fração (<=1) por compatibilidade."""
    s = str(text).strip().replace("%", "").replace(",", ".")
    v = float(s or 0)
    if v > 1:
        v /= 100
    return max(0.0, min(1.0, round(v, 4)))


def summarize(values: Iterable[str], empty: str = "Nenhum", show: int = 3) -> str:
    vals = list(values)
    if not vals:
        return empty
    head = ", ".join(vals[:show])
    return head if len(vals) <= show else f"{head} +{len(vals) - show}"
