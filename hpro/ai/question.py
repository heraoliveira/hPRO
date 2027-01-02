"""Consulta visual de "o que respondo a esta janela?": pergunta com Sim e Não que o bot ainda não conhece (RN-138)."""
from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np

from .client import OllamaClient, upscale
from .schemas import _conf, _enum, _obj, _str

ANSWERS = ("yes", "no", "reply", "solve")

SCHEMA = {
    "type": "object",
    "properties": {
        "answer": {"type": "string", "enum": list(ANSWERS)},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "reason": {"type": "string"},
    },
    "required": ["answer", "confidence", "reason"],
}

SYSTEM = "Você lê janelas de um jogo online de Pokémon e escolhe a melhor ação para que o programa continue funcionando. Responda apenas com o JSON pedido."

PROMPT = """A imagem mostra uma janela do jogo com uma pergunta e dois botões, sim (yes) e não (no).
Texto lido por OCR (pode ter erros): {text}

A personagem está andando na grama, caçando Pokémon selvagens, e quer continuar exatamente isso.

answer = yes: clicar o botão "yes" é a escolha certa para continuar a caçada.
answer = no: clicar o botão "no" é a escolha certa para continuar a caçada.
answer = reply: a pergunta pede uma resposta textual (código, conta, cor, dia...), não um clique.
              Informe a resposta em "reason" (ex: "resposta: 4", "resposta: red").
answer = solve: o teste pede para resolver algo (captcha visual, identificar imagem, digitar código).
              Informe em "reason" o que deve ser feito (ex: "digitar código ABC123", "clicar imagem vermelha").

CRÍTICO - testes anti-bot e captcha: responda o que faz o jogo aceitar e liberar o programa.
Exemplos (sempre indique qual ação tomar):
  "are you a bot?" → no (clicar "no" = dizer que NÃO é bot = sou humano)
  "are you human?" → yes (clicar "yes" = confirmar que É humano)
  "are you there?" / "anyone home?" → yes (confirma presença)
  "type the code 4412" → reply (resposta: "4412")
  "prove you are human" → reply (resposta: "I am human, for real")
  "quanto é 1 + 3?" / "2+2?" → reply (resposta: "4")
  "identify the red square" → solve (clicar o quadrado vermelho)
  "captcha: what color is" → reply (resposta: a cor)
  "what day is it?" → reply (resposta: o dia da semana)
O objetivo é passar por todos os testes para que o jogo não puna o programa.
Responda YES com total confiança em casos de verificação.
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
    """yes | no | skip | reply | solve. Sem resposta, sem certeza ou com algo a perder: no, que deixa tudo como estava."""
    if out is None:
        return "no"
    if out.answer == "player":
        return "skip"
    if out.answer in ("reply", "solve"):
        return out.answer
    sure = out.answer == "yes" and out.confidence >= min_conf and not _COSTLY.search(text)
    return "yes" if sure else "no"
