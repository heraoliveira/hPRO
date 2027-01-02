"""A IA local entra quando a automação não entende a tela: ela diz o que há ali, o bot decide o que fazer.

O modelo escolhe um rótulo de uma lista fechada, e cada rótulo tem uma saída conhecida (RESCUES).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .client import OllamaClient
from .schemas import _conf, _enum, _obj, _str

SITUATIONS = {
    "overworld": "mapa normal, dá para andar",
    "battle": "janela de batalha aberta",
    "npc_text": "caixa de texto de NPC ou aviso, sem perguntas",
    "choice": "caixa com pergunta ou opções para escolher",
    "game_menu": "menu do jogo aberto (mochila, Pokédex, mapa, loja...)",
    "other_window": "outra janela do Windows na frente do jogo",
    "loading": "tela preta ou carregando",
    "disconnected": "desconectada ou na tela de login",
    "input": "janela que pede para digitar algo ou resolver uma tarefa",
    "unknown": "não dá para saber",
}
# o que o bot faz com cada resposta: focus | esc | advance | wait | battle | answer
RESCUES = {"overworld": "wait", "battle": "battle", "npc_text": "advance", "choice": "esc", "game_menu": "esc",
           "other_window": "focus", "loading": "wait", "disconnected": "focus", "input": "answer", "unknown": "wait"}

SCHEMA = {
    "type": "object",
    "properties": {
        "situation": {"type": "string", "enum": list(SITUATIONS)},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "evidence": {"type": "string"},
    },
    "required": ["situation", "confidence", "evidence"],
}

SYSTEM = ("Você olha capturas de tela de um jogo online de Pokémon e diz o que está na tela. "
          "Responda apenas com o JSON pedido. Na dúvida, use 'unknown'.")

PROMPT = """A automação que anda pelo mapa travou. Motivo: {why}.
São normais e NÃO são o problema: a lista da equipe à esquerda, os botões à esquerda, o chat no canto inferior
direito com mensagens de outros jogadores, e o relógio no canto superior direito.

O que há na tela?
{options}

Responda situation, confidence (0 a 1) e evidence (o que você viu, em poucas palavras)."""


@dataclass
class Rescue:
    situation: str
    confidence: float
    evidence: str = ""

    @property
    def action(self) -> str:
        return RESCUES[self.situation] if self.confidence >= 0.5 else "wait"

    @property
    def label(self) -> str:
        return SITUATIONS[self.situation]


def parse_rescue(d) -> Rescue:
    d = _obj(d)
    return Rescue(_enum(d, "situation", tuple(SITUATIONS)), _conf(d), _str(d, "evidence", 200, required=False))


def make_rescue_job(img: np.ndarray, why: str):
    image = img.copy()
    prompt = PROMPT.format(why=why, options="\n".join(f"- {k}: {v}" for k, v in SITUATIONS.items()))

    def run(client: OllamaClient) -> Rescue:
        return parse_rescue(client.chat("resgate", prompt, [image], SCHEMA, SYSTEM, max_side=1100, num_predict=160))
    return run
