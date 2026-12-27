"""Tema escuro do HUD, com a mesma paleta do HDeck (tokens.css / ADR 0012)."""
from __future__ import annotations

import base64
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

import cv2
import numpy as np

C = {
    "app": "#08111F",        # fundo-app
    "panel": "#101B2D",      # fundo-app-2 / painel
    "side": "#071A2D",       # lateral (fim do degradê)
    "side_top": "#063D52",   # lateral (início do degradê)
    "side_text": "#E0F2FE",
    "side_text2": "#A5F3FC",
    "card": "#142338",
    "card_hover": "#1F3551",
    "raised": "#1A2C44",      # botão sobre o cartão
    "border": "#274057",
    "line": "#1D3049",        # fio entre as opções
    "text": "#E5F0F6",
    "text2": "#A7B3C5",
    "text3": "#8190A6",
    "accent": "#22D3EE",
    "accent_strong": "#06B6D4",
    "accent_text": "#06202B",
    "gold": "#FACC15",
    "brand": "#FFE88A",
    "danger": "#F87171",
    "warn": "#FBBF24",
    "ok": "#34D399",
}

SIDEBAR_W = 208
TITLE_H = 60


def font_family(root: tk.Misc) -> str:
    fams = set(tkfont.families(root))
    for f in ("Segoe UI Variable Text", "Segoe UI Variable", "Segoe UI", "Inter", "DejaVu Sans"):
        if f in fams:
            return f
    return "TkDefaultFont"


def mono_family(root: tk.Misc) -> str:
    fams = set(tkfont.families(root))
    for f in ("Cascadia Mono", "Consolas", "DejaVu Sans Mono"):
        if f in fams:
            return f
    return "TkFixedFont"


def apply(root: tk.Tk) -> dict[str, tuple]:
    """Configura o estilo ttk (tema clam) e devolve as fontes nomeadas."""
    fam = font_family(root)
    fonts = {
        "base": (fam, 10),
        "small": (fam, 9),
        "bold": (fam, 10, "bold"),
        "title": (fam, 17, "bold"),
        "h2": (fam, 12, "bold"),
        "brand": (fam, 16, "bold"),
        "stat": (fam, 19, "bold"),
        "hero": (fam, 15, "bold"),
        "mono": (mono_family(root), 9),
    }
    root.configure(bg=C["app"])
    root.option_add("*Font", fonts["base"])
    root.option_add("*TCombobox*Listbox.background", C["card"])
    root.option_add("*TCombobox*Listbox.foreground", C["text"])
    root.option_add("*TCombobox*Listbox.selectBackground", C["accent_strong"])
    root.option_add("*TCombobox*Listbox.selectForeground", C["accent_text"])
    root.option_add("*TCombobox*Listbox.font", fonts["base"])

    s = ttk.Style(root)
    s.theme_use("clam")
    s.configure(".", background=C["panel"], foreground=C["text"], fieldbackground=C["card"],
                bordercolor=C["border"], lightcolor=C["border"], darkcolor=C["border"],
                troughcolor=C["app"], focuscolor=C["accent"], selectbackground=C["accent_strong"],
                selectforeground=C["accent_text"], insertcolor=C["text"], font=fonts["base"])
    s.configure("TFrame", background=C["panel"])
    s.configure("Card.TFrame", background=C["card"])
    s.configure("TLabel", background=C["panel"], foreground=C["text"])
    s.configure("Card.TLabel", background=C["card"], foreground=C["text"])
    s.configure("Hint.TLabel", background=C["card"], foreground=C["text3"], font=fonts["small"])
    s.configure("CardTitle.TLabel", background=C["card"], foreground=C["text"], font=fonts["h2"])
    s.configure("Page.TLabel", background=C["panel"], foreground=C["text"], font=fonts["title"])
    s.configure("PageHint.TLabel", background=C["panel"], foreground=C["text2"])

    _shapes(root, s, fonts)

    return fonts


def rounded(w: int, h: int, r: float, fill: str, border: str | None = None, line: float = 1.0) -> np.ndarray:
    """Retângulo de cantos redondos, suave, com fundo transparente (BGRA)."""
    z = 4
    yy, xx = np.mgrid[0:h * z, 0:w * z].astype(np.float32)
    px, py = (xx + 0.5) / z - w / 2, (yy + 0.5) / z - h / 2

    def cover(inset: float) -> np.ndarray:
        rr = max(0.5, r - inset)
        dx = np.maximum(np.abs(px) - (w / 2 - inset - rr), 0)
        dy = np.maximum(np.abs(py) - (h / 2 - inset - rr), 0)
        inside = (np.hypot(dx, dy) <= rr).astype(np.float32)
        return inside.reshape(h, z, w, z).mean((1, 3))
    outer, inner = cover(0), cover(line if border else 0)
    a, b = _bgr(border or fill), _bgr(fill)
    mix = (inner / np.maximum(outer, 1e-6))[..., None]
    return np.dstack([a * (1 - mix) + b * mix, outer * 255]).round().astype(np.uint8)


def plate(w: int, h: int, r: int, fill: str, border: str | None, on: str) -> np.ndarray:
    """Fundo grande e opaco de cartão, campo ou botão, já sobre a cor do lugar onde fica (BGR).

    O Tk preenche o elemento repetindo o miolo da imagem. Com miolo de 2 px e transparência, um cartão virava
    milhares de colagens e o HUD levava segundos para se desenhar (a janela “não respondia”)."""
    k = r + 2
    small = rounded(2 * k, 2 * k, r, fill, border)
    a = small[..., 3:].astype(np.float32) / 255
    flat = (small[..., :3] * a + _bgr(on) * (1 - a)).round().astype(np.uint8)
    rows, cols = (np.r_[np.arange(k), np.full(n - 2 * k, k), np.arange(k, 2 * k)] for n in (h, w))
    return flat[rows][:, cols]


def _bgr(c: str) -> np.ndarray:
    return np.float32([int(c[i:i + 2], 16) for i in (5, 3, 1)])


def photo(root: tk.Misc, img: np.ndarray) -> tk.PhotoImage:
    return tk.PhotoImage(master=root, data=base64.b64encode(cv2.imencode(".png", img)[1]))


def _shapes(root: tk.Tk, s: ttk.Style, fonts: dict[str, tuple]) -> None:
    """Botões, campos, cartões e chaves com cantos redondos (o ttk puro só tem retângulos)."""
    keep: dict[str, tk.PhotoImage] = {}
    root._hpro_images = keep  # type: ignore[attr-defined]   # sem referência, o Tk apaga as imagens

    def shape(name: str, w: int, h: int, r: int, fill: str, border: str | None, on: str) -> str:
        keep[name] = photo(root, plate(w, h, r, fill, border, on))
        return keep[name].name

    def box(element: str, r: int, on: str, normal: tuple, *states: tuple, pad: int = 0,
            size: tuple[int, int] = (480, 56)) -> None:
        imgs = [(*st, shape(f"{element}-{'-'.join(st)}", *size, r, *look, on)) for *st, look in states]
        # width/height: o tamanho mínimo do elemento é o dos cantos, não o da imagem inteira
        s.element_create(element, "image", shape(element, *size, r, *normal, on), *imgs, border=r + 1,
                         padding=pad, sticky="nswe", width=2 * r + 4, height=2 * r + 4)

    def button(name: str, on: str, bg: str, fg: str, over: str, border: str | None = None, off: str | None = None,
               pad: tuple[int, int] = (15, 8), anchor: str = "center", font: str = "bold") -> None:
        """`on`: a cor do lugar onde o botão fica (aparece nos cantos)."""
        box(f"{name}.shape", 8, on, (bg, border), ("disabled", (off or on, C["border"])), ("pressed", (over, border)),
            ("active", (over, border)))
        s.layout(name, [(f"{name}.shape", {"sticky": "nswe", "children": [
            ("Button.padding", {"sticky": "nswe", "children": [("Button.label", {"sticky": "nswe"})]})]})])
        s.configure(name, background=on, foreground=fg, padding=pad, font=fonts[font], anchor=anchor, width=-4)
        s.map(name, background=[], foreground=[("disabled", C["text3"])])

    card, bar = C["card"], C["app"]
    button("TButton", card, C["raised"], C["text"], C["card_hover"], C["border"])
    button("Accent.TButton", bar, C["accent"], C["accent_text"], "#67E8F9")
    button("CardAccent.TButton", card, C["accent"], C["accent_text"], "#67E8F9")
    button("PanelAccent.TButton", C["panel"], C["accent"], C["accent_text"], "#67E8F9")
    button("PanelGhost.TButton", C["panel"], C["card"], C["text2"], C["card_hover"], C["border"])
    button("Danger.TButton", bar, "#3A1A22", C["danger"], "#4A2028", "#5B2630")
    button("Alert.TButton", "#3A1A22", "#5B2630", "#FFD9D9", "#7A3340", "#7A3340")
    button("Ghost.TButton", bar, C["panel"], C["text2"], C["card_hover"], C["border"])
    button("Side.TButton", C["side"], C["side"], C["side_text2"], C["side_top"], C["border"], pad=(8, 8))
    button("SideAccent.TButton", C["side"], C["accent"], C["accent_text"], "#67E8F9", pad=(8, 8))
    button("Picker.TButton", card, C["app"], C["text"], C["card_hover"], C["border"], pad=(12, 8), anchor="w",
           font="base")

    box("Card.shape", 12, C["panel"], (card, C["border"]), size=(1400, 900))
    s.layout("Round.TFrame", [("Card.shape", {"sticky": "nswe"})])
    s.configure("Round.TFrame", background=C["panel"])

    # chave liga/desliga
    def switch(name: str, track: str, knob: str, right: bool) -> str:
        img = rounded(40, 22, 11, track)
        dot = rounded(16, 16, 8, knob)
        x = 21 if right else 3
        a = dot[..., 3:].astype(np.float32) / 255
        part = img[3:19, x:x + 16]
        part[..., :3] = (dot[..., :3] * a + part[..., :3] * (1 - a)).astype(np.uint8)
        keep[name] = photo(root, img)
        return keep[name].name
    s.element_create("Switch.indicator", "image", switch("sw-off", "#31465F", C["text2"], False),
                     ("selected", "active", switch("sw-on2", "#67E8F9", "#FFFFFF", True)),
                     ("selected", switch("sw-on", C["accent_strong"], "#FFFFFF", True)),
                     ("active", switch("sw-off2", "#3D5672", C["text"], False)), sticky="")
    s.layout("TCheckbutton", [("Checkbutton.padding", {"sticky": "nswe", "children": [
        ("Switch.indicator", {"side": "left", "sticky": ""}),
        ("Checkbutton.label", {"side": "left", "sticky": "nswe"})]})])
    s.configure("TCheckbutton", background=card, foreground=C["text"], padding=(0, 2))
    s.map("TCheckbutton", background=[("active", card)])
    s.configure("Panel.TCheckbutton", background=C["panel"])
    s.map("Panel.TCheckbutton", background=[("active", C["panel"])])

    # campos
    box("Field.shape", 8, card, (C["app"], C["border"]), ("focus", (C["app"], C["accent"])),
        ("active", (C["app"], "#3B5B7A")), pad=3)
    s.layout("TEntry", [("Field.shape", {"sticky": "nswe", "children": [
        ("Entry.padding", {"sticky": "nswe", "children": [("Entry.textarea", {"sticky": "nswe"})]})]})])
    s.layout("TCombobox", [("Field.shape", {"sticky": "nswe", "children": [
        ("Combobox.downarrow", {"side": "right", "sticky": "ns"}),
        ("Combobox.padding", {"sticky": "nswe", "children": [("Combobox.textarea", {"sticky": "nswe"})]})]})])
    s.layout("TSpinbox", [("Field.shape", {"side": "top", "sticky": "we", "children": [
        ("null", {"side": "right", "sticky": "", "children": [
            ("Spinbox.uparrow", {"side": "top", "sticky": "e"}),
            ("Spinbox.downarrow", {"side": "bottom", "sticky": "e"})]}),
        ("Spinbox.padding", {"sticky": "nswe", "children": [("Spinbox.textarea", {"sticky": "nswe"})]})]})])
    for w in ("TEntry", "TSpinbox", "TCombobox"):
        s.configure(w, fieldbackground=C["app"], foreground=C["text"], background=card, insertcolor=C["text"],
                    arrowcolor=C["accent"], arrowsize=13, padding=(9, 5), bordercolor=C["app"],
                    lightcolor=C["app"], darkcolor=C["app"])
        s.map(w, foreground=[("disabled", C["text3"])], selectbackground=[("readonly", C["app"])],
              fieldbackground=[("readonly", C["app"])], selectforeground=[("readonly", C["text"])], background=[])

    # barra de rolagem fina, sem setas; some quando tudo cabe (o ttk a põe em "disabled")
    for kind, name, bg in (("Slim", "Vertical.TScrollbar", C["panel"]), ("Card", "Card.Vertical.TScrollbar", card)):
        thumb = f"{kind}.Vertical.Scrollbar.thumb"
        trough = f"{kind}.Vertical.Scrollbar.trough"
        s.element_create(trough, "image", shape(trough, 12, 1000, 0, bg, None, bg), sticky="ns", width=12, height=12)
        s.element_create(thumb, "image", shape(thumb, 12, 1000, 4, "#2B4058", None, bg),
                         ("disabled", shape(f"{thumb}-off", 12, 1000, 0, bg, None, bg)),
                         ("active", shape(f"{thumb}-on", 12, 1000, 4, "#3D5A7A", None, bg)), border=(0, 6), padding=0,
                         sticky="nswe", width=12, height=16)
        s.layout(name, [(trough, {"sticky": "ns", "children": [
            (thumb, {"expand": "1", "sticky": "nswe"})]})])
        s.configure(name, troughcolor=bg, background=bg, borderwidth=0)


def hover(widget: tk.Widget, normal: str, over: str) -> None:
    widget.bind("<Enter>", lambda _e: widget.configure(bg=over), add="+")
    widget.bind("<Leave>", lambda _e: widget.configure(bg=normal), add="+")
