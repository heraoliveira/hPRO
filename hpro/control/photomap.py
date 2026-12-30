"""Mapa fotografado: a usuária fotografa o cenário e pinta onde a personagem pode andar.

A posição é ABSOLUTA: a tela do jogo é encaixada na foto do mapa (pontos marcantes do cenário votam no
deslocamento e os melhores candidatos são conferidos pixel a pixel). Não depende de reconhecer grama, de
contar passos nem de IA — e, se a tela não encaixa com folga, o resultado é None (ninguém chuta).

A comparação ignora a luz: cada pixel vale pelo contraste com os vizinhos, não pelo brilho. O jogo vira
noite, dia e chuva no meio da caça, e os postes acendem: comparando brilho, um mapa fotografado à noite
deixava de ser reconhecido de dia (foi o que parou a caça de 25/12).

Coordenadas: tiles (x para a direita, y para baixo); 0,0 é onde a personagem estava na primeira foto.

Em disco (`calib/areas/<nome>/`): mapa.png (a foto), pontos.npz (pontos marcantes e o que já foi
fotografado) e area.json (o que foi pintado).
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from ..files import write_atomic
from ..vision.hud import last_zoom, zoom

Cell = tuple[int, int]
AREAS_DIR = Path("calib") / "areas"
WALK, BLOCK = "walk", "block"
SIDES = ("left", "up", "right", "down")       # ponto de pesca: para que lado fica a água
_S = 0.5                       # escala dos pontos marcantes
_Q = 0.25                      # escala da conferência pixel a pixel
_PAD = 256
_FEATURES = 1500              # pontos marcantes por tela
_WIN = 15                     # vizinhança (pixels da foto reduzida) usada para tirar a luz
_EDGE = 24                    # distância mínima (pixels) de um ponto até o que não foi fotografado


def slug(name: str) -> str:
    t = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", t).strip("_") or "mapa"


def scene_mask(shape: tuple[int, ...], player: tuple[float, float] | None, tile: float,
               zoom: float = 1.0) -> np.ndarray:
    """255 = cenário; 0 = interface do jogo ou a personagem (e o Pokémon que a segue).

    `zoom`: tamanho do HUD (vision/hud.py). Cada parte cresce a partir do canto em que está presa."""
    h, w = shape[:2]
    m = np.full((h, w), 255, np.uint8)

    def corner(tall: float, wide: float, bottom: bool = False, right: bool = False) -> None:
        y, x = min(h, int(h * tall * zoom)), min(w, int(w * wide * zoom))
        m[h - y if bottom else 0:h if bottom else y, w - x if right else 0:w if right else x] = 0
    corner(0.62, 0.09)                                    # equipe
    corner(0.28, 0.115, bottom=True)                      # botões
    corner(0.06, 0.22, bottom=True)                       # dinheiro e atalhos
    corner(0.22, 0.24, bottom=True, right=True)           # chat
    corner(0.09, 0.14, right=True)                        # relógio e nome do mapa
    corner(0.045, 0.16)                                   # ícones de bônus e evento
    m[:, w - min(w, int(w * 0.015 * zoom)):] = 0
    if player is not None:
        x, y = player
        m[max(0, int(y - tile * 1.9)):max(0, int(y + tile * 1.7)),
          max(0, int(x - tile * 1.7)):max(0, int(x + tile * 1.7))] = 0
    return m


@dataclass
class Fix:
    """Onde a tela está na foto: canto superior esquerdo (pixels da foto) e o quanto encaixou (0..1)."""
    x: float
    y: float
    score: float


@dataclass
class PhotoMap:
    name: str
    tile: float = 70.0
    resolution: tuple[int, int] = (0, 0)
    folder: Path | None = None
    image: np.ndarray | None = None              # BGR
    known: np.ndarray | None = None              # 255 = cenário limpo (serve para localizar)
    seen: np.ndarray | None = None               # 255 = já apareceu na tela (inclui sob a personagem)
    origin: tuple[float, float] = (0.0, 0.0)     # centro do tile 0,0 (pixels da foto)
    cells: dict[Cell, str] = field(default_factory=dict)
    mode: str = "walk"                           # para que tipo de caça é (config.MODES)
    aims: dict[Cell, str] = field(default_factory=dict)      # pontos de pesca: para que lado ela joga a vara
    pts: np.ndarray = field(default_factory=lambda: np.zeros((0, 2), np.float32))
    desc: np.ndarray = field(default_factory=lambda: np.zeros((0, 32), np.uint8))

    def __post_init__(self) -> None:
        self._orb = cv2.ORB_create(_FEATURES, fastThreshold=12)
        self._bf = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True)
        self._done: np.ndarray | None = None     # onde já se procuraram pontos marcantes
        self._flat: np.ndarray | None = None     # a foto reduzida e sem a luz (ver `flatten`)
        self._flat_ok: np.ndarray | None = None  # onde ela vale

    # ------------------------------------------------------------ disco
    @property
    def slug(self) -> str:
        return slug(self.name)

    @property
    def path(self) -> Path:
        return (self.folder or AREAS_DIR) / self.slug

    def save(self) -> Path:
        """Grava tudo (a foto só vale junto com os pontos dela)."""
        self.path.mkdir(parents=True, exist_ok=True)
        if self.image is not None:
            ok, png = cv2.imencode(".png", self.image)
            if not ok:
                raise OSError("não consegui gravar a foto do mapa")
            write_atomic(self.path / "mapa.png", png.tobytes())
            tmp = self.path / "pontos.tmp.npz"
            np.savez_compressed(tmp, pts=self.pts, desc=self.desc, known=self.known, seen=self.seen)
            tmp.replace(self.path / "pontos.npz")
        return self.save_paint()

    def save_paint(self) -> Path:
        """Grava só o que foi pintado."""
        self.path.mkdir(parents=True, exist_ok=True)
        data = {"name": self.name, "mode": self.mode, "tile": self.tile, "resolution": list(self.resolution),
                "origin": [round(v, 2) for v in self.origin],
                "cells": {f"{x},{y}": v for (x, y), v in sorted(self.cells.items())}}
        if self.aims:
            data["aims"] = {f"{x},{y}": v for (x, y), v in sorted(self.aims.items())}
        write_atomic(self.path / "area.json", json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8"))
        return self.path

    @classmethod
    def load(cls, name: str, folder: Path | None = None) -> PhotoMap:
        """Abre pelo nome ou pelo identificador da pasta. ValueError (com o motivo) se não der."""
        base = (folder or AREAS_DIR) / slug(name)
        try:
            return cls._read(base, folder)
        except FileNotFoundError as e:
            raise ValueError(f"o mapa “{name}” não existe mais (falta {Path(e.filename or '').name})") from e
        except Exception as e:  # noqa: BLE001 - zip, json ou imagem pela metade: cada um tem o seu erro
            raise ValueError(f"os arquivos do mapa “{name}” estão estragados ({e})") from e

    @classmethod
    def _read(cls, base: Path, folder: Path | None) -> PhotoMap:
        d = json.loads((base / "area.json").read_text("utf-8"))
        img = cv2.imdecode(np.frombuffer((base / "mapa.png").read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError("a foto do mapa está estragada")
        m = cls(d["name"], float(d["tile"]), tuple(d["resolution"]), folder, img, None, None, tuple(d["origin"]))
        m.mode = str(d.get("mode", "walk"))
        m.cells = {tuple(int(t) for t in k.split(",")): v for k, v in d.get("cells", {}).items()
                   if v in (WALK, BLOCK)}
        m.aims = {tuple(int(t) for t in k.split(",")): v for k, v in d.get("aims", {}).items() if v in SIDES}
        with np.load(base / "pontos.npz") as z:
            m.pts, m.desc, m.known, m.seen = z["pts"], z["desc"], z["known"], z["seen"]
        m._done = cv2.erode(m.known, np.ones((2 * _EDGE + 1,) * 2, np.uint8))
        return m

    # ------------------------------------------------------------ coordenadas
    def world(self, fix: Fix, pos: tuple[float, float]) -> tuple[float, float]:
        """Personagem em `pos` (pixels da tela) -> tiles, sem arredondar."""
        return ((fix.x + pos[0] - self.origin[0]) / self.tile, (fix.y + pos[1] - self.origin[1]) / self.tile)

    def center(self, c: Cell) -> tuple[float, float]:
        return self.origin[0] + c[0] * self.tile, self.origin[1] + c[1] * self.tile

    def cell_at(self, x: float, y: float) -> Cell:
        """Tile que contém o pixel (x, y) da foto."""
        return (int(np.floor((x - self.origin[0]) / self.tile + 0.5)),
                int(np.floor((y - self.origin[1]) / self.tile + 0.5)))

    def photographed(self, c: Cell) -> bool:
        x, y = (int(round(v)) for v in self.center(c))
        k = self.seen
        return k is not None and 0 <= y < k.shape[0] and 0 <= x < k.shape[1] and bool(k[y, x])

    def painted(self) -> dict[Cell, str]:
        """A pintura como o editor mostra: o ponto de pesca aparece pelo lado da água."""
        return {c: self.aims.get(c, v) if v == WALK else v for c, v in self.cells.items()}

    def paint(self, cells: dict[Cell, str]) -> None:
        """O contrário de `painted`: ponto de pesca também é verde, porque ela pisa nele."""
        self.aims = {c: v for c, v in cells.items() if v in SIDES}
        self.cells = {c: WALK if v in SIDES else v for c, v in cells.items()}

    def of(self, kind: str) -> set[Cell]:
        return {c for c, v in self.cells.items() if v == kind}

    # ------------------------------------------------------------ fotografar
    def _features(self, img: np.ndarray, mask: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Pontos marcantes de `img` onde `mask` deixa (com uma margem, para não pegar a borda da máscara)."""
        g = cv2.cvtColor(cv2.resize(img, None, fx=_S, fy=_S, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
        m = cv2.erode(cv2.resize(mask, (g.shape[1], g.shape[0]), interpolation=cv2.INTER_NEAREST),
                      np.ones((9, 9), np.uint8))
        return self._detect(g, m, _FEATURES)

    def _detect(self, g: np.ndarray, m: np.ndarray, limit: int) -> tuple[np.ndarray, np.ndarray]:
        self._orb.setMaxFeatures(limit)
        kp, desc = self._orb.detectAndCompute(g, m)
        if desc is None:
            return np.zeros((0, 2), np.float32), np.zeros((0, 32), np.uint8)
        # +0,5 / −0,5: centro do pixel da imagem reduzida -> pixel da tela inteira
        return (np.float32([k.pt for k in kp]) + 0.5) / _S - 0.5, desc

    def _index(self, box: tuple[int, int, int, int]) -> None:
        """Tira pontos marcantes do que a foto ganhou em `box` (x, y, largura, altura).

        Sai da própria foto, e não da tela que acabou de chegar: a novidade está sempre na borda da tela,
        onde um ponto não tem vizinhança para ser descrito. O que ainda está na borda da foto espera a
        foto crescer mais."""
        H, W = self.known.shape
        pad = 4 * _EDGE
        x0, y0 = (max(0, v - pad) // 2 * 2 for v in box[:2])
        x1, y1 = min(W, box[0] + box[2] + pad), min(H, box[1] + box[3] + pad)
        inner = cv2.erode(self.known[y0:y1, x0:x1], np.ones((2 * _EDGE + 1,) * 2, np.uint8),
                          borderType=cv2.BORDER_CONSTANT, borderValue=255)
        done = self._done[y0:y1, x0:x1]
        todo = cv2.bitwise_and(inner, cv2.bitwise_not(done))
        area = cv2.countNonZero(todo)
        if not area:
            return
        w, h = self.resolution
        g = cv2.cvtColor(cv2.resize(self.image[y0:y1, x0:x1], None, fx=_S, fy=_S, interpolation=cv2.INTER_AREA),
                         cv2.COLOR_BGR2GRAY)
        m = cv2.resize(todo, (g.shape[1], g.shape[0]), interpolation=cv2.INTER_NEAREST)
        pts, desc = self._detect(g, m, max(20, round(1.5 * _FEATURES * area / (w * h))))
        self.pts = np.vstack([self.pts, pts + np.float32([x0, y0])]).astype(np.float32)
        self.desc = np.vstack([self.desc, desc])
        cv2.bitwise_or(done, todo, done)

    def begin(self, img: np.ndarray, pos: tuple[float, float], tile: float) -> None:
        """Primeira foto: a personagem está no tile 0,0."""
        h, w = img.shape[:2]
        self.tile, self.resolution = float(tile), (w, h)
        self.image = np.zeros((h + 2 * _PAD, w + 2 * _PAD, 3), np.uint8)
        self.known = np.zeros(self.image.shape[:2], np.uint8)
        self.seen = np.zeros_like(self.known)
        self._done = np.zeros_like(self.known)
        self.pts, self.desc = np.zeros((0, 2), np.float32), np.zeros((0, 32), np.uint8)
        self.origin = (_PAD + pos[0], _PAD + pos[1])
        clean = scene_mask(img.shape, pos, tile, zoom(img))
        self._paste(img, _PAD, _PAD, clean)

    def extend(self, img: np.ndarray, pos: tuple[float, float], fix: Fix, min_new: float = 0.004) -> bool:
        """Acrescenta à foto o que esta tela mostra de novo. True = a foto cresceu."""
        h, w = img.shape[:2]
        x, y = int(round(fix.x)), int(round(fix.y))
        x, y = self._grow(x, y, w, h)
        clean = scene_mask(img.shape, pos, self.tile, zoom(img))
        new = cv2.bitwise_and(clean, cv2.bitwise_not(self.known[y:y + h, x:x + w]))
        if cv2.countNonZero(new) < min_new * w * h:
            return False
        self._paste(img, x, y, new)
        return True

    def _grow(self, x: int, y: int, w: int, h: int) -> tuple[int, int]:
        """Garante que a tela em (x, y) cabe na foto; devolve a posição na foto aumentada."""
        H, W = self.image.shape[:2]
        left, top = max(0, -x), max(0, -y)
        right, bottom = max(0, x + w - W), max(0, y + h - H)
        left, top, right, bottom = (v + _PAD if v else 0 for v in (left, top, right, bottom))
        if left or top or right or bottom:
            self.image = cv2.copyMakeBorder(self.image, top, bottom, left, right, cv2.BORDER_CONSTANT)
            self.known = cv2.copyMakeBorder(self.known, top, bottom, left, right, cv2.BORDER_CONSTANT)
            self._done = cv2.copyMakeBorder(self._done, top, bottom, left, right, cv2.BORDER_CONSTANT)
            self.seen = cv2.copyMakeBorder(self.seen, top, bottom, left, right, cv2.BORDER_CONSTANT)
            self.origin = (self.origin[0] + left, self.origin[1] + top)
            self.pts = self.pts + np.float32([left, top])
        return x + left, y + top

    def _paste(self, img: np.ndarray, x: int, y: int, new: np.ndarray) -> None:
        """`new`: a parte do cenário limpo desta tela que a foto ainda não tinha."""
        h, w = img.shape[:2]
        # sob a personagem: aparece na foto (sem buraco preto) até ela sair dali, mas não serve de marco
        first = cv2.bitwise_and(scene_mask(img.shape, None, self.tile, zoom(img)),
                                cv2.bitwise_not(self.seen[y:y + h, x:x + w]))
        cv2.copyTo(img, cv2.bitwise_or(new, first), self.image[y:y + h, x:x + w])
        self.seen[y:y + h, x:x + w][first > 0] = 255
        k = self.known[y:y + h, x:x + w]
        cv2.bitwise_or(k, new, k)
        bx, by, bw, bh = cv2.boundingRect(new)
        self._index((x + bx, y + by, bw, bh))
        self._flat = None

    # ------------------------------------------------------------ localizar
    def _prepare(self) -> None:
        if self._flat is None:
            self._flat = flatten(self.image)
            k = cv2.resize(self.known, (self._flat.shape[1], self._flat.shape[0]), interpolation=cv2.INTER_NEAREST)
            self._flat_ok = cv2.erode(k, np.ones((_WIN // 2 * 2 + 1,) * 2, np.uint8)) > 0

    def _compare(self, small: np.ndarray, mask: np.ndarray, off: tuple[float, float]) -> float:
        """Semelhança (−1..1) da tela (já sem a luz) com a foto naquele deslocamento."""
        self._prepare()
        cut = _overlap(small.shape, self._flat.shape, round(off[0] * _Q), round(off[1] * _Q))
        if cut is None:
            return -1.0
        here, there = cut
        return _similar(small[here], self._flat[there], mask[here] & self._flat_ok[there], small.size)

    def _compare_exact(self, img: np.ndarray, mask: np.ndarray, off: tuple[float, float]) -> float:
        """Como `_compare`, alinhando pixel a pixel antes de reduzir (mais lento: ~5 ms)."""
        self._prepare()
        cut = _overlap(img.shape, self.known.shape, round(off[0]), round(off[1]))
        if cut is None:
            return -1.0
        here, there = cut
        a, b = flatten(img[here]), flatten(self.image[there])
        size = (a.shape[1], a.shape[0])
        big = cv2.resize(mask.astype(np.uint8), (img.shape[1], img.shape[0]), interpolation=cv2.INTER_NEAREST)
        known = cv2.erode(cv2.resize(self.known[there], size, interpolation=cv2.INTER_NEAREST),
                          np.ones((_WIN // 2 * 2 + 1,) * 2, np.uint8))
        m = (cv2.resize(big[here], size, interpolation=cv2.INTER_NEAREST) > 0) & (known > 0)
        return _similar(a, b, m, mask.size)

    def _live(self, img: np.ndarray, pos, hud: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(máscara inteira, tela reduzida sem a luz, máscara reduzida)."""
        mask = scene_mask(img.shape, pos, self.tile, hud)
        small = flatten(img)
        sm = cv2.erode(cv2.resize(mask, (small.shape[1], small.shape[0]), interpolation=cv2.INTER_NEAREST),
                       np.ones((5, 5), np.uint8)) > 0
        return mask, small, sm

    def same_size(self, img: np.ndarray) -> bool:
        return (img.shape[1], img.shape[0]) == tuple(self.resolution)

    def track(self, img: np.ndarray, near: Fix, pos: tuple[float, float] | None, reach: float = 1.3) -> Fix | None:
        """Encaixe rápido (~4 ms) para quando ela está andando: procura só até `reach` tiles de `near`.

        A tela é procurada na foto em pedaços, longe da personagem e da interface, e as respostas são
        somadas: onde o chão se repete, o detalhe único de qualquer pedaço desempata.
        None = mudou a cena (batalha, outra janela) ou há pouco para comparar: quem chama usa `locate`."""
        if self.image is None or not self.same_size(img):
            return None
        self._prepare()
        _, small, sm = self._live(img, pos, last_zoom(img.shape))      # o HUD não muda de tamanho entre dois passos
        r = int(reach * self.tile * _Q) + 1
        nx, ny = near.x * _Q, near.y * _Q
        ix, iy = round(nx), round(ny)
        h, w = small.shape
        H, W = self._flat.shape
        ph, pw = h // 5, w // 6
        total, n = None, 0
        for y in range(0, h - ph + 1, ph):
            for x in range(0, w - pw + 1, pw):
                x0, y0, x1, y1 = ix + x - r, iy + y - r, ix + x + pw + r, iy + y + ph + r
                if x0 < 0 or y0 < 0 or x1 > W or y1 > H:
                    continue
                if sm[y:y + ph, x:x + pw].mean() < 0.97 or self._flat_ok[y0:y1, x0:x1].mean() < 0.97:
                    continue
                res = cv2.matchTemplate(self._flat[y0:y1, x0:x1], small[y:y + ph, x:x + pw], cv2.TM_CCOEFF_NORMED)
                total, n = (res if total is None else total + res), n + 1
        if not n:
            return None
        total /= n
        _, score, _, (lx, ly) = cv2.minMaxLoc(total)
        if score < 0.45:
            return None
        # outro lugar quase tão bom (chão e grama se repetem a cada tile): quem decide é o encaixe completo
        t = int(0.5 * self.tile * _Q)
        rest = total.copy()
        rest[max(0, ly - t):ly + t + 1, max(0, lx - t):lx + t + 1] = -1
        if score - float(rest.max()) < (0.04 if n >= 3 else 0.2):       # poucos pedaços: exige mais folga
            return None
        dx, dy = lx + _peak(total[ly], lx) - r, ly + _peak(total[:, lx], ly) - r
        return Fix((ix + dx) / _Q, (iy + dy) / _Q, float(score))

    def locate(self, img: np.ndarray, pos: tuple[float, float] | None, near: Fix | None = None) -> Fix | None:
        """Encaixa a tela em qualquer lugar da foto (~40 ms). `near`: um palpite para conferir também."""
        if self.image is None or not self.same_size(img):
            return None
        mask, small, sm = self._live(img, pos, zoom(img))
        pts, desc = self._features(img, mask)
        if len(pts) < 12 or len(self.pts) < 12:
            return None
        ms = self._bf.match(desc, self.desc)
        if len(ms) < 8:
            return None
        d = np.float32([self.pts[m.trainIdx] - pts[m.queryIdx] for m in ms])
        cands = self._votes(d)
        if near is not None:
            # os votos podem não trazer o lugar certo (outra luz, meio pixel): confere o palpite e em volta dele
            nx, ny, k = near.x, near.y, self.tile
            cands += [(nx, ny)] + [(nx + dx * i * k, ny + dy * i * k) for i in range(1, 5)
                                   for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))]
        scored = [(self._compare(small, sm, c), c) for c in cands]
        # os votos podem trazer um lugar só: confere também 1 e 2 tiles para cada lado, que é onde grama,
        # cerca e parede se repetem
        ox, oy = max(scored)[1]
        t = self.tile
        scored += [(self._compare(small, sm, c), c) for k in (t, 2 * t)
                   for c in ((ox + k, oy), (ox - k, oy), (ox, oy + k), (ox, oy - k))]
        best, off = max(scored)
        rest = [(s, c) for s, c in scored if max(abs(c[0] - off[0]), abs(c[1] - off[1])) > 12]
        if best < 0.5:
            return None
        if not rest or best - max(rest)[0] >= 0.15:
            return Fix(off[0], off[1], best)
        # parecidos demais na imagem reduzida, onde meio pixel já pesa: compara os 3 melhores no lugar exato
        close = sorted([(best, off), *sorted(rest, reverse=True)[:2]], reverse=True)
        exact = sorted(((self._compare_exact(img, sm, c), c) for _, c in close), reverse=True)
        best, off = exact[0]
        # num encaixe quase perfeito, basta o segundo errar bem mais que ele; cenário igual nos dois
        # lugares não tem folga nenhuma, e aí não chuta
        if best < 0.5 or (best - exact[1][0] < 0.15 and 1 - exact[1][0] < 2.5 * (1 - best) + 0.012
                          and not self._elected(d, off, [c for _, c in exact[1:]])):
            return None
        return Fix(off[0], off[1], best)

    @staticmethod
    def _elected(d: np.ndarray, off: tuple[float, float], rest: list[tuple[float, float]]) -> bool:
        """Os pontos marcantes desempatam? Numa caverna o chão é igual a cada tile, mas as pedras, não: o lugar certo
        reúne muito mais pontos que os vizinhos. Num chão que só se repete, os votos se dividem."""
        def votes(c: tuple[float, float]) -> int:
            return int((np.abs(d - np.float32(c)).max(1) <= 5).sum())
        mine = votes(off)
        return mine >= 25 and mine >= 3 * max(map(votes, rest), default=0)

    @staticmethod
    def _votes(d: np.ndarray, top: int = 6) -> list[tuple[float, float]]:
        """Deslocamentos mais votados (mediana dos pontos que concordam até 5 pixels)."""
        q = np.round(d / 6).astype(np.int64)
        uniq, count = np.unique(q, axis=0, return_counts=True)
        out: list[tuple[float, float]] = []
        for i in np.argsort(-count):
            c = uniq[i] * 6.0
            if any(max(abs(c[0] - o[0]), abs(c[1] - o[1])) < 12 for o in out):
                continue
            inl = d[np.abs(d - c).max(1) <= 5]
            if len(inl) < 4 and out:
                break
            med = np.median(inl, axis=0) if len(inl) else c
            out.append((float(med[0]), float(med[1])))
            if len(out) >= top:
                break
        return out


def flatten(img: np.ndarray) -> np.ndarray:
    """Imagem reduzida (1/4) em que cada pixel vale pelo contraste com a vizinhança, sem a luz do lugar."""
    g = cv2.cvtColor(cv2.resize(img, None, fx=_Q, fy=_Q, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
    g = g.astype(np.float32)
    mean = cv2.blur(g, (_WIN, _WIN))
    var = cv2.blur(g * g, (_WIN, _WIN)) - mean * mean
    return np.clip((g - mean) / (np.sqrt(np.maximum(var, 0)) + 6), -2.5, 2.5)


def _peak(row: np.ndarray, i: int) -> float:
    """Fração de pixel do máximo (parábola pelos vizinhos)."""
    if not 0 < i < len(row) - 1:
        return 0.0
    a, b, c = float(row[i - 1]), float(row[i]), float(row[i + 1])
    d = a - 2 * b + c
    return 0.0 if abs(d) < 1e-6 else max(-0.5, min(0.5, 0.5 * (a - c) / d))


def _overlap(screen: tuple[int, ...], photo: tuple[int, ...], x: int, y: int):
    """Recortes (na tela, na foto) da parte comum, com a tela em (x, y) da foto. None = quase nada em comum."""
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(photo[1], x + screen[1]), min(photo[0], y + screen[0])
    if x1 - x0 < 20 or y1 - y0 < 20:
        return None
    return (slice(y0 - y, y1 - y), slice(x0 - x, x1 - x)), (slice(y0, y1), slice(x0, x1))


def _similar(a: np.ndarray, b: np.ndarray, m: np.ndarray, total: int) -> float:
    """Correlação dos pixels em `m`."""
    if int(m.sum()) < 0.12 * total:
        return -1.0
    va, vb = a[m].astype(np.float32), b[m].astype(np.float32)
    va -= va.mean()
    vb -= vb.mean()
    n = float(np.linalg.norm(va) * np.linalg.norm(vb))
    return float(va @ vb) / n if n > 1e-3 else -1.0


def list_areas(folder: Path | None = None, mode: str = "") -> dict[str, str]:
    """{identificador: nome} dos mapas guardados. `mode`: só os deste tipo de caça."""
    out = {}
    for p in sorted((folder or AREAS_DIR).glob("*/area.json")):
        try:
            d = json.loads(p.read_text("utf-8"))
            if not mode or d.get("mode", "walk") == mode:
                out[p.parent.name] = str(d["name"])
        except (OSError, ValueError, KeyError):
            continue
    return out
