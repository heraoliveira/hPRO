"""Zona de caça no HUD: fotografar, marcar andando, abrir o editor e conferir se está pronta."""
from __future__ import annotations

import time
from pathlib import Path
from tkinter import messagebox, simpledialog

from ..config import MODES, READY

FRAMES = Path("frames")


class MapTools:
    """Ações do cartão “Zona de caça”. `app` é o HUD (gui.App)."""

    def __init__(self, app):
        self.app = app
        self.rec = None                  # MapRecorder em andamento

    def _say(self, text: str) -> None:
        messagebox.showinfo("hPRO", text, parent=self.app)

    def busy(self) -> bool:
        """Há uma gravação de verdade em andamento? (uma que parou com erro não conta)"""
        if self.rec is not None and not self.rec.active:
            if self.rec.begun:
                return True              # interrompida no meio: ainda dá para concluir com o que gravou
            self.rec = None
        return self.rec is not None

    def close(self) -> None:
        """HUD fechando no meio de uma gravação: guarda o que já tinha."""
        rec, self.rec = self.rec, None
        if rec is not None and rec.stop() and getattr(rec, "trip", None):
            self._finish_trip(rec, ask=False)
        elif rec is not None and rec.begun:
            rec.finish()
            self._store(rec.map)

    def _store(self, area) -> bool:
        try:
            area.save()
            return True
        except OSError as e:
            self.app.log(f"⚠ não consegui gravar a zona: {e}")
            return False

    def ready(self) -> bool:
        """Dá para caçar na zona escolhida? Senão, diz o que falta antes de começar."""
        why = self.why_not()
        if why:
            messagebox.showerror("hPRO", why, parent=self.app)
        return not why

    def why_not(self) -> str:
        """O que falta para a zona escolhida servir ('' = nada)."""
        from ..control.photomap import PhotoMap
        from ..control.zone import zone_for
        if self.app.cfg.hunt_mode not in READY:
            return f"A caça {MODES[self.app.cfg.hunt_mode]} ainda não está pronta: escolha outro tipo na página Caça."
        if not self.app.cfg.zone:
            return "Escolha a zona de caça na página Caça, ou fotografe um lugar novo."
        try:
            zone_for(PhotoMap.load(self.app.cfg.zone))
        except ValueError as e:
            return str(e)
        return ""

    def _walker(self, w):
        from ..calibration import Calibration
        from ..control.walker import Walker
        from ..vision.battle import AnchorFinder
        calib = Calibration.load()
        return Walker(w, calib, self.app.trace, quick_battle=AnchorFinder(scale=calib.battle_scale or None).quick)

    def _start(self, area, paint: bool, new: bool) -> None:
        from ..control.recorder import MapRecorder
        w = self.app.game()
        if w:
            self.rec = MapRecorder(self._walker(w), area, log=self.app.log, paint=paint, new=new)
            self.rec.start()

    def _free(self) -> bool:
        if self.app.bot and self.app.bot.running:
            self._say("Pare o bot antes.")
        elif self.busy():
            self._say("Já há uma gravação em andamento: clique em “Concluir”.")
        else:
            return True
        return False

    def new_photo(self) -> None:
        if not self._free():
            return
        from ..control.photomap import PhotoMap, list_areas, slug
        name = simpledialog.askstring("Fotografar lugar novo", "Nome desta zona (ex.: Route 2 - grama de cima):",
                                      parent=self.app)
        if not name or not name.strip():
            return
        mode = self.app.cfg.hunt_mode
        if mode != "walk":                            # a mesma rota pode ter uma zona de cada tipo
            name = f"{name.strip()} ({MODES[mode]})"
        if slug(name) in list_areas() and not messagebox.askyesno(
                "hPRO", f"Já existe uma zona “{name.strip()}”. Fotografar de novo apaga a foto e a pintura dela. "
                        "Continuar?", parent=self.app):
            return
        self._start(PhotoMap(name.strip(), mode=mode), paint=False, new=True)

    def _chosen(self):
        from ..control.photomap import PhotoMap
        name = self.app.fields["zone"].get()
        if not name:
            self._say("Escolha a zona na lista ou fotografe um lugar novo.")
            return None
        try:
            return PhotoMap.load(name)
        except ValueError as e:
            messagebox.showerror("hPRO", str(e), parent=self.app)
            return None

    def mark(self) -> None:
        if self._free() and (area := self._chosen()) is not None:
            self._start(area, paint=True, new=False)

    def record_trip(self, kind: str) -> None:
        """Grava o caminho da zona escolhida até o balcão e de volta."""
        from ..control.trip import KINDS, folder
        from ..control.trip_recorder import TripRecorder
        if not self._free() or (zone := self._chosen()) is None:
            return
        if (folder(zone, kind) / "trajeto.json").exists() and not messagebox.askyesno(
                "hPRO", f"“{zone.name}” já tem um trajeto até o {KINDS[kind]}. O novo fica no lugar dele. Continuar?",
                parent=self.app):
            return
        w = self.app.game()
        if w:
            self.rec = TripRecorder(self._walker(w), zone, kind, log=self.app.log)
            self.rec.start()

    def edit_trip(self, kind: str) -> None:
        """Abre o caminho gravado sobre a foto de cada lugar, para conferir e corrigir."""
        from ..control.trip import KINDS, load
        from .trip_editor import TripEditor
        if not self._free() or (zone := self._chosen()) is None:
            return
        try:
            trip = load(zone, kind)
        except ValueError as e:
            messagebox.showerror("hPRO", str(e), parent=self.app)
            return
        if trip is None:
            self._say(f"“{zone.name}” ainda não tem trajeto até o {KINDS[kind]}: grave um primeiro.")
            return
        TripEditor(self.app, zone, trip, where=self._where_on, log=self.app.log,
                   record=lambda i: self.record_more(zone, kind, i), photos=self._photos)

    def _photos(self) -> dict[str, str]:
        """Os mapas já fotografados que podem virar um trecho: {identificador: nome}."""
        from ..control.photomap import list_areas
        return list_areas()

    def record_more(self, zone, kind: str, i: int) -> bool:
        """Grava um pedaço a partir do trecho `i` (RN-166). False = não começou."""
        from ..control.trip import load
        from ..control.trip_recorder import TripRecorder
        if not self._free():
            return False
        try:
            trip = load(zone, kind)
        except ValueError as e:
            messagebox.showerror("hPRO", str(e), parent=self.app)
            return False
        w = self.app.game()
        if not w or trip is None:
            return False
        self.rec = TripRecorder(self._walker(w), zone, kind, log=self.app.log, into=(trip, i))
        self.rec.start()
        return True

    def trips(self, name: str) -> str:
        """Que trajetos a zona tem, para mostrar na página."""
        from ..control.photomap import slug
        from ..control.trip import recorded, unproven
        have = recorded(slug(name))
        new = [t for t in have if t in unproven(slug(name))]
        tail = f" A volta do {' e do '.join(new)} é a ida ao contrário e será conferida no primeiro uso." if new else ""
        return f"Gravados nesta zona: {' e '.join(have)}.{tail}" if have else "Nenhum trajeto gravado nesta zona ainda."

    def _keep_look(self, rec) -> None:
        """A última tela da gravação que não serviu: mostra onde ela estava quando não foi reconhecida."""
        if rec.last_look is None:
            return
        import cv2
        try:
            FRAMES.mkdir(exist_ok=True)
            p = FRAMES / f"{time.strftime('%Y%m%d-%H%M%S')}_trajeto.png"
            p.write_bytes(cv2.imencode(".png", rec.last_look)[1].tobytes())
            self.app.trace(f"🖼 tela salva em {p}")
        except OSError as e:
            self.app.trace(f"⚠ não consegui guardar a tela: {e!r}")

    def _same_way_back(self, trip, ask: bool) -> bool:
        """Só a ida foi gravada. Fechando o hPRO (`ask` falso), guarda assim mesmo, para não perder a gravação."""
        return not ask or messagebox.askyesno(
            "hPRO", f"Você gravou só a ida até o {trip.title}. A volta é pelo mesmo caminho?\n\n"
                    "Sim: guardo a volta como a ida ao contrário e já levo a personagem de volta agora, para conferir "
                    "que funciona. Deixe-a onde está.\n\nNão: a gravação não é guardada, porque falta a volta.",
            parent=self.app)

    def _finish_trip(self, rec, ask: bool = True) -> None:
        steps = rec.finish()
        trip = rec.trip
        if rec.into:                                 # só um pedaço: encaixa no trajeto que já existe
            trip, i = rec.into
            try:
                self.app.log(f"👣 trecho encaixado: {trip.splice(i, rec.trip)}")
            except ValueError as e:
                self.app.log(f"⚠ nada mudou no trajeto: {e}")
                self._keep_look(rec)
                self._say(f"Nada mudou no trajeto: {e}.")
                return
        back = not rec.into and trip.one_way and self._same_way_back(trip, ask)
        if back:
            trip.mirror()
        why = trip.problem()
        if why:
            self.app.log(f"⚠ o trajeto não foi guardado: {why}")
            self._keep_look(rec)
            return
        try:
            trip.save(rec.zone)
        except OSError as e:
            self.app.log(f"⚠ não consegui gravar o trajeto: {e}")
            return
        if n := sum(trip.jumps(k.path) for k in trip.legs):
            self.app.log(f"⚠ a linha do trajeto pula {n} vez(es): confira em “Ver o caminho” e pinte o que faltar")
        self.app.log(f"✅ trajeto até o {rec.trip.title} guardado em “{rec.zone.name}”: {steps} passos, "
                     f"{len(trip.places)} lugares" + (": confira em “Ver o caminho”" if rec.into else ""))
        if back and ask:
            self.use(rec.zone.slug)                  # ela pode ter escolhido outra zona durante a gravação
            self.app.check_way_back(trip.kind)

    def finish(self) -> None:
        rec, self.rec = self.rec, None
        if rec is None:
            return
        if not rec.stop():
            self.app.log("📷 nada foi gravado" + (f": {rec.error}" if rec.error else ""))
            return
        if getattr(rec, "trip", None):
            self._finish_trip(rec)
            return
        n = rec.finish()
        if not self._store(rec.map):
            return
        todo = "marque os pontos de pesca" if rec.map.mode == "fish" else "pinte de verde onde ela vai caçar"
        self.app.log(f"🚶 {n} tiles marcados de verde em “{rec.map.name}”" if rec.paint
                     else f"📷 “{rec.map.name}” guardado: agora {todo}")
        self.use(rec.map.slug)
        self.edit(rec.map)

    def use(self, key: str) -> None:
        f = self.app.fields["zone"]
        f.refresh()
        f.set(key)
        self.app.save()
        self.app.home.mini.show(key)

    def edit(self, area=None) -> None:
        if self.app.bot and self.app.bot.running:
            self._say("Pare o bot antes de mudar a zona.")
            return
        area = area or self._chosen()
        if area is None:
            return
        from .area_editor import AreaEditor, FishEditor
        editor = FishEditor if area.mode == "fish" else AreaEditor
        editor(self.app, area, where=lambda: self._where_on(area), on_use=self.use, log=self.app.log,
               on_save=lambda: self.app.home.mini.show(self.app.cfg.zone))

    def _where_on(self, area):
        """Tile em que a personagem está agora nesta zona (None = a tela não encaixou na foto)."""
        w = self.app.game()
        if not w:
            return None
        try:
            w.focus()
            time.sleep(0.5)                           # espera o jogo aparecer na frente
            walker = self._walker(w)
            walker.photo = area
            at = walker.observe(w.capture()) if area.same_size(w.capture()) else None
        finally:
            self.app.deiconify()
        return None if at is None else (round(at[0]), round(at[1]))
