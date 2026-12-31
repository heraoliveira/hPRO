"""Laço principal: andar na zona -> batalha -> decidir -> clicar -> repetir.

Duas saídas de texto: `log` (o que interessa a quem joga; aparece no HUD) e `trace` (passos, leituras e
tempos; só no hpro.log).
"""
from __future__ import annotations

import random
import threading
import time
from pathlib import Path

import cv2

from . import cleanup
from .ai import VisionService
from .calibration import Calibration
from .config import MODES, READY, Config
from .control.frozen import FrozenWatch
from .control.photomap import WALK, PhotoMap
from .control.reopen import MISSING, Reopener, in_world
from .control.walker import Walker
from .control.win import CaptureLost, Elsewhere, make_window
from .control.winapi import idle_seconds, keep_awake, key_pressed
from .play.answers import Answers
from .play.battle import Battle
from .play.contacts import Contacts
from .play.cure import Cure
from .play.dialogs import Dialogs
from .play.fishing import CAST, Fishing
from .play.greet import Greet
from .play.ledger import Finds, Ledger
from .play.ledger import lines as summary
from .play.part import Stats
from .play.rares import Rares
from .play.recovery import Recovery
from .play.rest import Rest
from .play.shop import Shop
from .play.stock import Stock
from .play.team import Team
from .play.trips import Trips
from .vision.dialogs import maybe_dialog
from .vision.hud import party_hp

KEEP_FRAMES = 60                  # telas de diagnóstico guardadas por tipo (as de shiny ficam todas)
# estados em que há uma janela do jogo aberta por ele: não é hora de fechar o programa
IN_THE_MIDDLE = ("curando a equipe", "conhecendo a equipe", "respondendo ao jogo", "reabrindo o jogo", "jogo fechado",
                 "esperando para reabrir")
BLIND_S = 5                       # sem a imagem do jogo por isso tudo: avisa
AGAIN_MIN = (1, 2, 5, 15, 30)     # não conseguiu reabrir o jogo: espera isso, cada vez mais, e tenta de novo
STEADY_S = 300                    # reaberto há mais que isso, a próxima queda é outra história
AT_IT_S = 60                      # mexeu no PC há menos que isso, com o jogo na frente: é ela entrando
TELL_AFTER = 3                    # tentativas seguidas sem voltar ao mapa: avisa (e continua tentando)


def _jpg(picture) -> bytes:
    return cv2.imencode(".jpg", picture, [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tobytes()


def next_time(clock: str, now: float | None = None) -> float:
    """A próxima vez que o relógio marcar “22:30”. 0 = não é uma hora."""
    try:
        at = time.strptime(clock, "%H:%M")
    except ValueError:
        return 0.0
    now = now or time.time()
    day = time.localtime(now)
    for more in (0, 1):
        t = time.mktime((day.tm_year, day.tm_mon, day.tm_mday + more, at.tm_hour, at.tm_min, 0, 0, 0, -1))
        if t > now:
            break
    return t


class Bot:
    def __init__(self, cfg: Config, log=print, frames_dir: str | Path = "frames", persist=None, trace=None,
                 vision: VisionService | None = None, tell=None, pin=None):
        self.cfg = cfg
        self.log = log
        self.trace = trace or log
        self._tell = tell                # manda um aviso ao celular dela (None = não há)
        self._pin = pin                  # deixa num canal do servidor dela (None = não há)
        self.persist = persist           # chamado quando catch.owned muda (o HUD salva o config.yaml)
        self.frames_dir = Path(frames_dir)
        self.stats = Stats()
        self.win = self._make_window()
        self.calib = Calibration.load()
        self.vision = vision or VisionService(cfg.vision, log, trace=self.trace)
        self.team = Team(self)
        self.cure = Cure(self)
        self.battle = Battle(self)
        self.shop = Shop(self)
        self.stock = Stock(self)
        self.trips = Trips(self)
        self.dialogs = Dialogs(self)
        self.rares = Rares(self)
        self.recovery = Recovery(self)
        self.contacts = Contacts(self)
        self.greet = Greet(self)
        self.answers = Answers(self)
        self.breaks = Rest(self)
        self.fishing = Fishing(self)
        self.ledger = Ledger(self.frames_dir / "sessoes.csv")
        self.finds = Finds(self.frames_dir / "achados.csv")
        self.walker = Walker(self.win, self.calib, self.trace, quick_battle=self._interrupted,
                             should_stop=self.should_stop)
        self.alert = ""                  # motivo da última pausa que precisa da usuária (o HUD mostra)
        self.resume_at = 0.0             # retomada automática depois de um alerta (0 = só quando ela mandar)
        self._next_beep = 0.0
        self._take_front = True          # mandou começar/retomar: aí sim traz o jogo para a frente
        self._away_since = 0.0           # desde quando ela está em outra janela
        self._away_said = False
        self._refused = 0                # vezes seguidas em que o jogo não veio para a frente (cliques reais)
        self._blind_since = 0.0          # desde quando o Windows não entrega a imagem do jogo
        self._blind_said = False
        self._reopen_at = 0.0            # quando fechar e abrir o jogo (0 = ainda não sorteado)
        self._reopen_asked = False       # ela pediu para reabrir agora
        self._open_game = False          # começar abrindo o jogo, se ele estiver fechado
        self._stop_want, self._stop_ts = "", 0.0         # a hora de parar que ela marcou, e quando isso é
        self.stop_spent = False          # a hora chegou: o HUD desmarca (vale uma vez só)
        self._out = False                # o jogo fechou, ou ainda não voltou ao mapa depois de reaberto (RN-153)
        self._fails = 0                  # tentativas seguidas de voltar ao mapa que não deram certo
        self._again_at = self._back_at = 0.0     # quando tentar de novo; quando voltou da última vez
        self._left = 0                   # a janela em que a última tentativa não deu certo (0 = nenhuma)
        self.frozen = FrozenWatch(self)
        self._errors: list[float] = []   # erros inesperados recentes
        self._in_use = self._fixed()     # as opções que só valem depois de trocar de peça (RN-150)
        self._resting = False            # parado até a equipe ser curada
        self._was_low, self._rest_look = False, 0.0
        self._rest_at: tuple[int, int] | None = None
        self._alert_at = 0.0             # hora da pausa que volta sozinha (0 = não é uma dessas)
        self._stop = threading.Event()
        self._pause = threading.Event()
        self._thread: threading.Thread | None = None

    def _make_window(self, mode: str = ""):
        win = make_window(self.cfg.window.title, mode or self.cfg.window.input)
        win.shy = True                   # nunca rouba a tela de quem está usando o PC (RN-125)
        win.halted = lambda: self._stop.is_set()             # depois de Parar, nenhum comando a mais (RN-136)
        return win

    # ------------------------------------------------------------ opções mudadas durante a caça
    def _fixed(self) -> dict[str, tuple]:
        """Quase toda opção é lida na hora do uso. Estas, não: escolhem a janela, a IA e o mapa que já estão abertos."""
        c = self.cfg
        return {"window": (c.window.title, c.window.input), "vision": (c.vision.enabled, c.vision.model),
                "zone": (c.zone,)}

    def _apply_changes(self) -> None:
        """Ela mudou uma dessas com a caça andando: troca a peça, entre uma batalha e outra (RN-150)."""
        now = self._fixed()
        if now == self._in_use or not self.between():
            return
        old, self._in_use = self._in_use, now
        self.walker.reset()
        if now["window"] != old["window"]:
            win = self._make_window()
            if win.find():
                self.win.release_all()
                self.win = self.walker.win = win
                self._take_front = not win.background
                keep_awake(True, screen=not win.background)
                self.log("⚙ passei a usar " + ("cliques injetados" if win.background else "o mouse e o teclado reais"))
            else:
                self.log("⚠ não achei a janela do jogo com a nova opção: sigo com a de antes")
        if now["vision"] != old["vision"]:
            self.vision.stop()
            self.vision = VisionService(self.cfg.vision, self.log, trace=self.trace)
            self.vision.start_async()
            if not self.cfg.vision.enabled:
                self.log("⚙ IA local desligada")
        if now["zone"] != old["zone"]:
            self.walker.flush()
            if self._load_zone():
                self.recovery.restart()
            else:
                self.log("sigo na zona de antes")

    # ------------------------------------------------------------ controle
    def start(self, open_game: bool = False) -> None:
        """`open_game`: com o jogo fechado, abre e entra, em vez de só avisar (ela está longe do PC, RN-158)."""
        if self._thread and self._thread.is_alive():
            self._pause.clear()
            return
        self._stop.clear()
        self._pause.clear()
        self._resting = False
        self._take_front = True
        self._reopen_at, self._reopen_asked, self._open_game = 0.0, False, open_game
        self._out, self._fails, self._again_at, self._back_at = False, 0, 0.0, 0.0
        self._stop_want, self._stop_ts = "", 0.0
        self._blind_since, self._blind_said = 0.0, False
        self._in_use = self._fixed()
        self.stats = Stats()
        self.team.forget()                         # parado, ela pode ter curado, trocado ou ensinado golpes
        self._thread = threading.Thread(target=self._run, daemon=True, name="hpro-bot")
        self._thread.start()

    def stop(self, reason: str = "") -> None:
        """Toda parada fica registrada com o motivo (antes o botão Parar parava sem deixar rastro)."""
        if not self._stop.is_set():
            self.log(f"⏹ parando: {reason or 'pedido externo'}")
        self._stop.set()

    def pause(self, reason: str = "") -> None:
        self._pause.set()
        self.stats.state = "pausado"
        self.log(f"⏸ pausado{': ' + reason if reason else ''}")
        self.beep()

    def attention_pause(self, reason: str, img=None, text: str = "", resume: bool = True) -> None:
        """Pausa, alerta e, com `resume`, volta sozinho depois do tempo configurado."""
        mins = self.cfg.safety.attention_resume_min if resume else 0
        self.alert = reason + (f": {text}" if text else "")
        self.save_debug(img if img is not None else self._last_look(), "atencao")
        self.pause(f"🚨 {self.alert}")
        self._alert_at = time.time() if resume else 0.0
        if mins > 0:
            self.resume_at = self._alert_at + mins * 60
            self.log(f"volto sozinho em {mins:.0f} min se você não retomar antes")
        back = f" Volto sozinho em {mins:.0f} min." if mins > 0 else " Fico parado até você voltar."
        self.tell("needs", f"⏸ Preciso de você: {self.alert}.{back}")
        self.alarm()
        self._next_beep = time.time() + 60

    def rest(self, why: str) -> None:
        """A equipe não tem como lutar: para de verdade, avisa uma vez e só volta quando ela estiver curada, de volta
        à zona (RN-152). Tentar de novo a cada minuto não muda nada."""
        img = self._last_look()
        hps = [] if img is None else [h for h in party_hp(img) if h is not None]
        low = bool(hps) and min(hps) < 0.9
        self.attention_pause(f"{why}. Cure a equipe e leve-a de volta à zona: " + (
            "eu volto sozinho" if low else "depois clique em Retomar"), resume=False)
        self._resting, self._rest_look, self._next_beep = True, 0.0, float("inf")
        self._was_low, self._rest_at = low, None

    def _rested(self) -> bool:
        """Curada, na parte verde e parada? Olha a cada 4 segundos, só com a imagem."""
        now = time.time()
        if now < self._rest_look:
            return False
        self._rest_look = now + 4
        try:
            img = self.grab()
        except CaptureLost:
            return False
        hps = [h for h in party_hp(img) if h is not None] if img is not None else []
        if not hps:
            return False
        if min(hps) < 0.9:
            self._was_low = True
        if not self._was_low or min(hps) <= 0.97 or self._interrupted(img):
            self._rest_at = None
            return False
        w = self.walker
        w.reset()
        at = w.observe(img) if w.photo is not None and w.photo.same_size(img) else None
        cell = None if at is None else (round(at[0]), round(at[1]))
        still, self._rest_at = cell is not None and cell == self._rest_at, cell
        return still and w.photo.cells.get(cell) == WALK

    def tell(self, kind: str, text: str, picture=None) -> None:
        """Aviso no celular, se ela ligou esse tipo (`rare` ou `needs`), com a foto da batalha, se houver."""
        n = self.cfg.notify
        self.pin({"rare": "raros", "needs": "avisos"}[kind], text, picture if n.photo else None,
                 quiet=not (n.enabled and getattr(n, kind)))
        if self._tell is None or not n.enabled or not getattr(n, kind):
            return
        if picture is None or not n.photo or not picture.size:
            self._tell(text)
        else:
            self._tell(text, _jpg(picture))

    def pin(self, where: str, text: str, picture=None, quiet: bool = False) -> None:
        """No canal do servidor dela, se ela criou os canais: `raros`, `capturas`, `avisos` ou `sessoes`.

        `quiet`: fica no canal sem tocar o celular."""
        if self._pin is not None:
            self._pin(where, text, None if picture is None or not picture.size else _jpg(picture), quiet)

    def resume(self) -> None:
        self.walker.reset()
        self._take_front = True
        self._pause.clear()
        self._resting = False
        self.resume_at = self._alert_at = self._again_at = 0.0
        self.alert = ""
        self._fails = 0                            # se ela abriu o jogo na pausa, continua dele
        self.recovery.restart()
        self.battle.progress_at = time.time()

    def hold(self) -> None:
        """Pausa que não volta sozinha: só quando ela mandar."""
        if not self.paused:
            self.pause("pelo celular")
        self.resume_at = self._alert_at = 0.0
        self._resting = False

    def ask_reopen(self) -> None:
        self._reopen_asked = True

    @property
    def reopens_in(self) -> float:
        """Minutos até a próxima reabertura programada; 0 = não há."""
        return max(0.0, (self._reopen_at - time.time()) / 60) if self._reopen_at and self.cfg.reopen.enabled else 0.0

    def join(self, seconds: float) -> None:
        if self._thread:
            self._thread.join(timeout=seconds)

    def should_stop(self) -> bool:
        """Checado ~15x por segundo durante a caminhada: a tecla de parar vale na hora."""
        if not self._stop.is_set() and key_pressed(self.cfg.hotkey_stop):
            self.stop("tecla de atalho")
        return self._stop.is_set() or self._pause.is_set() or not self.win.usable()

    @property
    def stopping(self) -> bool:
        return self._stop.is_set()

    @property
    def out(self) -> bool:
        """O jogo está fechado, ou abrindo."""
        return self._out

    @property
    def paused(self) -> bool:
        return self._pause.is_set()

    def between(self) -> bool:
        """Entre uma coisa e outra: sem batalha, trajeto, nem janela do jogo aberta no meio de alguma tarefa."""
        return not (self.battle.active or self.trips.trip or self.dialogs.due or self.stats.state in IN_THE_MIDDLE) \
            and time.time() - self.battle.ended_at > 3

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    # ------------------------------------------------------------ laço
    def _run(self) -> None:
        try:
            self._out = self._open_game and not self.win.find()
            if not self._out and not self.win.find():
                self.log("❌ Janela do jogo não encontrada (título contém "
                         f"'{self.cfg.window.title}'). Abra o jogo e entre na conta.")
                return
            if not self._load_zone():
                return
            key_pressed(self.cfg.hotkey_stop)       # descarta um toque de antes de iniciar
            self.vision.start_async()
            self.frozen.start()
            keep_awake(True, screen=not self.win.background)
            while not self._stop.is_set():
                if key_pressed(self.cfg.hotkey_stop):
                    self.stop("tecla de atalho")
                    break
                if self._time_up() and (self._pause.is_set() or not self.battle.active and not self.trips.trip):
                    self.log(f"⏰ chegou a hora de parar que você marcou ({self._stop_want})")
                    self.stop_spent = True
                    self._over("parei: chegou a hora que você marcou")
                    break
                if self._pause.is_set():
                    self.stats.state = "pausado"
                    t0 = time.time()
                    self._while_paused()
                    time.sleep(0.25)
                    self.stats.waited += time.time() - t0
                    continue
                if self._limits_reached():
                    self._over("terminei: cheguei ao limite que você marcou")
                    break
                try:
                    t0 = time.time()
                    if self._game_out():
                        time.sleep(0.25)
                        self.stats.waited += time.time() - t0
                        continue
                    self._apply_changes()
                    if cleanup.due():
                        cleanup.tidy(self.frames_dir, self.trace)
                    if self._she_is_busy():
                        time.sleep(0.25)
                        continue
                    self._tick()
                    self._sees_again()
                except CaptureLost:
                    self._blind()
                except Elsewhere as e:           # mudou de janela no meio de uma jogada: refaz quando voltar
                    if e.args:
                        self.trace(f"⚠ {e}")
                    self.walker.reset()
                except Exception as e:  # noqa: BLE001 - um tropeço (OCR, captura) não encerra a sessão
                    if not self._survive(e):
                        self._over("parei por causa de erros seguidos")
                        break
        except BaseException as e:  # noqa: BLE001 - erro ao começar, ou interrupção: fica no registro
            self.log(f"💥 interrompido: {e!r}")
            raise
        finally:
            self.stats.ended = time.time()
            self.frozen.stop()
            keep_awake(False)
            self.walker.release()
            self.win.release_all()
            self.walker.flush()
            self.rares.close()
            self.vision.stop()
            self.stats.state = "parado"
            self.log(f"⏹ parado — {self.stats.encounters} encontros, {self.stats.caught} capturas")
            self._account()

    def _over(self, why: str) -> None:
        self.tell("needs", f"⏹ {why[:1].upper() + why[1:]}. {self.stats.encounters} encontros, "
                           f"{self.stats.caught} capturas.\n" + "\n".join(filter(None, summary(self.stats))))

    def _account(self) -> None:
        """Fecha as contas da sessão: quanto rendeu, e a média da zona para comparar."""
        if self.stats.encounters:
            for line in filter(None, summary(self.stats)):
                self.log(f"📊 {line}")
            self.pin("sessoes", "\n".join((f"📊 {self.cfg.zone.replace('_', ' ').title()}, "
                                           f"{self.stats.minutes():.0f} min, {self.stats.caught} capturas",
                                           *filter(None, summary(self.stats)))))
        try:
            self.ledger.add(self.cfg.zone, self.stats)
        except OSError as e:                         # aberto no Excel, disco cheio
            self.trace(f"⚠ não consegui anotar a sessão: {e!r}")

    def _she_is_busy(self) -> bool:
        """Cliques reais: o teclado e o mouse são um só; enquanto ela usa outra janela, o bot espera.

        Volta quando o jogo volta para a frente ou quando ninguém mexe em nada por `window.share_wait_s`."""
        if self._take_front:
            self._take_front = False
            if not self.win.find():                  # acabou de fechar: _game_out cuida
                return True
            self.win.focus(force=True)
        if self.win.usable():
            if self._away_since:
                away, self._away_since = time.time() - self._away_since, 0.0
                if self._away_said:
                    self.log("▶ de volta à caça")
                self._away_said, self._refused = False, 0
                self.walker.reset()
                # o tempo parado não conta como batalha travada nem como estar perdida
                self.battle.progress_at = time.time()
                self.battle.seen_at += away
                self.battle.forget_timers()
                self.recovery.restart()
            return False
        now = time.time()
        if not self._away_since:
            self._away_since = now
            self.walker.release()
            self.win.lower()                         # ela voltou ao PC: o jogo não fica por cima do que ela abriu
        if self.win.background:                      # minimizada, a janela não tem imagem para ler
            if now - self._away_since > 1.5 and not self._away_said:
                self._away_said = True
                self.log("⏸ o jogo está minimizado: deixe a janela aberta, pode ser atrás das outras")
            self.stats.state = "jogo minimizado"
            return True
        wait = self.cfg.window.share_wait_s
        if now - self._away_since > 1.5:             # trocas rápidas (Alt+Tab) não viram aviso
            self.stats.state = "esperando você"
            if not self._away_said:
                self._away_said = True
                self.log("⏸ você está em outra janela: espero " + (
                    f"{wait} s sem mexer no PC, ou você voltar ao jogo" if wait else "você voltar ao jogo"))
        hud = self.win.hud_in_front()                # só clicou no HUD: espera pouco
        if wait and idle_seconds() >= (min(10, wait) if hud else wait) and now - self._away_since > 1.5:
            self.win.focus(force=True)
            if not self.win.usable():
                self._refused += 1
                if self._refused >= 2:
                    self.inject("o jogo não vem para a frente")
        return True

    def inject(self, why: str) -> bool:
        """Os toques reais não estão chegando: troca para os injetados até o fim desta caça. False = não trocou.

        29/12: algo por cima do jogo barrava o teclado e o mouse, e a caça ficou 3 horas parada."""
        if self.win.background:
            return False
        win = self._make_window("background")
        win.hwnd = getattr(self.win, "hwnd", 0)          # a mesma janela, se houver duas cópias do jogo
        if not win.find():
            return False
        win.process = getattr(self.win, "process", None)
        self.win.release_all()
        self.win = self.walker.win = win
        self._refused, self._away_since, self._away_said = 0, 0.0, False
        self.log(f"⚙ {why}: sigo com cliques injetados até você parar a caça")
        return True

    def _blind(self) -> None:
        """O Windows não entregou a imagem: tela bloqueada, aviso de administrador. Espera (RN-132).

        Se foi o jogo que fechou, `_game_out` reabre na volta seguinte."""
        now = time.time()
        if not self._blind_since:
            self._blind_since = now
            self.walker.reset()
        away = now - self._blind_since
        self.battle.progress_at = now                    # esse tempo não conta como batalha travada
        self.stats.state = "sem a imagem do jogo"
        if away > BLIND_S and not self._blind_said:
            self._blind_said = True
            self.log("⏸ o Windows não está mostrando o jogo (tela bloqueada?): continuo assim que ele aparecer")
        time.sleep(0.5)

    def _sees_again(self) -> None:
        if self._blind_said:
            self.log("▶ o jogo apareceu de novo")
        self._blind_since, self._blind_said = 0.0, False

    def _survive(self, e: Exception) -> bool:
        """Erro inesperado: solta a tecla, registra e segue. False = está se repetindo, melhor parar."""
        import traceback
        now = time.time()
        self._errors = [t for t in self._errors if now - t < 60] + [now]
        self.trace(f"💥 erro: {e!r}")
        self.trace("   " + " | ".join(traceback.format_exc().strip().splitlines()[-6:]))
        self.walker.reset()
        if len(self._errors) >= 5:
            self.log(f"💥 parei: 5 erros em menos de um minuto ({e!r})")
            return False
        time.sleep(1.0)
        return True

    def _load_zone(self) -> bool:
        """Abre o mapa pintado; False = não dá para começar (o registro diz por quê)."""
        if self.cfg.hunt_mode not in READY:
            self.log(f"❌ a caça {MODES[self.cfg.hunt_mode]} ainda não está pronta: escolha outro tipo na página Caça")
            return False
        if not self.cfg.zone:
            self.log("❌ escolha a zona de caça na página Caça (ou fotografe um lugar novo)")
            return False
        try:
            photo = PhotoMap.load(self.cfg.zone)
            self.walker.set_map(photo)
        except ValueError as e:                  # arquivo ruim ou nada pintado (ZoneError)
            self.log(f"❌ {e}")
            return False
        self.trips.restart(photo)
        self.breaks.restart()
        self.fishing.restart()
        self.greet.restart()
        self.answers.restart()
        self.log(f"▶ caçando em “{photo.name}” — {self.cfg.hotkey_stop} para parar")
        return True

    def _while_paused(self) -> None:
        now = time.time()
        if self._resting:
            if self._rested():
                self.log("✅ equipe curada e de volta à zona: voltando a caçar")
                self.team.forget()
                self.resume()
            return
        if self._alert_at:                       # o tempo de espera também pode ser mudado durante a pausa
            mins = self.cfg.safety.attention_resume_min
            self.resume_at = self._alert_at + mins * 60 if mins > 0 else 0.0
        if self.resume_at and now >= self.resume_at:
            self.log(f"▶ voltando sozinho ({self.cfg.safety.attention_resume_min:.0f} min depois do alerta)")
            self.resume()
            return
        if self.alert and now >= self._next_beep:
            self._next_beep = now + 60
            left = f" — volto sozinho em {(self.resume_at - now) / 60:.0f} min" if self.resume_at else ""
            self.log(f"🚨 ainda pausado: {self.alert}{left}")
            self.alarm()

    def _time_up(self) -> bool:
        """Chegou a hora marcada? Conta a partir de quando ela marcou, ou de quando a caça começou."""
        want = self.cfg.safety.stop_at
        if want != self._stop_want:
            self._stop_want, self._stop_ts = want, next_time(want)
        return bool(self._stop_ts) and time.time() >= self._stop_ts

    def _limits_reached(self) -> bool:
        if self.battle.active:                   # termina a que está aberta (RN-063)
            return False
        s = self.cfg.safety
        if s.max_battles and self.stats.encounters >= s.max_battles:
            self.log("limite de batalhas atingido")
            return True
        if s.max_minutes and self.stats.minutes() >= s.max_minutes:
            self.log("limite de tempo atingido")
            return True
        return False

    def grab(self):
        if self.win.is_minimized():
            time.sleep(0.5)
            return None
        return self.win.capture()

    def _last_look(self):
        """Tela para guardar junto do aviso, se houver uma."""
        try:
            return self.grab()
        except CaptureLost:
            return None

    def _tick(self) -> None:
        self.rares.check()
        img = self.grab()
        if img is None:
            return
        if not self.breaks.until:                  # descansando, a imagem pode mesmo ficar parada
            self.frozen.picture(img)
        anchor = self.battle.reader.finder.find(img)
        if anchor is None:
            if self.battle.active and time.time() - self.battle.seen_at > (0.5 if self.battle.ctx.result else 1.5):
                self.battle.end()
            if not self.battle.active:
                if self.breaks.step():
                    time.sleep(0.25)
                    self.stats.waited += 0.25
                elif self._reopen_due():
                    t0, r = time.time(), self.cfg.reopen
                    if self._reopen_asked:
                        self.reopen_game("fechando e abrindo o jogo, como você pediu")
                    else:
                        self.reopen_game("fechando o jogo para ele não ficar lento",
                                         closed_s=60 * random.uniform(r.min_closed, r.max_closed))
                    self.stats.waited += time.time() - t0            # fechado, não conta no rendimento por hora
                else:
                    self._walk()
            else:
                time.sleep(0.2)
            return
        if not self.battle.active and time.time() - self.battle.ended_at < 3.0:
            time.sleep(0.3)  # janela da batalha anterior ainda fechando
            return
        self.battle.seen_at = time.time()
        if not self.battle.active:
            self.battle.start()
        self.battle.step(img, anchor)

    def _interrupted(self, img) -> bool:
        """Algo abriu por cima do mapa (batalha ou uma janela com No e Yes)? Visto 4x por segundo andando."""
        return self.battle.reader.finder.quick(img) or self.dialogs.asking(img)

    # ------------------------------------------------------------ caminhada
    def _walk(self) -> None:
        img = self.grab()
        if img is None:
            return
        # logo depois da batalha olha sempre; no resto do tempo, só se parece haver uma janela aberta
        if self.dialogs.due or self.dialogs.asking(img) or (
                time.time() - self.dialogs.clear_at > 25 and maybe_dialog(img)):
            if self.dialogs.check(img):
                return                             # pode vir outro logo atrás
            self.dialogs.due = False
        if self.trips.step(img) or self.cure.look(img) or self.team.look(img) or self.stock.look(img) \
                or self._team_down(img):
            return
        if not self.recovery.since:
            self.stats.state = "caçando"
            if self.contacts.keep_chat_open(img) or self.contacts.open_private() or self.greet.step(img) \
                    or self.answers.step(img):
                return
        r = self.fishing.step() if self.fishing.on else self.walker.step()
        if r.moved or r.battle or r.state == CAST:
            self.recovery.found()
        if r.trouble == "lost" and self.recovery.since and self.trips.rescue():
            self.recovery.found()
            return
        if r.trouble:
            self.recovery.handle(r.trouble)

    # ------------------------------------------------------------ reabrir o jogo
    def _reopen_due(self) -> bool:
        """Chegou a hora sorteada? Só no mapa, sem batalha acabando de fechar."""
        r, now = self.cfg.reopen, time.time()
        busy = self.trips.trip or self.dialogs.due or now - self.battle.ended_at <= 4
        if self._reopen_asked:
            return not busy
        if not r.enabled:
            self._reopen_at = 0.0
            return False
        if not self._reopen_at:
            self._reopen_at = now + 60 * random.uniform(r.min_minutes, r.max_minutes)
            self.trace(f"próxima reabertura do jogo em {(self._reopen_at - now) / 60:.0f} min")
        return now >= self._reopen_at and not busy

    def _game_out(self) -> bool:
        """O jogo fechou sozinho? Abre, entra e volta a caçar sem esperar por ela (RN-153). True = ainda não voltou."""
        if not self._out and self.win.exists():
            return False
        now = time.time()
        if not self._out:
            self._out = True
            self._drop_all()
            self.log("⚠ o jogo fechou")
            if now - self._back_at > STEADY_S:
                self._fails = 0
            else:                                    # caiu logo depois de voltar: não fica abrindo sem parar
                self._try_later("ele fecha logo depois de abrir")
        if self._fixed()["window"] != self._in_use["window"]:      # ela trocou o executável ou o modo na espera
            self._in_use["window"] = self._fixed()["window"]
            self.win = self.walker.win = self._make_window()
        if now < self._again_at or self._she_is_entering():
            if self._she_opened():
                self._back_in_game()
            else:
                self.stats.state = "esperando para reabrir"
            return True
        # a janela que sobrou de uma tentativa que não deu é fechada; qualquer outra foi ela que abriu: continua dela
        keep = not self._fails or self.win.find() and self.win.hwnd != self._left
        self.reopen_game("abrindo o jogo de novo", keep=keep)
        return True

    def _drop_all(self) -> None:
        """O que estava no meio se perdeu com o jogo."""
        self.walker.reset()
        self.win.release_all()
        self.battle.drop()
        self.dialogs.due = False
        self._blind_since, self._blind_said = 0.0, False

    def _she_is_entering(self) -> bool:
        """Já falhou uma vez, e ela está com o jogo na frente, mexendo nele: fechar ou clicar atrapalharia."""
        return bool(self._fails) and self.win.find() and not self.win.hung() and self.win.in_front() \
            and idle_seconds() < AT_IT_S

    def _she_opened(self) -> bool:
        """Esperando para tentar de novo: ela mesma entrou no jogo, ou ele só demorou a carregar?"""
        try:
            return self.win.find() and self.win.usable() and in_world(self.win.capture())
        except CaptureLost:
            return False

    def _try_later(self, why: str) -> None:
        mins = AGAIN_MIN[min(self._fails, len(AGAIN_MIN) - 1)]
        self._fails += 1
        self._again_at = time.time() + 60 * mins
        self.log(f"⚠ não consegui voltar ao jogo: {why}. Tento de novo em {mins} min")
        if self._fails == TELL_AFTER:
            self.alert = f"não consigo voltar ao jogo: {why}. Continuo tentando sozinho"
            self.tell("needs", f"⚠ {self.alert[:1].upper() + self.alert[1:]}.")
            self.alarm()

    def _back_in_game(self) -> None:
        self._out, self._again_at, self._back_at, self._left = False, 0.0, time.time(), 0
        self.alert = ""
        self.wait(3.0)                             # o mapa e as outras pessoas ainda aparecendo
        self.log("✅ jogo reaberto: voltando a caçar")
        self.recovery.restart()
        self.trips.resume()
        self.battle.forget_timers()
        self.battle.progress_at = time.time()

    def reopen_game(self, why_now: str, keep: bool = False, closed_s: float = 0.0) -> None:
        """Fecha o jogo, espera, abre, entra e volta a caçar (RN-128). Com `keep`, continua do que já estiver aberto."""
        if closed_s:
            back = time.strftime("%H:%M:%S", time.localtime(time.time() + closed_s))
            mins = f"{closed_s / 60:.1f}".replace(".", ",")
            why_now += f": fica fechado {mins} min e abro de novo às {back}"
        self.log(f"🔄 {why_now}")
        if not self._out and time.time() - self._back_at > STEADY_S:
            self._fails = 0
        self._out = True                           # até chegar ao mapa
        self.stats.state = "jogo fechado" if closed_s else "reabrindo o jogo"
        self.walker.reset()
        self._reopen_at, self._reopen_asked = 0.0, False

        def opening() -> None:
            self.stats.state = "reabrindo o jogo"

        def stopped() -> bool:
            if not self._stop.is_set() and key_pressed(self.cfg.hotkey_stop):
                self.stop("tecla de atalho")
            return self._stop.is_set() or self._pause.is_set()
        r = Reopener(self.win, self.cfg.window.exe_path, self.cfg.reopen.server, self.trace, stopped)
        why = r.run(keep, closed_s, opening)
        if why == "parado":
            self._fails = 0
            self.log("reabertura interrompida: ao retomar, continuo de onde o jogo estiver")
            return
        if why.startswith(MISSING):                # só ela sabe onde o jogo está
            self.attention_pause(f"{why}: escolha o executável em Ajustes → Jogo", resume=False)
            return
        if why:
            self._left = 0 if r.hers else self.win.hwnd        # a que ela abriu não é fechada na próxima tentativa
            self._try_later(why)
            if "login" in why:
                self.inject("os cliques não chegam à tela de entrada")
            return
        self._back_in_game()

    def wait(self, seconds: float) -> None:
        t_end = time.time() + seconds
        while time.time() < t_end and not self.should_stop():
            time.sleep(0.1)

    def _team_down(self, img) -> bool:
        """Sem Pokémon Center: 1º quase sem HP, mochila sem cura e ninguém para entrar no lugar (RN-015): pausa."""
        hp = party_hp(img)
        lead = hp[0] if hp and hp[0] is not None else 1.0
        if self.cfg.battle.switch_weak and any(
                v is not None and v >= 0.12 and i not in self.team.drained for i, v in enumerate(hp) if i):
            return False
        if lead < 0.12 and (not self.cfg.battle.use_hp_items or self.battle.ctx.no_hp_items):
            self.rest(f"o 1º da equipe está com {lead:.0%} de HP, não há poção e ninguém da equipe pode entrar")
            return True
        return False

    # ------------------------------------------------------------ util
    def save_debug(self, img, tag: str) -> None:
        if img is None:
            return
        self.frames_dir.mkdir(parents=True, exist_ok=True)
        p = self.frames_dir / f"{time.strftime('%Y%m%d-%H%M%S')}_{tag}.png"
        p.write_bytes(cv2.imencode(".png", img)[1].tobytes())      # cv2.imwrite não grava em pasta com acento
        self.trace(f"🖼 tela salva em {p}")
        if tag != "shiny":                       # o prazo e o limite de espaço são do cleanup (RN-119)
            for old in sorted(self.frames_dir.glob(f"????????-??????_{tag}.png"))[:-KEEP_FRAMES]:
                try:
                    old.unlink()
                except OSError:
                    pass

    def alarm(self) -> None:
        for _ in range(5):
            try:
                import winsound
                winsound.Beep(1400, 220)
                winsound.Beep(900, 220)
            except Exception:  # noqa: BLE001
                self.beep()
            time.sleep(0.1)

    @staticmethod
    def beep() -> None:
        try:
            import winsound
            winsound.MessageBeep()
        except Exception:
            pass
