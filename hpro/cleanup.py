"""O que o hPRO guarda no disco tem prazo e limite (RN-119): imagens de encontro e telas de diagnóstico saem."""
from __future__ import annotations

import csv
import time
from pathlib import Path

KEEP_DAYS = 3                     # imagens dos encontros e telas de diagnóstico
KEEP_RARE = 100                   # telas de shiny e raros: sem prazo, só as mais recentes
MAX_BYTES = 1_000_000_000         # tudo o que há em frames/: acima disso as mais antigas saem antes do prazo
EVERY_S = 3600

_next = 0.0


def due() -> bool:
    """De hora em hora basta."""
    global _next
    if time.time() < _next:
        return False
    _next = time.time() + EVERY_S
    return True


def tidy(frames: Path, trace=print, now: float | None = None) -> int:
    """Apaga o que passou do prazo ou do limite. Só mexe em imagens com nome dado pelo hPRO. Devolve quantas saíram."""
    old = (now or time.time()) - KEEP_DAYS * 86400
    meetings = _files(frames / "encontros", "????????-??????_*.jpg")
    screens = _files(frames, "????????-??????_*.png")
    rare = [f for f in screens if f[2].stem.endswith("_shiny")]
    common = sorted(meetings + [f for f in screens if f not in rare])
    gone = [f for f in common if f[0] < old] + rare[:-KEEP_RARE]
    left = [f for f in common if f[0] >= old] + rare[-KEEP_RARE:]        # as raras por último: são as que mais valem
    over = sum(size for _, size, _ in left) - MAX_BYTES
    for f in left:
        if over <= 0:
            break
        gone.append(f)
        over -= f[1]
    n = freed = 0
    for _, size, path in gone:
        try:
            path.unlink()
        except OSError:                              # aberta em outro programa: fica para a próxima
            continue
        n, freed = n + 1, freed + size
    if n:
        trace(f"🧹 {n} imagens antigas apagadas ({freed / 1e6:.0f} MB)")
        _trim(frames / "encontros")
    return n


def _files(folder: Path, pattern: str) -> list[tuple[float, int, Path]]:
    """(data, tamanho, arquivo), do mais antigo para o mais novo."""
    out = []
    for p in folder.glob(pattern):
        try:
            s = p.stat()
        except OSError:
            continue
        out.append((s.st_mtime, s.st_size, p))
    return sorted(out)


def _trim(folder: Path) -> None:
    """Tira do registro as linhas cuja imagem já saiu."""
    index = folder / "encontros.csv"
    try:
        with index.open(encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        keep = [r for r in rows if (folder / (r.get("imagem") or "?")).exists()]
        if not rows or len(keep) == len(rows):
            return
        new = index.with_suffix(".novo")
        with new.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, list(rows[0]), extrasaction="ignore")
            w.writeheader()
            w.writerows(keep)
        new.replace(index)
    except (OSError, ValueError, csv.Error):         # aberto no Excel: fica para a próxima
        pass
