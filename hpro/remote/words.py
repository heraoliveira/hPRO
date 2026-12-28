"""O que ela escreveu: qual painel, qual ordem, ou só conversa."""
from __future__ import annotations

import re
import time
import unicodedata

# painéis, na ordem do menu “/” do Telegram
PANELS = {"menu": "Tudo o que dá para fazer", "caca": "Como está a caça agora", "controle": "Pausar, parar, curar…",
          "achados": "Raros e capturas", "captura": "O que capturar e quantas bolas", "limites": "Quando parar sozinho",
          "avisos": "O que chega aqui sem você pedir", "sistema": "Versão, registro e atualização",
          "ajuda": "O que você pode escrever"}
# ordens, por assunto: é assim que a ajuda mostra
ORDERS = {
    "🎮 Controle": {"pausar": "pausa até você mandar voltar", "continuar": "volta a caçar, ou começa",
                    "parar": "para já", "curar": "vai ao Pokécenter agora", "reabrir": "fecha e abre o jogo"},
    "🎯 Captura": {"capturar": "marca um Pokémon: capturar pikachu", "naocapturar": "desmarca: naocapturar pikachu",
                   "bolas": "máximo por batalha: bolas 10"},
    "⏰ Limites": {"parar": "com hora: parar às 22h, parar em 2h, parar nunca",
                  "batalhas": "para depois de N na sessão: batalhas 500",
                  "minutos": "para depois de N na sessão: minutos 240"},
    "🧰 Sistema": {"atualizar": "instala a versão nova do hPRO"}}
VIEWS = {"raros": "os raros que apareceram", "capturas": "o que foi capturado",
         "registro": "as últimas linhas do registro"}
KNOWN = {*PANELS, *VIEWS, *(k for group in ORDERS.values() for k in group)}
LOOK = {*PANELS, *VIEWS}                          # só olham: valem mesmo atrasados
ALIASES = {"start": "menu", "inicio": "menu", "painel": "menu", "status": "caca", "help": "ajuda", "comandos": "ajuda",
           "iniciar": "continuar", "retomar": "continuar", "comecar": "continuar", "pausa": "pausar", "shiny": "raros",
           "shinies": "raros", "raro": "raros", "ultimas": "registro", "alvos": "captura", "alvo": "captura",
           "limite": "limites", "aviso": "avisos"}
NUMBERS = {"bolas": ("catch.max_balls", 1, 99), "batalhas": ("safety.max_battles", 0, 100000),
           "minutos": ("safety.max_minutes", 0, 10000)}        # os mesmos limites dos campos do HUD
WITH_REST = {"capturar", "naocapturar", "parar", *NUMBERS}     # os outros não têm nada depois do nome
YES = {"sim", "s", "ss", "ok", "pode", "isso", "claro", "faz", "faca", "confirmo", "quero"}


def plain(text: str) -> str:
    """Minúsculas e sem acento."""
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))


def clock(rest: str, now: float | None = None) -> str:
    """“as 22h”, “22:30”, “em 2h”, “em 90 min”: a hora do relógio. '' = não entendi."""
    if m := re.fullmatch(r"(?:em|daqui a|dentro de)\s*(?:(\d{1,2})\s*(?:horas?|hs?)(?:\s*e)?)?\s*"
                         r"(?:(\d{1,4})\s*(minutos?|mins?|m)?)?", rest):
        mins = 60 * int(m[1] or 0) + int(m[2] or 0)
        if not 1 <= mins < 24 * 60 or m[2] and not m[1] and not m[3]:       # “em 2”: 2 o quê?
            return ""
        return time.strftime("%H:%M", time.localtime((now or time.time()) + 60 * mins))
    m = re.fullmatch(r"(?:as|a)?\s*(\d{1,2})(?:\s*(?:horas?|hs?|:)\s*(\d{2})?)?\s*(?:min)?", rest)
    if not m or int(m[1]) > 23 or int(m[2] or 0) > 59:
        return ""
    return f"{int(m[1]):02d}:{m[2] or '00'}"


def parse(text: str) -> tuple[str, str]:
    """(painel ou ordem, resto) de “/pausar”, “⏸ Pausar” ou “não capturar pikachu”. ('', '') = é conversa.

    Frase que só começa com o nome de uma ordem (“continuar é seguro?”) também é conversa: não vira ordem."""
    words = re.sub(r"\bnao[\s_]+capturar\b", "naocapturar", re.sub(r"@\w+", "", plain(text)))
    m = re.search(r"[a-z]+", words)
    if not m:
        return "", ""
    name, rest = ALIASES.get(m[0], m[0]), words[m.end():].strip()
    if not text.lstrip().startswith("/"):
        rest = rest.rstrip(" .!")
        if rest and (name not in WITH_REST or name in NUMBERS and not rest.isdigit()
                     or name == "parar" and rest not in ("agora", "ja", "nunca") and not clock(rest)):
            return "", ""
    return (name, rest) if name in KNOWN else ("", "")


def says_yes(text: str) -> bool:
    said = re.sub(r"[^a-z ]", "", plain(text)).split()
    return bool(said) and said[0] in YES and len(said) <= 3
