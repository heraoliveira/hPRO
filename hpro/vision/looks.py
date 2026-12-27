"""A aparência de cada espécie, aprendida na caça: um desenho diferente do de sempre é um encontro raro (RN-024).

O jogo não escreve “Christmas” no título nem avisa no chat de um jeito confiável, e a pokébola de “já capturado” vale
para a espécie, não para a forma. O desenho não engana: o do Pokémon normal é sempre o mesmo, de dia ou de noite. A
primeira vez que uma espécie aparece vira a referência; nada vem de fora.

Só se compara o que é comparável: mesmo tamanho de janela (em outro, o desenho cai em outro lugar e com outros pontos) e
mesmo sexo (em algumas espécies macho e fêmea são diferentes)."""
from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from ..files import write_atomic
from .layout import Anchor, Rect

ARENA: Rect = (225, 95, 385, 185)        # onde o adversário fica, com um pedaço de chão à esquerda
SIZE = (320, 180)
BOX = (110, 20, 315, 165)                # nesse recorte, onde está o desenho (x1, y1, x2, y2)
SAME = 0.7                               # nas telas reais, o mesmo desenho dá 0,93 ou mais; outro, 0,20 ou menos
KEEP = 6                                 # aparências guardadas por espécie e sexo
VARIANT = 8                              # vista mais de 1 vez a cada 8 do normal: é só outro desenho normal
_NEAR = 14                               # diferença de cor que ainda é a mesma cor


@dataclass
class Look:
    picture: np.ndarray                  # recorte (BGR)
    mask: np.ndarray                     # onde é o Pokémon
    scale: float                         # tamanho da janela de batalha quando foi visto
    count: int = 0

    def same_size(self, other: Look) -> bool:
        return abs(self.scale - other.scale) <= 0.004

    def likeness(self, other: Look) -> float:
        """0..1: quanto os dois desenhos coincidem, nos dois sentidos (um chapéu a mais também conta)."""
        return min(_found(self, other), _found(other, self))

    def alike(self, other: Look) -> bool:
        return self.same_size(other) and self.likeness(other) >= SAME


def _lab(img: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(np.int16)


def _found(a: Look, b: Look, reach: int = 3) -> float:
    """Parte dos pontos de `a` que estão em `b`, no melhor encaixe, ali ou no ponto vizinho.

    O vizinho conta porque o jogo às vezes põe o mesmo desenho meio ponto ao lado, e as bordas mudam de cor."""
    ys, xs = np.nonzero(a.mask)
    if not len(ys):
        return 0.0
    want, there = _lab(a.picture)[ys, xs], _lab(b.picture)
    r = reach + 1
    hit = np.array([[np.abs(want - there[ys + dy, xs + dx]).max(1) < _NEAR for dx in range(-r, r + 1)]
                    for dy in range(-r, r + 1)])
    return max(float(hit[i - 1:i + 2, j - 1:j + 2].any((0, 1)).mean())
               for i in range(1, 2 * r) for j in range(1, 2 * r))


def take_look(img: np.ndarray, a: Anchor) -> Look | None:
    """O desenho do adversário. None = não está à vista inteiro (animação, janela por cima)."""
    x1, y1, x2, y2 = a.rect(ARENA)
    if x1 < 0 or y1 < 0 or y2 > img.shape[0] or x2 > img.shape[1]:
        return None
    pic = cv2.resize(img[y1:y2, x1:x2], SIZE, interpolation=cv2.INTER_AREA)
    lab = _lab(pic).astype(np.float32)
    ground = np.unique((lab[:, :100].reshape(-1, 3) / 6).round(), axis=0) * 6       # as cores do cenário
    bx1, by1, bx2, by2 = BOX
    part = lab[by1:by2, bx1:bx2]
    far = np.full(part.shape[:2], np.inf, np.float32)
    for color in ground:
        far = np.minimum(far, ((part - color) ** 2).sum(2))
    m = cv2.morphologyEx((far > 14 ** 2).astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(cv2.dilate(m, np.ones((5, 5), np.uint8)))
    h, w = m.shape
    # um pedaço só, longe das bordas: o que encosta nelas é o barranco do fundo ou uma janela do jogo
    inside = [i for i in range(1, n) if stats[i, 1] > 3 and stats[i, 0] > 0 and stats[i, 1] + stats[i, 3] < h
              and stats[i, 0] + stats[i, 2] < w]
    if not inside:
        return None
    best = max(inside, key=lambda i: stats[i, 4])
    m = ((labels == best) & (m > 0)).astype(np.uint8)
    if int(m.sum()) < 250:
        return None
    mask = np.zeros(SIZE[::-1], np.uint8)
    mask[by1:by2, bx1:bx2] = m
    return Look(pic, mask, round(a.scale, 3))


class LookBook:
    """{espécie: aparências}, em calib/aparencias.json. A mais vista é a normal."""

    def __init__(self, path: Path):
        self.path = path
        self.known: dict[str, list[Look]] = {}
        try:
            for name, looks in json.loads(path.read_text("utf-8")).items():
                self.known[name] = [Look(_unpack(k["picture"], cv2.IMREAD_COLOR),
                                         _unpack(k["mask"], cv2.IMREAD_GRAYSCALE),
                                         k["scale"], k["count"]) for k in looks]
        except (OSError, ValueError, KeyError, TypeError, AttributeError, cv2.error):
            self.known = {}                          # não existe ou estragou: aprende de novo

    def _group(self, species: str, sex: str, look: Look) -> list[Look]:
        """O que já se viu desta espécie e sexo, neste tamanho de janela. O que foi guardado sem o sexo só vale se for
        igual: diferente, pode ser apenas o outro sexo."""
        group = [k for k in self.known.get(species + sex, []) if k.same_size(look)]
        return group or [k for k in self.known.get(species, []) if sex and k.alike(look)]

    def likeness(self, species: str, sex: str, look: Look) -> float | None:
        """Quanto se parece com o desenho de sempre. None = não há com o que comparar ainda."""
        group = self._group(species, sex, look)
        return max(group, key=lambda k: k.count).likeness(look) if group else None

    def is_odd(self, species: str, sex: str, look: Look) -> bool:
        """Já se conhece o desenho de sempre, e este não é ele. Sem referência que sirva, não: na dúvida é comum."""
        group = self._group(species, sex, look)
        if not group:
            return False
        usual = max(group, key=lambda k: k.count)
        if usual.alike(look):
            return False
        twin = next((k for k in group if k is not usual and k.alike(look)), None)
        return twin is None or twin.count * VARIANT < usual.count

    def learn(self, species: str, sex: str, look: Look) -> None:
        """Mais um encontro. Quem chama não ensina os que sabe que são raros."""
        all_ = self.known.setdefault(species + sex, [])
        twin = next((k for k in all_ if k.alike(look)), None)
        if twin is not None:
            twin.count += 1
            if twin.count > 5 and twin.count % 10:
                return                               # a contagem já não muda nada: poupa o disco
        else:
            old = next((k for k in self.known.get(species, []) if sex and k.alike(look)), None)
            look.count = 1 + (old.count if old else 0)
            all_.append(look)
            if len(all_) > KEEP:
                all_.remove(min(all_[:-1], key=lambda k: k.count))
        self._save()

    def _save(self) -> None:
        data = {name: [{"count": k.count, "scale": k.scale, "picture": _pack(k.picture), "mask": _pack(k.mask * 255)}
                       for k in looks] for name, looks in sorted(self.known.items())}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            write_atomic(self.path, json.dumps(data))
        except OSError:
            pass                                     # sem disco, vale até fechar


def _pack(img: np.ndarray) -> str:
    return base64.b64encode(cv2.imencode(".png", img)[1].tobytes()).decode()


def _unpack(text: str, how: int) -> np.ndarray:
    img = cv2.imdecode(np.frombuffer(base64.b64decode(text), np.uint8), how)
    if img is None:
        raise ValueError("imagem estragada")
    return img if how == cv2.IMREAD_COLOR else (img > 0).astype(np.uint8)
