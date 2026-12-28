"""Conversa com ela pelo Telegram, com a IA do próprio PC (RN-159).

O modelo só vê os números que o hPRO já contou e só responde texto. Se ela pediu uma ação, ele diz qual comando seria;
quem confere, pergunta a ela e faz é o hPRO."""
from __future__ import annotations

from dataclasses import dataclass

from .client import OllamaClient
from .schemas import _enum, _obj, _str

NONE = "nenhum"
FACTS, QUESTION, TURN = 4500, 500, 200       # letras: tudo tem de caber na memória do modelo (4096 tokens)
TURNS = 2                                    # perguntas anteriores que ele lembra

SYSTEM = """Você é o hPRO, o programa que caça Pokémon sozinho no jogo Pokémon Revolution Online para a dona dele, a
Hera. Ela está longe do computador e conversa com você pelo celular. Responda em português do Brasil, com carinho e em
poucas frases, sem markdown. Responda somente com o JSON pedido."""

PROMPT = """O QUE VOCÊ SABE AGORA (tudo contado pelo programa; é a única fonte de números):
{facts}

COMANDOS QUE EXISTEM:
{commands}

{history}ELA DISSE: {question}

reply = a sua resposta. Sobre a caça, use só os dados acima; se não estiver lá, diga que não sabe. Não invente números,
Pokémon nem horários, e não diga que fez alguma coisa: você não faz nada sozinho.
command = o comando que faz o que ela PEDIU para fazer, ou "nenhum" se ela só perguntou ou conversou.
arg = o que vai depois do comando (por exemplo "às 22:00", "10" ou "pikachu"), ou vazio."""


@dataclass
class Reply:
    text: str
    command: str = ""
    arg: str = ""


def ask(client: OllamaClient, question: str, facts: str, commands: dict[str, str],
        history: list[tuple[str, str]] = ()) -> Reply:
    names = (NONE, *commands)
    schema = {"type": "object", "required": ["reply", "command", "arg"], "properties": {
        "reply": {"type": "string"}, "command": {"type": "string", "enum": list(names)}, "arg": {"type": "string"}}}
    past = "".join(f"ANTES ELA DISSE: {q[:TURN]}\nVOCÊ RESPONDEU: {a[:TURN]}\n" for q, a in history[-TURNS:])
    d = _obj(client.chat("conversa", PROMPT.format(
        facts=facts[:FACTS], commands="\n".join(f"{k}: {v}" for k, v in commands.items()),
        history=past + "\n" * bool(past), question=question[:QUESTION]), None, schema, SYSTEM, num_predict=350))
    command = _enum(d, "command", names)
    return Reply(_str(d, "reply", 1500), "" if command == NONE else command, _str(d, "arg", 60, required=False))
