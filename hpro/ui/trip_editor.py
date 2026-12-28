"""Ver e corrigir o trajeto gravado até o Pokécenter ou o Pokémart, na foto de cada lugar (RN-155)."""
from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import messagebox, ttk

import cv2
import numpy as np

from ..control import trip as tr
from ..control.photomap import BLOCK, WALK, Cell, PhotoMap
from .area_editor import AreaEditor, render
from .theme import C

SIDES = {"up": "para cima", "down": "para baixo", "left": "para a esquerda", "right": "para a direita"}
LINE, LOOSE = (255, 255, 255), (200, 60, 230)          # BGR: por onde vai; tiles soltos, que não chegam ao fim


class TripEditor(AreaEditor):
    TOOLS = (("path", "🟦  Caminho"), ("end", "🏁  Fim deste trecho"), ("block", "🟥  Evitar"),
             ("erase", "🧽  Apagar"), ("pan", "✋  Mover o mapa"))
    HEADING = "Corrigir"
    CLEAR = "Refazer trecho"
    HELP = ("Azul é por onde ela vai; a linha branca mostra a\nordem, e o círculo, onde o trecho acaba (a porta\n"
            "ou o balcão).\n\nPontos brancos: como ela sai da grama até o\ncomeço do caminho.\n\n"
            "Pinte os tiles sem deixar buraco: ela usa o\ncaminho mais curto por eles.\n\n"
            "Vermelho ela só atravessa se a volta for\nmuito maior.")

    def __init__(self, master, zone: PhotoMap, trip: tr.Trip,
                 where: Callable[[PhotoMap], Cell | None] = lambda _p: None, log=print,
                 on_save: Callable[[], None] = lambda: None) -> None:
        self.zone, self.trip, self._where_in = zone, trip, where
        self.leg = 0
        self.paths = [list(k.path) for k in trip.legs]           # como estão agora: na ordem, se ninguém mexeu
        self.ends = [k.path[-1] if k.path else None for k in trip.legs]
        self.sides = [k.exit or k.facing for k in trip.legs]
        self.paint_of = [dict(p.cells) for p in trip.places]
        super().__init__(master, trip.places[trip.legs[0].place], lambda: self._where_in(self.map), log=log,
                         on_save=on_save)
        self.title(f"hPRO — trajeto até o {trip.title} ({zone.name})")
        self.tool.set("path")
        self._saved = self._state()
        self._pick()

    # ------------------------------------------------------------ janela
    def _names(self) -> list[str]:
        inside = next((k.place for k in self.trip.legs if k.counter), -1)
        out = []
        for i, k in enumerate(self.trip.legs):
            here = self.zone.name if k.place == 0 else self.trip.title if k.place == inside else f"lugar {k.place + 1}"
            what = "até o balcão" if k.counter else "até a porta" if k.exit else \
                "volta à caça" if i == len(self.trip.legs) - 1 else "até a conversa"
            out.append(f"{i + 1}. {here}: {what}")
        return out

    def _top(self, side) -> None:
        ttk.Label(side, text="Trecho", style="CardTitle.TLabel").pack(anchor="w")
        self.which = tk.IntVar(value=0)
        for i, text in enumerate(self._names()):
            tk.Radiobutton(side, text=text, value=i, variable=self.which, indicatoron=False, bg=C["app"], fg=C["text"],
                           selectcolor=C["accent_strong"], activebackground=C["card_hover"],
                           activeforeground=C["text"], relief="flat", bd=0, anchor="w", padx=10, pady=5,
                           takefocus=False, command=self._pick).pack(fill="x", pady=2)
        row = ttk.Frame(side, style="Card.TFrame")
        row.pack(fill="x", pady=(6, 10))
        self.side_lbl = ttk.Label(row, style="Card.TLabel")
        self.side_lbl.pack(side="left")
        self.side_box = ttk.Combobox(row, values=list(SIDES.values()), width=16, state="readonly")
        self.side_box.pack(side="right")
        self.side_box.bind("<<ComboboxSelected>>", self._side_chosen)

    def _foot(self, foot) -> None:
        ttk.Button(foot, text="Salvar", style="CardAccent.TButton", command=self.save,
                   takefocus=False).pack(side="left")
        ttk.Button(foot, text="Fechar", command=self.close, takefocus=False).pack(side="right")

    def _pick(self) -> None:
        """Mostra o trecho escolhido, na foto do lugar dele."""
        self.leg = self.which.get()
        k = self.trip.legs[self.leg]
        place = self.trip.places[k.place]
        moved, self.map = place is not self.map, place
        self.cells = self.paint_of[k.place]
        self.me = None if moved else self.me
        turns = bool(k.exit or k.facing)
        self.side_lbl.configure(text="Sai pela porta" if k.exit else "Vira" if k.facing else "")
        self.side_box.configure(state="readonly" if turns else "disabled")
        self.side_box.set(SIDES.get(self.sides[self.leg], ""))
        self.fit() if moved else self.redraw()
        self.tell()

    def _side_chosen(self, _e=None) -> None:
        self.undo = [*self.undo[-49:], self._state()]
        self.sides[self.leg] = next(k for k, v in SIDES.items() if v == self.side_box.get())
        self.side_box.selection_clear()

    # ------------------------------------------------------------ o caminho
    def path(self, i: int) -> tuple[list[Cell], set[Cell]]:
        """(caminho na ordem, tiles que não chegam ao fim). O que ninguém mexeu fica como foi gravado."""
        if self.paths[i] == self.trip.legs[i].path and self.ends[i] == self.trip.legs[i].path[-1]:
            return list(self.paths[i]), set()
        return tr.ordered(set(self.paths[i]), self.ends[i])

    def missing(self, i: int) -> str:
        """O que falta neste trecho ('' = nada)."""
        path, loose = self.path(i)
        if not path:
            return "marque onde ele acaba, com “Fim deste trecho”"
        return "há um buraco no caminho: ligue os tiles roxos ao resto, ou apague-os" if loose else ""

    def approach(self) -> tuple[Cell, list[Cell]] | None:
        """Da grama ao começo do caminho: (tile de onde sai, por onde passa). None = não há como chegar."""
        path, _ = self.path(0)
        photo = PhotoMap(self.map.name, self.map.tile, seen=self.map.seen, origin=self.map.origin,
                         cells=self.paint_of[0])
        green = {c for c, v in self.zone.cells.items() if v == WALK}
        if not path or not green:
            return None
        if green & set(path):
            return next(iter(green & set(path))), []
        track, best = tr.Track(photo, path), None
        for c in green:
            keys = track._detour(c, lambda _c, _k: False)
            if keys and (best is None or len(keys) < len(best[1])):
                best = c, keys
        if best is None:
            return None
        (x, y), out = best[0], []
        for key in best[1]:
            x, y = x + tr.DIRS[key][0], y + tr.DIRS[key][1]
            out.append((x, y))
        return best[0], out

    def tell(self, before: str = "") -> None:
        """Diz se o trecho está bom."""
        why = self.missing(self.leg)
        if why:
            self.say(f"Falta: {why}.", bad=True)
            return
        text = f"{before}Trecho {self.leg + 1}: {len(self.path(self.leg)[0])} tile(s), sem buracos."
        if self.leg == 0:
            way = self.approach()
            if way is None:
                self.say(text + " Mas não acho como chegar a ele saindo da grama: comece o caminho mais perto dela.",
                         bad=True)
                return
            red = sum(self.paint_of[0].get(c) == BLOCK for c in way[1])
            text += f" Da grama até ele: {len(way[1])} tile(s)" + (f", {red} no vermelho." if red else ".")
        self.say(text)

    # ------------------------------------------------------------ desenho e pintura
    def _image(self, size: tuple[int, int]) -> np.ndarray:
        path, loose = self.path(self.leg)
        cells = {**self.cells, **dict.fromkeys(path, "path"), **dict.fromkeys(loose, "loose")}
        img = render(self.map, cells, tuple(self.view), self.zoom, size, self.me, self.rect)
        t = self.map.tile * self.zoom

        def px(c: Cell) -> tuple[int, int]:
            x, y = self.map.center(c)
            return round((x - self.view[0]) * self.zoom), round((y - self.view[1]) * self.zoom)
        if self.trip.legs[self.leg].place == 0 and self.leg == 0 and (way := self.approach()):
            for c in (way[0], *way[1]):
                cv2.circle(img, px(c), max(2, int(t / 9)), LINE, -1, cv2.LINE_AA)
        for a, b in zip(path, path[1:], strict=False):
            cv2.line(img, px(a), px(b), LINE, max(1, int(t / 14)), cv2.LINE_AA)
        if self.ends[self.leg]:
            cv2.circle(img, px(self.ends[self.leg]), max(4, int(t / 3)), LINE, max(2, int(t / 12)), cv2.LINE_AA)
        return img

    def kind(self, c: Cell) -> str:
        if c in self.paths[self.leg]:
            return "caminho" + (" (fim do trecho)" if c == self.ends[self.leg] else "")
        return {WALK: "grama de caça", BLOCK: "evitar"}.get(self.cells.get(c, ""), "fora do caminho")

    def paint(self, cells: list[Cell], tool: str) -> None:
        mine = self.paths[self.leg]
        for c in cells:
            if tool in ("path", "end") and self.map.photographed(c):
                if c not in mine:
                    mine.append(c)
                if tool == "end":
                    self.ends[self.leg] = c
            elif tool == "block" and c not in mine and self.map.photographed(c):
                self.cells[c] = BLOCK
            elif tool == "erase":
                if c in mine:
                    mine.remove(c)
                    if c == self.ends[self.leg]:
                        self.ends[self.leg] = None
                elif self.cells.get(c) == BLOCK:         # o verde é da zona: muda no editor dela
                    del self.cells[c]

    def _release(self, e) -> None:
        super()._release(e)
        self.tell()

    def clear(self) -> None:
        """Tira o caminho deste trecho, menos o fim."""
        self.undo = [*self.undo[-49:], self._state()]
        end = self.ends[self.leg]
        self.paths[self.leg] = [end] if end else []
        self.redraw()
        self.tell()

    def _state(self):
        return [list(p) for p in self.paths], list(self.ends), list(self.sides), [dict(c) for c in self.paint_of]

    def _restore(self, state) -> None:
        paths, ends, sides, paint = state
        self.paths, self.ends = [list(p) for p in paths], list(ends)
        self.sides, self.paint_of = list(sides), [dict(c) for c in paint]
        self._pick()

    # ------------------------------------------------------------ guardar
    def save(self) -> bool:
        """Só grava o trajeto inteiro: um trecho partido deixaria ela no meio do caminho."""
        for i in range(len(self.paths)):
            if why := self.missing(i):
                self.which.set(i)
                self._pick()
                self.say(f"Não salvei. Falta no trecho {i + 1}: {why}.", bad=True)
                return False
        new = [self.path(i)[0] for i in range(len(self.paths))]
        for k, path, side in zip(self.trip.legs, new, self.sides, strict=True):
            k.path = path
            if k.exit:
                k.exit = side
            elif k.facing:
                k.facing = side
        for place, cells in zip(self.trip.places, self.paint_of, strict=True):
            place.cells = dict(cells)
        try:
            self.trip.save_route(self.zone)
        except OSError as e:
            self.say(f"não consegui gravar: {e}", bad=True)
            return False
        self.paths, self.ends = [list(p) for p in new], [p[-1] for p in new]
        self._saved = self._state()
        self.on_save()
        self._pick()
        self.log(f"👣 trajeto até o {self.trip.title} de “{self.zone.name}” corrigido")
        self.tell("Salvo. ")
        return True

    def close(self) -> None:
        if self._state() != self._saved:
            ans = messagebox.askyesnocancel("hPRO", "Guardar as mudanças neste trajeto?", parent=self)
            if ans is None or (ans and not self.save()):
                return
        self.destroy()
