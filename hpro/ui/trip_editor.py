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
    TOOLS = (("path", "🟦  Caminho"), ("end", "🏁  Fim deste trecho"), ("lead", "⚪  Da grama ao caminho"),
             ("block", "🟥  Evitar"), ("erase", "🧽  Apagar"), ("pan", "✋  Mover o mapa"))
    HEADING = "Corrigir"
    CLEAR = "Refazer trecho"
    HELP = ("Círculo = onde o trecho acaba. Pontos brancos =\nda grama ao começo do caminho; no 1º trecho dá\n"
            "para pintar por onde. Não deixe buracos no azul.")

    def __init__(self, master, zone: PhotoMap, trip: tr.Trip,
                 where: Callable[[PhotoMap], Cell | None] = lambda _p: None, log=print,
                 on_save: Callable[[], None] = lambda: None, record: Callable[[int], bool] | None = None) -> None:
        self.zone, self.trip, self._where_in, self._record = zone, trip, where, record
        self.leg = 0
        self.paths = [list(k.path) for k in trip.legs]           # como estão agora: na ordem, se ninguém mexeu
        self.ends = [k.path[-1] if k.path else None for k in trip.legs]
        self.sides = [k.exit or k.facing for k in trip.legs]
        self.keep = list(range(len(trip.legs)))                  # trechos do trajeto que ficam, na ordem
        self.lead = list(trip.lead)
        self.paint_of = [dict(p.cells) for p in trip.places]
        super().__init__(master, trip.places[trip.legs[0].place], lambda: self._where_in(self.map), log=log,
                         on_save=on_save)
        self.title(f"hPRO — trajeto até o {trip.title} ({zone.name})")
        self.tool.set("path")
        self._saved = self._state()
        self._pick()

    # ------------------------------------------------------------ janela
    def _names(self) -> list[str]:
        out, legs = [], [self.trip.legs[i] for i in self.keep]
        for n, k in enumerate(legs):
            what = "até o balcão" if k.counter else \
                f"até {self.trip.name_of(legs[n + 1].place, self.zone.name)}" if k.exit and n + 1 < len(legs) else \
                "volta à caça" if n == len(legs) - 1 else "até a conversa"
            out.append(f"{n + 1}. {self.trip.name_of(k.place, self.zone.name)}: {what}")
        return out

    def _top(self, side) -> None:
        ttk.Label(side, text="Trecho", style="CardTitle.TLabel").pack(anchor="w")
        self.which = tk.IntVar(value=0)                          # o trecho, como está em trip.legs
        box = ttk.Frame(side, style="Card.TFrame")
        box.pack(fill="x")
        self.list = tk.Listbox(box, height=4, bg=C["app"], fg=C["text"], selectbackground=C["accent_strong"],
                               selectforeground=C["text"], relief="flat", bd=0, highlightthickness=0, width=44,
                               activestyle="none", exportselection=False, takefocus=False)
        bar = ttk.Scrollbar(box, command=self.list.yview)
        self.list.configure(yscrollcommand=bar.set)
        self.list.pack(side="left", fill="x", expand=True)
        self._bar = bar
        self.list.bind("<<ListboxSelect>>", self._listed)
        row = ttk.Frame(side, style="Card.TFrame")
        row.pack(fill="x", pady=(4, 0))
        ttk.Button(row, text="Gravar o que vem depois", command=self.record_after, takefocus=False).pack(side="left")
        ttk.Button(row, text="Tirar", command=self.remove, takefocus=False).pack(side="left", padx=6)
        self.mirror_bt = ttk.Button(row, text="Igual à ida", command=self.mirror, takefocus=False)
        self.mirror_bt.pack(side="left")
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

    def _listed(self, _e=None) -> None:
        if got := self.list.curselection():
            self.which.set(self.keep[got[0]])
            self._pick()

    def _refill(self) -> None:
        names = self._names()
        if list(self.list.get(0, "end")) != names:
            self.list.delete(0, "end")
            self.list.insert("end", *names)
            self.list.configure(height=min(7, len(names)))
            if len(names) > 7:
                self._bar.pack(side="right", fill="y")
            else:
                self._bar.pack_forget()
        n = self.keep.index(self.leg)
        self.list.selection_clear(0, "end")
        self.list.selection_set(n)
        self.list.see(n)

    def _pick(self) -> None:
        """Mostra o trecho escolhido, na foto do lugar dele."""
        if self.which.get() not in self.keep:
            self.which.set(self.keep[0])
        self.leg = self.which.get()
        self._refill()
        self.mirror_bt.configure(state="normal" if self._way_out() is not None else "disabled")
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

    # ------------------------------------------------------------ trechos
    def _way_out(self) -> int | None:
        """O trecho de ida que passa por este mesmo lugar, se este é da volta."""
        n = self.keep.index(self.leg)
        same = [i for i in self.keep[:n] if self.trip.legs[i].place == self.trip.legs[self.leg].place and self.ends[i]]
        return same[0] if same and not self.trip.legs[self.leg].acts else None

    def mirror(self) -> None:
        """A volta pelo mesmo caminho da ida, ao contrário."""
        i = self._way_out()
        path = [] if i is None else self.path(i)[0]
        if not path:
            return
        self.undo = [*self.undo[-49:], self._state()]
        self.paths[self.leg], self.ends[self.leg] = path[::-1], path[0]
        self.redraw()
        self.tell()

    def remove(self) -> None:
        """Tira este trecho do trajeto (o Desfazer traz de volta)."""
        k = self.trip.legs[self.leg]
        if len(self.keep) < 2 or self.leg in (self.keep[0], self.keep[-1]) or k.counter:
            self.say("Este trecho não pode sair: o primeiro, o do balcão e a volta à caça fazem falta.", bad=True)
            return
        self.undo = [*self.undo[-49:], self._state()]
        n = self.keep.index(self.leg)
        self.keep = [i for i in self.keep if i != self.leg]
        self.which.set(self.keep[n - 1])
        self._pick()

    def cut(self) -> str:
        """Tirar um trecho separou dois lugares que não têm porta entre si? ('' = não)"""
        legs = self.trip.legs
        doors = {(a.place, b.place) for a, b in zip(legs, legs[1:], strict=False) if a.exit}
        for n, (i, j) in enumerate(zip(self.keep, self.keep[1:], strict=False)):
            a, b = legs[i], legs[j]
            if a.place != b.place and (not a.exit or (a.place, b.place) not in doors):
                return f"Do trecho {n + 1} não há como passar ao {n + 2}: você tirou um que faz falta. Use Desfazer."
        return ""

    def record_after(self) -> None:
        """Falta um lugar aqui no meio: grava só ele, e o resto do trajeto fica como está."""
        if self._record is None:
            return
        n = self.keep.index(self.leg)
        after = self._names()[n + 1].split(". ", 1)[1].split(":")[0] if n + 1 < len(self.keep) else self.zone.name
        here = self.trip.name_of(self.trip.legs[self.leg].place, self.zone.name)
        if not messagebox.askokcancel(
                "hPRO", f"Leve-a até {here}, perto de onde este trecho acaba, e clique em OK.\n\nDepois passe pela "
                        f"porta, faça o que precisa e volte até {after}. Aí clique em “Concluir gravação”, na página "
                        "Caça.\n\nO resto do trajeto não muda.", parent=self):
            return
        if self._state() != self._saved and not self.save():
            return
        if self._record(self.keep.index(self.leg)):
            self.destroy()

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

    def jumps(self, i: int) -> int:
        """Quantas vezes o caminho pula de um tile para outro que não é vizinho (a gravação não viu os do meio)."""
        path, _ = self.path(i)
        return sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) != 1 for a, b in zip(path, path[1:], strict=False))

    def approach(self) -> tuple[Cell, list[Cell]] | None:
        """Da grama ao começo do caminho: (tile de onde sai, por onde passa). None = não há como chegar."""
        path, _ = self.path(0)
        photo = PhotoMap(self.map.name, self.map.tile, seen=self.map.seen, origin=self.map.origin,
                         cells=self.paint_of[0])
        green = {c for c, v in self.zone.cells.items() if v == WALK}
        if not path or not green:
            return None
        if green & set(path) and not self.lead:
            return next(iter(green & set(path))), []
        track, best = tr.Track(photo, path, lead=self.lead), None
        near = {(x + dx, y + dy) for x, y in self.lead for dx, dy in ((0, 0), *tr.DIRS.values())}
        for c in green & near or green:                  # com pontos brancos marcados, mostra a saída por eles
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
        n = self.keep.index(self.leg) + 1
        if j := self.jumps(self.leg):
            self.say(f"{before}Trecho {n}: a linha pula {j} vez(es), porque a gravação não viu os tiles do meio. "
                     "Pinte o que falta" + (" ou use “Igual à ida”." if self._way_out() is not None else "."), bad=True)
            return
        text = f"{before}Trecho {n}: {len(self.path(self.leg)[0])} tile(s), sem buracos."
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
        lead = self.lead if self.leg == 0 else []
        cells = {**self.cells, **dict.fromkeys(lead, "lead"), **dict.fromkeys(path, "path"),
                 **dict.fromkeys(loose, "loose")}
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
        if self.leg == 0 and c in self.lead:
            return "da grama ao caminho"
        return {WALK: "grama de caça", BLOCK: "evitar"}.get(self.cells.get(c, ""), "fora do caminho")

    def paint(self, cells: list[Cell], tool: str) -> None:
        mine = self.paths[self.leg]
        for c in cells:
            if tool in ("path", "end") and self.map.photographed(c):
                if c not in mine:
                    mine.append(c)
                if tool == "end":
                    self.ends[self.leg] = c
            elif tool == "lead" and self.leg == 0 and self.map.photographed(c):
                if c not in mine and c not in self.lead:
                    self.lead.append(c)
            elif tool == "block" and c not in mine and self.map.photographed(c):
                self.cells[c] = BLOCK
            elif tool == "erase":
                if c in mine:
                    mine.remove(c)
                    if c == self.ends[self.leg]:
                        self.ends[self.leg] = None
                elif self.leg == 0 and c in self.lead:
                    self.lead.remove(c)
                elif self.cells.get(c) == BLOCK:         # o verde é da zona: muda no editor dela
                    del self.cells[c]

    def _release(self, e) -> None:
        super()._release(e)
        if self.tool.get() == "lead" and self.leg != 0:
            self.say("Os pontos brancos são só do 1º trecho: da grama até o começo do caminho.", bad=True)
            return
        self.tell()

    def clear(self) -> None:
        """Tira o caminho deste trecho, menos o fim."""
        self.undo = [*self.undo[-49:], self._state()]
        end = self.ends[self.leg]
        self.paths[self.leg] = [end] if end else []
        self.redraw()
        self.tell()

    def _state(self):
        return [list(p) for p in self.paths], list(self.ends), list(self.sides), [dict(c) for c in self.paint_of], \
            list(self.keep), list(self.lead)

    def _restore(self, state) -> None:
        paths, ends, sides, paint, keep, lead = state
        self.keep, self.lead = list(keep), list(lead)
        self.paths, self.ends = [list(p) for p in paths], list(ends)
        self.sides, self.paint_of = list(sides), [dict(c) for c in paint]
        self._pick()

    # ------------------------------------------------------------ guardar
    def save(self) -> bool:
        """Só grava o trajeto inteiro: um trecho partido deixaria ela no meio do caminho."""
        for n, i in enumerate(self.keep):
            if why := self.missing(i):
                self.which.set(i)
                self._pick()
                self.say(f"Não salvei. Falta no trecho {n + 1}: {why}.", bad=True)
                return False
        if why := self.cut():
            self.say(f"Não salvei. {why}", bad=True)
            return False
        now, keep = self.keep.index(self.leg), self.keep
        new, sides = [self.path(i)[0] for i in keep], [self.sides[i] for i in keep]
        self.trip.legs = [self.trip.legs[i] for i in keep]
        self.trip.lead = list(self.lead)
        for k, path, side in zip(self.trip.legs, new, sides, strict=True):
            k.path = path
            if k.exit:
                k.exit = side
            elif k.facing:
                k.facing = side
        for place, cells in zip(self.trip.places, self.paint_of, strict=True):
            place.cells = dict(cells)
        self.paths, self.ends, self.sides = [list(p) for p in new], [p[-1] for p in new], sides
        if keep != list(range(len(new))):                # os números dos trechos mudaram: o Desfazer de antes não serve
            self.undo = []
        self.keep = list(range(len(new)))
        self.which.set(now)
        self.leg = now
        try:
            self.trip.save_route(self.zone)
        except OSError as e:
            self.say(f"não consegui gravar: {e}", bad=True)
            return False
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
