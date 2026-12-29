"""Janela da lista de compras: para cada item de um grupo, o mínimo e até quanto ter (RN-180)."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .theme import C

MOST = 999


def _money(value: int | None) -> str:
    return f"${value:,}".replace(",", ".") if value else ""


class ShopDialog(tk.Toplevel):
    """`hints`: {item: o que ele faz}. `amounts` e `result`: {item: [mínimo, até ter]}.

    `result` é None se ela cancelar."""

    def __init__(self, parent: tk.Misc, title: str, hints: dict[str, str], amounts: dict[str, list[int]],
                 prices: dict[str, int | None]) -> None:
        super().__init__(parent)
        self.withdraw()
        self.title(title)
        self.configure(bg=C["panel"])
        self.transient(parent)
        self.result: dict[str, list[int]] | None = None
        self.prices = prices
        outer = ttk.Frame(self, padding=16)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text=title, style="Page.TLabel").pack(anchor="w")
        ttk.Label(outer, text="Quando chegar ao mínimo, ela compra até ter o que você disser. 0 = não comprar.",
                  style="PageHint.TLabel").pack(anchor="w", pady=(2, 10))
        foot = ttk.Frame(outer)
        foot.pack(side="bottom", fill="x", pady=(12, 0))
        self.count = tk.StringVar()
        ttk.Label(foot, textvariable=self.count, style="PageHint.TLabel").pack(side="left")
        ttk.Button(foot, text="Aplicar", style="PanelAccent.TButton", command=self._apply).pack(side="right")
        ttk.Button(foot, text="Cancelar", style="PanelGhost.TButton", command=self.destroy).pack(side="right", padx=8)
        ttk.Button(foot, text="Zerar", style="PanelGhost.TButton", command=self._clear).pack(side="right")

        box = tk.Frame(outer, bg=C["card"])
        box.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(box, bg=C["card"], highlightthickness=0, bd=0)
        bar = ttk.Scrollbar(box, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=bar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        rows = ttk.Frame(self.canvas, style="Card.TFrame", padding=(14, 6))
        win = self.canvas.create_window(0, 0, window=rows, anchor="nw")
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(win, width=e.width))
        rows.columnconfigure(0, weight=1)

        for col, text in ((1, "Mínimo"), (2, "Até ter")):
            ttk.Label(rows, text=text, style="Hint.TLabel").grid(row=0, column=col, pady=(4, 0))
        self.vars: dict[str, tuple[tk.StringVar, tk.StringVar]] = {}
        # um item que ela já tinha e saiu da lista continua aqui, para ela decidir
        for i, name in enumerate([*hints, *(n for n in amounts if n not in hints)]):
            tk.Frame(rows, bg=C["line"], height=1).grid(row=2 * i + 1, column=0, columnspan=3, sticky="we")
            cell = ttk.Frame(rows, style="Card.TFrame")
            cell.grid(row=2 * i + 2, column=0, sticky="we", pady=7)
            ttk.Label(cell, text=name, style="Card.TLabel").pack(anchor="w")
            if tail := " · ".join(t for t in (_money(prices.get(name)), hints.get(name, "")) if t):
                ttk.Label(cell, text=tail, style="Hint.TLabel").pack(anchor="w")
            self.vars[name] = tuple(tk.StringVar(value=str(n)) for n in amounts.get(name, (0, 0)))
            for col, var in enumerate(self.vars[name]):
                var.trace_add("write", lambda *_: self._tally())
                box = ttk.Spinbox(rows, from_=0, to=MOST, increment=5, textvariable=var, width=5)
                box.grid(row=2 * i + 2, column=1 + col, padx=6)
                box.bind("<Return>", lambda _e: self._apply())
                box.bind("<MouseWheel>", self._wheel)
        self._tally()

        self.bind("<Escape>", lambda _e: self.destroy())
        self.bind("<MouseWheel>", self._wheel)
        self.update_idletasks()
        need = rows.winfo_reqheight()
        self.canvas.configure(scrollregion=(0, 0, 0, need), height=min(need, 470))
        if need > 470:
            bar.pack(side="right", fill="y")
        self.update_idletasks()
        w, h = 700, self.winfo_reqheight()
        x = parent.winfo_rootx() + max(0, (parent.winfo_width() - w) // 2)
        y = parent.winfo_rooty() + max(0, (parent.winfo_height() - h) // 3)
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.deiconify()
        self.grab_set()

    def _wheel(self, e) -> str:
        """A roda sempre rola a lista: em cima de um número, mudaria o valor sem querer."""
        self.canvas.yview_scroll(-1 if e.delta > 0 else 1, "units")
        return "break"

    def _amount(self, name: str) -> tuple[int, int]:
        """(mínimo, até ter), do jeito que vale: o mínimo fica sempre abaixo do outro."""
        low, top = (min(MOST, int("".join(ch for ch in v.get() if ch.isdigit()) or 0)) for v in self.vars[name])
        return min(low, max(0, top - 1)), top

    def _tally(self) -> None:
        picked = {n: self._amount(n) for n in self.vars if self._amount(n)[1]}
        cost = sum((top - low) * (self.prices.get(n) or 0) for n, (low, top) in picked.items())
        n = len(picked)
        self.count.set(f"{n} {'item' if n == 1 else 'itens'}" + (f" · cerca de {_money(cost)} por ida" if cost else ""))

    def _clear(self) -> None:
        for low, top in self.vars.values():
            low.set("0")
            top.set("0")

    def _apply(self) -> None:
        self.result = {n: list(q) for n in self.vars if (q := self._amount(n))[1]}
        self.destroy()
