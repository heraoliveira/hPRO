"""Alguém falou com ela? Entende uma linha do chat, uma janela ou uma aba: quem fala e o que pede (RN-171).

Trabalha com o texto que já foi lido por outro motivo, sem OCR, IA nem captura a mais."""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from difflib import SequenceMatcher, get_close_matches
from functools import lru_cache
from pathlib import Path

CHANNELS = ("All", "Trade", "Battle", "Other", "Help", "Guild", "Local")
TABS = ("local", "all", "brasil", "trade", "battle", "other", "help", "guild", "support")      # não são pessoas
STAFF, PLAYER, GAME = "equipe", "jogador", "jogo"

_TS = re.compile(r"^\s*\[?(\d{1,2}):?(\d{2})(?::?(\d{2}))?[\])]?\s*")
_CHANNEL = r"\(\s*(?P<channel>[A-Za-z0-9 ]{2,20})\s*\)?\s*"
_ROLE = (r"(?P<role>game\s*master|gm|administrator|admin|adm|trade\s*mod(?:erator)?|moderator|mod|developer|dev|staff|"
         r"community\s*coordinator|cc)")
_TAG = re.compile(r"^[\[(<{|]\s*" + _ROLE + r"\s*[\])>}|]\s*", re.I)
_SAID = re.compile(r"^(?P<name>[A-Za-z0-9_]{2,20})\s*(?P<whisper>whispers?|(?:to|para)\s+you)?\s*:\s*(?P<text>.*)$",
                   re.I)
_FROM = re.compile(r"^(?:\[?pm\]?|from|de)\s+(?P<name>[A-Za-z0-9_]{2,20})\s*:\s*(?P<text>.*)$", re.I)
_INSIDE = re.compile(r"(?<![\])])\s(?=(?:\[?\d{1,2}:\d{2}:\d{2}[\])]\s*)?\((?:" + "|".join(CHANNELS) +
                     r")\)\s*\w{2,20}\s*:)")
_WIDE = str.maketrans("（）：［］", "():[]")             # o OCR às vezes usa a pontuação chinesa
_ROUTINE = re.compile(r"younolongerafk|youare(no|now)\w*afk|encountered|youhaveused|welcometopokemonrev")

# o que cada mensagem pede (o OCR às vezes come os espaços)
_CODE = re.compile(r"captcha|verif|botcheck|antibot|type(the|this|in)|(the|this|your|enter|security|a)code|"
                   r"(digite|escreva)(o|a|isso|esse)|codigo|código")
_REPLY = re.compile(r"areyou(still|really)*(there|here|afk|abot|botting|online|real)|youthere|"
                    r"answer(me|this|the)|please(respond|reply|answer)|(respond|reply)(to|in|within)|"
                    r"(voce|você|vc|ce|tu)(esta|está|ta|tá)(ai|aí|on|online|afk)|(me)?respond[ae]")
_ORDER = re.compile(r"\b(stop|move|come|follow|go to|wait|leave|pare|para|venha|vem|siga|saia|espere)\b")


@dataclass
class Contact:
    where: str                       # chat | janela | aba | privada
    who: str                         # equipe | jogador | jogo
    text: str
    name: str = ""
    role: str = ""                   # cargo de quem é da equipe
    channel: str = ""
    asks: str = ""                   # codigo | resposta | acao | pergunta | "" (nada em especial)
    to_her: bool = True              # False = alguém da equipe falando com todos
    sure: bool = True                # False = pode não ser com ela (alguém por perto, uma aba desconhecida)
    clock: str = ""                  # a hora que o chat mostra, “102833”
    at: float = field(default_factory=time.time, compare=False)
    outcome: str = field(default="", compare=False)      # o que se fez com ele (RN-185); "" = ainda nada


def squash(text: str) -> str:
    return re.sub(r"[^a-zà-ú0-9]", "", text.lower())


def same_name(name: str) -> str:
    """O nome sem o que o OCR troca: l, I e 1; O e 0."""
    return re.sub(r"[^a-z0]", "", name.lower().replace("1", "l").replace("i", "l").replace("o", "0"))


def what_it_asks(text: str) -> str:
    t = squash(text)
    return "codigo" if _CODE.search(t) else "resposta" if _REPLY.search(t) else \
        "acao" if _ORDER.search(text.lower()) else "pergunta" if "?" in text else ""


@lru_cache(maxsize=1)
def _team() -> dict[str, str]:
    raw = json.loads((Path(__file__).parent / "data" / "equipe.json").read_text("utf-8"))
    return {same_name(n): role for role, names in raw["cargos"].items() for n in names}


def staff_role(name: str) -> str:
    """O cargo de quem está na lista pública da equipe; '' = não está."""
    return _team().get(same_name(name), "")


def mentions(text: str, me: str) -> bool:
    """O texto traz o nome dela, inteiro ou o começo dele (“hera” para Heraoliveira)?"""
    mine = same_name(me)
    return bool(mine) and any(len(w) >= 4 and (mine.startswith(w) or mine in w)
                              for w in map(same_name, re.findall(r"\w+", text)))


def routine(text: str) -> bool:
    """Aviso de todo dia do jogo (a vara usada, AFK, um encontro): não é ninguém falando com ela."""
    return bool(_ROUTINE.search(squash(text)))


def split(line: str) -> list[str]:
    """Uma leitura às vezes junta duas mensagens na mesma linha."""
    return [p.strip() for p in _INSIDE.split(line) if p.strip()]


def from_chat(line: str, me: str) -> Contact | None:
    """O contato numa mensagem do chat; None = conversa dos outros, anúncio ou algo que ela mesma escreveu."""
    line = line.translate(_WIDE)
    ts = _TS.match(line)
    clock = "".join(g or "00" for g in ts.groups()).zfill(6) if ts else ""
    rest, channel = re.sub(r"^1(?=\()", "", line[ts.end():]) if ts else line, ""      # “]” lido como 1
    if routine(rest):
        return None
    tag = _TAG.match(rest)
    if not tag and (m := re.match(_CHANNEL, rest)):
        channel, rest = _channel(m["channel"]), rest[m.end():]
        tag = _TAG.match(rest)
    role = " ".join(tag["role"].split()) if tag else ""
    if tag:
        rest = rest[tag.end():]
    private = _FROM.match(rest) or (channel.lower() == "pm" and _SAID.match(rest)) or None
    m = private or _SAID.match(rest)
    if not m or not m["text"].strip():
        return None
    name, text = m["name"], m["text"].strip()
    if me and same_name(name) == same_name(me):
        return None
    private = bool(private) or bool(m.groupdict().get("whisper"))
    if same_name(name) == same_name("System"):
        return Contact("chat", GAME, text, "System", channel=channel, asks=what_it_asks(text), clock=clock)
    role = role or staff_role(name)
    called = mentions(text, me)
    if not (role or private or called or ts and not channel):
        return None
    return Contact("chat", STAFF if role else PLAYER, text, name, role, "PM" if private else channel,
                   what_it_asks(text), to_her=private or called or not channel,
                   sure=private or bool(role) or same_name(me) in same_name(text),
                   clock=clock)


def from_private(line: str, who: str) -> Contact | None:
    """Uma mensagem da janela “MSG - Fulano”. None = o que ela mesma escreveu."""
    line = line.translate(_WIDE)
    ts = _TS.match(line)
    m = _SAID.match(line[ts.end():]) if ts else None
    if not m or not m["text"].strip() or SequenceMatcher(None, same_name(m["name"]), same_name(who)).ratio() < 0.75:
        return None
    text, role = m["text"].strip(), staff_role(who)
    return Contact("privada", STAFF if role else PLAYER, text, who, role, "PM", what_it_asks(text),
                   clock="".join(g or "00" for g in ts.groups()).zfill(6))


def from_her(line: str, me: str) -> tuple[str, str] | None:
    """(hora, texto) do que ela mesma escreveu na janela “MSG - Fulano”; None = não é dela."""
    line = line.translate(_WIDE)
    ts = _TS.match(line)
    m = _SAID.match(line[ts.end():]) if ts else None
    if not m or not me or SequenceMatcher(None, same_name(m["name"]), same_name(me)).ratio() < 0.75:
        return None
    return "".join(g or "00" for g in ts.groups()).zfill(6), m["text"].strip()


def _channel(read: str) -> str:
    near = get_close_matches(read.strip().replace("1", "l").capitalize(), (*CHANNELS, "Pm"), 1, 0.6)
    return near[0] if near else read.strip()


def from_window(text: str, me: str, buttons: bool, invite: bool = False) -> Contact | None:
    """O contato numa janela do jogo. Sem botões conhecidos, só conta se diz ser da equipe ou pede algo a ela."""
    role = re.search(r"\b" + _ROLE + r"\b", text, re.I)
    asks = what_it_asks(text)
    if role and len(role["role"]) < 5 and not re.search(r"[\[(<]\s*" + role["role"] + r"\s*[\])>]", text, re.I):
        role = None                                          # “gm”, “mod” ou “cc” soltos podem ser qualquer coisa
    if not (role or asks in ("codigo", "resposta") or invite or buttons):
        return None
    m = re.search(r"\(([A-Za-z0-9_]{3,20})\)", text) if invite else None
    return Contact("janela", STAFF if role else PLAYER if invite else GAME, text, m[1] if m else "",
                   " ".join(role["role"].split()) if role else "", asks=asks)


@lru_cache(maxsize=1)
def _tabs() -> set[str]:
    return {same_name(t) for t in TABS}


def from_tab(name: str) -> Contact | None:
    """Uma aba do chat que não é canal: pode ser uma conversa particular que alguém abriu."""
    if len(squash(name)) < 3 or get_close_matches(same_name(name), _tabs(), 1, 0.8):
        return None
    role = staff_role(name)
    return Contact("aba", STAFF if role else PLAYER, f"aba “{name}”", name, role, "PM", sure=bool(role))
