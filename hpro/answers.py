"""O que responder a quem falou com ela, só com o que o hPRO já sabe (RN-185). Sem IA, sem tela e sem estado.

Três saídas: ANSWERED (há uma resposta certa), NEEDS_AI (é uma pergunta simples que as regras não conhecem) e IGNORE."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from .contact import PLAYER, Contact, same_name

ANSWERED, NEEDS_AI, IGNORE = "ANSWERED", "NEEDS_AI", "IGNORE"
MOST = 70                         # letras de uma resposta: digitar isso leva uns 10 segundos
ASKED = 160                       # pergunta mais comprida que isso não é uma pergunta simples


@dataclass(frozen=True)
class Verdict:
    result: str
    text: str = ""                   # a resposta, se ANSWERED
    why: str = ""                    # por que ficou sem resposta
    hers: bool = False               # só ela pode decidir: vale avisar no registro
    lang: str = "en"


@dataclass(frozen=True)
class Facts:
    """O que o bot sabe agora. Só o que ele mesmo contou ou o que ela configurou."""
    fishing: bool = False
    zone: str = ""
    targets: tuple[str, ...] = ()
    uncaught: bool = False           # captura qualquer espécie que ela ainda não tem
    encounters: int = 0
    caught: int = 0
    rares: int = 0
    minutes: int = 0


def fold(text: str) -> str:
    """Minúsculas e sem acento: “Você” → “voce”."""
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))


def bare(text: str, me: str = "") -> str:
    """Só letras e números, sem o nome dela: o OCR às vezes come os espaços e troca l, I e 1."""
    t = re.sub(r"[^a-z0-9]", "", fold(text))
    if not me:
        return t
    like = "".join("[li1]" if c in "li1" else "[o0]" if c in "o0" else re.escape(c)
                   for c in re.sub(r"[^a-z0-9]", "", fold(me)))
    return re.sub(like, "", t)


# ---------------------------------------------------------------- o que fica para ela
# querem saber se há alguém ali, ou se é um programa: só ela responde, nunca o bot nem a IA
CHECK = re.compile(r"bot(?!h|tom|tle)|macro|script|cheat|hack|autohunt|autofarm|automati|afk|human|realperson|"
                   r"pessoa(real|deverdade)|anyone(there|here|home)|alguemai|captcha|(say|type|write)(some|any)?(thing|hi|"
                   r"hello|yes|the|this)|(diga|digite|escreva|fala)(algo|oi|sim|alguma)|prove|prova(que|r)|report|denunci|"
                   r"banned|gamemaster|moderator|staff|atyourkeyboard|autoclick|jail|awake|acordad[oa]|(you|u|vc|voce)(e|eh)?(real|alive|ok)$|"
                   r"what(colou?r|day|time|year)|que(cor|dia|horas)|(walk|mov)(e|ing)?like|paying?attention|prestandoatencao")
_SUM = re.compile(r"\d\s*[-+x*/]\s*\d|\b(plus|minus|times|mais|menos|vezes)\s+\d")       # “2+2?” é uma verificação
# trocas, convites, favores e compromissos: mexem com itens, Pokémon ou tempo dela
DEAL = re.compile(r"trade|troca|sell|vend[eo]|vender|buy|compra|price|preco|quanto(custa|vale)|howmuch|offer|oferta|"
                  r"auction|leilao|wt[sb]|swap|pvp|duel|batalha(comigo|contra)|battle(me|with)|fight|guild|party|join|"
                  r"invite|convid|convite|friendrequest|befriend|bemyfriend|add(me|you)|adiciona|amizade|give|lend|borrow|"
                  r"empresta|medaum|doa(r|cao)|money|dinheiro|help|ajud|follow|meet|comehere|vemaqui")
# dados dela
PRIVATE = re.compile(r"discord|whatsapp|whatszap|zapzap|instagram|facebook|telegram|phone|telefone|password|senha|"
                     r"mail|account|suaconta|howold|suaidade|quantosanos|realname|nomereal|seunome|yourname|"
                     r"youfrom|deondevoce|(do)?youlive|voce?mora|gender|http|www|dotcom")

# ---------------------------------------------------------------- o que as regras sabem responder
_U = r"(are|r)?(you|u|ya)?(are)?"
_V = r"(voce|vc|ce|tu)?(esta|ta|tas)?"
_END = r"(xd|lol|(ha)+|k+)?"
_HUNT = r"(hunting|lookingfor|looking|searching|catching|farming|after|seeking)"
_CACA = r"(cacando|procurando|farmando|capturando|atrasde)"

# (assunto, em inglês, em português). Cumprimento, obrigado… só se for a mensagem inteira
_WHOLE = (
    ("hi", r"hi+|hello+|hey+|yo|gm|goodmorning|goodafternoon|goodevening", r"oi+|ola|eai|opa|bomdia|boatarde|boanoite"),
    ("thanks", r"(ty|tysm|thanks|thankyou|thx)(so|very)?(much)?", r"(muito)?(obrigad[oa]|brigad[oa]|vlw|valeu)"),
    ("gz", r"gz|grats|gratz|congrats|congratulations|gl|goodluck", r"parabens|boasorte"),
    ("bye", r"bye+|cya|seeya|gn|goodnight", r"tchau|flw|falou|atemais"),
)
_ASKS = (
    ("target", rf"what(poke(mon)?|mons?|shiny|species)?{_U}(trying(to|2))?({_HUNT}|catch$|hunt$)|^{_HUNT}what",
     rf"(?<!por)(que|q|qual)(poke(mon)?|shiny)?{_V}{_CACA}|{_CACA}o?(que|q|qual)$"),
    ("doing", rf"what{_U}doing|wyd", rf"(?<!por)(que|q){_V}fazendo|fazendoo?(que|q)$"),
    ("where", rf"where{_U}(at|now|rn|hunting)?$|(what|which)(map|route|area|place){_U}(on|at|in|hunting)?$",
     rf"onde{_V}(cacando|agora)?$|(qual|que)(mapa|rota|lugar|area){_V}(cacando)?$"),
    ("rares", r"(any|got|found|get)(a|any)?shin(y|ies)|howmanyshin(y|ies)",
     r"(algum|achou|pegou|veio|saiu|quantos)(algum|um)?shin(y|ies)"),
    ("caught", r"howmany(poke(mon)?|mons)?(did|have|has)?(you|u)(caught|catch|got)",
     r"quantos(poke(mon)?)?(voce|vc|ce|tu)?(ja)?(capturou|pegou)"),
    ("met", r"howmany(encounters|battles)", r"quant[oa]s(encontros|batalhas)"),
    ("time", rf"howlong(have)?{_U}(been)?(hunting|here|farming|fishing)",
     rf"quantotempo{_V}(cacando|aqui|farmando|pescando|nisso)"),
)
WHOLE = tuple((k, re.compile(f"(?:{en}){_END}"), re.compile(f"(?:{pt}){_END}")) for k, en, pt in _WHOLE)
ASKS = tuple((k, re.compile(en), re.compile(pt)) for k, en, pt in _ASKS)
_ASKING = ("what", "where", "when", "why", "who", "which", "how", "do", "does", "did", "is", "are", "can", "quem",
           "qual", "quando", "como", "onde", "porque", "quanto", "quantos", "quantas", "oq")
_PT = re.compile(r"\b(voce|vc|que|qual|onde|como|quando|porque|pq|nao|sim|uma?|esta|ta|tem|para|pra|isso|aqui|meu|sabe|"
                 r"oi|ola|quem|quanto|muito|jogo)\b|cao\b")


def _asks(c: Contact, me: str) -> bool:
    """É uma pergunta? Com “?” ou começando como uma (muita gente não põe o sinal)."""
    mine = same_name(me)
    words = [w for w in re.findall(r"[a-z0-9]+", fold(c.text)) if not mine or mine not in same_name(w)]
    return c.asks == "pergunta" or len(words) > 2 and words[0] in _ASKING \
        or words[:2] == ["o", "que"]


def language(text: str) -> str:
    return "pt" if _PT.search(fold(text)) else "en"


def _found(t: str) -> tuple[str, str]:
    """(assunto, língua) do que as regras conhecem; '' = nenhum."""
    for table, match in ((WHOLE, "fullmatch"), (ASKS, "search")):
        for kind, *ways in table:
            for lang, way in zip(("en", "pt"), ways, strict=True):
                if getattr(way, match)(t):
                    return kind, lang
    return "", ""


def say(kind: str, lang: str, f: Facts) -> str:
    pt = lang == "pt"
    fixed = {"hi": ("hi", "oi"), "thanks": ("np", "de nada"), "gz": ("ty", "vlw"), "bye": ("bye", "flw"),
             "unknown": ("not sure, sorry", "nao sei, desculpa")}
    if kind in fixed:
        return fixed[kind][pt]
    doing = ("fishing", "pescando") if f.fishing else ("hunting", "cacando")
    if kind == "target":
        if f.targets:
            more = len(f.targets) - 3
            return ", ".join(f.targets[:3]) + ((f" e mais {more}" if pt else f" and {more} more") if more > 0 else "")
        if f.uncaught:
            return "qualquer um que eu ainda nao tenho" if pt else "anything i dont have yet"
        return "nada especifico" if pt else "nothing specific"
    if kind == "where":
        return f.zone
    if kind == "doing":
        return doing[pt]
    if kind == "rares":
        if not f.rares:
            return "nenhum nesta sessao" if pt else "none this session"
        return f"{f.rares} shiny ou raro nesta sessao" if pt else f"{f.rares} shiny or rare this session"
    if kind == "caught":
        return f"{f.caught} nesta sessao" if pt else f"{f.caught} this session"
    if kind == "met":
        return f"{f.encounters} nesta sessao" if pt else f"{f.encounters} this session"
    return f"uns {f.minutes} min nesta sessao" if pt else f"about {f.minutes} min this session"


def judge(c: Contact, me: str, facts: Facts) -> Verdict:
    """O que fazer com este contato."""
    t = bare(c.text, me)
    lang = language(c.text)
    if c.who != PLAYER:                              # equipe do jogo ou o próprio jogo: nunca é o bot que responde
        return Verdict(IGNORE, why="é da equipe do jogo" if c.role else "é um aviso do jogo",
                       hers=bool(c.role) and c.to_her)
    if c.where == "janela":
        return Verdict(IGNORE, why="convites e janelas têm regra própria")
    if c.where == "aba":
        return Verdict(IGNORE, why="uma aba não tem mensagem para responder")
    if not (c.to_her and c.sure):
        return Verdict(IGNORE, why="pode não ser com ela")
    if c.asks in ("codigo", "resposta") or CHECK.search(t) or _SUM.search(fold(c.text)):
        return Verdict(IGNORE, why="quer saber se você está aí", hers=True)
    if DEAL.search(t):
        return Verdict(IGNORE, why="troca, convite ou pedido", hers=True)
    if PRIVATE.search(t):
        return Verdict(IGNORE, why="pergunta sobre você", hers=True)
    if c.asks == "acao":
        return Verdict(IGNORE, why="pede que você faça algo", hers=True)
    kind, spoken = _found(t)
    if kind == "hi" and "?" in c.text:               # “hello??” é alguém conferindo se há resposta
        return Verdict(IGNORE, why="quer saber se você está aí", hers=True)
    if kind:
        text = typed(say(kind, spoken, facts))
        if text and len(text) <= MOST:
            return Verdict(ANSWERED, text, lang=spoken)
    if _asks(c, me) and len(t) >= 4 and len(c.text) <= ASKED:
        return Verdict(NEEDS_AI, lang=lang)
    return Verdict(IGNORE, why="não pede resposta")


# ---------------------------------------------------------------- o que pode ser escrito no jogo
_PROMISE = re.compile(r"\b(i ?ll|will|gonna|promise|later|vou|prometo|depois|"
                      r"(just|already) (caught|sent|gave|bought|sold)|acabei de)\b")
_OK = re.compile(r"[a-z0-9][a-z0-9 ,.]*")


def typed(text: str) -> str:
    """O texto só com as teclas que saem iguais em qualquer teclado. '' = não dá para escrever.

    Começa sempre por letra ou número: nada vira comando do jogo."""
    t = re.sub(r"[!?:;()'’\"“”]", "", fold(text)).replace("-", " ").replace("_", " ")
    t = " ".join(t.split()).strip(" ,.") if "\n" not in text.strip() else ""
    return t if _OK.fullmatch(t) else ""


def problem(reply: str, known: str) -> str:
    """Por que esta resposta da IA não pode ir para o chat; '' = pode. `known`: o que ela podia saber."""
    if not reply:
        return "vazia, em mais de uma linha ou com letras que não dá para digitar"
    if len(reply) > MOST:
        return f"passa de {MOST} letras"
    t = bare(reply)
    if CHECK.search(t) or DEAL.search(t) or PRIVATE.search(t):
        return "fala de um assunto que é só dela"
    if _PROMISE.search(reply):
        return "promete ou diz que fez algo"
    if extra := set(re.findall(r"\d+", reply)) - set(re.findall(r"\d+", known)):
        return f"traz um número que ninguém contou ({', '.join(sorted(extra))})"
    from .gamedata import get_data
    said = set(re.findall(r"[a-z]+", fold(known)))
    if extra := [w for w in re.findall(r"[a-z]{3,}", reply) if w in get_data().pokemon and w not in said]:
        return f"traz um Pokémon que ninguém citou ({', '.join(extra)})"
    return ""


def to(name: str, text: str) -> str:
    """Num canal aberto a resposta diz para quem é."""
    who = typed(name) if re.fullmatch(r"[A-Za-z0-9]+", name) else ""
    return f"{who}, {text}" if who else text


def same_person(a: Contact, b: Contact) -> bool:
    return same_name(a.name) == same_name(b.name)
