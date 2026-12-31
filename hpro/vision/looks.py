"""A aparência de cada espécie, aprendida na caça: um desenho diferente do de sempre é um encontro raro (RN-024).

O jogo não escreve “Christmas” no título nem avisa no chat de um jeito confiável, e a pokébola de “já capturado” vale
para a espécie, não para a forma. O desenho não engana: o do Pokémon normal é sempre o mesmo, de dia ou de noite. A
primeira vez que uma espécie aparece vira a referência; nada vem de fora.

Só se compara o que é comparável: mesmo tamanho de janela (em outro, o desenho cai em outro lugar e com outros pontos) e
mesmo sexo (em algumas espécies macho e fêmea são diferentes).

O mesmo desenho só varia nas bordas; num shiny, manchas inteiras trocam de cor, mesmo que poucas. É isso que se mede.
Medido em 28/12 com os 613 pares normal/shiny: a regra antiga (70% dos pontos iguais) deixava passar 42, esta, 1."""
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
BACK = 36                                # ... e até que altura dele o fundo (barranco, mato) pode aparecer
SAME = 0.95                              # nas telas reais, o mesmo desenho dá 0,98 ou mais; os shinies, 0,94 ou menos
KEEP = 6                                 # aparências guardadas por espécie e sexo
VARIANT = 8                              # vista mais de 1 vez a cada 8 do normal: é só outro desenho normal
_NEAR = 14                               # diferença de cor que ainda serve para encaixar um desenho no outro
_CHANGED = 12                            # ... e a partir da qual a cor é outra
_REACH = 8                               # até quantos pontos ao lado procura o encaixe (um Pidgey aparecia 5 ao lado)
LEAD = 0.08                              # quanto as cores do shiny têm de ganhar das normais (as de um comum perdem)


@dataclass
class Look:
    picture: np.ndarray                  # recorte (BGR)
    mask: np.ndarray                     # onde é o Pokémon
    scale: float                         # tamanho da janela de batalha quando foi visto
    count: int = 0

    def same_size(self, other: Look) -> bool:
        return abs(self.scale - other.scale) <= 0.004

    def likeness(self, other: Look) -> float:
        """0..1: quanto do desenho não mudou de cor nem de forma, nos dois sentidos (um chapéu a mais também conta)."""
        return 1.0 - max(_patches(self, other), _patches(other, self))

    def alike(self, other: Look) -> bool:
        return self.same_size(other) and self.likeness(other) >= SAME


def _lab(img: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(np.int16)


def _fit(a: Look, b: Look) -> tuple[int, int]:
    """Quantos pontos (y, x) andar para o desenho de `a` cair em cima do de `b`."""
    ys, xs = np.nonzero(a.mask)
    want, there = _lab(a.picture)[ys, xs], _lab(b.picture)
    h, w = a.mask.shape

    def hit(dy: int, dx: int) -> float:
        near = there[np.clip(ys + dy, 0, h - 1), np.clip(xs + dx, 0, w - 1)]
        return float((np.abs(want - near).max(1) < _NEAR).mean())
    if hit(0, 0) > 0.9:                              # quase sempre está no mesmo lugar
        return 0, 0
    around = range(-_REACH, _REACH + 1)
    return max(((dy, dx) for dy in around for dx in around), key=lambda d: (hit(*d), -abs(d[0]) - abs(d[1])))


def _patches(a: Look, b: Look) -> float:
    """Parte de `a` que tem outra cor em `b`, contando só manchas: ponto solto e borda são do redimensionamento."""
    size = int(a.mask.sum())
    if not size:
        return 1.0
    dy, dx = _fit(a, b)
    want, there = _lab(a.picture), _lab(b.picture)
    far = np.full(a.mask.shape, 255, np.int16)
    for j in (-1, 0, 1):                             # o vizinho conta: o desenho às vezes cai meio ponto ao lado
        for i in (-1, 0, 1):
            far = np.minimum(far, np.abs(want - np.roll(there, (-dy - j, -dx - i), (0, 1))).max(2))
    other = ((far >= _CHANGED) & (a.mask > 0)).astype(np.uint8)
    return float(cv2.morphologyEx(other, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)).sum()) / size


class Colors:
    """As cores do desenho normal e do shiny de cada espécie até a 5ª geração (data/cores.json, dos sprites da PokeAPI).

    Vale já na primeira vez que a espécie aparece, quando ainda não há desenho aprendido para comparar."""

    def __init__(self, path: Path | None = None):
        self._path = path or Path(__file__).resolve().parent.parent / "data" / "cores.json"
        self._all: dict[str, list[str]] | None = None

    def lead(self, species: str, look: Look) -> float | None:
        """-1..1: quanto as cores dele combinam mais com o shiny que com o normal. None = não se conhece a espécie."""
        if self._all is None:
            self._all = json.loads(self._path.read_text("utf-8"))
        inner = cv2.erode(look.mask, np.ones((3, 3), np.uint8)) > 0
        if species not in self._all or int(inner.sum()) < 100:
            return None
        points = _lab(look.picture)[inner]
        usual, shiny = (self._share(points, colors) for colors in self._all[species])
        return shiny - usual if shiny >= 0.4 else -1.0       # não combina com nenhum dos dois: não diz nada

    @staticmethod
    def _share(points: np.ndarray, colors: str) -> float:
        rgb = np.array([[int(c[i:i + 2], 16) for i in (4, 2, 0)] for c in colors.split()], np.uint8)
        return float((np.abs(points[:, None] - _lab(rgb[None])[0][None]).max(2).min(1) < 8).mean())

    def is_shiny(self, species: str, look: Look) -> bool:
        lead = self.lead(species, look)
        return lead is not None and lead >= LEAD


def _away(part: np.ndarray, scenery: np.ndarray) -> np.ndarray:
    """A distância de cada ponto até a cor mais parecida do cenário."""
    far = np.full(part.shape[:2], np.inf, np.float32)
    for color in np.unique((scenery.reshape(-1, 3) / 6).round(), axis=0) * 6:
        far = np.minimum(far, ((part - color) ** 2).sum(2))
    return far


def _drawing(far: np.ndarray) -> np.ndarray | None:
    """Onde é o Pokémon, entre o que não é cenário. None = não há um pedaço inteiro à vista."""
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
    return m if int(m.sum()) >= 250 else None


def take_look(img: np.ndarray, a: Anchor) -> Look | None:
    """O desenho do adversário. None = não está à vista inteiro (animação, janela por cima)."""
    x1, y1, x2, y2 = a.rect(ARENA)
    if x1 < 0 or y1 < 0 or y2 > img.shape[0] or x2 > img.shape[1]:
        return None
    pic = cv2.resize(img[y1:y2, x1:x2], SIZE, interpolation=cv2.INTER_AREA)
    lab = _lab(pic).astype(np.float32)
    bx1, by1, bx2, by2 = BOX
    part = lab[by1:by2, bx1:bx2]
    far = _away(part, lab[:, :100])                  # o que não tem as cores do cenário
    m = _drawing(far)
    if m is None:                                    # a asa do Pidgeotto encosta no barranco do fundo: separa os dois
        far[:BACK] = np.minimum(far[:BACK], _away(part[:BACK], lab[:by1]))
        m = _drawing(far)
    if m is None:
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

    def well_known(self, species: str, sex: str, look: Look) -> bool:
        """É o desenho de sempre, já visto muitas vezes? Um shiny não aparece tanto."""
        group = self._group(species, sex, look)
        return bool(group) and max(k.count for k in group) >= VARIANT and max(
            group, key=lambda k: k.count).alike(look)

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
