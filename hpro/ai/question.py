"""Consulta visual de "o que respondo a esta janela?": pergunta com Sim e Não que o bot ainda não conhece (RN-138)."""
from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np

from .client import OllamaClient, upscale
from .schemas import _conf, _enum, _obj, _str

ANSWERS = ("yes", "no", "player")

SCHEMA = {
    "type": "object",
    "properties": {
        "answer": {"type": "string", "enum": list(ANSWERS)},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "reason": {"type": "string"},
    },
    "required": ["answer", "confidence", "reason"],
}

SYSTEM = "Você lê janelas de um jogo online de Pokémon e escolhe o botão. Responda apenas com o JSON pedido."

PROMPT = """A imagem mostra uma janela do jogo com uma pergunta e dois botões, sim (yes) e não (no).
Texto lido por OCR (pode ter erros): {text}

A personagem está andando na grama, caçando Pokémon selvagens, e quer continuar exatamente isso.
answer = yes: aceitar é preciso para continuar a caçada ou só confirma algo sem custo.
answer = no: convite, compra, venda, troca, apagar, soltar um Pokémon, sair do lugar ou do jogo, ou na dúvida.
answer = player: só quem está jogando sabe responder (pergunta à pessoa, ou algo para digitar).
Informe também confidence (0 a 1) e reason (em poucas palavras)."""

# gasta, perde ou sai: aqui um "sim" da IA não basta
_COSTLY = re.compile(r"trade|sell|buy|purchase|pay|spend|cost|price|coin|money|[$₽]|release|delete|drop|discard|toss|"
                     r"abandon|leave|quit|exit|logout|teleport|reset", re.I)


@dataclass
class Answer:
    answer: str
    confidence: float
    reason: str = ""


def parse_answer(d) -> Answer:
    d = _obj(d)
    return Answer(_enum(d, "answer", ANSWERS), _conf(d), _str(d, "reason", 200, required=False))


def make_question_job(window: np.ndarray, text: str):
    image = upscale(window, 1.5).copy()

    def run(client: OllamaClient) -> Answer:
        return parse_answer(client.chat("pergunta", PROMPT.format(text=text[:400]), [image], SCHEMA, SYSTEM,
                                        max_side=1000, num_predict=160))
    return run


def decide(out: Answer | None, text: str, min_conf: float = 0.6) -> str:
    """yes | no | player. Sem resposta, sem certeza ou com algo a perder: no, que deixa tudo como estava."""
    if out is None:
        return "no"
    if out.answer == "player":
        return "player"
    sure = out.answer == "yes" and out.confidence >= min_conf and not _COSTLY.search(text)
    return "yes" if sure else "no"
