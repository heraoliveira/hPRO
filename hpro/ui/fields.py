"""Campos do HUD: cada um liga um controle a uma chave do config."""
from __future__ import annotations

import re
import tkinter as tk
from collections.abc import Callable, Sequence
from pathlib import Path
from tkinter import filedialog, ttk

from ..items import PRICES, SHOP
from ..pokemon_catalog import display_pokemon_name
from . import choices as ch
from .select_dialog import SelectDialog

INPUTS = (ttk.Spinbox, ttk.Combobox)


def wheel_guard(w: tk.Widget) -> None:
    """A roda do mouse só mexe no valor de um campo que você clicou (com foco).

    Sem foco, rolar em cima dele rola a página, como em qualquer outro lugar (antes trocava o valor
    sem querer ao descer a página).
    """
    def on_wheel(e):
        if w.focus_get() is w:
            return None                      # campo escolhido: a roda altera o valor
        top = w.winfo_toplevel()
        if hasattr(top, "scroll_page"):
            top.scroll_page(e.delta)
        return "break"
    w.bind("<MouseWheel>", on_wheel)


class Field:
    """Um controle ligado a uma chave do config ('catch.max_balls')."""
    widget: tk.Widget

    def get(self):  # pragma: no cover - interface
        raise NotImplementedError

    def set(self, value) -> None:  # pragma: no cover - interface
        raise NotImplementedError


class BoolField(Field):
    def __init__(self, parent, text: str = "") -> None:
        self.var = tk.BooleanVar()
        self.widget = ttk.Checkbutton(parent, text=text, variable=self.var, takefocus=False)

    def get(self) -> bool:
        return bool(self.var.get())

    def set(self, value) -> None:
        self.var.set(bool(value))


class NumberField(Field):
    def __init__(self, parent, lo: float, hi: float, step: float = 1, kind: type = int, unit: str = "",
                 width: int = 7) -> None:
        self.kind, self.lo, self.hi = kind, lo, hi
        self.var = tk.StringVar()
        self.widget = ttk.Frame(parent, style="Card.TFrame")
        sb = ttk.Spinbox(self.widget, from_=lo, to=hi, increment=step, textvariable=self.var, width=width,
                         format="%.1f" if kind is float and step < 1 else "")
        sb.pack(side="left")
        wheel_guard(sb)
        if unit:
            ttk.Label(self.widget, text=unit, style="Hint.TLabel").pack(side="left", padx=(6, 0))

    def get(self):
        raw = self.var.get().strip().replace(",", ".") or "0"
        v = max(self.lo, min(self.hi, float(raw)))
        return int(round(v)) if self.kind is int else round(v, 2)

    def set(self, value) -> None:
        self.var.set(str(int(value)) if self.kind is int else f"{float(value):g}")


class ClockField(Field):
    """Uma hora do dia, como 22:30; vazio = nenhuma."""

    def __init__(self, parent) -> None:
        self.var = tk.StringVar()
        self.widget = ttk.Entry(parent, textvariable=self.var, width=8)

    def get(self) -> str:
        raw = self.var.get().strip()
        if not raw:
            return ""
        m = re.fullmatch(r"(\d{1,2}):(\d{2})", raw)
        if not m or int(m[1]) > 23 or int(m[2]) > 59:
            raise ValueError("escreva a hora assim: 22:30")
        return f"{int(m[1]):02d}:{m[2]}"

    def set(self, value) -> None:
        self.var.set(str(value or ""))


class PercentField(NumberField):
    """Valores 0–1 do config aparecem como 0–100 %."""

    def __init__(self, parent) -> None:
        super().__init__(parent, 0, 100, 5, int, "%")

    def get(self) -> float:
        return ch.from_percent(self.var.get() or 0)

    def set(self, value) -> None:
        self.var.set(str(ch.percent(value)))


class ChoiceField(Field):
    """Lista fechada com rótulos legíveis (grava o valor técnico)."""

    def __init__(self, parent, options: dict[str, str], width: int = 40, editable: bool = False) -> None:
        self.options = options
        self.var = tk.StringVar()
        self.widget = ttk.Combobox(parent, textvariable=self.var, values=list(options.values()), width=width,
                                   state="normal" if editable else "readonly")
        wheel_guard(self.widget)

    def get(self) -> str:
        return ch.value_for(self.options, self.var.get())

    def set(self, value) -> None:
        self.var.set(ch.label_for(self.options, str(value)))


class PickerField(Field):
    """Botão que abre o seletor pesquisável (um ou vários itens)."""

    def __init__(self, parent, app: tk.Tk, title: str, options: Callable[[], Sequence[tuple[str, str]]],
                 multi: bool, summary: Callable[[list[str]], str], hint: str = "", allow_custom: bool = False,
                 can_edit: Callable[[], bool] = lambda: True, noun: str = "itens") -> None:
        self.app, self.title, self.options, self.multi = app, title, options, multi
        self.summary, self.hint, self.allow_custom = summary, hint, allow_custom
        self.can_edit, self.noun = can_edit, noun
        self.values: list[str] = []
        self.var = tk.StringVar()
        self.widget = ttk.Button(parent, textvariable=self.var, style="Picker.TButton", command=self.open,
                                 takefocus=False, width=36)

    def open(self) -> None:
        if not self.can_edit():
            return
        d = SelectDialog(self.app, self.title, self.options(), self.values, multi=self.multi, hint=self.hint,
                         allow_custom=self.allow_custom, noun=self.noun)
        self.app.wait_window(d)
        if d.result is not None:
            self.set(d.result if self.multi else d.result[:1])

    def get(self):
        return list(self.values) if self.multi else (self.values[0] if self.values else "")

    def set(self, value) -> None:
        vals = list(value) if isinstance(value, (list, tuple)) else ([value] if value else [])
        self.values = [str(v) for v in vals]
        self.var.set("▾   " + self.summary(self.values))


class ZoneField(PickerField):
    """Uma das zonas fotografadas que existem no disco, com pesquisa (RN-156)."""

    def __init__(self, parent, app: tk.Tk) -> None:
        super().__init__(parent, app, "Zona de caça", self._areas, False, self._name,
                         hint="Digite parte do nome (ex.: “moon”) e clique na zona, ou Enter.", noun="zonas")

    def _areas(self) -> list[tuple[str, str]]:
        """Em ordem de nome (Route 2 antes de Route 10), com os trajetos que cada uma tem."""
        from ..control.photomap import list_areas
        from ..control.trip import recorded

        def natural(item: tuple[str, str]) -> list:
            return [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in re.split(r"(\d+)", item[1].casefold()) if p]
        return [(key, name + (f"   ·   {' e '.join(have)}" if (have := recorded(key)) else ""))
                for key, name in sorted(list_areas(mode=self.app.cfg.hunt_mode).items(), key=natural)]

    @staticmethod
    def _name(values: list[str]) -> str:
        from ..control.photomap import list_areas
        return list_areas().get(values[0], f"⚠ {values[0]} (não existe mais)") if values else \
            "Nenhuma — clique para escolher"

    def refresh(self) -> None:
        self.set(self.get())


class ModeField(Field):
    """O tipo de caça: três botões lado a lado, um deles aceso."""

    def __init__(self, parent, app, options: dict[str, str]) -> None:
        self.app, self.value = app, ""
        self.widget = ttk.Frame(parent, style="Card.TFrame")
        self.buttons = {}
        for mode, text in options.items():
            b = ttk.Button(self.widget, text=text, takefocus=False, command=lambda m=mode: self.app.switch_mode(m))
            b.pack(side="left", padx=(8, 0))
            self.buttons[mode] = b

    def get(self) -> str:
        return self.value

    def set(self, value) -> None:
        self.value = str(value)
        for mode, b in self.buttons.items():
            b.configure(style="CardAccent.TButton" if mode == self.value else "TButton")


class ShopField(PickerField):
    """O que comprar de um grupo de itens: o mínimo e até quanto ter de cada um."""

    def __init__(self, parent, app: tk.Tk, title: str, group: str) -> None:
        self.group, self.amounts = group, {}
        super().__init__(parent, app, title, list, True, lambda _v: "")

    def open(self) -> None:
        from .shop_dialog import ShopDialog
        d = ShopDialog(self.app, self.title, SHOP[self.group], self.amounts, PRICES)
        self.app.wait_window(d)
        if d.result is not None:
            self.set(d.result)

    def get(self) -> dict[str, list[int]]:
        return {n: list(v) for n, v in self.amounts.items()}

    def set(self, value) -> None:
        self.amounts = {n: list(v) for n, v in dict(value or {}).items()}
        names = [f"{n} ({low} a {top})" for n, (low, top) in self.amounts.items()]
        self.var.set("▾   " + ch.summarize(names, "Nada", 2))


class PathField(Field):
    def __init__(self, parent) -> None:
        self.var = tk.StringVar()
        self.widget = ttk.Frame(parent, style="Card.TFrame")
        ttk.Entry(self.widget, textvariable=self.var, width=34).pack(side="left", fill="x", expand=True)
        ttk.Button(self.widget, text="…", width=3, takefocus=False, command=self._browse).pack(side="left", padx=(6, 0))

    def _browse(self) -> None:
        cur = Path(self.var.get() or ".")
        p = filedialog.askopenfilename(title="Executável do jogo", initialdir=str(cur.parent if cur.name else cur),
                                       filetypes=[("Programas", "*.exe"), ("Todos", "*.*")])
        if p:
            self.var.set(str(Path(p)))

    def get(self) -> str:
        return self.var.get().strip()

    def set(self, value) -> None:
        self.var.set(str(value or ""))


def pokemon_summary(values: list[str]) -> str:
    names = [display_pokemon_name(v) for v in values]
    if len(names) > 3:
        return f"{len(names)} Pokémon — " + ", ".join(names[:2]) + "…"
    return ch.summarize(names, "Nenhum — clique para escolher")
