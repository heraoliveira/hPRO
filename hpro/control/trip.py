"""Trajeto gravado: da zona de caça até o Pokécenter ou o Pokémart, e de volta (RN-135).

Não é vídeo. É a lista dos tiles por onde ela passou, na ordem, mais o que ela fez parada (conversar, clicar), e a foto
de cada lugar para saber onde está. Cada trajeto mora dentro da pasta da zona em que começa e só vale para ela:
`calib/areas/<zona>/trajetos/<destino>/` com `trajeto.json` (os passos) e `lugar-N/` (as fotos)."""
from __future__ import annotations

import base64
import heapq
import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from ..files import write_atomic
from .photomap import BLOCK, WALK, Cell, PhotoMap
from .zone import DIRS, OPP, legs

KINDS = {"pokecenter": "Pokécenter", "pokemart": "Pokémart"}
FULL = 0.97                            # HP de quem acabou de ser curado
PATCH = (70, 24)                       # em volta de um clique gravado: o bot só clica se a tela estiver igual ali
RED = 15.0                             # vermelho é o que não é para caçar, não uma parede: só se for bem mais curto
LEAD = 0.15                            # por onde ela marcou os pontos brancos: quase de graça
FAR = 45.0                             # volta maior que isto para contornar alguém: antes, dá passagem
BACK = 3                               # tiles que recua para dar passagem
UNKNOWN = 6.0                          # um tile por onde ela nunca passou custa como seis dos conhecidos


@dataclass
class Act:
    """O que ela fez parada: uma tecla, ou um clique num lugar da tela."""
    key: str = ""                      # vazio = clique
    at: tuple[int, int] = (0, 0)
    wait: float = 0.5                  # segundos desde a ação anterior
    look: np.ndarray | None = None     # a tela em volta do clique, antes dele
    when: float = 0.0                  # hora em que ela fez isso (só durante a gravação)


@dataclass
class Leg:
    """Um pedaço do trajeto: anda `path` em um lugar, faz `acts` e, com `exit`, sai por aquele lado para o seguinte."""
    place: int
    path: list[Cell] = field(default_factory=list)
    facing: str = ""
    acts: list[Act] = field(default_factory=list)
    exit: str = ""
    counter: bool = False              # é aqui o balcão (e não uma conversa no caminho)


@dataclass
class Trip:
    kind: str
    places: list[PhotoMap] = field(default_factory=list)
    legs: list[Leg] = field(default_factory=list)
    names: list[str] = field(default_factory=list)       # como o jogo chama cada lugar ('' = não foi lido)
    lead: list[Cell] = field(default_factory=list)       # da grama ao começo do caminho, se ela quis escolher (RN-165)
    tested: bool = True                # False = a volta é a ida ao contrário, e ainda não foi usada

    @property
    def title(self) -> str:
        return KINDS[self.kind]

    @staticmethod
    def jumps(path: list[Cell]) -> int:
        """Quantas vezes o caminho pula para um tile que não é vizinho (a gravação não viu os do meio)."""
        return sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) != 1 for a, b in zip(path, path[1:], strict=False))

    def name_of(self, place: int, zone: str) -> str:
        """O nome do lugar para mostrar a ela."""
        if place == 0:
            return zone
        if place < len(self.names) and self.names[place]:
            return self.names[place]
        # gravado antes de os nomes serem lidos: se ali se chega ao balcão sem passar por porta, só pode ser ele
        inside = any(k.counter and k.place == place for k in self.legs)
        return self.title if inside else f"lugar {place + 1}"

    def splice(self, i: int, piece: Trip) -> str:
        """Encaixa o que foi gravado a partir do trecho `i`, no lugar do que havia até o ponto em que ela voltou ao
        caminho (RN-166). Devolve o que mudou, para contar a ela.

        Serve para o mapa que faltou (Route 24 → Route 25 → Route 24), para o Pokécenter e para refazer um trecho."""
        new = [k for k in piece.legs if k.path]
        if not new:
            raise ValueError("não reconheci nenhum passo desta gravação")
        counter = next((n for n, k in enumerate(self.legs) if k.counter), -1)
        serves = any(k.counter for k in new)
        end = new[-1]
        back = next((j for j in range(i, len(self.legs)) if self.legs[j].place == end.place
                     and (not serves or j > max(i, counter)) and (serves or j <= counter or i > counter)), None)
        if back is None:
            name = self.name_of(end.place, "a zona de caça")
            raise ValueError(f"a gravação acabou em {name}, e o trajeto não passa ali depois: leve-a até um lugar "
                             "por onde ele passa antes de concluir")
        here, there = self.legs[i], self.legs[back]
        if not serves and any(k.counter for k in self.legs[i:back]):
            raise ValueError("a gravação passou do balcão sem falar com ninguém")

        def near(path: list[Cell], c: Cell) -> int:
            return min(range(len(path)), key=lambda n: (abs(path[n][0] - c[0]) + abs(path[n][1] - c[1]), -n))
        first = new[0]
        # da grama ela pode sair de qualquer ponto: o começo de antes não serve
        head = [] if i == 0 and first.path[0] not in here.path else here.path[:near(here.path, first.path[0]) + 1]
        tail = there.path[near(there.path, end.path[-1]):]
        if end.acts:                                     # ela ainda fez algo ali: dali em diante é outro trecho
            new.append(Leg(end.place))
            end = new[-1]
        end.path = straighten(fill([*end.path, *tail]))
        end.exit, end.acts, end.facing, end.counter = there.exit, there.acts, there.facing, there.counter
        first.path = straighten(fill([*head, *first.path]))
        if serves:
            for n, k in enumerate(self.legs):
                if not i <= n <= back:
                    k.counter = False
        self.legs[i:back + 1] = new
        self.places, self.names = piece.places, piece.names
        return " → ".join(self.name_of(k.place, "zona de caça") for k in new)

    @property
    def one_way(self) -> bool:
        """Só falta a volta: a ida e o atendimento estão gravados."""
        n = next((i for i, k in enumerate(self.legs) if k.counter), -1)
        return n > 0 and self.legs[-1].place != 0

    def mirror(self) -> None:
        """A volta inteira pelo caminho da ida, ao contrário: os mesmos lugares e as mesmas portas (RN-181)."""
        n = next(i for i, k in enumerate(self.legs) if k.counter)
        back: list[Leg] = []
        for i in range(n, -1, -1):
            path = self.legs[i].path[::-1]
            door = OPP.get(self.legs[i - 1].exit, "") if i else ""
            if back and not back[-1].exit:               # parou no caminho para uma conversa: na volta passa direto
                back[-1].path = straighten(fill([*back[-1].path, *path]))
                back[-1].exit = door
            else:
                back.append(Leg(self.legs[i].place, straighten(path), exit=door))
        self.legs[n + 1:] = back
        self.tested = False

    def tiles(self) -> int:
        return sum(len(k.path) for k in self.legs)

    def problem(self) -> str:
        """O que falta para o trajeto servir ('' = nada)."""
        acts = [i for i, k in enumerate(self.legs) if k.acts and k.place != 0]
        if not acts:
            return "não vi você falar com ninguém lá dentro: converse no balcão (barra de espaço) durante a gravação"
        if not any(k.counter for k in self.legs):
            return "a equipe não ficou curada depois da conversa: espere a cura terminar antes de sair do balcão"
        if self.legs[-1].place != 0 or acts[-1] == len(self.legs) - 1:
            return "faltou a volta: depois de falar no balcão, leve-a de volta à zona de caça antes de concluir"
        return ""

    def save(self, zone: PhotoMap) -> Path:
        base = folder(zone, self.kind)
        new = base.with_name(base.name + ".novo")
        shutil.rmtree(new, ignore_errors=True)
        new.mkdir(parents=True)
        for i, p in enumerate(self.places):
            p.name, p.folder = f"lugar-{i}", new
            p.save()
        self._write(new, zone)
        shutil.rmtree(base, ignore_errors=True)          # só troca o antigo quando o novo está inteiro no disco
        new.replace(base)
        for p in self.places:
            p.folder = base
        return base

    def save_route(self, zone: PhotoMap) -> None:
        """Grava os passos e a pintura; as fotos continuam as mesmas."""
        for p in self.places:
            p.save_paint()
        self._write(folder(zone, self.kind), zone)

    def _write(self, where: Path, zone: PhotoMap) -> None:
        data = {"zona": zone.name, "volta_conferida": self.tested, "destino": self.title, "nomes": self.names,
                "chegada": [f"{x},{y}" for x, y in self.lead], "trechos": [
            {"lugar": k.place, "passos": [f"{x},{y}" for x, y in k.path], "virada": k.facing, "saida": k.exit,
             "balcao": k.counter, "acoes": [_pack(a) for a in k.acts]} for k in self.legs]}
        write_atomic(where / "trajeto.json", json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8"))


def folder(zone: PhotoMap, kind: str) -> Path:
    return zone.path / "trajetos" / kind


def recorded(key: str) -> list[str]:
    """Que trajetos esta zona tem gravados, pelo nome."""
    from .photomap import AREAS_DIR
    return [t for k, t in KINDS.items() if (AREAS_DIR / key / "trajetos" / k / "trajeto.json").exists()]


def unproven(key: str) -> list[str]:
    """Os trajetos desta zona em que a volta é a ida ao contrário e ainda não foi usada."""
    from .photomap import AREAS_DIR
    out = []
    for k, title in KINDS.items():
        try:
            data = json.loads((AREAS_DIR / key / "trajetos" / k / "trajeto.json").read_text("utf-8"))
        except (OSError, ValueError):
            continue
        if not data.get("volta_conferida", True):
            out.append(title)
    return out


def load(zone: PhotoMap, kind: str) -> Trip | None:
    """None = não há esse trajeto nesta zona. ValueError se os arquivos estão estragados."""
    base = folder(zone, kind)
    if not (base / "trajeto.json").exists():
        return None
    try:
        data = json.loads((base / "trajeto.json").read_text("utf-8"))
        out = [Leg(int(k["lugar"]), [_cell(c) for c in k["passos"]], k["virada"], [_unpack(a) for a in k["acoes"]],
                   k["saida"], bool(k.get("balcao"))) for k in data["trechos"]]
        lead, names = [_cell(c) for c in data.get("chegada", [])], [str(n) for n in data.get("nomes", [])]
        places = [PhotoMap.load(f"lugar-{i}", base) for i in range(max(k.place for k in out) + 1)]
    except (OSError, KeyError, TypeError, ValueError) as e:
        raise ValueError(f"o trajeto até o {KINDS[kind]} está estragado ({e}): grave de novo") from e
    return Trip(kind, places, out, names, lead, bool(data.get("volta_conferida", True)))


def _cell(text: str) -> Cell:
    x, y = text.split(",")
    return int(x), int(y)


def _pack(a: Act) -> dict:
    d: dict = {"espera": round(a.wait, 1)}
    if a.key:
        return {**d, "tecla": a.key}
    d["clique"] = list(a.at)
    if a.look is not None:
        d["tela"] = base64.b64encode(cv2.imencode(".png", a.look)[1].tobytes()).decode()
    return d


def _unpack(d: dict) -> Act:
    if "tecla" in d:
        return Act(d["tecla"], wait=float(d["espera"]))
    pic = d.get("tela")
    look = None if pic is None else cv2.imdecode(np.frombuffer(base64.b64decode(pic), np.uint8), cv2.IMREAD_COLOR)
    return Act("", tuple(d["clique"]), float(d["espera"]), look)


def patch(img: np.ndarray, at: tuple[int, int]) -> np.ndarray:
    """A tela em volta do clique, com borda preta onde ela acaba."""
    (x, y), (w, h) = at, PATCH
    big = cv2.copyMakeBorder(img, h, h, w, w, cv2.BORDER_CONSTANT)
    return big[max(0, y):y + 2 * h, max(0, x):x + 2 * w].copy()


def looks_same(img: np.ndarray, act: Act) -> bool:
    """O botão gravado está ali agora? (a cor muda um pouco com o ponteiro em cima, e de dia para noite)"""
    if act.look is None:
        return True
    now = patch(img, act.at)
    if now.shape != act.look.shape:
        return False
    a, b = (cv2.cvtColor(p, cv2.COLOR_BGR2GRAY).astype(np.float32) for p in (now, act.look))
    if min(a.std(), b.std()) < 2:                       # liso: não há desenho para comparar
        return max(a.std(), b.std()) < 4 and abs(float(a.mean() - b.mean())) < 25
    return float(cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED)[0, 0]) > 0.6


def fill(path: list[Cell], gap: int = 4) -> list[Cell]:
    """Completa os tiles pulados entre duas olhadas quando o trecho é curto. Numa esquina, segue primeiro para onde ela
    vinha andando."""
    out: list[Cell] = []
    for c in path:
        if out:
            a = out[-1]
            dx, dy = c[0] - a[0], c[1] - a[1]
            if 1 < abs(dx) + abs(dy) <= gap and (dx == 0 or dy == 0 or len(out) > 1):
                sideways = dy == 0 or dx != 0 and out[-2][1] == a[1]
                turn = (c[0], a[1]) if sideways else (a[0], c[1])
                for to in (turn, c):
                    x, y = out[-1]
                    sx, sy = (to[0] > x) - (to[0] < x), (to[1] > y) - (to[1] < y)
                    out += [(x + sx * k, y + sy * k) for k in range(1, abs(to[0] - x) + abs(to[1] - y) + 1)]
        if not out or out[-1] != c:
            out.append(c)
    return out


def straighten(path: list[Cell]) -> list[Cell]:
    """Tira as voltas: se ela passou duas vezes pelo mesmo tile, o que houve no meio não faz falta."""
    out: list[Cell] = []
    for c in path:
        if c in out:
            del out[out.index(c) + 1:]
        else:
            out.append(c)
    return out


def ordered(cells: set[Cell], end: Cell | None) -> tuple[list[Cell], set[Cell]]:
    """Tiles pintados, sem ordem -> (o caminho mais curto até `end`, do tile mais longe dele; os que não ligam)."""
    if end is None:
        return [], set(cells)
    step: dict[Cell, Cell | None] = {end: None}
    line = [end]
    for x, y in line:                                    # cresce enquanto percorre: os mais longe ficam por último
        for dx, dy in DIRS.values():
            c = x + dx, y + dy
            if c in cells and c not in step:
                step[c] = (x, y)
                line.append(c)
    out: list[Cell] = []
    at: Cell | None = line[-1]
    while at is not None:
        out.append(at)
        at = step[at]
    return out, cells - set(step)


class Track:
    """Faz o papel da zona para a caminhada: em vez de percorrer o verde, segue os passos gravados até o último.

    Se ela não está sobre o trajeto (saiu da grama em outro ponto, alguém no caminho), vai ao passo mais próximo, de
    preferência por onde já se sabe que dá para andar.

    Pessoas e Pokémon andam pelos mapas (RN-177). Quem barra um tile do caminho é alguém: contorna. Sem espaço para
    isso, recua para dar passagem (há quem só ande por ali) e tenta de novo."""
    people = True

    def __init__(self, photo: PhotoMap, path: list[Cell], also: set[Cell] = frozenset(), lead=()):
        self.path = path
        self.goal = path[-1]
        self.photo = photo
        self.block = photo.of(BLOCK)
        self.lead = set(lead)                            # por onde ela quer que chegue ao caminho
        self.walk = set(path) | set(also) | self.lead | photo.of(WALK)
        self._i = 0                                      # até que passo já chegou
        self.shut: set[tuple[Cell, str]] = set()
        self._held_at = -1                               # o passo em que alguém fechou a passagem
        self._waits = 0                                  # vezes seguidas em que alguém fechou a passagem

    def reset(self) -> None:
        pass

    def edge(self, c: Cell, key: str) -> bool:
        return False                                     # o trajeto não tem cerca: ela passou por ali na gravação

    def tight(self, corner: Cell, came: str, key: str) -> bool:
        return False

    def next_legs(self, here: Cell, wall) -> list[tuple[str, int]] | None:
        if here == self.goal:
            return []
        ahead = [k for k in range(self._i, len(self.path)) if self.path[k] == here]
        if ahead:
            self._i = ahead[-1]
            keys = []
            for a, b in zip(self.path[self._i:], self.path[self._i + 1:], strict=False):
                key = next((k for k, d in DIRS.items() if (a[0] + d[0], a[1] + d[1]) == b), "")
                if not key or wall(a, key):
                    break                                # um tile que a gravação pulou, ou alguém na frente
                keys.append(key)
            if keys:
                if self._i > self._held_at:
                    self._waits = 0
                return legs(keys)
        keys, cost = self._detour(here, wall)
        if ahead and (not keys or cost > FAR and self._waits < 4):
            self._waits, self._held_at = self._waits + 1, max(self._i, self._held_at)
            back = self._back_off(here, wall) if self._waits % 2 else []
            return legs(back) if back else None
        return legs(keys) if keys else None

    def _back_off(self, here: Cell, wall) -> list[str]:
        """Uns passos para trás, por onde veio."""
        out, c = [], here
        for prev in self.path[max(0, self._i - BACK):self._i][::-1]:
            key = next((k for k, d in DIRS.items() if (c[0] + d[0], c[1] + d[1]) == prev), "")
            if not key or wall(c, key):
                break
            out.append(key)
            c = prev
        return out

    def _detour(self, here: Cell, wall) -> tuple[list[str], float]:
        """O caminho mais barato até um dos próximos passos, e quanto custa."""
        goals = {c: k for k, c in enumerate(self.path) if k > self._i or (k == self._i and c != here)}
        cost: dict[Cell, float] = {here: 0.0}
        prev: dict[Cell, tuple[Cell, str]] = {}
        heap = [(0.0, here)]
        while heap:
            d, c = heapq.heappop(heap)
            if d > cost[c]:
                continue
            if c in goals:
                out = []
                while c != here:
                    c, key = prev[c]
                    out.append(key)
                return out[::-1], d
            if len(cost) > 6000:
                break
            for key, (dx, dy) in DIRS.items():
                n = (c[0] + dx, c[1] + dy)
                if wall(c, key) or not (n in self.walk or self.photo.photographed(n)):
                    continue
                e = d + (LEAD if n in self.lead else 1.0 if n in self.path else RED if n in self.block
                         else 1.0 if n in self.walk else UNKNOWN)
                if e < cost.get(n, 1e9):
                    cost[n], prev[n] = e, (c, key)
                    heapq.heappush(heap, (e, n))
        return [], 0.0
