"""Seletor pesquisável (um ou vários itens), usado para Pokémon, bolas e outras listas do HUD."""
from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Sequence
from tkinter import ttk

from .theme import C


def default_match(query: str, value: str, label: str) -> bool:
    q = "".join(ch for ch in query.casefold() if ch.isalnum())
    if not q:
        return True
    return any(q in "".join(ch for ch in t.casefold() if ch.isalnum()) for t in (value, label))


class SelectDialog(tk.Toplevel):
    """Lista com busca enquanto digita.

    multi=True: clique marca/desmarca; Aplicar devolve a lista (na ordem do catálogo).
    multi=False: clique (ou Enter) escolhe e fecha; devolve uma lista com 1 item.
    Valores já escolhidos que não estão no catálogo (configs antigas) aparecem marcados com ⚠
    para a pessoa decidir; nada some sozinho. allow_custom deixa usar o texto digitado.
    `result` é None se cancelar.
    """

    def __init__(self, parent: tk.Misc, title: str, options: Sequence[tuple[str, str]], selected: Sequence[str],
                 multi: bool = True, hint: str = "", allow_custom: bool = False,
                 match: Callable[[str, str, str], bool] = default_match, noun: str = "itens") -> None:
        super().__init__(parent)
        self.withdraw()
        self.title(title)
        self.configure(bg=C["panel"])
        self.transient(parent)
        self.result: list[str] | None = None
        self.options = list(options)
        self.keys = {v for v, _ in self.options}
        self.multi, self.allow_custom, self.match, self.noun = multi, allow_custom, match, noun
        self.selected: list[str] = list(dict.fromkeys(s for s in selected if s))
        self.query = tk.StringVar()
        self.only_sel = tk.BooleanVar(value=False)
        self.visible: list[str] = []

        outer = ttk.Frame(self, padding=16)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text=title, style="Page.TLabel").pack(anchor="w")
        ttk.Label(outer, text=hint or ("Digite para filtrar. Clique para marcar ou desmarcar." if multi
                                       else "Digite para filtrar e clique na opção (ou Enter)."),
                  style="PageHint.TLabel", wraplength=460).pack(anchor="w", pady=(2, 10))

        bar = ttk.Frame(outer)
        bar.pack(fill="x", pady=(0, 8))
        self.entry = ttk.Entry(bar, textvariable=self.query)
        self.entry.pack(side="left", fill="x", expand=True)
        if multi:
            ttk.Checkbutton(bar, text="  Só marcados", variable=self.only_sel, command=self._render,
                            style="Panel.TCheckbutton").pack(side="left", padx=(10, 0))

        box = tk.Frame(outer, bg=C["border"], bd=0)
        box.pack(fill="both", expand=True)
        sb = ttk.Scrollbar(box, orient="vertical")
        self.lb = tk.Listbox(box, activestyle="none", exportselection=False, selectmode=tk.BROWSE,
                             yscrollcommand=sb.set, bg=C["app"], fg=C["text"], bd=0, highlightthickness=0,
                             selectbackground=C["card_hover"], selectforeground=C["text"], height=16,
                             relief="flat")
        sb.configure(command=self.lb.yview)
        self.lb.pack(side="left", fill="both", expand=True, padx=1, pady=1)
        sb.pack(side="right", fill="y")

        self.count = tk.StringVar()
        foot = ttk.Frame(outer)
        foot.pack(fill="x", pady=(10, 0))
        ttk.Label(foot, textvariable=self.count, style="PageHint.TLabel").pack(side="left")
        ttk.Button(foot, text="Cancelar", style="PanelGhost.TButton", command=self._cancel).pack(side="right")
        if multi:
            ttk.Button(foot, text="Aplicar", style="PanelAccent.TButton", command=self._apply).pack(
                side="right", padx=6)
            ttk.Button(foot, text="Limpar", style="PanelGhost.TButton", command=self._clear).pack(side="right")

        self.lb.bind("<ButtonRelease-1>", self._click)
        self.lb.bind("<Return>", self._enter)
        self.lb.bind("<space>", self._enter)
        self.entry.bind("<Down>", self._to_list)
        self.entry.bind("<Return>", self._enter)
        self.bind("<Escape>", self._cancel)
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.query.trace_add("write", lambda *_: self._render())
        self._render()

        self.update_idletasks()
        w, h = 560, 640
        px, py = parent.winfo_rootx(), parent.winfo_rooty()
        pw, ph = parent.winfo_width(), parent.winfo_height()
        self.geometry(f"{w}x{h}+{px + max(0, (pw - w) // 2)}+{py + max(0, (ph - h) // 3)}")
        self.minsize(420, 420)
        self.deiconify()
        self.entry.focus_set()
        self.grab_set()

    # ------------------------------------------------------------ lista
    def _rows(self) -> list[tuple[str, str]]:
        q = self.query.get().strip()
        rows = [(v, lbl) for v, lbl in self.options if self.match(q, v, lbl)]
        extra = [(v, f"⚠ {v} (fora da lista)") for v in self.selected
                 if v not in self.keys and self.match(q, v, v)]
        rows = extra + rows
        if self.only_sel.get():
            rows = [r for r in rows if r[0] in self.selected]
        if self.allow_custom and q and q not in self.keys and not any(lbl == q for _, lbl in rows):
            rows.append((q, f"＋ usar “{q}”"))
        return rows

    def _render(self) -> None:
        rows = self._rows()
        self.visible = [v for v, _ in rows]
        self.lb.delete(0, tk.END)
        sel = set(self.selected)
        for i, (v, lbl) in enumerate(rows):
            mark = ("☑  " if v in sel else "☐  ") if self.multi else ("●  " if v in sel else "    ")
            self.lb.insert(tk.END, mark + lbl)
            if v in sel:
                self.lb.itemconfigure(i, fg=C["accent"])
        if not rows:
            self.lb.insert(tk.END, "    nada encontrado")
            self.lb.itemconfigure(0, fg=C["text3"])
        n = len(self.selected)
        self.count.set(f"{n} marcado(s) · {len(rows)} na lista" if self.multi else f"{len(rows)} opção(ões)")

    def _index(self, event) -> int | None:
        i = self.lb.nearest(event.y)
        box = self.lb.bbox(i)
        if box is None or not box[1] <= event.y < box[1] + box[3] or not 0 <= i < len(self.visible):
            return None
        return i

    def _choose(self, i: int) -> None:
        v = self.visible[i]
        if not self.multi:
            self.result = [v]
            self.destroy()
            return
        if v in self.selected:
            self.selected.remove(v)
        else:
            self.selected.append(v)
        top = self.lb.yview()[0]
        self._render()
        self.lb.yview_moveto(top)
        self.lb.selection_set(i)
        self.lb.activate(i)

    def _click(self, event) -> None:
        i = self._index(event)
        if i is not None:
            self._choose(i)

    def _enter(self, _e=None):
        cur = self.lb.curselection()
        if cur:
            self._choose(cur[0])
        elif len(self.visible) == 1 or (not self.multi and self.visible):
            self._choose(0)
        return "break"

    def _to_list(self, _e=None):
        if self.visible:
            self.lb.focus_set()
            self.lb.selection_clear(0, tk.END)
            self.lb.selection_set(0)
            self.lb.activate(0)
        return "break"

    # ------------------------------------------------------------ fim
    def ordered(self) -> list[str]:
        order = {v: i for i, (v, _) in enumerate(self.options)}
        known = sorted((v for v in self.selected if v in order), key=order.__getitem__)
        return [v for v in self.selected if v not in order] + known

    def _clear(self) -> None:
        self.selected.clear()
        self._render()

    def _apply(self, _e=None) -> None:
        self.result = self.ordered()
        self.destroy()

    def _cancel(self, _e=None) -> None:
        self.result = None
        self.destroy()
