"""Lê o estado da batalha a partir de um screenshot da janela do jogo."""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from ..gamedata import Move, get_data, slug
from . import layout as L
from .hud import hud_scale, last_scale
from .layout import Anchor, Rect
from .motion import same_picture
from .ocr import read_line

ASSETS = Path(__file__).resolve().parent.parent / "assets"


@dataclass
class MoveSlot:
    index: int
    text: str
    move: Move | None
    pp: int | None
    pp_max: int | None


@dataclass
class BattleState:
    in_battle: bool
    anchor: Anchor | None = None
    title: str = ""
    enemy: str | None = None          # nome normalizado (slug) do Pokémon selvagem
    enemy_raw: str = ""
    encounter: str = "unknown"        # wild | other (treinador/jogador) | unknown (título ilegível)
    caught: bool | None = None        # pokébola sob o nível do adversário: True já capturado; None = não leu
    enemy_level: int | None = None
    enemy_hp: float | None = None     # 0..1
    enemy_status: str = ""            # "" | "par" | "slp" | "psn" | "brn" | "frz" | "status"
    shiny: bool = False
    form: str = ""              # forma especial no título (ex.: "Christmas", "Shiny")
    own: str | None = None
    own_hp: float | None = None
    own_level: int | None = None
    own_attack: tuple[int, int] | None = None      # (Atk., Sp. Atk.) da ficha dele, se foi lida
    panel: str = ""                   # "attack" | "pokemon" | "" (vazio/outro)
    message_visible: bool = False
    buttons_ready: bool = False       # botões vermelhos = aguardando decisão
    moves: list[MoveSlot] = field(default_factory=list)


# ---------------------------------------------------------------- utilitários de imagem
def fit(a: Anchor, upscale: float) -> float:
    """Ampliação para o OCR: com a janela grande a letra já é grande, e ampliar só gasta CPU (e atrapalha)."""
    return upscale * min(1.0, 1.33 / a.scale)


def crop(img: np.ndarray, r: Rect) -> np.ndarray:
    h, w = img.shape[:2]
    x1, y1, x2, y2 = max(0, r[0]), max(0, r[1]), min(w, r[2]), min(h, r[3])
    return img[y1:y2, x1:x2]


def hp_ratio(bar: np.ndarray, mine: bool = False) -> float | None:
    """Fração preenchida de uma barra de HP (verde/amarela/vermelha).

    A do adversário enche a partir da esquerda; a dela (`mine`) é espelhada: o que resta fica encostado na direita."""
    if bar.size == 0:
        return None
    hsv = cv2.cvtColor(bar, cv2.COLOR_BGR2HSV)
    colored = (hsv[..., 1] > 90) & (hsv[..., 2] > 110)
    hue = hsv[..., 0]
    # verde(35-85), amarelo/laranja(10-34), vermelho(0-9 ou >160); exclui azul da barra de XP
    hp_hue = (hue < 90) | (hue > 160)
    col = (colored & hp_hue).mean(axis=0) > 0.4
    if not col.any():
        return 0.0
    if mine:
        col = col[::-1]
    last = int(np.nonzero(col)[0].max()) + 1
    return round(min(1.0, last / col.size), 3)


def red_fraction(img: np.ndarray) -> float:
    if img.size == 0:
        return 0.0
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    red = ((hsv[..., 0] < 8) | (hsv[..., 0] > 170)) & (hsv[..., 1] > 120) & (hsv[..., 2] > 90)
    return float(red.mean())


def caught_mark(img: np.ndarray) -> bool | None:
    """Pokébola pequena sob o nível do adversário: o jogo marca assim as espécies já capturadas.

    Exige o vermelho E o branco da bola juntos (uma seta ou mancha vermelha sozinha não conta).
    None quando o recorte está vazio (janela fora da tela)."""
    if img is None or img.size == 0:
        return None
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    n = h.size
    red = (((h < 8) | (h > 170)) & (s > 110) & (v > 110)).sum() / n
    white = ((s < 45) & (v > 200)).sum() / n
    return bool(red >= 0.006 and white >= 0.012)


def gold_mark(img: np.ndarray) -> bool:
    """O jogo marca o Pokémon shiny com um 'S' dourado ao lado do nome."""
    if img.size == 0:
        return False
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    gold = (hsv[..., 0] >= 15) & (hsv[..., 0] <= 34) & (hsv[..., 1] > 120) & (hsv[..., 2] > 150)
    return int(gold.sum()) >= max(6, int(gold.size * 0.04))


def sex_mark(img: np.ndarray) -> str:
    """♂ azul ou ♀ rosa, antes do nível do adversário. "" = não tem ou não deu para ver."""
    if img.size == 0:
        return ""
    hsv = cv2.cvtColor(img[:, int(0.6 * img.shape[1]):], cv2.COLOR_BGR2HSV)
    strong, hue = (hsv[..., 1] > 110) & (hsv[..., 2] > 120), hsv[..., 0]
    blue, pink = (strong & (hue > 92) & (hue < 125)).mean(), (strong & (hue > 145) & (hue < 178)).mean()
    return "" if max(blue, pink) < 0.012 else "♂" if blue > pink else "♀"


def status_badge(img: np.ndarray) -> str:
    """Selo de status do adversário (aparece acima do 'Lv'). Retorna '' se não houver."""
    if img.size == 0:
        return ""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    bright = hsv[..., 2] > 165
    if bright.mean() < 0.3:
        return ""
    hue = float(np.median(hsv[..., 0][bright]))
    sat = float(np.median(hsv[..., 1][bright]))
    if sat < 50:
        return "slp"
    if 18 <= hue <= 35:
        return "par"
    if 125 <= hue <= 160:
        return "psn"
    if 5 <= hue < 18:
        return "brn"
    if 85 <= hue < 125:
        return "frz"
    return "status"


def panel_open(img: np.ndarray, a: Anchor) -> bool:
    """Há golpes, equipe ou itens na coluna da direita? Fechada, ela é toda escura (0%); aberta, de 0,9% para cima."""
    c = crop(img, a.rect(L.BAG))
    return c.size > 0 and float((c.max(axis=2) > 110).mean()) > 0.003


def message_box_visible(img: np.ndarray) -> bool:
    """A caixa de mensagem é escura e cinza; a arena atrás é verde/marrom e saturada."""
    if img.size == 0:
        return False
    top = img.max(axis=2)
    # a diferença entre as cores, e não a saturação: num ponto escuro, a luz do pôr do sol já parecia “colorida”
    return float(((top < 90) & (top - img.min(axis=2) < 26)).mean()) > 0.6


_PP = re.compile(r"(\d{1,2})\s*/\s*(\d{1,2})")


VERSUS = re.compile(r"\s*v\s*s?\s*\.", re.IGNORECASE)


def parse_title(title: str) -> tuple[str, bool]:
    """'Jogador VS. Wild Rattata' -> ('Rattata', True). Tolera OCR ruim ('V.  ild Rattata')."""
    t = title.strip()
    # o nome dela sai muitas vezes colado: “HeraoliveiraVS. Wild”; sem o “VS.”, o “Wild” é que separa os dois lados
    m = VERSUS.search(t) or re.search(r"\bvs\b", t, re.IGNORECASE)
    if m is None and (glued := re.search(r"wild\s*(?=\S)", t, re.IGNORECASE)):
        return t[glued.end():].strip(" .:"), True
    right = t[m.end():] if m else t
    right = right.strip(" .:")
    w = re.match(r"(?:w?\s*[il1|]\s*[il1|]?\s*d)\s+(.+)$", right, re.IGNORECASE)
    w2 = re.match(r"wild(.+)$", right, re.IGNORECASE)
    if w:
        return w.group(1).strip(), True
    if w2:
        return w2.group(1).strip(), True
    return right, False


def split_form(name: str, find_pokemon) -> tuple[str, str]:
    """'Christmas Zubat' -> ('Zubat', 'Christmas'); 'Mr. Mime' -> ('Mr. Mime', '').

    O jogo põe a forma especial antes da espécie. Só vale quando o resto do título é uma espécie certa e a
    palavra a mais é uma palavra de verdade (o OCR às vezes solta letras perdidas)."""
    words = name.split()
    if len(words) < 2 or find_pokemon(name, cutoff=0.92):
        return name, ""
    for n in (1, 2):
        rest = " ".join(words[n:])
        extra = " ".join(words[:n])
        if difflib.SequenceMatcher(None, extra.lower(), "wild").ratio() > 0.7:
            continue                                 # “WWild Ledyba”: é o Wild do título, com uma letra a mais
        if rest and re.fullmatch(r"[A-Z][a-z]{3,}(?: [A-Z][a-z]{2,})?", extra) and find_pokemon(rest, cutoff=0.88):
            return rest, extra
    return name, ""


def parse_pp(text: str, known_max: int | None) -> tuple[int | None, int | None]:
    """Interpreta o texto de PP lido por OCR ("20/20", "20 20", "40/4", "30130"...).

    O '/' costuma sumir ou virar '1'; usamos o PP máximo do banco de dados para separar.
    """
    m = _PP.search(text)
    if m and (known_max is None or (int(m.group(2)) == known_max and int(m.group(1)) <= known_max)):
        return int(m.group(1)), int(m.group(2))
    nums = re.findall(r"\d+", text)
    if len(nums) >= 2 and (known_max is None or (int(nums[-1]) == known_max and int(nums[0]) <= known_max)):
        return int(nums[0]), int(nums[-1])
    digits = "".join(nums)
    if not digits or known_max is None:
        return None, known_max
    mx = str(known_max)
    if digits.endswith(mx) and len(digits) > len(mx):
        cur = digits[: -len(mx)]
        if cur == "1":
            return None, known_max  # só sobrou a barra lida como '1'
        if int(cur) > known_max and cur.endswith("1"):
            cur = cur[:-1]  # '/' lido como '1'
        if cur and int(cur) <= known_max:
            return int(cur), known_max
    # só um número legível: se for <= máx, é o atual
    first = int(nums[0])
    if first <= known_max:
        return first, known_max
    return None, known_max


# ---------------------------------------------------------------- localizador do logo
class AnchorFinder:
    """Acha a janela da batalha pelo logo dela.

    Procura em meia resolução e confirma na resolução cheia. Com a batalha aberta, olha primeiro onde
    o logo estava (~2 ms). A janela pode ser aumentada dentro do jogo, então o tamanho aprendido é só o
    primeiro palpite: se ele deixa de servir, os outros continuam sendo tentados."""

    def __init__(self, template: np.ndarray | None = None, threshold: float = 0.8, scale: float | None = None):
        if template is None:
            # cv2.imread não abre arquivo em pasta com acento
            raw = np.frombuffer((ASSETS / "battle_logo.png").read_bytes(), np.uint8)
            template = cv2.imdecode(raw, cv2.IMREAD_COLOR)
        self.tpl = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)
        self.threshold = threshold
        self.scale: float | None = scale or None        # escala da última batalha vista
        self.last: Anchor | None = None
        self._misses = 0

    def _match(self, gray: np.ndarray, s: float) -> tuple[float, tuple[int, int]]:
        t = cv2.resize(self.tpl, None, fx=s, fy=s, interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC)
        if t.shape[0] >= gray.shape[0] or t.shape[1] >= gray.shape[1]:
            return 0.0, (0, 0)
        _, mx, _, loc = cv2.minMaxLoc(cv2.matchTemplate(gray, t, cv2.TM_CCOEFF_NORMED))
        return float(mx), loc

    def _around(self, gray: np.ndarray, a: Anchor, scales, margin: int) -> tuple[float, Anchor]:
        """Melhor encaixe perto de `a`, na resolução cheia."""
        h, w = (int(v * max(scales)) + 2 for v in self.tpl.shape)
        x, y = max(0, a.x - margin), max(0, a.y - margin)
        roi = gray[y:a.y + h + margin, x:a.x + w + margin]
        best = (0.0, a)
        for s in scales:
            score, loc = self._match(roi, float(s))
            if score > best[0]:
                best = (score, Anchor(x + loc[0], y + loc[1], float(s)))
        return best

    def find(self, img: np.ndarray) -> Anchor | None:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        if self.last is not None:
            score, a = self._around(gray, self.last, (self.last.scale,), 6)
            if score >= self.threshold:
                self.last = a
                return a
        half = cv2.resize(gray, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        # a janela acompanha o tamanho do HUD, se ninguém a aumentou separado
        hud = hud_scale(img) or last_scale(img.shape)
        scales = [hud * f for f in (1.0, 0.95, 1.05)]
        if self.scale:
            scales.insert(0, self.scale)
        a = self._search(gray, half, scales)
        if a is None:
            self._misses += 1
            if self._misses % 10 == 1:                   # todos os tamanhos: só de vez em quando
                a = self._search(gray, half, np.arange(0.5, 2.51, 0.05))
        self.last = a
        if a is not None:
            self.scale, self._misses = a.scale, 0
        return a

    def _search(self, gray: np.ndarray, half: np.ndarray, scales) -> Anchor | None:
        hits = []
        for s in scales:
            score, loc = self._match(half, float(s) * 0.5)
            hits.append((score, loc, float(s)))
        for score, loc, s in sorted(hits, reverse=True)[:4]:
            if score < 0.6:
                break
            near = Anchor(loc[0] * 2, loc[1] * 2, s)
            # escala fina: um erro de 2% já desloca os cliques do outro lado da janela em ~15 pixels
            score, a = self._around(gray, near, [s + d / 100 for d in range(-6, 7)], 10)
            if score >= self.threshold:
                return a
        return None

    def quick(self, img: np.ndarray, threshold: float = 0.75) -> bool:
        """Batalha abriu? Versão rápida (~3 ms) para checar várias vezes por segundo andando.

        Uma escala só (a aprendida; o tamanho do HUD, se ele mudou), em 1/4 da resolução. Quem confirma
        a batalha de verdade continua sendo `find`."""
        hud = last_scale(img.shape)
        sizes = [self.scale] if self.scale and abs(self.scale / hud - 1) < 0.03 else [hud, *filter(None, [self.scale])]
        small = cv2.cvtColor(cv2.resize(img, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
        return any(self._match(small, 0.25 * s)[0] >= threshold for s in sizes)


def ink(img: np.ndarray, upscale: float, floor: int = 170, span: int = 60) -> np.ndarray:
    """Só o texto branco, em preto no papel branco: a arena de dia, clara, confundia o OCR."""
    white = cv2.resize(img, None, fx=upscale, fy=upscale, interpolation=cv2.INTER_CUBIC).min(axis=2).astype(np.float32)
    ink = (255 - np.clip((white - floor) / span, 0, 1) * 255).astype(np.uint8)
    return cv2.cvtColor(cv2.copyMakeBorder(ink, 10, 10, 12, 12, cv2.BORDER_CONSTANT, value=255), cv2.COLOR_GRAY2BGR)


# ---------------------------------------------------------------- leitor
class BattleReader:
    def __init__(self, finder: AnchorFinder | None = None):
        self.finder = finder or AnchorFinder()
        self.data = get_data()
        self.known: dict[str, int | None] = {}       # {golpe: PP} do Pokémon em campo, pela ficha e pelos turnos
        self._labels: dict[str, tuple[np.ndarray, str]] = {}      # último recorte de cada rótulo e o texto lido

    def _label(self, name: str, img: np.ndarray, upscale: float) -> str:
        """Texto de um rótulo da arena. Um brilho de chuva ou folha atrás dele não pede outra leitura."""
        old = self._labels.get(name)
        if old is None or not same_picture(old[0], img, 0.004):
            old = self._labels[name] = (img.copy(), read_line(img, upscale))
        return old[1]

    def _level(self, name: str, img: np.ndarray, a: Anchor, label: Rect) -> int | None:
        """O nível, no fim do rótulo. O texto é branco com contorno preto: sobra só ele, sem a arena atrás."""
        x1, y1, x2, y2 = label
        c = crop(img, a.rect((x1 + round(0.74 * (x2 - x1)), y1 - 1, x2 + 6, y2 + 1)))
        if c.size == 0:
            return None
        seen: list[int] = []
        for i, (floor, span) in enumerate(((170, 60), (150, 50), (120, 80), (140, 60))):
            # tem de acabar no número: em 28/12 o “1” de “41” saiu como “一”, ficou 4, e um Arbok raro foi derrubado
            m = re.search(r"(\d{1,3})[\s.,:;'`]*$", self._label(f"{name}{i}", ink(c, fit(a, 4.0), floor, span), 1.0))
            n = int(m.group(1)) if m else 0
            if n in seen:                            # duas leituras iguais: um “20” lido como “2” já custou um alvo
                return n
            if 1 <= n <= 100:
                seen.append(n)
        for i in range(4):
            self._labels.pop(f"{name}{i}", None)     # não saiu desta vez: lê de novo na próxima olhada
        return None

    def buttons_red(self, img: np.ndarray, a: Anchor) -> bool:
        """Os botões da batalha estão acesos? Com uma mensagem na tela, isso sozinho não quer dizer que é a vez dela."""
        reds = [red_fraction(crop(img, self._btn_rect(a, k))) for k in ("fight", "items", "run")]
        return sum(r > 0.12 for r in reds) >= 2

    def confirms_form(self, img: np.ndarray, form: str) -> bool:
        """O título diz esta forma também lido em outros tamanhos? Um tropeço do OCR não se repete neles."""
        a = self.finder.find(img)
        if a is None:
            return True                              # não deu para conferir: na dúvida, é raro
        agree = 0
        for size in (1.25, 1.5, 3.0):
            raw, wild = parse_title(title := read_line(crop(img, a.rect(L.TITLE)), upscale=fit(a, size)))
            said = split_form(raw, self.data.find_pokemon)[1] if wild or raw != title.strip(" .:") else ""
            agree += difflib.SequenceMatcher(None, said.lower(), form.lower()).ratio() >= 0.8
        return agree >= 2

    def read(self, img: np.ndarray, want_moves: bool = True, anchor: Anchor | None = None) -> BattleState:
        """`anchor`: posição da janela, se já foi achada nesta mesma imagem."""
        a = anchor or self.finder.find(img)
        if a is None:
            return BattleState(in_battle=False)
        st = BattleState(in_battle=True, anchor=a)

        # título -> nome do adversário
        st.title = read_line(crop(img, a.rect(L.TITLE)), upscale=fit(a, 2.0))
        st.enemy_raw, has_wild = parse_title(st.title)
        name, form = split_form(st.enemy_raw, self.data.find_pokemon)
        # sem achar onde acaba o nome dela, o que vem antes da espécie pode ser ele, e não uma forma
        whole = not has_wild and st.enemy_raw == st.title.strip(" .:")
        st.enemy_raw, st.form = name, "" if whole else form
        st.enemy = self.data.find_pokemon(st.enemy_raw) if st.enemy_raw else None
        if not st.enemy and st.enemy_raw and " " in st.enemy_raw:
            st.enemy = self.data.find_pokemon(st.enemy_raw.split()[-1])
        # selvagem = "Wild" no título, ou o nome lido é um Pokémon; treinador = nome que não é Pokémon;
        # título ilegível fica "unknown" (não vira selvagem por padrão)
        if has_wild or st.enemy is not None:
            st.encounter = "wild"
        elif len(st.enemy_raw.strip()) >= 3:
            st.encounter = "other"

        st.message_visible = message_box_visible(crop(img, a.rect(L.MESSAGE)))
        # com uma mensagem na tela ninguém decide nada: nome, nível e painel ficam para quando ela sair
        busy = st.message_visible and not want_moves
        st.enemy_level = None if busy else self._level("enemy", img, a, L.ENEMY_LABEL)
        st.enemy_hp = hp_ratio(crop(img, a.rect(L.ENEMY_HP)))
        st.enemy_status = status_badge(crop(img, a.rect(L.ENEMY_STATUS)))
        st.shiny = gold_mark(crop(img, a.rect(L.SHINY_MARK)))
        st.caught = caught_mark(crop(img, a.rect(L.CAUGHT_MARK)))
        st.own_hp = hp_ratio(crop(img, a.rect(L.OWN_HP)), mine=True)
        if not busy:
            st.own_level = self._level("own", img, a, L.OWN_LABEL)
            name = crop(img, a.rect(L.OWN_NAME))
            if name.size:
                st.own = self.data.find_pokemon(self._label("own_name", ink(name, fit(a, 4.0)), 1.0), cutoff=0.75) \
                    or self.data.find_pokemon(self._label("own_name_raw", name, fit(a, 4.0)), cutoff=0.75)

        st.buttons_ready = self.buttons_red(img, a) and not st.message_visible

        panel = read_line(crop(img, a.rect(L.PANEL_TITLE)), fit(a, 3.0)).lower()
        if "attack" in panel:
            st.panel = "attack"
        elif "pok" in panel:
            st.panel = "pokemon"
        elif "item" in panel:
            st.panel = "items"
        if st.panel == "attack" and want_moves:
            st.moves = self.read_moves(img, a)
        return st

    def _btn_rect(self, a: Anchor, key: str) -> Rect:
        x, y = L.BUTTONS[key]
        hx, hy = L.BUTTON_HALF
        return a.rect((x - hx, y - hy - 8, x + hx, y + hy - 8))

    def read_moves(self, img: np.ndarray, a: Anchor) -> list[MoveSlot]:
        rects = [L.move_rects(i)[:2] for i in range(4)]
        names = [read_line(crop(img, a.rect(nr)), fit(a, 3.0)) for nr, _ in rects]
        moves = self._from_card(names, [self.data.find_move(n) if n else None for n in names])
        out, dim = [], []
        for i, (nr, pr) in enumerate(rects):
            if not names[i] and moves[i] is None:
                continue
            cur, mx = self._read_pp(crop(img, a.rect(pr)), a, moves[i])
            ink = min(float(np.percentile(crop(img, a.rect(r)).min(axis=2), 99)) for r in (nr, pr))
            dim.append(ink < 180)                # letra branca = 255; o jogo apaga para 128 o golpe que não deixa usar
            out.append(MoveSlot(i, names[i] or moves[i].name, moves[i], cur, mx))
        if not all(dim):                         # todos apagados: o painel ainda está aparecendo
            for m, off in zip(out, dim, strict=True):
                if off:                          # o “0/5” apagado saía “1/5”
                    m.pp = 0
                elif m.pp == 0:                  # aceso tem PP: o número é que foi mal lido
                    m.pp = None
        return out

    def _from_card(self, texts: list[str], moves: list[Move | None]) -> list[Move | None]:
        """Nome cortado pelo OCR (“Ta W”): é um dos golpes que a ficha dele mostrou e que não apareceu nos outros."""
        left = [n for n in self.known if n not in {m.name for m in moves if m}]
        for i, m in enumerate(moves):            # “Pound” lido “Round”, que também é um golpe
            if m and m.name not in self.known and difflib.get_close_matches(m.name, left, 1, 0.75):
                moves[i] = None
        holes = [i for i, m in enumerate(moves) if m is None]
        pairs = sorted(((difflib.SequenceMatcher(None, slug(texts[i]), n).ratio(), i, n) for i in holes for n in left),
                       reverse=True)
        for score, i, n in pairs:
            if i in holes and n in left and (score >= 0.5 or len(holes) == len(left) == 1 < sum(m is not None
                                                                                               for m in moves)):
                moves[i] = self.data.find_move(n)
                holes.remove(i)
                left.remove(n)
        return moves

    def _read_pp(self, spot: np.ndarray, a: Anchor, move: Move | None) -> tuple[int | None, int | None]:
        """O PP que resta. Leitura duvidosa (a “/” que virou 1, ou mais PP do que ele tinha) é refeita em outro
        tamanho; vale a que se repete ou a mais perto do que já se sabia (RN-151)."""
        top = move.pp if move else None
        last = self.known.get(move.name) if move else None
        seen: list[int] = []
        one = False
        for size in (3.0, 4.0, 2.2):
            text = read_line(spot, upscale=fit(a, size))
            cur, mx = parse_pp(text, top)
            if cur is None:
                one = one or re.sub(r"\D", "", text) == f"1{top}"       # “1/10” sem a barra
                continue
            slash = "/" in text
            if slash and (last is None or last - 2 <= cur <= last):
                return cur, mx
            if cur in seen and last is None:         # duas leituras iguais
                return cur, mx
            seen.append(cur)
            if (not slash or last is not None) and cur >= 10 and cur % 10 == 1:
                seen.append(cur // 10)               # “1 15” lido “1115”: pode ser 11 ou 1
        if not seen:
            return 1 if one and (last is None or last <= 3) else last, top
        if last is not None:
            return min(seen, key=lambda v: (v > last, abs(v - last))), top
        return seen[0], top

    def click_point(self, a: Anchor, what: str, index: int = 0) -> tuple[int, int]:
        if what == "move":
            return a.point(L.move_rects(index)[2])
        if what == "party":
            return a.point(L.PARTY_SLOTS[index])
        return a.point(L.BUTTONS[what])


# ---------------------------------------------------------------- equipe
def party_slots(img: np.ndarray, a: Anchor) -> list[dict]:
    """Analisa a grade "Choose Pokemon": ocupado? apagado (ativo/desmaiado)?"""
    out = []
    hx, hy = L.PARTY_SLOT_HALF
    for i, (x, y) in enumerate(L.PARTY_SLOTS):
        c = crop(img, a.rect((x - hx, y - hy, x + hx, y + hy)))
        if c.size == 0:
            out.append({"slot": i, "occupied": False, "bright": False})
            continue
        v = cv2.cvtColor(c, cv2.COLOR_BGR2HSV)[..., 2]
        occupied = float((v > 40).mean()) > 0.08
        bright = float((v > 120).mean()) > 0.08   # ícone aceso = disponível p/ trocar
        out.append({"slot": i, "occupied": occupied, "bright": bright})
    return out
