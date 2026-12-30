"""Miniatura da zona no painel: o verde, o vermelho e onde ela está agora."""
from __future__ import annotations

import tkinter as tk

import cv2

from ..control.photomap import Cell, PhotoMap
from .area_editor import render
from .theme import C


class MiniMap(tk.Canvas):
    def __init__(self, parent, fonts: dict) -> None:
        super().__init__(parent, bg=C["app"], highlightthickness=0, width=300, height=220)
        self.map: PhotoMap | None = None
        self.name = ""
        self._drawn: tuple = ()
        self._img = self.create_image(0, 0, anchor="nw")
        self._msg = self.create_text(0, 0, fill=C["text3"], font=fonts["base"], justify="center", width=240)
        self.photo: tk.PhotoImage | None = None

    def show(self, name: str) -> None:
        """Abre a zona do disco (de novo, se já era ela: a pintura pode ter mudado)."""
        self.name, self.map, self._drawn = name, None, ()
        if name:
            try:
                self.map = PhotoMap.load(name)
            except ValueError:
                pass

    def update_view(self, me: Cell | None) -> None:
        """Redesenha só se algo mudou. `me`: o tile dela, se o bot sabe."""
        w, h = self.winfo_width(), self.winfo_height()
        now = (w, h, me, self.name, self.map is None)
        if now == self._drawn or w < 40 or h < 40:
            return
        self._drawn = now
        m = self.map
        if m is None or not m.cells:
            self.itemconfigure(self._img, image="")
            self.coords(self._msg, w // 2, h // 2)
            self.itemconfigure(self._msg, text="Escolha a zona de caça na página Caça, ou fotografe um lugar novo."
                               if m is None else "Esta zona ainda não foi pintada.")
            return
        self.itemconfigure(self._msg, text="")
        cells = [*m.cells, *([me] if me else [])]
        x0, x1 = min(c[0] for c in cells) - 2, max(c[0] for c in cells) + 2
        y0, y1 = min(c[1] for c in cells) - 2, max(c[1] for c in cells) + 2
        t = m.tile
        zoom = min(w / ((x1 - x0 + 1) * t), h / ((y1 - y0 + 1) * t))
        cx, cy = m.center(((x0 + x1) / 2, (y0 + y1) / 2))
        img = render(m, m.painted(), (cx - w / 2 / zoom, cy - h / 2 / zoom), zoom, (w, h), me, labels=False)
        self.photo = tk.PhotoImage(master=self, format="PPM",
                                   data=b"P6 %d %d 255\n" % (w, h) + cv2.cvtColor(img, cv2.COLOR_BGR2RGB).tobytes())
        self.itemconfigure(self._img, image=self.photo)
