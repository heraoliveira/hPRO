"""Painel do HUD: o que está acontecendo agora, os números da sessão, o mapa ao vivo e o registro."""
from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from ..play.ledger import lines
from .mini_map import MiniMap
from .theme import C
from .window import put, wrap

HINTS = {                                    # estados em que a caça está esperando alguma coisa (em amarelo)
    "pausado": "Clique em Retomar para continuar.",
    "jogo minimizado": "Abra a janela do jogo de novo; pode ficar atrás das outras.",
    "sem a imagem do jogo": "O Windows não está mostrando o jogo (tela bloqueada?). Continuo assim que ele aparecer.",
    "jogo fechado": "Fica fechado de 1 a 5 minutos para não ficar lento. Depois abro, entro e volto a caçar sozinho.",
    "reabrindo o jogo": "Abre, entra no servidor e volta a caçar. Leva de um a dois minutos.",
    "esperando para reabrir": "O jogo não voltou na última tentativa. Tento de novo sozinho daqui a pouco.",
    "esperando você": "Você está em outra janela. Volto quando você abrir o jogo ou parar de mexer no PC.",
}


class Home(tk.Frame):
    def __init__(self, app, parent):
        super().__init__(parent, bg=C["panel"])
        self.app = app
        self._build()

    def _panel(self, parent, title: str = "") -> tuple[ttk.Frame, tk.Frame | None]:
        """Cartão do painel: (corpo, linha do título)."""
        card = ttk.Frame(parent, style="Round.TFrame", padding=(18, 14))
        head = None
        if title:
            head = tk.Frame(card, bg=C["card"])
            head.pack(fill="x", pady=(0, 10))
            tk.Label(head, text=title, bg=C["card"], fg=C["text"], font=self.app.fonts["h2"]).pack(side="left")
        return card, head

    def _build(self) -> None:
        """Painel: o que está acontecendo agora, os números da sessão, o mapa e o registro."""
        home = self
        hero, _ = self._panel(home)
        hero.pack(fill="x", padx=22, pady=(20, 0))
        self.hero_dot = tk.Label(hero, text="●", bg=C["card"], fg=C["text3"], font=self.app.fonts["hero"])
        self.hero_dot.pack(side="left", padx=(2, 12))
        mid = tk.Frame(hero, bg=C["card"])
        mid.pack(side="left", fill="x", expand=True)
        self.hero_title = tk.Label(mid, bg=C["card"], fg=C["text"], font=self.app.fonts["hero"], anchor="w")
        self.hero_title.pack(fill="x")
        self.hero_hint = tk.Label(mid, bg=C["card"], fg=C["text2"], font=self.app.fonts["base"], anchor="w",
                                  justify="left")
        self.hero_hint.pack(fill="x", pady=(2, 0))
        wrap(self.hero_hint)
        self.stat: dict[str, tk.Label] = {}
        clock = tk.Frame(hero, bg=C["card"])
        clock.pack(side="right", padx=(16, 2))
        self.stat["time"] = tk.Label(clock, text="0 min", bg=C["card"], fg=C["text"], font=self.app.fonts["stat"])
        self.stat["time"].pack(anchor="e")
        tk.Label(clock, text="nesta sessão", bg=C["card"], fg=C["text3"], font=self.app.fonts["small"]).pack(anchor="e")

        row = tk.Frame(home, bg=C["panel"])
        row.pack(fill="x", padx=22, pady=14)
        for i, (key, label, color) in enumerate((
                ("encounters", "Encontros", C["text"]), ("defeated", "Derrotados", C["text"]),
                ("caught", "Capturados", C["ok"]), ("shinies", "Shiny", C["gold"]), ("fled", "Fugas", C["text2"]),
                ("balls", "Bolas usadas", C["accent"]), ("potions", "Itens usados", C["accent"]))):
            chip = ttk.Frame(row, style="Round.TFrame", padding=(16, 10))
            chip.grid(row=0, column=i, sticky="nswe", padx=(0 if i == 0 else 10, 0))
            row.columnconfigure(i, weight=1, uniform="chip")
            v = tk.Label(chip, text="0", bg=C["card"], fg=color, font=self.app.fonts["stat"])
            v.pack(anchor="w")
            tk.Label(chip, text=label, bg=C["card"], fg=C["text3"], font=self.app.fonts["small"]).pack(anchor="w")
            self.stat[key] = v

        gain, _ = self._panel(home)
        gain.pack(fill="x", padx=22, pady=(0, 14))
        self.gain = tk.Label(gain, bg=C["card"], fg=C["text"], font=self.app.fonts["base"], anchor="w", justify="left")
        self.gain.pack(fill="x")
        self.gain_who = tk.Label(gain, bg=C["card"], fg=C["text3"], font=self.app.fonts["small"], anchor="w",
                                 justify="left")
        self.gain_who.pack(fill="x", pady=(3, 0))
        for lbl in (self.gain, self.gain_who):
            wrap(lbl)
        self._usual: tuple[tuple, float] = ((), 0.0)         # ((zona, sessão), média da zona)

        low = tk.Frame(home, bg=C["panel"])
        low.pack(fill="both", expand=True, padx=22, pady=(0, 20))
        low.columnconfigure(0, weight=5, uniform="low")
        low.columnconfigure(1, weight=6, uniform="low")
        low.rowconfigure(0, weight=1)
        card, head = self._panel(low, "Zona de caça")
        card.grid(row=0, column=0, sticky="nswe", padx=(0, 7))
        self._link(head, "pintar", self.app.maps.edit)
        self.mini = MiniMap(card, self.app.fonts)
        self.mini.pack(fill="both", expand=True)
        self.mini_lbl = tk.Label(card, bg=C["card"], fg=C["text2"], font=self.app.fonts["small"], anchor="w")
        self.mini_lbl.pack(fill="x", pady=(8, 0))
        card, head = self._panel(low, "Registro")
        card.grid(row=0, column=1, sticky="nswe", padx=(7, 0))
        self._link(head, "registro completo", self.app.open_log)
        self._link(head, "limpar", self.clear)
        box = tk.Frame(card, bg=C["card"])
        box.pack(fill="both", expand=True)
        sb = ttk.Scrollbar(box, orient="vertical", style="Card.Vertical.TScrollbar")
        self.txt = tk.Text(box, height=6, width=20, bg=C["card"], fg=C["text2"], bd=0, highlightthickness=0,
                           wrap="word", font=self.app.fonts["base"], state="disabled", yscrollcommand=sb.set, padx=2,
                           pady=2, spacing1=3, spacing3=3, insertbackground=C["text"],
                           selectbackground=C["card_hover"])
        sb.configure(command=self.txt.yview)
        sb.pack(side="right", fill="y")
        self.txt.pack(side="left", fill="both", expand=True)
        self.txt.tag_configure("warn", foreground=C["warn"])
        self.txt.tag_configure("bad", foreground=C["danger"])
        self.txt.tag_configure("good", foreground=C["ok"])
        self.txt.tag_configure("time", foreground=C["text3"], font=self.app.fonts["small"])
        self.txt.tag_configure("line", lmargin2=62)

    def _link(self, parent, text: str, cmd: Callable[[], None]) -> None:
        b = tk.Label(parent, text=text, bg=C["card"], fg=C["accent"], cursor="hand2", font=self.app.fonts["small"])
        b.pack(side="right", padx=(14, 0))
        b.bind("<Button-1>", lambda _e: cmd())

    def append(self, line: str) -> None:
        tag = ("bad" if any(m in line for m in ("💥", "🚨", "❌")) else
               "warn" if any(m in line for m in ("⚠", "⏸")) else
               "good" if any(m in line for m in ("✅", "🎉", "✨")) else "")
        self.txt.configure(state="normal")
        self.txt.insert("end", line[:10], "time")
        self.txt.insert("end", line[10:] + "\n", (tag, "line"))
        if int(self.txt.index("end-1c").split(".")[0]) > 2000:
            self.txt.delete("1.0", "500.0")
        self.txt.see("end")
        self.txt.configure(state="disabled")

    def clear(self) -> None:
        self.txt.configure(state="normal")
        self.txt.delete("1.0", "end")
        self.txt.configure(state="disabled")

    def refresh(self) -> None:
        bot = self.app.bot
        if bot:
            s = bot.stats
            vals = {"time": f"{s.minutes():.0f} min", "encounters": s.encounters, "caught": s.caught,
                    "defeated": s.defeated, "fled": s.fled, "balls": s.balls, "potions": s.potions,
                    "shinies": s.shinies}
            for k, v in vals.items():
                put(self.stat[k], text=str(v))
            key = (self.app.cfg.zone, id(bot), bot.running)
            if self._usual[0] != key:                        # só relê o arquivo quando muda a zona ou a sessão
                self._usual = key, bot.ledger.usual(self.app.cfg.zone)
            rate, who = lines(s, self._usual[1])
            put(self.gain, text=rate)
            put(self.gain_who, text=who or "A Exp. de cada Pokémon aparece aqui conforme o jogo anuncia.")
        else:
            put(self.gain, text="O rendimento da sessão aparece aqui: batalhas por hora, Exp. e dinheiro.")
        running = bool(bot and bot.running)
        chosen = self.app.fields["zone"]
        zone = chosen.summary(chosen.values) if chosen.values else ""
        if self.app.maps.busy():
            dot, title = C["danger"], "Gravando a zona"
            hint = "Ande pelo lugar. Para terminar: Caça → Concluir gravação."
        elif not running:
            dot, title = C["text3"], "Parado"
            hint = f"Pronto para caçar em “{zone}”. Clique em Iniciar." if zone else \
                "Comece pela página Caça: fotografe o lugar e pinte onde caçar."
        else:
            state = bot.stats.state or "começando"
            dot = C["danger"] if bot.alert else C["warn"] if state in HINTS else C["ok"]
            title = state[:1].upper() + state[1:]
            last = bot.stats.last_enemy.replace("-", " ").title()
            hint = f"Zona “{zone}”" + (f"  ·  último encontro: {last}" if last else "")
            hint = HINTS.get(state, hint)
        put(self.hero_dot, fg=dot)
        put(self.hero_title, text=title)
        put(self.hero_hint, text=hint)
        if not self.winfo_ismapped():
            return
        if self.mini.name != self.app.cfg.zone:
            self.mini.show(self.app.cfg.zone)
        me = bot.walker.cell if running and bot.walker.fix else None
        try:
            self.mini.update_view(me)
        except Exception as e:  # noqa: BLE001 - a miniatura nunca derruba o HUD
            self.app.trace(f"miniatura: {e!r}")
        m = self.mini.map
        green = len(m.of("walk")) if m else 0
        put(self.mini_lbl, text=f"{m.name}  ·  {green} tiles de caça" if m else "")
