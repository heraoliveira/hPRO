"""Consulta visual de "a batalha não anda: o que eu faço?" (RN-141). A IA escolhe uma jogada de uma lista fechada."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .client import OllamaClient
from .schemas import _conf, _enum, _obj, _str

MOVES = {
    "switch": "colocar outro Pokémon: o meu desmaiou, ou a lista Choose Pokemon está aberta",
    "fight": "atacar com um golpe que ainda tem PP: é a minha vez e o meu Pokémon está de pé",
    "back": "fechar a mochila ou outra lista que ficou aberta no painel da direita",
    "window": "responder a uma janela do jogo, com botões, que abriu por cima da batalha",
    "run": "fugir: não há como lutar nem trocar",
    "wait": "esperar: há uma animação acontecendo",
    "player": "só quem está jogando sabe responder: pergunta à pessoa, ou algo para digitar — nunca use",
}

SCHEMA = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": list(MOVES)},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "reason": {"type": "string"},
    },
    "required": ["action", "confidence", "reason"],
}

SYSTEM = ("Você joga uma batalha de um jogo online de Pokémon e escolhe o próximo passo. "
          "Responda apenas com o JSON pedido.")

PROMPT = """A batalha está parada há {seconds:.0f} segundos. A imagem mostra a tela agora.
Leitura automática (pode ter erros):
- última mensagem: {message!r}
- HP do meu Pokémon: {hp}
- painel da direita: {panel}
- golpes (PP que resta): {moves}
- já tentei, sem resultado: {tried}

Escolha action:
{options}

Informe também confidence (0 a 1) e reason (o que você viu, em poucas palavras)."""


@dataclass
class Advice:
    action: str
    confidence: float
    reason: str = ""


def parse_advice(d) -> Advice:
    d = _obj(d)
    return Advice(_enum(d, "action", tuple(MOVES)), _conf(d), _str(d, "reason", 200, required=False))


def _pp(moves) -> str:
    """“Fire Fang 10, Last Resort 0 (acabou)”: um golpe sem PP não responde ao clique."""
    return ", ".join(f"{name} " + ("?" if pp is None else f"{pp}" + " (acabou)" * (pp == 0))
                     for name, pp in moves) or "não li"


def make_impasse_job(img: np.ndarray, seconds: float, message: str, hp: float | None, panel: str, tried: list[str],
                     moves: list[tuple[str, int | None]] = ()):
    image = img.copy()
    prompt = PROMPT.format(seconds=seconds, message=message, hp="não li" if hp is None else f"{hp:.0%}",
                           panel=panel or "vazio", moves=_pp(moves), tried=", ".join(tried) or "nada",
                           options="\n".join(f"- {k}: {v}" for k, v in MOVES.items() if k not in tried))

    def run(client: OllamaClient) -> Advice:
        return parse_advice(client.chat("impasse", prompt, [image], SCHEMA, SYSTEM, max_side=1100, num_predict=160))
    return run
