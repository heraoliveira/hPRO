"""Editor da zona de caça: pintar na foto do mapa onde a personagem caça."""
from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import messagebox, ttk

import cv2
import numpy as np

from ..control.photomap import BLOCK, SIDES, WALK, Cell, PhotoMap
from ..control.zone import DIRS, ZoneError, zone_for
from .theme import C

TOOLS = (("walk", "🟩  Caçar aqui"), ("block", "🟥  Não caçar aqui"), ("erase", "🧽  Apagar"),
         ("pan", "✋  Mover o mapa"))
COLORS = {WALK: (80, 220, 60), BLOCK: (60, 60, 235),           # BGR
          **dict.fromkeys(SIDES, (80, 220, 60)),
          "path": (240, 170, 30), "loose": (200, 60, 230), "lead": (255, 255, 255)}      # só no editor de trajeto
ZOOMS = (0.15, 0.2, 0.3, 0.4, 0.5, 0.7, 1.0)


def render(m: PhotoMap, cells: dict[Cell, str], view: tuple[float, float], zoom: float, size: tuple[int, int],
           me: Cell | None = None, rect: tuple[Cell, Cell] | None = None,
           labels: bool = True) -> np.ndarray:
    """Pedaço visível do mapa (BGR): foto + grade + pintura. `view`: canto na foto (pixels)."""
    w, h = size
    M = np.float32([[1 / zoom, 0, view[0]], [0, 1 / zoom, view[1]]])
    img = cv2.warpAffine(m.image, M, (w, h), flags=cv2.WARP_INVERSE_MAP | cv2.INTER_LINEAR, borderValue=(31, 17, 8))
    t = m.tile * zoom

    def px(c: Cell) -> tuple[int, int]:
        x, y = m.center(c)
        return int(round((x - view[0]) * zoom)), int(round((y - view[1]) * zoom))
    c0, c1 = m.cell_at(*view), m.cell_at(view[0] + w / zoom, view[1] + h / zoom)
    xs, ys = range(c0[0], c1[0] + 1), range(c0[1], c1[1] + 1)
    over = img.copy()
    for (x, y), kind in cells.items():
        if x in xs and y in ys:
            cx, cy = px((x, y))
            cv2.rectangle(over, (int(cx - t / 2), int(cy - t / 2)), (int(cx + t / 2), int(cy + t / 2)),
                          COLORS[kind], -1)
    if rect:
        (ax, ay), (bx, by) = px((min(rect[0][0], rect[1][0]), min(rect[0][1], rect[1][1]))), \
            px((max(rect[0][0], rect[1][0]), max(rect[0][1], rect[1][1])))
        cv2.rectangle(over, (int(ax - t / 2), int(ay - t / 2)), (int(bx + t / 2), int(by + t / 2)), (238, 211, 34), -1)
    if t >= 10:
        for x in xs:
            gx = int(px((x, 0))[0] - t / 2)
            cv2.line(over, (gx, 0), (gx, h), (30, 30, 30), 1)
        for y in ys:
            gy = int(px((0, y))[1] - t / 2)
            cv2.line(over, (0, gy), (w, gy), (30, 30, 30), 1)
    img = cv2.addWeighted(over, 0.45, img, 0.55, 0)
    for c, kind in cells.items():
        if kind in SIDES and c[0] in xs and c[1] in ys:          # ponto de pesca: a seta aponta para a água
            (cx, cy), (dx, dy), r = px(c), DIRS[kind], 0.34 * t
            a, b = (int(cx - dx * r), int(cy - dy * r)), (int(cx + dx * r), int(cy + dy * r))
            for tone, thick in (((0, 0, 0), max(3, int(t / 7))), ((255, 255, 255), max(1, int(t / 14)))):
                cv2.arrowedLine(img, a, b, tone, thick, cv2.LINE_AA, tipLength=0.45)
    if me is not None:
        cv2.circle(img, px(me), max(6, int(t / 3)), (21, 204, 250), max(2, int(t / 10)), cv2.LINE_AA)
    if not labels:
        return img
    # coordenadas na borda
    step = next((s for s in (1, 2, 5, 10, 20) if s * t >= 34), 50)

    def tag(text: str, x: int, y: int) -> None:
        cv2.putText(img, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.putText(img, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (255, 255, 255), 1, cv2.LINE_AA)
    for x in xs:
        if x % step == 0:
            tag(str(x), px((x, 0))[0] - 6, 13)
    for y in ys:
        if y % step == 0:
            tag(str(y), 3, px((0, y))[1] + 4)
    return img


class AreaEditor(tk.Toplevel):
    TOOLS = TOOLS
    HEADING = "Pintar"
    CLEAR = "Limpar pintura"
    HELP = ("O verde é uma cerca: ela anda por ele todo e\nnunca planeja sair.\n\n"
            "Se você a deixar fora, ela entra no verde\npelo caminho mais curto.\n\n"
            "Vermelho marca o que tem no meio: moita,\npedra, poste, treinador.\n\n"
            "Perto da troca de mapa, deixe 1 tile sem\npintar.")

    def __init__(self, master, area: PhotoMap, where: Callable[[], Cell | None] = lambda: None,
                 on_use: Callable[[str], None] = lambda key: None, log=print,
                 on_save: Callable[[], None] = lambda: None) -> None:
        super().__init__(master)
        self.map, self.where, self.on_use, self.log = area, where, on_use, log
        self.on_save = on_save
        self.title(f"hPRO — mapa {area.name}")
        self.configure(bg=C["panel"])
        self.geometry("1180x760")
        self.minsize(900, 560)
        self.cells = area.painted()
        self.undo: list[dict[Cell, str]] = []
        self.tool = tk.StringVar(value="walk")
        self.zoom = 0.4
        self.me: Cell | None = None
        self.view = [0.0, 0.0]
        self.rect: tuple[Cell, Cell] | None = None
        self._drag: tuple | None = None
        self._last: Cell | None = None
        self._pending = False
        self._saved = dict(self.cells)
        self._build()
        self.fit()
        self.protocol("WM_DELETE_WINDOW", self.close)

    # ------------------------------------------------------------ janela
    def _build(self) -> None:
        side = ttk.Frame(self, style="Card.TFrame", padding=(14, 12))
        side.pack(side="right", fill="y")
        self.canvas = tk.Canvas(self, bg=C["app"], highlightthickness=0, cursor="crosshair")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.photo_id = self.canvas.create_image(0, 0, anchor="nw")

        self._top(side)
        ttk.Label(side, text=self.HEADING, style="CardTitle.TLabel").pack(anchor="w")
        for key, label in self.TOOLS:
            tk.Radiobutton(side, text=label, value=key, variable=self.tool, indicatoron=False, bg=C["app"],
                           fg=C["text"], selectcolor=C["accent_strong"], activebackground=C["card_hover"],
                           activeforeground=C["text"], relief="flat", bd=0, anchor="w", padx=10, pady=5,
                           takefocus=False).pack(fill="x", pady=2)
        ttk.Label(side, text="Arraste para pintar. Shift + arrastar = retângulo.\nBotão direito apaga. Roda = zoom; "
                             "botão do\nmeio = mover o mapa.", style="Hint.TLabel", justify="left").pack(anchor="w",
                                                                                                    pady=(4, 6))
        bar = ttk.Frame(side, style="Card.TFrame")
        bar.pack(fill="x")
        ttk.Button(bar, text="Desfazer", command=self.undo_last, takefocus=False).pack(side="left")
        ttk.Button(bar, text=self.CLEAR, command=self.clear, takefocus=False).pack(side="left", padx=6)
        ttk.Button(side, text="📍  Onde ela está agora?", command=self.find_me, takefocus=False).pack(fill="x", pady=6)

        foot = ttk.Frame(side, style="Card.TFrame")
        foot.pack(side="bottom", fill="x", pady=(8, 0))
        self._foot(foot)
        self.status = ttk.Label(side, text="", style="Card.TLabel", wraplength=280, justify="left")
        self.status.pack(side="bottom", fill="x", pady=(6, 0))
        ttk.Label(side, text=self.HELP, style="Hint.TLabel", justify="left").pack(anchor="w", pady=(10, 0))

        c = self.canvas
        c.bind("<Configure>", lambda _e: self.redraw())
        c.bind("<ButtonPress-1>", lambda e: self._press(e, self.tool.get()))
        c.bind("<B1-Motion>", self._move)
        c.bind("<ButtonRelease-1>", self._release)
        for b in (2, 3):
            c.bind(f"<ButtonPress-{b}>", lambda e, t=("pan" if b == 2 else "erase"): self._press(e, t))
            c.bind(f"<B{b}-Motion>", self._move)
            c.bind(f"<ButtonRelease-{b}>", self._release)
        c.bind("<Motion>", self._hover)
        c.bind("<MouseWheel>", lambda e: self._zoom_at(e.x, e.y, 1 if e.delta > 0 else -1))
        c.bind("<Button-4>", lambda e: self._zoom_at(e.x, e.y, 1))
        c.bind("<Button-5>", lambda e: self._zoom_at(e.x, e.y, -1))
        c.bind("<Control-z>", lambda _e: self.undo_last())

    def _top(self, side) -> None:
        """O que vem acima das ferramentas."""

    def _foot(self, foot) -> None:
        ttk.Button(foot, text="Salvar", command=self.save, takefocus=False).pack(side="left")
        ttk.Button(foot, text="Salvar e usar", style="CardAccent.TButton", command=self.save_and_use,
                   takefocus=False).pack(side="right")

    # ------------------------------------------------------------ desenho
    def size(self) -> tuple[int, int]:
        self.update_idletasks()
        return max(50, self.canvas.winfo_width()), max(50, self.canvas.winfo_height())

    def fit(self) -> None:
        """Mostra tudo o que foi fotografado."""
        self.update()
        w, h = self.size()
        ys, xs = np.nonzero(self.map.known[::8, ::8])
        x0, x1, y0, y1 = xs.min() * 8, xs.max() * 8, ys.min() * 8, ys.max() * 8
        ideal = min(w / max(1, x1 - x0), h / max(1, y1 - y0))
        self.zoom = max((z for z in ZOOMS if z <= ideal), default=ZOOMS[0])
        self.view = [(x0 + x1) / 2 - w / 2 / self.zoom, (y0 + y1) / 2 - h / 2 / self.zoom]
        self.redraw()

    def redraw(self) -> None:
        if not self._pending:                    # junta os pedidos: um desenho por vez
            self._pending = True
            self.after_idle(self._draw)

    def _draw(self) -> None:
        self._pending = False
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        if w < 10 or h < 10:
            return
        img = self._image((w, h))
        rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        self.photo = tk.PhotoImage(master=self, data=b"P6 %d %d 255\n" % (w, h) + rgb.tobytes(), format="PPM")
        self.canvas.itemconfigure(self.photo_id, image=self.photo)

    def _image(self, size: tuple[int, int]) -> np.ndarray:
        return render(self.map, self.cells, tuple(self.view), self.zoom, size, self.me, self.rect)

    # ------------------------------------------------------------ mouse
    def cell(self, x: float, y: float) -> Cell:
        return self.map.cell_at(self.view[0] + x / self.zoom, self.view[1] + y / self.zoom)

    def _hover(self, e) -> None:
        c = self.cell(e.x, e.y)
        self.say(f"tile {c[0]},{c[1]} — {self.kind(c)}")

    def kind(self, c: Cell) -> str:
        return {WALK: "caça aqui", BLOCK: "não caça aqui"}.get(self.cells.get(c, ""), "sem pintura")

    def _press(self, e, tool: str) -> None:
        self.canvas.focus_set()
        c = self.cell(e.x, e.y)
        if tool == "pan":
            self._drag = ("pan", e.x, e.y, *self.view)
            return
        self.undo = [*self.undo[-49:], self._state()]
        self._last = c
        if e.state & 0x0001:                     # Shift: retângulo
            self._drag = ("rect", tool, c)
            self.rect = (c, c)
        else:
            self._drag = ("brush", tool)
            self.paint([c], tool)
        self.redraw()

    def _move(self, e) -> None:
        if not self._drag:
            return
        c = self.cell(e.x, e.y)
        if self._drag[0] == "pan":
            _, x, y, vx, vy = self._drag
            self.view = [vx - (e.x - x) / self.zoom, vy - (e.y - y) / self.zoom]
        elif self._drag[0] == "rect":
            self.rect = (self._drag[2], c)
        else:
            a = self._last                       # mouse rápido: pinta também os tiles do meio
            n = max(abs(c[0] - a[0]), abs(c[1] - a[1]), 1)
            self.paint([(round(a[0] + (c[0] - a[0]) * i / n), round(a[1] + (c[1] - a[1]) * i / n))
                        for i in range(n + 1)], self._drag[1])
            self._last = c
        self.redraw()

    def _release(self, _e) -> None:
        if self._drag and self._drag[0] == "rect" and self.rect:
            (ax, ay), (bx, by) = self.rect
            self.paint([(x, y) for x in range(min(ax, bx), max(ax, bx) + 1)
                        for y in range(min(ay, by), max(ay, by) + 1)], self._drag[1])
        self._drag = self.rect = None
        self.redraw()

    def _zoom_at(self, x: int, y: int, d: int) -> None:
        i = min(range(len(ZOOMS)), key=lambda k: abs(ZOOMS[k] - self.zoom))
        new = ZOOMS[max(0, min(len(ZOOMS) - 1, i + d))]
        # o ponto sob o mouse fica no lugar
        self.view = [self.view[0] + x / self.zoom - x / new, self.view[1] + y / self.zoom - y / new]
        self.zoom = new
        self.redraw()

    # ------------------------------------------------------------ pintura
    def paint(self, cells: list[Cell], tool: str) -> None:
        for c in cells:
            if tool == "erase":
                self.cells.pop(c, None)
            elif self.map.photographed(c):
                self.cells[c] = tool

    def undo_last(self) -> None:
        if self.undo:
            self._restore(self.undo.pop())
            self.redraw()

    def _state(self):
        """O que o Desfazer guarda."""
        return dict(self.cells)

    def _restore(self, state) -> None:
        self.cells = state

    def clear(self) -> None:
        self.undo = [*self.undo[-49:], dict(self.cells)]
        self.cells = {}
        self.redraw()

    def find_me(self) -> None:
        self.me = self.where()
        self.lift()
        self.say(f"ela está no tile {self.me[0]},{self.me[1]} (círculo amarelo)" if self.me
                 else "não reconheci a tela do jogo neste mapa", bad=not self.me)
        self.redraw()

    # ------------------------------------------------------------ guardar
    def say(self, text: str, bad: bool = False) -> None:
        self.status.configure(text=text, foreground=C["danger"] if bad else C["text2"])

    def save(self) -> bool:
        """Grava. False = gravou, mas ainda falta algo para poder usar (o aviso diz o quê)."""
        self.map.paint(self.cells)
        try:
            self.map.save_paint()
        except OSError as e:
            self.say(f"não consegui gravar: {e}", bad=True)
            return False
        self._saved = dict(self.cells)
        self.on_save()
        try:
            zone = zone_for(self.map)
        except ZoneError as e:
            self.say(f"Salvo, mas ainda não dá para usar: {e}", bad=True)
            return False
        self.say("Salvo." if zone.parts == 1 else
                 f"Salvo. São {zone.parts} partes verdes separadas: ela fica só na parte onde começar.")
        return True

    def save_and_use(self) -> None:
        if self.save():
            self.on_use(self.map.slug)
            self.log(f"🗺 zona “{self.map.name}” pronta: {self._size()}")
            self.destroy()

    def _size(self) -> str:
        return f"{sum(v == WALK for v in self.cells.values())} tiles de caça"

    def close(self) -> None:
        if self.cells != self._saved:
            ans = messagebox.askyesnocancel("hPRO", "Guardar as mudanças nesta zona?", parent=self)
            if ans is None:
                return
            if ans:
                self.save()
        self.destroy()


class FishEditor(AreaEditor):
    """Zona de pesca: cada ponto diz para que lado ela joga a vara (RN-182)."""
    TOOLS = (("left", "⬅  Pescar para a esquerda"), ("up", "⬆  Pescar para cima"),
             ("right", "➡  Pescar para a direita"), ("down", "⬇  Pescar para baixo"),
             ("walk", "🟩  Só passar por aqui"), ("block", "🟥  Não passar aqui"), ("erase", "🧽  Apagar"),
             ("pan", "✋  Mover o mapa"))
    HEADING = "Pontos de pesca"
    HELP = ("Marque o tile encostado na água em que ela\nfica parada. A seta aponta para a água.\n\n"
            "Com mais de um ponto, ela troca de vez em\nquando. Só troca entre pontos ligados: se não\n"
            "se encostam, pinte o caminho entre eles com\n“Só passar por aqui”.\n\n"
            "A vara de pesca fica no atalho 1 do jogo.")

    def __init__(self, *a, **k) -> None:
        super().__init__(*a, **k)
        self.tool.set("left")

    def kind(self, c: Cell) -> str:
        side = {"left": "a esquerda", "up": "cima", "right": "a direita", "down": "baixo"}.get(self.cells.get(c, ""))
        return f"pesca para {side}" if side else {WALK: "só passa", BLOCK: "não passa"}.get(
            self.cells.get(c, ""), "sem pintura")

    def _size(self) -> str:
        n = sum(v in SIDES for v in self.cells.values())
        return f"{n} ponto{'s' if n > 1 else ''} de pesca"
