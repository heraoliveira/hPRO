"""Registro dos encontros: uma imagem pequena da batalha e o que o bot concluiu, para conferir depois (RN-140).

Quem apaga as antigas é o `cleanup` (RN-119)."""
from __future__ import annotations

import csv
import html
import time
from pathlib import Path

import cv2
import numpy as np

FIELDS = ("quando", "especie", "nivel", "parecido", "sinais", "titulo", "resultado", "imagem")
CLOSE_CALL = 0.98                 # abaixo disto o desenho está um pouco diferente: vale olhar


class Album:
    def __init__(self, folder: Path):
        self.folder = folder
        self.index = folder / "encontros.csv"

    def add(self, picture: np.ndarray, species: str, level: int | None, likeness: float | None, signs: list[str],
            title: str) -> dict:
        """Guarda a imagem e devolve a linha do registro, que `finish` completa com o resultado."""
        when = time.strftime("%Y%m%d-%H%M%S")
        name = f"{when}_{species or 'desconhecido'}.jpg"
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / name).write_bytes(cv2.imencode(".jpg", picture, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes())
        return dict(zip(FIELDS, (when, species, level or "", "" if likeness is None else f"{likeness:.2f}",
                                 " + ".join(signs), title, "", name), strict=True))

    def finish(self, row: dict, result: str) -> None:
        new = not self.index.exists()
        with self.index.open("a", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, FIELDS)
            if new:
                w.writeheader()
            w.writerow({**row, "resultado": result})

    def log(self) -> list[dict]:
        """Os encontros anotados, do mais antigo para o mais novo."""
        try:
            with self.index.open(encoding="utf-8", newline="") as f:
                return list(csv.DictReader(f))
        except (OSError, csv.Error, UnicodeDecodeError):
            return []

    def rows(self) -> list[dict]:
        """Os encontros que ainda têm imagem, do mais novo para o mais antigo."""
        return [r for r in reversed(self.log()) if (self.folder / (r["imagem"] or "?")).exists()]

    def page(self) -> Path | None:
        """Monta a página para conferir: raros e diferentes primeiro, depois cada espécie. None = nada guardado."""
        rows = self.rows()
        if not rows:
            return None
        odd = [r for r in rows if r["sinais"] or not r["parecido"] or float(r["parecido"]) < CLOSE_CALL]
        species: dict[str, list[dict]] = {}
        for r in rows:
            species.setdefault(r["especie"] or "não reconhecido", []).append(r)
        parts = [_section(f"Raros, diferentes ou vistos pela 1ª vez ({len(odd)})", odd)]
        parts += [_section(f"{_name(k)} ({len(v)})", v) for k, v in sorted(species.items())]
        out = self.folder / "encontros.html"
        out.write_text(_PAGE.format(total=len(rows), parts="\n".join(parts)), encoding="utf-8")
        return out


def _name(species: str) -> str:
    return species.replace("-", " ").title()


def _section(title: str, rows: list[dict]) -> str:
    return f"<h2>{html.escape(title)}</h2><div class=g>{''.join(map(_card, rows))}</div>"


def _card(r: dict) -> str:
    w = r["quando"]
    like = f"desenho {float(r['parecido']):.0%} igual ao normal" if r["parecido"] else "sem desenho para comparar"
    level = f" Lv{r['nivel']}" if r["nivel"] else ""
    lines = [f"<b>{html.escape(_name(r['especie'] or '?'))}{level}</b>",
             f"{w[6:8]}/{w[4:6]} {w[9:11]}:{w[11:13]} · {html.escape(r['resultado'])}", like]
    if r["sinais"]:
        lines.append(f"<em>✨ {html.escape(r['sinais'])}</em>")
    text = "<br>".join(lines)
    return f"<figure><img loading=lazy src='{html.escape(r['imagem'])}'><figcaption>{text}</figcaption></figure>"


_PAGE = """<!DOCTYPE html><html lang=pt-BR><meta charset=utf-8><title>hPRO: encontros</title><style>
body{{background:#0b1220;color:#e5ecf6;font:15px/1.45 "Segoe UI",sans-serif;margin:24px}}
h1{{font-size:24px;margin:0 0 4px}}h2{{font-size:18px;margin:28px 0 10px;color:#22d3ee}}
.g{{display:grid;grid-template-columns:repeat(auto-fill,minmax(340px,1fr));gap:12px}}
figure{{margin:0;background:#152238;border-radius:8px;overflow:hidden}}img{{width:100%;display:block}}
figcaption{{padding:8px 10px}}em{{color:#facc15;font-style:normal}}
</style><h1>Encontros guardados: {total}</h1>
<p>Ficam guardados por 3 dias. Se um raro passou, ele está aqui: compare o desenho com os outros da mesma espécie.</p>
{parts}
</html>
"""
