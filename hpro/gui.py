"""HUD do hPRO (tkinter): barra de comando, navegação lateral, painel (ao vivo) e páginas de opções.

Visual inspirado no HDeck (mesma paleta). A zona de caça é pintada numa janela própria (ui/area_editor.py).
O registro na tela mostra só o que interessa a quem joga; o resto vai para o hpro.log (`trace`).
"""
from __future__ import annotations

import os
import queue
import subprocess
import threading
import time
import tkinter as tk
from collections import deque
from pathlib import Path
from tkinter import messagebox, ttk

from . import __version__, shortcut, update
from .bot import Bot
from .config import Config
from .discord import Discord
from .play.album import Album
from .pokemon_catalog import normalize_selected_pokemon
from .remote import Remote
from .remote.pages import esc
from .telegram import Telegram
from .ui import theme
from .ui.fields import INPUTS
from .ui.home import Home
from .ui.map_tools import MapTools
from .ui.pages import OptionPages
from .ui.theme import C
from .ui.update_button import UpdateButton
from .ui.window import MAXIMIZED, MIN_SIZE, SIZE, fit, put, wrap

CFG_PATH = Path(os.environ.get("HPRO_CONFIG", "config.yaml"))
LOG_PATH = Path("hpro.log")


# ================================================================ app
PAGES = (("home", "📊", "Painel"), ("hunt", "🎯", "Caça"), ("catch", "🔴", "Captura"), ("battle", "⚔", "Batalha"),
         ("trips", "🏥", "Pokécenter e Pokémart"), ("alerts", "🔔", "Avisos"), ("setup", "⚙", "Ajustes"))


class App(tk.Tk):
    def __init__(self) -> None:
        shortcut.claim_taskbar()                     # antes da primeira janela
        super().__init__()
        self.title(f"hPRO {__version__}")
        self._show_icon()
        self.geometry(f"{SIZE[0]}x{SIZE[1]}")
        self.minsize(*MIN_SIZE)
        self.fonts = theme.apply(self)
        _rotate_log()
        self.cfg, warn = Config.load_or_default(CFG_PATH)
        for key in ("catch.targets", "catch.owned", "battle.run_from"):
            self._set_attr(key, normalize_selected_pokemon(self._get_attr(key)))
        self.logq: queue.Queue[str] = queue.Queue()
        self.bot: Bot | None = None
        self.maps = MapTools(self)
        self._shown: dict | None = None  # valores do formulário já gravados (salva sozinho quando mudam)
        self._rec_shown = False
        self._typed = 0.0                # última tecla num campo: espera terminar de digitar para gravar
        self.bind_all("<Key>", lambda _e: setattr(self, "_typed", time.time()), add="+")
        self.telegram, self.discord = Telegram(self.trace), Discord(self.trace)
        self.recent: deque[str] = deque(maxlen=15)   # as últimas linhas do registro, para o celular
        self.remotes = [Remote(self, self.telegram), Remote(self, self.discord)]
        self._alert_shown = ""
        self.reopen_hunting: bool | None = None      # fechou para atualizar: abre de novo (e volta a caçar?)
        self._build()
        self._load_into_form()
        if self.cfg.hud_geometry:
            from .control.winapi import monitors
            where = self.cfg.hud_geometry
            try:
                self.geometry(fit(where.removeprefix(MAXIMIZED), monitors()))
                if where.startswith(MAXIMIZED):
                    self.state("zoomed")
            except tk.TclError:                      # “zoomed” só existe no Windows
                pass
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        if warn:
            self.log(f"⚠ {warn}")
        self.after(250, self._poll)
        self.after(250, self._hear_her)
        self.after(3000, self.update_button.look)

    def _show_icon(self) -> None:
        """O h vermelho na janela, na barra de tarefas e nas janelas que o HUD abrir (RN-161)."""
        try:
            self.iconbitmap(default=str(shortcut.ICON))
        except tk.TclError:                          # .ico só existe no Windows
            self._icon = tk.PhotoImage(master=self, file=str(shortcut.ICON.with_suffix(".png")))
            self.iconphoto(True, self._icon)

    def report_callback_exception(self, exc, val, tb) -> None:
        """Erro num botão: sem console (pythonw) ele sumiria sem ninguém saber."""
        import traceback
        self.log(f"💥 erro no HUD: {val!r}")
        self.trace("   " + " | ".join("".join(traceback.format_exception(exc, val, tb)).strip().splitlines()[-6:]))

    # ------------------------------------------------------------ estrutura
    def _build(self) -> None:
        self._build_titlebar()
        self.alert = tk.Frame(self, bg="#3A1A22")
        self.alert_lbl = tk.Label(self.alert, bg="#3A1A22", fg=C["danger"], font=self.fonts["bold"], justify="left",
                                  anchor="w")
        wrap(self.alert_lbl)
        self.alert_lbl.pack(side="left", fill="x", expand=True, padx=16, pady=10)
        ttk.Button(self.alert, text="Retomar", style="Alert.TButton", takefocus=False,
                   command=self.toggle_pause).pack(side="right", padx=12)

        self.body = tk.Frame(self, bg=C["panel"])
        self.body.pack(fill="both", expand=True)
        self._build_sidebar(self.body)
        main = tk.Frame(self.body, bg=C["panel"])
        main.pack(side="left", fill="both", expand=True)
        self.home = Home(self, main)
        self._build_pages(main)
        self.show_page("home")

    def _build_titlebar(self) -> None:
        bar = tk.Frame(self, bg=C["app"], height=theme.TITLE_H)
        bar.pack(fill="x")
        bar.pack_propagate(False)
        tk.Label(bar, text="hPRO", bg=C["app"], fg=C["brand"], font=self.fonts["brand"]).pack(side="left", padx=(18, 4))
        tk.Label(bar, text=f"v{__version__}", bg=C["app"], fg=C["text3"], font=self.fonts["small"]).pack(side="left")
        self.pill = tk.Label(bar, text="●  parado", bg=C["card"], fg=C["text2"], font=self.fonts["bold"],
                             padx=12, pady=3)
        self.pill.pack(side="left", padx=18)

        right = tk.Frame(bar, bg=C["app"])
        right.pack(side="right", padx=12)
        self.btn_start = ttk.Button(right, text="▶  Iniciar", style="Accent.TButton", command=self.start)
        self.btn_pause = ttk.Button(right, text="⏸  Pausar", style="Ghost.TButton", command=self.toggle_pause)
        self.btn_stop = ttk.Button(right, text="⏹  Parar", style="Danger.TButton", command=self.stop)
        for b in (self.btn_start, self.btn_pause, self.btn_stop):
            # só pelo clique: com foco de teclado, um Espaço/Enter digitado no HUD apertava o Parar
            b.configure(takefocus=False)
            b.pack(side="left", padx=4)
        tk.Frame(self, bg=C["border"], height=1).pack(fill="x")

    def _build_sidebar(self, parent) -> None:
        side = tk.Frame(parent, bg=C["side"], width=theme.SIDEBAR_W)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        tk.Frame(side, bg=C["side_top"], height=4).pack(fill="x")
        tk.Label(side, text="MENU", bg=C["side"], fg=C["text3"], font=self.fonts["small"],
                 anchor="w").pack(fill="x", padx=18, pady=(16, 6))
        self.nav: dict[str, tuple[tk.Frame, tk.Label, tk.Frame]] = {}
        for key, icon, label in PAGES:
            if key == "hunt":
                tk.Label(side, text="OPÇÕES", bg=C["side"], fg=C["text3"], font=self.fonts["small"],
                         anchor="w").pack(fill="x", padx=18, pady=(18, 6))
            row = tk.Frame(side, bg=C["side"], cursor="hand2")
            row.pack(fill="x", padx=8, pady=1)
            mark = tk.Frame(row, bg=C["side"], width=3)
            mark.pack(side="left", fill="y")
            lbl = tk.Label(row, text=f"{icon}   {label}", bg=C["side"], fg=C["side_text"], anchor="w",
                           font=self.fonts["base"], padx=14, pady=10)
            lbl.pack(side="left", fill="x", expand=True)
            for w in (row, lbl):
                w.bind("<Button-1>", lambda _e, k=key: self.show_page(k))
                w.bind("<Enter>", lambda _e, k=key: self._nav_hover(k, True))
                w.bind("<Leave>", lambda _e, k=key: self._nav_hover(k, False))
            self.nav[key] = (row, lbl, mark)

        tk.Label(side, text="FERRAMENTAS", bg=C["side"], fg=C["text3"], font=self.fonts["small"],
                 anchor="w").pack(fill="x", padx=18, pady=(22, 6))
        for text, cmd in (("🎮   Abrir o jogo", self.open_game),
                          ("🖥   HUD no outro monitor", self.to_other_monitor)):
            b = tk.Label(side, text=text, bg=C["side"], fg=C["side_text2"], anchor="w", padx=20, pady=6,
                         cursor="hand2", font=self.fonts["base"])
            b.pack(fill="x", padx=8)
            b.bind("<Button-1>", lambda _e, c=cmd: c())
            theme.hover(b, C["side"], C["side_top"])

        foot = tk.Frame(side, bg=C["side"])
        foot.pack(side="bottom", fill="x", padx=18, pady=14)
        self.update_button = UpdateButton(self, foot)
        self.lbl_key = tk.Label(foot, bg=C["side"], fg=C["text3"], font=self.fonts["small"], anchor="w")
        self.lbl_key.pack(fill="x")

    def _nav_hover(self, key: str, on: bool) -> None:
        if key == self.page:
            return
        row, lbl, mark = self.nav[key]
        bg = C["side_top"] if on else C["side"]
        for w in (row, lbl, mark):
            w.configure(bg=bg)

    def _build_pages(self, parent) -> None:
        self.holder = holder = tk.Frame(parent, bg=C["panel"])
        self.canvas = tk.Canvas(holder, bg=C["panel"], highlightthickness=0, bd=0)
        sb = ttk.Scrollbar(holder, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True, padx=(22, 12), pady=(16, 0))
        self.page = ""
        self._win = None
        self.canvas.bind("<Configure>", self._fit_width)
        self.bind_all("<MouseWheel>", self._wheel, add="+")
        self.bind_all("<Button-1>", self._click_focus, add="+")
        self.pages = OptionPages(self, self.canvas)
        self.fields = self.pages.fields

    def _fit_width(self, e) -> None:
        if self._win is not None:
            self.canvas.itemconfigure(self._win, width=e.width)

    def scroll_page(self, delta: int) -> None:
        self.canvas.yview_scroll(int(-delta / 120) or (-1 if delta > 0 else 1), "units")

    def _click_focus(self, e) -> None:
        """Clicar fora de um campo tira o foco dele (aí a roda volta a só rolar a página)."""
        if not isinstance(e.widget, (ttk.Entry, tk.Entry, tk.Text, tk.Listbox, *INPUTS)):
            try:
                if e.widget.winfo_toplevel() is self:
                    self.canvas.focus_set()
            except (tk.TclError, AttributeError):
                pass

    def _wheel(self, e) -> None:
        w = self.winfo_containing(e.x_root, e.y_root)
        if isinstance(w, INPUTS):
            return                       # o próprio campo decide (ui/fields.py)
        while w is not None and w is not self.canvas:
            if w in (self.home.txt,) or isinstance(w, (tk.Listbox, tk.Toplevel)):
                return
            w = w.master
        if w is self.canvas:
            self.scroll_page(e.delta)

    def show_page(self, key: str) -> None:
        if self._win is not None:
            self.canvas.delete(self._win)
            self._win = None
        self.page = key
        self._mark_nav()
        if key == "home":
            self.holder.pack_forget()
            self.home.pack(fill="both", expand=True)
            return
        self.home.pack_forget()
        self.holder.pack(fill="both", expand=True)
        self.update_idletasks()
        frame = self.pages.frames[key]
        self._win = self.canvas.create_window(0, 0, window=frame, anchor="nw", width=self.canvas.winfo_width() or 700)
        frame.update_idletasks()
        self.canvas.configure(scrollregion=(0, 0, 0, frame.winfo_reqheight()))
        frame.bind("<Configure>", lambda _e: self.canvas.configure(scrollregion=(0, 0, 0, frame.winfo_reqheight())))
        self.canvas.yview_moveto(0)

    def _mark_nav(self) -> None:
        for k, (row, lbl, mark) in self.nav.items():
            on = k == self.page
            bg = C["card"] if on else C["side"]
            row.configure(bg=bg)
            lbl.configure(bg=bg, fg=C["accent"] if on else C["side_text"], font=self.fonts["bold" if on else "base"])
            mark.configure(bg=C["accent"] if on else bg)

    # ------------------------------------------------------------ form <-> config
    def _get_attr(self, key: str):
        obj = self.cfg
        for part in key.split("."):
            obj = getattr(obj, part)
        return obj

    def _set_attr(self, key: str, value) -> None:
        *head, last = key.split(".")
        obj = self.cfg
        for part in head:
            obj = getattr(obj, part)
        setattr(obj, last, value)

    def _load_into_form(self) -> None:
        for key, f in self.fields.items():
            f.set(self._get_attr(key))
        self.fields["zone"].refresh()
        self.pages.show_mode(self.cfg.hunt_mode)
        self._shown = self._values()

    def _values(self) -> dict:
        """O que está nos campos agora (um número pela metade fica de fora até ser válido)."""
        out = {}
        for key, f in self.fields.items():
            try:
                out[key] = f.get()
            except ValueError:
                pass
        return out

    def _autosave(self) -> None:
        """Mudou um campo: vale e fica gravado na hora, sem botão Salvar."""
        now = self._values()
        if now == self._shown or len(now) < len(self.fields) or time.time() - self._typed < 1.0:
            return
        self._shown = now
        self.save()

    def _read_form(self) -> None:
        for key, f in self.fields.items():
            if key == "catch.owned" and self.bot and self.bot.running:
                continue                         # quem manda nela agora é o bot: não desfaz uma captura recente
            try:
                self._set_attr(key, f.get())
            except ValueError as e:
                raise ValueError(f"{key}: {e}") from e

    def switch_mode(self, mode: str) -> None:
        """Outro tipo de caça: volta a zona que ela usava nele."""
        if self.maps.busy() or self.bot and self.bot.running:
            messagebox.showinfo("hPRO", "Pare a caça ou a gravação antes de mudar o tipo de caça.", parent=self)
            return
        if not self.save():
            return
        self.cfg.switch_mode(mode)
        self._load_into_form()
        self.save()
        self.home.mini.show(self.cfg.zone)

    def owned_editable(self) -> bool:
        # durante a caça o bot acrescenta espécies a esta lista: editar só parado para não apagar registros
        if self.bot and self.bot.running:
            messagebox.showinfo("Pokémon que já tenho", "Pare o bot para editar esta lista. Enquanto ele caça, "
                                "as espécies capturadas entram sozinhas.", parent=self)
            return False
        return True

    def _sync_owned(self) -> None:
        """Reflete no seletor as capturas registradas automaticamente pelo bot."""
        f = self.fields["catch.owned"]
        owned = list(self.cfg.catch.owned)
        if owned != f.get():
            f.set(owned)

    def save(self) -> bool:
        try:
            self._read_form()
        except ValueError as e:
            messagebox.showerror("hPRO", f"Valor inválido — {e}", parent=self)
            return False
        try:
            self.cfg.save(CFG_PATH)
        except OSError as e:
            self.log(f"⚠ não consegui gravar as configurações: {e}")
        self._shown = self._values()
        return True

    # ------------------------------------------------------------ ações
    def log(self, msg: str) -> None:
        """O que interessa a quem joga: aparece no HUD (e fica no arquivo)."""
        line = f"[{time.strftime('%H:%M:%S')}] {msg}"
        self.logq.put(line)
        self.recent.append(line)
        self.trace(msg)

    def trace(self, msg: str) -> None:
        """Detalhes técnicos: só no hpro.log."""
        line = f"[{time.strftime('%H:%M:%S')}] {msg}"
        try:
            with LOG_PATH.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass

    def start(self) -> None:
        if self.bot and self.bot.running:
            self.bot.resume()
            return
        if not self.save():
            return
        if self.maps.busy():
            messagebox.showinfo("hPRO", "Conclua a gravação do mapa (botão “Concluir”) antes de iniciar.", parent=self)
            return
        if not self.maps.ready():
            return
        self._hunt()

    def check_way_back(self, kind: str) -> None:
        """Gravou só a ida: leva a personagem de volta agora, pela ida ao contrário, e para ao chegar."""
        if self.save() and self.maps.ready():
            self._hunt(check_back=kind)

    def _hunt(self, open_game: bool = False, check_back: str = "") -> None:
        if self.cfg.window.input == "real" and self.covers_game():
            self.iconify()
        self.bot = Bot(self.cfg, log=self.log, trace=self.trace, persist=lambda: self.cfg.save(CFG_PATH),
                       tell=self.tell_her,
                       pin=lambda where, text, jpg, quiet: self.discord.pin(where, esc(text), jpg, quiet))
        self.bot.trips.check_back = check_back
        self.bot.start(open_game)

    def tell_her(self, text: str, photo: bytes | None = None) -> None:
        """No celular. No Discord, com os canais criados, quem avisa são eles: o privado fica só para o menu."""
        self.telegram.post(text, photo)
        if not self.discord.channels:
            self.discord.post(text, photo)

    def start_from_afar(self) -> str:
        """Iniciar pelo celular: nenhuma janela de aviso, que ficaria aberta sem ninguém para fechar. '' = começou."""
        if self.maps.busy():
            return "há uma gravação de mapa aberta no hPRO"
        if len(self._values()) < len(self.fields):
            return "há um número pela metade nas opções do hPRO"
        if not self.save():
            return "não consegui gravar as opções"
        why = self.maps.why_not()
        if not why:
            self._hunt(open_game=True)
        return why

    def toggle_pause(self) -> None:
        if not self.bot or not self.bot.running:
            return
        if self.bot.paused:
            self.bot.resume()
            self.log("▶ retomado")
        else:
            self.bot.pause("pelo usuário")

    def stop(self) -> None:
        if self.bot:
            self.bot.stop("botão Parar do HUD")

    def open_game(self) -> None:
        self._read_form()
        exe = Path(self.cfg.window.exe_path)
        if not exe.is_file():
            messagebox.showerror("hPRO", "Não achei o jogo: escolha o executável em Ajustes → Jogo.", parent=self)
            return
        subprocess.Popen([str(exe)], cwd=str(exe.parent))
        self.log("🎮 jogo aberto: entre na sua conta e deixe a personagem na zona de caça")

    def test_read(self) -> None:
        """Mostra em linguagem simples o que o bot entende da tela de agora."""
        w = self.game()
        if not w:
            return

        def go():
            from .control.photomap import PhotoMap
            from .vision.battle import BattleReader
            time.sleep(0.5)
            img = w.capture()
            st = BattleReader().read(img)
            self.trace(f"leitura {img.shape[1]}x{img.shape[0]}: {st!r}")
            if st.in_battle:
                caught = {True: "já capturado", False: "ainda não capturado",
                          None: "não sei se já foi capturado"}[st.caught]
                self.log(f"🔍 vejo uma batalha: {st.enemy or 'Pokémon não reconhecido'} Lv{st.enemy_level or '?'}, "
                         f"{caught}{', SHINY' if st.shiny else ''}")
                return
            where = "nenhuma zona escolhida"
            if self.cfg.zone:
                try:
                    area = PhotoMap.load(self.cfg.zone)
                    walker = self.maps._walker(w)
                    walker.photo = area
                    at = walker.observe(img) if area.same_size(img) else None
                    where = f"ela está na zona “{area.name}”" if at else f"não reconheço este lugar em “{area.name}”"
                except ValueError as e:
                    where = str(e)
            self.log(f"🔍 fora de batalha; {where}")
        self.background(go)

    def to_other_monitor(self) -> None:
        """Leva o HUD para um monitor sem o jogo e lembra a posição."""
        from .control.win import other_monitor
        m = other_monitor(self.cfg.window.title)
        if not m:
            self.log("não achei outro monitor (ou o jogo não está aberto)")
            return
        w, h = self.winfo_width(), self.winfo_height()
        x = m[0] + max(0, (m[2] - m[0] - w) // 2)
        y = m[1] + max(0, (m[3] - m[1] - h) // 2)
        self.state("normal")
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.update()
        self.cfg.hud_geometry = self.geometry()
        self.trace("HUD movido para o outro monitor")

    def covers_game(self) -> bool:
        """O bot lê a tela: se o HUD estiver em cima do jogo, ele atrapalha a leitura."""
        try:
            from .control.win import GameWindow
            w = GameWindow(self.cfg.window.title)
            if not w.find():
                return False
            gx, gy, gw, gh = w.client_rect()
        except Exception:  # noqa: BLE001
            return False
        x, y = self.winfo_rootx(), self.winfo_rooty()
        ww, wh = self.winfo_width(), self.winfo_height()
        return not (x + ww <= gx or gx + gw <= x or y + wh <= gy or gy + gh <= y)

    def game(self):
        """Janela do jogo, com o HUD fora da frente. None = não achou (já avisou)."""
        from .control.win import make_window
        self._read_form()
        w = make_window(self.cfg.window.title, self.cfg.window.input)
        if not w.background and self.covers_game():
            self.iconify()
            self.update()
        if not w.find():
            messagebox.showerror("hPRO", "Janela do jogo não encontrada. Abra o jogo.", parent=self)
            return None
        return w

    def background(self, fn) -> None:
        def run():
            try:
                fn()
            except Exception as e:  # noqa: BLE001
                self.log(f"💥 não deu certo: {e}")
        threading.Thread(target=run, daemon=True).start()

    def test_ai(self) -> None:
        """Testa a visão de verdade: Ollama, modelo instalado e uma imagem com resposta conhecida."""
        self._read_form()
        from .ai.client import OllamaClient
        from .ai.selftest import run_selftest
        v = self.cfg.vision
        client = OllamaClient(v.url, v.model, v.timeout_s, v.keep_alive, v.num_ctx)

        def go():
            from .ai import start_ollama
            try:
                client.installed_models(timeout=3)
            except Exception:  # noqa: BLE001
                if start_ollama(self.log):
                    time.sleep(8)
            run_selftest(client, self.log)
        self.background(go)

    def open_log(self) -> None:
        try:
            os.startfile(str(LOG_PATH.resolve()))  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            self.log(f"o registro completo está em {LOG_PATH.resolve()}")

    def open_album(self) -> None:
        """A página com as imagens dos encontros, para conferir se algum raro passou."""
        page = Album(Path("frames") / "encontros").page()
        if page is None:
            self.log("ainda não há encontros guardados: eles aparecem depois das próximas batalhas")
            return
        try:
            os.startfile(str(page.resolve()))  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            self.log(f"a página dos encontros está em {page.resolve()}")

    # ------------------------------------------------------------ ciclo
    def _poll(self) -> None:
        while True:
            try:
                self.home.append(self.logq.get_nowait())
            except queue.Empty:
                break
        self._autosave()
        self.pages.show_trips(self.maps.trips(self.cfg.zone))
        on = self.maps.busy()
        if on != self._rec_shown:                   # gravando: só o que faz sentido agora
            self._rec_shown = on
            self.pages.recording(on)
        bot = self.bot
        if bot:
            if bot.stop_spent:                      # a hora de parar vale uma vez só
                bot.stop_spent = False
                self.fields["safety.stop_at"].set("")
            self._sync_owned()
            self._show_alert(bot.alert if bot.running else "")
        self.home.refresh()
        for card in self.pages.robots:
            card.refresh()
        put(self.lbl_key, text=f"Parar a qualquer hora: {self.cfg.hotkey_stop}")
        self._update_pill()
        self.after(400, self._poll)
        self.update_button.refresh()                 # por último: pode fechar o HUD

    def _hear_her(self) -> None:
        """O que veio do celular não espera a volta do HUD: ela está do outro lado olhando para o botão."""
        for r in self.remotes:
            r.tick()
        self.after(50, self._hear_her)

    def _update_pill(self) -> None:
        bot = self.bot
        if not bot or not bot.running:
            text, fg, bg = "parado", C["text2"], C["card"]
        elif bot.alert:
            text, fg, bg = "precisa de você", C["danger"], "#3A1A22"
        elif bot.paused:
            text, fg, bg = "pausado", C["warn"], "#3A2E12"
        else:
            text, fg, bg = bot.stats.state or "rodando", C["ok"], "#0F3A33"
        put(self.pill, text=f"●  {text}", fg=fg, bg=bg)
        running = bool(bot and bot.running)
        paused = bool(running and bot.paused)
        put(self.btn_start, text="▶  Retomar" if paused else "▶  Iniciar",
             state="normal" if (not running or paused) else "disabled")
        put(self.btn_pause, state="normal" if running and not paused else "disabled")
        put(self.btn_stop, state="normal" if running else "disabled")

    def _show_alert(self, text: str) -> None:
        if text == self._alert_shown:
            return
        self._alert_shown = text
        if text:
            mins = self.cfg.safety.attention_resume_min
            back = f" (ou o bot volta sozinho em {mins:g} min)" if self.bot and self.bot.resume_at else ""
            do = "" if getattr(self.bot, "_resting", False) else f"\nResolva no jogo e clique em Retomar{back}."
            self.alert_lbl.configure(text=f"🚨 {text}{do}")
            self.alert.pack(fill="x", before=self.body)
            self._come_up()
            self.bell()
        else:
            self.alert.pack_forget()

    def _come_up(self) -> None:
        """Mostra o HUD sem tirar o teclado dela da janela em que está (`deiconify` toma o foco no Windows).

        Com um jogo ou vídeo em tela cheia naquele monitor, nem aparece por cima: pisca na barra de tarefas."""
        from .control import winapi
        me = int(self.wm_frame(), 16)
        if winapi.fullscreen_over(me):
            winapi.flash_taskbar(me)
        elif not winapi.show_quietly(me):
            self.deiconify()
            self.lift()

    # ------------------------------------------------------------ atualizar
    def can_reopen(self) -> bool:
        """Dá para fechar agora sem perder nada: nem batalha, nem trajeto, nem gravação ou pintura aberta."""
        if self.maps.busy() or any(isinstance(w, tk.Toplevel) for w in self.winfo_children()):
            return False
        return not self.bot or not self.bot.running or self.bot.paused or self.bot.between()

    def reopen(self) -> None:
        """Fecha para abrir na versão nova; se estava caçando, volta a caçar sozinho."""
        self.reopen_hunting = bool(self.bot and self.bot.running and not self.bot.paused)
        self._on_close()

    def _on_close(self) -> None:
        for part in (*self.pages.robots, *self.remotes):
            part.close()
        try:
            self._read_form()
            big = self.state() == "zoomed"
            if big:                                  # guarda o tamanho normal, para quando ela desfizer
                self.state("normal")
                self.update_idletasks()
            self.cfg.hud_geometry = MAXIMIZED * big + self.geometry()
            self.cfg.save(CFG_PATH)
        except Exception:  # noqa: BLE001
            pass
        if self.bot and self.bot.running:
            self.bot.stop("HUD fechado")
            self.bot.join(3)
            self.bot.win.release_all()               # se ele não terminou a tempo, a tecla não fica presa no jogo
        self.maps.close()
        self._unload_model()
        self.destroy()

    def _unload_model(self) -> None:
        """Fechar o HUD libera a memória do modelo (o Ollama segura por keep_alive se ninguém pedir)."""
        v = self.cfg.vision
        if not v.enabled:
            return
        from .ai.client import OllamaClient, VisionError
        try:
            OllamaClient(v.url, v.model).unload(timeout=3)
        except VisionError:
            pass


def _rotate_log(limit: int = 3_000_000) -> None:
    """Registro grande demais vira hpro.log.1 (guarda o atual e o anterior)."""
    try:
        if LOG_PATH.exists() and LOG_PATH.stat().st_size > limit:
            LOG_PATH.replace(LOG_PATH.with_name(LOG_PATH.name + ".1"))
    except OSError:
        pass


def main(hunt: bool = False) -> None:
    if not shortcut.only_one():
        return
    try:
        app = App()
    except Exception as e:
        # sem console (pythonw), o programa só "não abriria": registra e mostra o motivo
        import traceback
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%H:%M:%S')}] 💥 o HUD não abriu\n{traceback.format_exc()}\n")
        messagebox.showerror("hPRO", f"O hPRO não conseguiu abrir: {e}\n\nOs detalhes estão em {LOG_PATH.resolve()}")
        raise
    if hunt:
        app.after(1500, app.start)
    for r in app.remotes:
        r.start()
    app.background(lambda: shortcut.keep(app.trace))
    app.mainloop()
    shortcut.leave()
    if app.reopen_hunting is not None:
        update.reopen(str(CFG_PATH), app.reopen_hunting)
