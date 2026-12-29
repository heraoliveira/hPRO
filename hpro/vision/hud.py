"""O HUD do jogo no mapa: que tamanho ele tem agora, onde está cada parte e o HP da equipe.

O tamanho é escolha dela (Options → GUI Scale). Tudo cresce na mesma proporção, preso ao canto da tela em que fica,
então basta descobrir um número: quantos pixels vale uma unidade das medidas daqui (RN-133). Quem o entrega é o painel
da equipe: os selos amarelos “HP” ficam sempre no mesmo desenho, um por Pokémon."""
from __future__ import annotations

import re

import cv2
import numpy as np

REF_W = 1456                 # largura da tela em que as medidas foram tiradas (com o HUD no menor tamanho)
TAG = (45.0, 52.0)           # selo “HP”: x, e y da linha do primeiro e distância até o próximo
FIRST, STEP = 29.6, 41.0
SLOTS = 6
STATUS_HUES = (("brn", 4, 17), ("par", 17, 36), ("frz", 85, 125), ("psn", 125, 162))     # cor do fundo do selo
TAG_DIFF = 28.0              # quanto dois desenhos do mesmo nome diferem, no máximo, na largura de uma letra
_known: dict[tuple[int, int], float] = {}      # {tamanho da tela: escala}: confere antes de procurar de novo

Box = tuple[int, int, int, int]


def _yellow(bgr: np.ndarray) -> np.ndarray:
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    return ((hsv[..., 0] > 12) & (hsv[..., 0] < 30) & (hsv[..., 1] > 170) & (hsv[..., 2] > 100)).astype(np.uint8)


def _fits(total: np.ndarray, s: float) -> float:
    """Quanto os selos caem no lugar com esta escala (0 = nem o primeiro)."""
    h, w = total.shape[0] - 1, total.shape[1] - 1

    def share(x1: float, y1: float, x2: float, y2: float) -> float:
        a, b, c, d = round(x1 * s), round(y1 * s), round(x2 * s), round(y2 * s)
        if c <= a or d <= b or c > w or d > h:
            return 0.0
        return float(total[d, c] - total[b, c] - total[d, a] + total[b, a]) / ((c - a) * (d - b))
    score = 0.0
    for i in range(SLOTS):
        y = FIRST + STEP * i
        tag = share(TAG[0], y - 2, TAG[1], y + 2)
        around = max(share(TAG[0] - 5, y - 2, TAG[0] - 2, y + 2), share(TAG[0], y - 8, TAG[1], y - 5),
                     share(TAG[0], y + 6, TAG[1], y + 9))
        if tag < 0.3 or around > 0.5 * tag:
            if i == 0:
                return 0.0
            break                                    # a equipe não tem buracos
        score += tag - around
    return score


def _on_card(img: np.ndarray, s: float) -> bool:
    """O selo está num cartão do painel? O fundo dele é cinza e escuro; um risco amarelo do cenário, não."""
    spot = img[int((FIRST - 3) * s):int((FIRST + 3) * s) + 1, int(100 * s):int(106 * s)]
    if spot.size == 0:
        return False
    top = spot.max(axis=2)
    return float(np.median(top - spot.min(axis=2))) < 40 and float(np.median(top)) < 110


def hud_scale(img: np.ndarray) -> float | None:
    """Pixels por unidade do HUD nesta tela. None = o painel da equipe não está à vista (entrada, carregando)."""
    h, w = img.shape[:2]
    base = w / REF_W
    side = img[:min(h, int(250 * 4.4 * base)), :min(w, int(60 * 4.4 * base))]
    total = cv2.integral(_yellow(side))
    last = _known.get((h, w))
    if last and _fits(total, last) > 0.42 and _on_card(img, last):
        return last
    sizes = np.geomspace(0.72 * base, 4.2 * base, 260)
    scores = np.array([_fits(total, s) for s in sizes])
    if scores.max() < 0.42:
        return None
    good = np.nonzero(scores >= 0.92 * scores.max())[0]      # os vizinhos também servem: fica no meio deles
    best = int(scores.argmax())
    s = float(np.mean(sizes[[i for i in good if abs(i - best) <= 6]]))
    if not _on_card(img, s):
        return None
    _known[(h, w)] = s
    return s


def last_scale(shape: tuple[int, ...]) -> float:
    """A última escala vista numa tela deste tamanho (sem nenhuma, a menor do jogo)."""
    return _known.get((shape[0], shape[1]), shape[1] / REF_W)


def zoom(img: np.ndarray) -> float:
    """Quantas vezes o HUD está maior que o menor tamanho dele."""
    return (hud_scale(img) or last_scale(img.shape)) / (img.shape[1] / REF_W)


def last_zoom(shape: tuple[int, ...]) -> float:
    """Como `zoom`, sem medir de novo: a última vez que se viu o HUD numa tela deste tamanho."""
    return last_scale(shape) / (shape[1] / REF_W)


def slot_box(i: int, s: float) -> Box:
    """O cartão do Pokémon `i` no painel da equipe."""
    y = (FIRST - 21 + STEP * i) * s
    return int(12 * s), int(y), int(108 * s), int(y + 34 * s)


def name_box(i: int, s: float) -> Box:
    y = (FIRST - 15 + STEP * i) * s
    return int(51 * s), int(y), int(108 * s), int(y + 12 * s)


def chat_box(shape: tuple[int, ...], s: float) -> Box:
    h, w = shape[:2]
    return max(0, int(w - 316 * s)), max(0, int(h - 151 * s)), w - int(4 * s), h - int(19 * s)


def party_status(img: np.ndarray) -> dict[int, str]:
    """Quem está com status, pelo selo em cima do nome: {lugar: par | psn | slp | brn | frz | outro}."""
    s = hud_scale(img)
    out: dict[int, str] = {}
    for i, hp in enumerate(party_hp(img)):
        if not hp:                                   # lugar vazio, ou desmaiado: item de status não resolve
            continue
        y = FIRST + STEP * i
        tag = img[int((y - 20) * s):int((y - 15) * s), int(45 * s):int(57 * s)]
        hsv = cv2.cvtColor(tag, cv2.COLOR_BGR2HSV)
        if tag.size == 0 or float((hsv[..., 2] > 150).mean()) < 0.45:
            continue
        ground = hsv[(hsv[..., 1] > 90) & (hsv[..., 2] > 140)]       # o fundo do selo, sem as letras brancas
        if len(ground) < 0.15 * hsv[..., 0].size:
            out[i] = "slp"
            continue
        hue = float(np.median(ground[:, 0]))
        out[i] = next((n for n, a, b in STATUS_HUES if a <= hue < b), "outro")
    return out


def _bar_fill(bar: np.ndarray) -> float:
    hsv = cv2.cvtColor(bar, cv2.COLOR_BGR2HSV)
    colored = (hsv[..., 1] > 80) & (hsv[..., 2] > 100) & ((hsv[..., 0] < 90) | (hsv[..., 0] > 160))
    col = colored.mean(axis=0) >= 0.25
    if not col.any():
        return 0.0
    return round(min(1.0, (int(np.nonzero(col)[0].max()) + 1) / col.size), 3)


def party_hp(img: np.ndarray, slots: int = SLOTS) -> list[float | None]:
    """HP (0..1) de cada Pokémon da equipe pelas barras do HUD; None = slot vazio."""
    s = hud_scale(img)
    if s is None:
        return [None] * slots
    out: list[float | None] = []
    for i in range(slots):
        y = FIRST + STEP * i
        tag = img[int((y - 2) * s):int((y + 2) * s), int(TAG[0] * s):int(TAG[1] * s)]
        bar = img[int((y - 2) * s):int((y + 2.5) * s), int(55 * s):int(99 * s)]
        if tag.size == 0 or bar.size == 0 or float(_yellow(tag).mean()) <= 0.12:
            out.append(None)
        else:
            out.append(_bar_fill(bar))
    return out


def place_tag(img: np.ndarray) -> np.ndarray | None:
    """O nome do lugar que o jogo escreve sob o relógio, como desenho (~0,3 ms; não é lido, só comparado).

    None = não está à vista (tela preta entre dois lugares, entrada do jogo)."""
    h, w = img.shape[:2]
    s = last_scale(img.shape)
    spot = img[int(34 * s):int(49 * s), max(0, w - int(132 * s)):w - int(2 * s)]
    if spot.shape[0] < 8 or spot.shape[1] < 40:
        return None
    low = cv2.resize(spot, (260, 30), interpolation=cv2.INTER_AREA).min(axis=2)
    outline = cv2.dilate((low < 70).astype(np.uint8), np.ones((5, 5), np.uint8))       # letra branca de contorno preto
    ink = ((low > 150) & (outline > 0)).astype(np.float32)
    return cv2.GaussianBlur(ink, (3, 3), 0) if 60 < ink.sum() < 2500 else None


def place_name(img: np.ndarray) -> str:
    """O mesmo nome, lido (“Cerulean City”). '' = não deu."""
    from .ocr import read_line
    h, w = img.shape[:2]
    s = last_scale(img.shape)
    text = read_line(img[int(33 * s):int(50 * s), max(0, w - int(150 * s)):w - int(2 * s)], upscale=2.0, detect=True)
    text = re.sub(r"(?<=[a-z])(?=\d)", " ", text)           # “Route4”
    return " ".join(text.split()) if sum(c.isalpha() for c in text) >= 4 else ""


def same_tag(a: np.ndarray, b: np.ndarray) -> bool:
    """É o mesmo nome? “Mt. Moon B1F” e “Mt. Moon B2F” só mudam em uma letra: vale o pior trecho, não a média."""
    moved = (np.abs(a - np.roll(b, (dy, dx), (0, 1))).sum(axis=0) for dx in (-1, 0, 1) for dy in (-1, 0, 1))
    return min(float(np.convolve(m, np.ones(16), "valid").max()) for m in moved) < TAG_DIFF
