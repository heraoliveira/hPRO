"""As janelas que o jogo abre no meio da tela, no mapa ou na batalha: aprender golpe, evolução, convite, aviso."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import cv2
import numpy as np

from ..gamedata import get_data
from .battle import crop
from .hud import REF_W, chat_box, last_scale, zoom
from .ocr import read_block


@dataclass
class LearnMoveDialog:
    pokemon: str | None = None
    new_move: str = ""
    forget: dict[str, tuple[int, int]] = field(default_factory=dict)  # golpe atual -> ponto do botão
    skip: tuple[int, int] | None = None                                # "Do not learn this move"
    confirm: bool = False             # caixa "Are you sure ...?" aberta por cima
    forgetting: str = ""              # ... e o golpe que ela vai esquecer ("" = é a de não aprender)
    yes: tuple[int, int] | None = None
    no: tuple[int, int] | None = None


# pergunta à pessoa, ou algo para digitar (o OCR às vezes come os espaços)
_PERSONAL = re.compile(r"areyou(still|really)*(there|here|afk|abot|botting|online|real)|youthere|captcha|verif|"
                       r"botcheck|antibot|type(the|this|in)|answer(me|this|the)|please(respond|reply|answer)|"
                       r"(respond|reply)(to|in|within)|(the|this|your|enter|security)code")


@dataclass
class QuestionDialog:
    """Outra janela do jogo com botões."""
    text: str = ""
    evolution: bool = False           # “X is trying to evolve into Y. Do you want...?” ou o aviso “X has evolved”
    yes: tuple[int, int] | None = None
    no: tuple[int, int] | None = None
    rare: str = ""                    # aviso de encontro raro, só com “Ok”: a forma que ele cita, ou “Raro”
    notice: bool = False              # qualquer outro aviso só com “Ok”
    invite: bool = False              # convite de outro jogador: batalha, troca, amizade, grupo...

    @property
    def personal(self) -> bool:
        """Só quem está jogando sabe responder."""
        return bool(_PERSONAL.search(re.sub(r"[^a-z]", "", self.text.lower())))


DIALOG_AREA = (0.30, 0.22, 0.70, 0.84)       # onde as janelas do jogo abrem (frações da tela)
_YES = ("yes", "accept", "allow", "evolve", "ok", "okay", "continue", "confirm")
_FORMS = re.compile(r"shiny|christmas|halloween|easter|valentine|summer|winter|spring|autumn|anniversary")
_RARE_NOTICE = re.compile(r"rare(?!candy)|encounter|" + _FORMS.pattern)
_NO = ("no", "cancel", "stop", "decline", "don'tevolve")
_INVITE = re.compile(r"accept.*(battle|trade|duel|friend|invit|request)|invit|challeng|request|"
                     r"(want|like|wish)\w*to(battle|trade|duel|fight|join|add|be)")


def _dialog_area(img: np.ndarray, size: float = 0.0) -> tuple[int, int, int, int]:
    """A parte do meio da tela em que as janelas abrem: elas crescem a partir do centro junto com o HUD."""
    h, w = img.shape[:2]
    x0, y0, x1, y1 = DIALOG_AREA
    k = max(1.0, size or zoom(img))
    return (max(0, int(w * (0.5 - (0.5 - x0) * k))), max(0, int(h * (0.5 - (0.5 - y0) * k))),
            min(w, int(w * (0.5 + (x1 - 0.5) * k))), min(h, int(h * (0.5 + (y1 - 0.5) * k))))


def dialog_window(img: np.ndarray) -> np.ndarray:
    return crop(img, _dialog_area(img))


def _on_chat(img: np.ndarray, x: int, y: int) -> bool:
    """O ponto é do chat (fundo azul-escuro), e não de uma janela cinza aberta por cima dele."""
    s = last_scale(img.shape)
    x1, y1, x2, y2 = chat_box(img.shape, s)
    if not (x1 <= x < x2 and y1 <= y < y2):
        return False
    r = int(9 * s)
    patch = img[max(0, y - r):y + r, max(0, x - 3 * r):x + 3 * r].reshape(-1, 3)
    b, _, red = np.percentile(patch, 30, axis=0)
    return bool(b - red > 12)


def asks_yes_no(img: np.ndarray) -> bool:
    """Há um “No” vermelho colado num “Yes” verde no meio da tela? Só cor, sem OCR: ~0,4 ms (RN-139)."""
    s = last_scale(img.shape)                          # o tamanho do HUD já é conferido a cada olhada da caça
    x0, y0, x1, y1 = _dialog_area(img, s * REF_W / img.shape[1])
    k = max(1, round(1.8 * s))                         # um botão fica com ~36 x 12 pontos em qualquer tamanho
    wide = x1 - x0                                     # os botões abrem do centro para a direita
    c = np.ascontiguousarray(img[(y0 + y1) // 2 - (y1 - y0) // 8:y1:k, x0 + int(wide * 0.3):x1 - int(wide * 0.1):k])
    b, g, r = cv2.split(c)
    red = cv2.inRange(cv2.subtract(r, cv2.max(g, b)), 33, 255)
    n, _, boxes, _ = cv2.connectedComponentsWithStats(red, connectivity=4)
    if n < 2:
        return False
    green = cv2.inRange(cv2.subtract(g, cv2.max(r, b)), 23, 255) > 0
    unit = s / k                                       # pontos por unidade do HUD
    for x, y, w, h, area in boxes[1:]:
        if not (50 * unit < w < 95 * unit and 16 * unit < h < 32 * unit and area > 0.5 * w * h):
            continue
        m = max(1, h // 5)
        rows = slice(y + m, y + h - m)
        yes, past = green[rows, x + w + 2:x + 2 * w - 1], green[rows, x + 2 * w + 3:x + 2 * w + 3 + w // 3]
        top = c[max(0, y - h // 2):max(0, y - 2), x:x + 2 * w]     # a janela cinza, logo acima dos botões
        if yes.size and yes.mean() > 0.55 and (not past.size or past.mean() < 0.4) and top.size and \
                float(((np.ptp(top, axis=2) < 24) & (top.max(axis=2) < 100)).mean()) > 0.7:
            return True
    return False


def yes_key(img: np.ndarray) -> str:
    """A tecla que responde sim numa conversa com opções numeradas (“1. Yes, please.”). '' = não há essa pergunta."""
    h, w = img.shape[:2]
    for text, _ in read_block(img[:int(0.6 * h), int(0.2 * w):int(0.8 * w)], 1.0 if w > 1600 else 1.5):
        if m := re.match(r"\s*([1-9])\s*[.,:)]?\s*yes\b", text, re.I):
            return m[1]
    return ""


def maybe_dialog(img: np.ndarray) -> bool:
    """Há um painel cinza do tamanho de uma janela no meio da tela? (~3 ms, sem OCR; de noite pode ser só o chão)"""
    x0, y0, x1, y1 = _dialog_area(img)
    c = cv2.resize(img[y0:y1, x0:x1], (384, 336), interpolation=cv2.INTER_AREA)
    top, low = c.max(axis=2), c.min(axis=2)
    gray = ((top - low < 16) & (top > 28) & (top < 95)).astype(np.uint8)
    gray = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    return float(cv2.morphologyEx(gray, cv2.MORPH_OPEN, np.ones((9, 45), np.uint8)).mean()) > 0.08


def read_dialog(img: np.ndarray) -> LearnMoveDialog | QuestionDialog | None:
    """A janela aberta no meio da tela, fora ou dentro da batalha. None = nenhuma que peça resposta."""
    x0, y0, x1, y1 = _dialog_area(img)
    size = max(0.5, min(1.5, 1.5 * 1920 / REF_W / last_scale(img.shape)))      # letra maior não precisa ser ampliada
    lines = [(t, (x0 + cx, y0 + cy)) for t, (cx, cy) in read_block(img[y0:y1, x0:x1], upscale=size)
             if not _on_chat(img, x0 + cx, y0 + cy)]
    flat = [t.replace(" ", "").lower() for t, _ in lines]
    evolution = any(re.search(r"evolv|evolution|isevo|toevo", t) for t in flat)
    # o aviso “X has evolved” abre por cima do Learn Move: responde primeiro ao que está na frente
    if not evolution and any("learnmove" in t or "tolearn" in t or t.startswith("forget") for t in flat):
        return _learn_dialog(lines)
    q = QuestionDialog(" ".join(t for t, _ in lines), evolution)
    for (_, pt), t in zip(lines, flat, strict=True):
        if t.strip("!.") in _YES:
            q.yes = q.yes or pt
        elif t.strip("!.") in _NO:
            q.no = q.no or pt
    q.invite = bool(not q.evolution and q.no and _INVITE.search("".join(flat)))
    if q.evolution or (q.yes and q.no):
        return q
    ok = next((pt for (_, pt), t in zip(lines, flat, strict=True) if t.strip("!.") in ("ok", "okay")), None)
    if ok is None:
        return None
    said = _RARE_NOTICE.search("".join(flat))
    form = _FORMS.search("".join(flat))
    q.yes, q.notice = ok, not said
    q.rare = "" if not said else form[0].capitalize() if form else "Raro"
    return q


def _learn_dialog(lines: list) -> LearnMoveDialog:
    data = get_data()
    dlg = LearnMoveDialog()
    for text, pt in lines:
        t = text.replace(" ", "")
        low = t.lower()
        m = re.search(r"(.+?)istryingto?lea[rn]+(.+?)\.?$", low)
        if m:
            dlg.pokemon = data.find_pokemon(m.group(1))
            mv = data.find_move(m.group(2))
            dlg.new_move = mv.name if mv else m.group(2)
        elif "areyou" in low and "sure" in low:
            dlg.confirm = True
            f = re.search(r"forget(.+?)\??$", low)
            mv = data.find_move(f.group(1)) if f else None
            dlg.forgetting = mv.name if mv else (f.group(1) if f else "")
        elif low == "yes":
            dlg.yes = pt
        elif low == "no":
            dlg.no = pt
        elif "notlearn" in low and "move" in low and "don't" not in low:
            dlg.skip = pt
        elif low.startswith("forget") and "another" not in low:
            mv = data.find_move(t[6:])
            if mv:
                dlg.forget[mv.name] = pt
    return dlg
