"""Leitura do chat por OCR (sem IA): ele anuncia encontro raro, “Fulana encountered a Christmas Dunsparce.”"""
from __future__ import annotations

import re
import time

import cv2
import numpy as np

from .vision.hud import REF_W, chat_box, hud_scale, last_scale
from .vision.motion import same_picture

CHAT_OCR = 1920 / REF_W                # escala do HUD em que o texto do chat já tem o tamanho que o OCR lê melhor

KEPT = 30                              # linhas lembradas, contando as que já subiram
KNOWN_H = 27                           # altura, no HUD, do pedaço de baixo procurado na leitura seguinte (duas linhas)

_TS = re.compile(r"^\s*\[?\d{1,2}:\d{2}(?::\d{2})?\]?\s*")
_RARE = re.compile(r"^\s*(?P<who>[A-Za-z0-9_]{3,20}|A player)\s+encountered\s+an?\s+"
                   r"(?P<what>[A-Za-z' .-]+?)[.!]?\s*$", re.I)
_SHINY = re.compile(r"^(?P<who>[A-Za-z0-9_]{2,20}?)encountered(an?)?shiny[A-Za-z'.-]+[.!]?$", re.I)


def anonymous_encounter(line: str) -> tuple[str, str]:
    """(hora “113427”, “Christmas Zubat”) se a linha é “A player encountered a...”: pode ser o encontro dela."""
    ts, m = _TS.match(line), _RARE.match(clean_line(line))
    if not ts or not m or m["who"].lower() != "a player":
        return "", ""
    return "".join(re.findall(r"\d", ts[0])).zfill(6), m["what"].strip()


def shiny_of_others(line: str, player_name: str) -> tuple[str, str]:
    """(hora “113427”, quem) se a linha anuncia o shiny de outra pessoa. Quem = “” no “A player encountered a…”.

    Conversa não conta, nem forma de evento que não é shiny. O OCR às vezes come os espaços."""
    ts = _TS.match(line)
    m = _SHINY.match(re.sub(r"\s", "", clean_line(line)))
    if not ts or not m or player_name and m["who"].lower() == player_name.lower():
        return "", ""
    hour, minute, *second = re.findall(r"\d+", ts[0])
    clock = f"{int(hour):02}{minute}{second[0] if second else '00'}"
    return clock, "" if m["who"].lower() == "aplayer" else m["who"]


def rare_encounter(lines: list[str], player_name: str) -> str:
    """'Christmas Dunsparce' se o chat anunciou um encontro raro DESTA jogadora; '' se não."""
    for line in reversed(lines):
        m = _RARE.match(clean_line(line))
        if m and player_name and m["who"].lower() == player_name.lower():
            return m["what"].strip()
    return ""


def chat_crop(img: np.ndarray, below: int = 0) -> np.ndarray:
    """O chat, no tamanho em que ele estiver. `below`: até onde a janela da batalha o cobre (com o HUD grande)."""
    x1, y1, x2, y2 = chat_box(img.shape, hud_scale(img) or last_scale(img.shape))
    return img[max(y1, min(below, y2 - 1)):y2, x1:x2]


def clean_line(text: str) -> str:
    return " ".join(_TS.sub("", text).split())


def _ink(crop: np.ndarray) -> np.ndarray:
    """Só as letras: o fundo do chat é transparente e muda enquanto ela anda."""
    return cv2.threshold(crop.max(axis=2), 140, 255, cv2.THRESH_BINARY)[1]


def _new_part(old: np.ndarray | None, new: np.ndarray, s: float) -> int:
    """De que altura para baixo o chat é novo: acha as duas últimas linhas da leitura anterior. 0 = tudo é novo."""
    high = round(KNOWN_H * s)
    if old is None or old.shape[1] != new.shape[1] or min(old.shape[0], new.shape[0]) <= high:
        return 0
    side = round(8 * s)                              # a barra de rolagem não sobe junto
    last, now = _ink(old[-high:, :-side]), _ink(new[:, :-side])
    if cv2.countNonZero(last) < 0.01 * last.size:
        return 0
    match = cv2.matchTemplate(now, last, cv2.TM_CCOEFF_NORMED)[:, 0]
    y = int(match.argmax())
    return y + high if match[y] > 0.85 else 0


class ChatReader:
    """Lê as últimas linhas do chat de tempos em tempos, à procura de anúncios novos."""

    def __init__(self, interval_s: float = 12.0, player_name: str = "", ocr=None):
        self.interval_s = interval_s
        self.player_name = player_name
        self._ocr = ocr                 # injetável (testes); padrão = read_block do RapidOCR
        self._last = 0.0
        self._crop: np.ndarray | None = None        # último recorte lido e o que estava escrito nele
        self._lines: list[str] = []
        self._first = True
        self._rare_seen: set[tuple[str, str]] = set()
        self.rare_maybe_old = False
        self.anonymous: list[tuple[str, str]] = []  # (hora, o quê) dos novos anúncios sem nome
        self.rare = ""                  # encontro raro anunciado na última leitura ("Christmas Dunsparce")

    @property
    def lines(self) -> list[str]:
        return self._lines

    def due(self, now: float | None = None) -> bool:
        return (now or time.time()) - self._last >= self.interval_s

    def soon(self) -> None:
        """Mudou algo que vale ler já."""
        self._last = min(self._last, time.time() - self.interval_s + 1)

    def read(self, img: np.ndarray, below: int = 0) -> list[str]:
        if self._ocr is None:
            from .vision.ocr import read_block
            self._ocr = read_block
        crop = chat_crop(img, below)
        s = last_scale(img.shape)
        if self._crop is not None and self._crop.shape == crop.shape and same_picture(self._crop, crop):
            return self._lines                      # ninguém escreveu nada desde a última leitura
        top = _new_part(self._crop, crop, s)        # o que já foi lido só subiu: lê o resto
        part, before = (crop[top:], self._lines) if top else (crop, [])
        rows = []
        if crop.shape[0] - top > 6 * s:              # às vezes não sobra nada abaixo do que já foi lido
            if top:                                  # sem uma folga, o OCR erra a linha encostada na beira
                part = cv2.copyMakeBorder(part, m := round(5 * s), m, 0, 0, cv2.BORDER_CONSTANT, value=(40, 25, 20))
            rows = sorted(self._ocr(part, max(0.5, min(1.5, CHAT_OCR / s))), key=lambda t: t[1][1])
        # junta pedaços da mesma linha (o OCR às vezes quebra)
        lines: list[tuple[int, list[tuple[int, str]]]] = []
        for text, (cx, cy) in rows:
            if lines and abs(lines[-1][0] - cy) < 4.6 * s:
                lines[-1][1].append((cx, text))
            else:
                lines.append((cy, [(cx, text)]))
        # mensagem longa quebra em 2 linhas: a continuação não começa com [hh:mm] — junta na anterior
        out = list(before)
        for t in (" ".join(t for _, t in sorted(parts, key=lambda p: p[0])) for _, parts in lines):
            if out and not _TS.match(t) and _TS.match(out[-1]):
                out[-1] = out[-1] + " " + t
            else:
                out.append(t)
        self._crop, self._lines = crop.copy(), out[-KEPT:]
        return self._lines

    def _new_rare(self, lines: list[str]) -> str:
        """Anúncio que ainda não tinha aparecido. A hora faz parte: a mesma espécie pode vir de novo mais tarde."""
        first, self._first = self._first, False
        fresh = []
        for t in lines:
            ts = _TS.match(t)
            key = ("".join(re.findall(r"\d", ts[0])) if ts else "", clean_line(t).lower())
            if _RARE.match(clean_line(t)) and key not in self._rare_seen:
                self._rare_seen.add(key)
                fresh.append(t)
        # na primeira leitura da sessão o anúncio pode ser de um encontro antigo: quem usa confere a espécie
        self.rare_maybe_old = first
        self.anonymous = [a for a in map(anonymous_encounter, fresh) if a[1]]
        return rare_encounter(fresh, self.player_name)

    def check(self, img: np.ndarray, now: float | None = None, below: int = 0) -> str:
        """O encontro raro desta jogadora que acabou de ser anunciado; '' se nenhum."""
        self._last = now or time.time()
        self.rare = self._new_rare(self.read(img, below))
        return self.rare
