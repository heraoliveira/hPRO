"""O rendimento da sessão: experiência e dinheiro que o jogo anunciou, e a média de cada zona (RN-146)."""
from __future__ import annotations

import csv
import io
import re
import time
from pathlib import Path

from ..files import read_text, write_atomic

HEAD = ["quando", "zona", "minutos", "batalhas", "capturas", "exp", "dinheiro"]
LEAST_MIN = 10                    # sessão mais curta que isso não diz quanto a zona rende
KEEP = 500
_EXP = re.compile(r"^(.+?)\s+gained\s+([\d.,\s]+?)\s*exp", re.I)
_MONEY = re.compile(r"dropped\s+\$\s*([\d.,]+)", re.I)


def gained(msg: str) -> tuple[str, int] | None:
    """(“Raichu”, 74) em “Raichu gained 74 Exp.”"""
    m = _EXP.match(msg.strip())
    n = int(re.sub(r"\D", "", m[2]) or 0) if m else 0
    return (m[1].strip(), n) if m and n else None


def dropped(msg: str) -> int:
    m = _MONEY.search(msg)
    return int(re.sub(r"\D", "", m[1]) or 0) if m else 0


def big(n: float) -> str:
    """55.679"""
    return f"{round(n):,}".replace(",", ".")


def lines(stats, usual: float = 0.0) -> tuple[str, str]:
    """(o que rendeu, quem ganhou quanto), para o painel, o registro e o Telegram."""
    h = stats.active() / 60
    first = f"{stats.encounters} batalhas  ·  {big(stats.exp)} de Exp.  ·  ${big(stats.money)}"
    if h >= 1 / 30:                                  # nos primeiros 2 minutos a conta por hora ainda pula muito
        first = f"{stats.encounters / h:.0f} batalhas por hora  ·  {big(stats.exp)} de Exp. " \
                f"({big(stats.exp / h)} por hora)  ·  ${big(stats.money)}"
    if usual:
        first += f"  ·  média desta zona: {big(usual)} de Exp. por hora"
    who = sorted(stats.exp_by.items(), key=lambda kv: -kv[1])
    return first, "  ·  ".join(f"{name.replace('-', ' ').title()} {big(n)}" for name, n in who[:8])


class Finds:
    """Os raros que apareceram, com o fim de cada um, e o que foi capturado: frames/achados.csv."""
    FIELDS = ("quando", "especie", "nivel", "raro", "resultado")

    def __init__(self, path: Path):
        self.path = path

    def add(self, species: str, level: int | None, rare: str, result: str) -> None:
        new = (time.strftime("%Y-%m-%d %H:%M"), species, level or "", rare, result)
        rows = [*self.rows(), dict(zip(self.FIELDS, new, strict=True))][-KEEP:]
        out = io.StringIO()
        w = csv.DictWriter(out, self.FIELDS, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(self.path, out.getvalue())

    def rows(self) -> list[dict]:
        """Do mais antigo para o mais novo."""
        try:
            return [r for r in csv.DictReader(io.StringIO(read_text(self.path))) if all(r.get(k) is not None
                                                                                        for k in self.FIELDS)]
        except (OSError, csv.Error, UnicodeDecodeError):
            return []


class Ledger:
    """Uma linha por sessão em frames/sessoes.csv."""

    def __init__(self, path: Path):
        self.path = path

    def rows(self) -> list[dict]:
        try:
            return list(csv.DictReader(io.StringIO(read_text(self.path))))
        except (OSError, csv.Error, UnicodeDecodeError):
            return []

    def usual(self, zone: str) -> float:
        """Exp. por hora desta zona, somando as sessões guardadas. 0 = ainda não se sabe."""
        exp = minutes = 0.0
        for r in self.rows():
            try:
                if r["zona"] == zone:
                    exp, minutes = exp + float(r["exp"]), minutes + float(r["minutos"])
            except (KeyError, TypeError, ValueError):
                continue
        return exp / minutes * 60 if minutes else 0.0

    def add(self, zone: str, stats) -> bool:
        if stats.active() < LEAST_MIN or not stats.encounters:
            return False
        rows = [[r.get(h) or "" for h in HEAD] for r in self.rows()][-(KEEP - 1):]
        rows.append([time.strftime("%Y-%m-%d %H:%M"), zone, f"{stats.active():.0f}", stats.encounters, stats.caught,
                     stats.exp, stats.money])
        out = io.StringIO()
        csv.writer(out, lineterminator="\n").writerows([HEAD, *rows])
        self.path.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(self.path, out.getvalue())
        return True
