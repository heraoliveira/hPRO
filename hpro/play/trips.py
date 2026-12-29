"""Ir ao Pokécenter e ao Pokémart pelo trajeto que ela gravou, e voltar à caça (RN-135)."""
from __future__ import annotations

import time

import numpy as np

from ..control import trip as tr
from ..control.photomap import PhotoMap
from ..control.zone import DIRS
from ..vision.dialogs import yes_key
from ..vision.hud import party_hp
from .part import Part

AGAIN_S = 600                     # foi e não resolveu: só tenta de novo depois disso
BROKE_S = 3600                    # ... ou disto, se faltou dinheiro
GIVE_UP_S = 90.0                  # andando por isso tudo sem pisar em nenhum tile novo: chama a jogadora
DOOR_TRIES = 6                    # quantas vezes tenta sair por uma porta


class Trips(Part):
    def __init__(self, bot):
        super().__init__(bot)
        self.trip: tr.Trip | None = None         # o que está sendo feito agora
        self._home: PhotoMap | None = None       # a foto da caça, para quando voltar
        self._known: dict[str, tr.Trip | None] = {}
        self._i = 0
        self._did = 0                            # quantas ações deste trecho já fez (não repete depois de uma pausa)
        self._faced = False                      # já está de frente para o balcão
        self._want = ""
        self.check_back = ""                     # acabou de gravar só a ida: volta agora do balcão, para conferir
        self._not_before: dict[str, float] = {}
        self._idle = 0.0                         # segundos andando sem chegar a um tile novo (batalha não conta)
        self._been: set[tuple[int, int]] = set()     # por onde já passou neste trecho
        self._door = 0                           # tentativas de sair pela porta deste trecho

    # ------------------------------------------------------------ quando
    def restart(self, home: PhotoMap) -> None:
        """Começou a caçar nesta zona: só valem os trajetos dela."""
        self.bot.shop.unsold.clear()
        self.bot.stock.restart()
        self.trip, self._home, self._want, self._known, self._not_before = None, home, "", {}, {}
        for kind in tr.KINDS:
            try:
                self._known[kind] = tr.load(home, kind)
            except ValueError as e:
                self.log(f"⚠ {e}")
                self._known[kind] = None
        if (trip := self._known.get(self.check_back)) is not None:
            self.trip = trip
            self._enter(next(i for i, k in enumerate(trip.legs) if k.counter) + 1)
            self.log(f"👣 voltando do {trip.title} pelo caminho da ida, para conferir")
        have = [t.title for t in self._known.values() if t]
        if have and self.cfg.trips.enabled:
            self.log(f"👣 trajetos desta zona: {' e '.join(have)}")

    @property
    def busy(self) -> bool:
        """Em viagem, ou já decidiu ir."""
        return bool(self.trip or self._want)

    def ready(self, kind: str) -> bool:
        return bool(self.cfg.trips.enabled and self._known.get(kind) and not self.trip
                    and time.time() >= self._not_before.get(kind, 0.0))

    def ask(self, kind: str, why: str) -> bool:
        """Precisa ir. True = vai assim que estiver no mapa; False = não há trajeto (ou acabou de tentar)."""
        if self._want or not self.ready(kind):
            return bool(self._want or self.trip)
        self._want = kind
        self.log(f"👣 {why}: vou ao {tr.KINDS[kind]} pelo trajeto gravado")
        return True

    def request(self, kind: str) -> str:
        """Ela mandou ir agora. '' = vai; senão, por que não."""
        if self.trip or self._want:
            return "já estou a caminho"
        if not self.cfg.trips.enabled or not self._known.get(kind):
            return f"não há trajeto do {tr.KINDS[kind]} gravado nesta zona, ou os trajetos estão desligados"
        self._not_before.pop(kind, None)
        self.ask(kind, "você pediu")
        return ""

    # ------------------------------------------------------------ andar
    def step(self, img: np.ndarray) -> bool:
        """No mapa. True = está em viagem (a caça espera)."""
        if not self.trip:
            if not self._want:
                self._needs(img)
            if not self._want:
                return False
            self.trip, self._want = self._known[self._want], ""
            self._enter(0)
        self.stats.state = f"indo ao {self.trip.title}" if not self._done_acts() else "voltando à zona de caça"
        leg = self.trip.legs[self._i]
        w = self.bot.walker
        if self.check_back == "pokemart" and self._idle == 0.0 and not self._been:
            self.bot.shop.close()                    # ela pode ter concluído com a loja aberta
        if not leg.path or (w.fix and w.cell == leg.path[-1]):
            self._arrived(leg)
            return True
        t0 = time.time()
        r = w.step()
        self._idle += time.time() - t0
        if w.fix and w.cell not in self._been:       # ir e voltar pelos mesmos tiles não é avançar
            self._been.add(w.cell)
            self._idle = 0.0
        if r.battle or w.fix and w.cell == leg.path[-1]:
            return True
        if r.trouble or self._idle > GIVE_UP_S:
            t0 = time.time()
            self._trouble(r.trouble)
            self._idle += time.time() - t0
        return True

    def _needs(self, img: np.ndarray) -> None:
        """Falta algo que se resolve com uma viagem?"""
        c, team = self.cfg, self.bot.team
        if team.tired(party_hp(img)):
            self.ask("pokecenter", "ninguém da equipe está em condições de lutar")
        elif c.trips.no_false_swipe and team.no_false_swipe(party_hp(img)):
            self.ask("pokecenter", "acabou o PP do False Swipe")
        elif self.ready("pokemart") and (name := self.bot.stock.short(self.bot.shop.unsold)):
            n = self.bot.stock.have.get(name, 0)
            self.ask("pokemart", f"restam {n}× {name}" if n else f"acabou {name}")

    def resume(self) -> None:
        """O jogo foi reaberto: a conversa no balcão se perdeu, então refaz este trecho desde o começo."""
        if self.trip:
            self._enter(self._i)

    def _done_acts(self) -> bool:
        return not any(k.counter for k in self.trip.legs[self._i:])

    def _enter(self, i: int, door: bool = False) -> None:
        """`door`: chegou agora, pela porta do trecho anterior."""
        self._i, self._did, self._faced, self._idle, self._been, self._door = i, 0, False, 0.0, set(), 0
        leg, w = self.trip.legs[i], self.bot.walker
        self._place(leg.place)
        if door and leg.path:
            w.expect(leg.path[0])
        if leg.path:
            also = {c for k in self.trip.legs if k.place == leg.place for c in k.path}
            w.zone = tr.Track(w.photo, leg.path, also, self.trip.lead if i == 0 else ())
        self.trace(f"trajeto: trecho {i + 1} de {len(self.trip.legs)} (lugar {leg.place + 1}, {len(leg.path)} tiles)")

    def _place(self, place: int) -> None:
        w, photo = self.bot.walker, self.trip.places[place]
        w.release()
        if w.photo is not photo:
            w.flush()
            w.photo = photo
            w.fix = w._last = w._jump = None
        w.walls.clear()

    def _arrived(self, leg: tr.Leg) -> None:
        if leg.acts and not self._act(leg):
            return
        if self._i + 1 >= len(self.trip.legs):
            self._finish()
            return
        if leg.exit and not self._leave(leg, self.trip.legs[self._i + 1].place):
            return
        self._enter(self._i + 1, door=bool(leg.exit))

    def _finish(self) -> None:
        trip, kind, title = self.trip, self.trip.kind, self.trip.title
        self.trip = None
        if not trip.tested:
            trip.tested = True
            trip.save_route(self._home)
            self.log(f"✅ a volta do {title} pelo caminho da ida funcionou: conferida")
        self.bot.walker.flush()
        self.bot.walker.set_map(self._home)
        self.bot.battle.no_items_until = {"hp": 0.0, "pp": 0.0}
        self.bot.cure.forget()
        broke = kind == "pokemart" and self.bot.shop.broke
        self._not_before[kind] = time.time() + (BROKE_S if broke else AGAIN_S)
        self.bot.recovery.found()
        if self.check_back:
            self.check_back = ""
            self.bot.stop("ela voltou à zona de caça pelo caminho da ida")
            return
        self.log(f"✅ voltei do {title}: continuando a caça")

    # ------------------------------------------------------------ no balcão
    def _act(self, leg: tr.Leg) -> bool:
        """Repete o que ela fez. False = parou no meio (batalha, pausa, ou a tela não é a da gravação)."""
        w = self.bot.walker
        w.release()
        if leg.facing in DIRS and not self._faced:
            self._faced = True
            self._tap(leg.facing)                     # de frente para quem atende
            time.sleep(0.4)
        shopping = self.trip.kind == "pokemart" and leg.counter
        for a in leg.acts[self._did:]:
            self.bot.wait(min(8.0, max(0.5, a.wait)))
            if self.bot.should_stop():
                return False
            if shopping and not a.key:
                break                                     # daqui em diante a gravação é a compra que ela fez
            if a.key:
                self._tap(a.key)
                self._did += 1
                continue
            t_end = time.time() + 8.0
            while (img := self.grab()) is None or not tr.looks_same(img, a):
                if self.bot.should_stop():
                    return False                      # ela pausou: não é defeito da tela, continua daqui depois
                if time.time() > t_end:
                    self._fail(f"a tela do {self.trip.title} não está como na gravação", img)
                    return False
                time.sleep(0.3)
            self.win.click(*a.at)
            self._did += 1
        if shopping:
            if why := self.bot.shop.visit():
                if not self.bot.should_stop():
                    self._fail(why, self.grab())
                return False
            self._did = len(leg.acts)
            return True
        return not leg.counter or self._healed()

    def _tap(self, key: str) -> None:
        self.win.hold(key, 0.07)

    def _healed(self) -> bool:
        """A equipe está cheia? Se a conversa andou mais devagar que na gravação, insiste um pouco."""
        for _ in range(12):
            time.sleep(1.2)
            img = self.grab()
            hps = [] if img is None else [h for h in party_hp(img) if h is not None]
            if hps and min(hps) >= tr.FULL:
                self.bot.team.forget()
                self.bot.team.drained.clear()
                self.log("💚 equipe curada")
                return True
            if self.bot.should_stop():
                return False
            self._tap(img is not None and yes_key(img) or "space")      # “Would you like me to heal…? 1. Yes”
        self._fail("falei no balcão, mas a equipe não foi curada", img)
        return False

    # ------------------------------------------------------------ portas
    def _leave(self, leg: tr.Leg, place: int) -> bool:
        """Sai pelo lado gravado e espera o lugar seguinte aparecer. False = ainda não saiu: volta à porta e insiste.

        A gravação às vezes anota a tecla de depois da porta: aí serve o lado para onde ela vinha andando."""
        w = self.bot.walker
        here, there = w.photo, self.trip.places[place]
        keys = [leg.exit]
        if len(leg.path) > 1:
            (x0, y0), (x1, y1) = leg.path[-2:]
            keys += [k for k, d in DIRS.items() if d == (x1 - x0, y1 - y0) and k != leg.exit]
        gone = 0                                          # tiles além do fim do trecho, na direção da porta
        while self._door < DOOR_TRIES:
            if self._is_at(there):
                return True
            key = keys[self._door % len(keys)]
            self._door += 1
            w._press(key)
            try:
                for _ in range(6):
                    time.sleep(0.15)
                    img = self.grab()
                    if img is None or self.bot.should_stop():
                        return False
                    if w.quick_battle(img):
                        return False
                    if here.locate(img, w.find_player(img, near=False)) is None:
                        break                         # já não é mais o mesmo lugar
            finally:
                w.release()
            t_end = time.time() + 6.0
            while time.time() < t_end:
                if self._is_at(there):
                    return True
                if self.bot.should_stop():
                    return False
                if (at := self._where(here)) is not None:
                    (dx, dy), (gx, gy) = DIRS[key], leg.path[-1]
                    on, off = (at[0] - gx) * dx + (at[1] - gy) * dy, (at[0] - gx) * dy + (at[1] - gy) * dx
                    if on > gone and not off:         # o trecho acaba antes da porta: segue em frente
                        gone, keys, self._door = on, [key], self._door - 1
                        break
                    w.reset()                         # pode ter saído de cima da porta: volta a ela primeiro
                    w.doubt()
                    return False
                time.sleep(0.4)
        self._fail("não consegui passar para o lugar seguinte do trajeto", self.grab())
        return False

    def _is_at(self, photo: PhotoMap) -> bool:
        return self._where(photo) is not None

    def _where(self, photo: PhotoMap) -> tuple[int, int] | None:
        """O tile dela, se a tela é deste lugar."""
        img = self.grab()
        pos = None if img is None else self.bot.walker.find_player(img, near=False)
        fix = None if img is None else photo.locate(img, pos)
        if fix is None:
            return None
        x, y = photo.world(fix, pos)
        return round(x), round(y)

    # ------------------------------------------------------------ quando algo sai errado
    def _trouble(self, kind: str) -> None:
        self.trace(f"trajeto: {kind}")
        img = self.grab()
        if kind == "size" or self._idle > GIVE_UP_S:
            self._fail("a janela do jogo está num tamanho diferente do da gravação" if kind == "size" else
                       "não consigo seguir o trajeto gravado", img)
            return
        if self.bot.dialogs.check():
            return
        self.bot.walker.reset()                      # antes: `_find` já diz por onde ela entrou no lugar novo
        if kind == "stuck":
            self._tap("space")                       # sobrou uma conversa aberta
            time.sleep(0.6)
        elif kind == "lost" and img is not None:
            self._find(img)
        time.sleep(0.5)

    def _find(self, img: np.ndarray, adrift: bool = False) -> bool:
        """Está em outro lugar do trajeto? (passou da porta, ou desmaiou e acordou no Pokécenter)

        `adrift`: não estava em viagem; não se sabe nada de antes."""
        pos = self.bot.walker.find_player(img, near=False)
        here = self.trip.legs[self._i].place
        for p, photo in enumerate(self.trip.places):
            if p == here or photo.locate(img, pos) is None:
                continue
            legs = self.trip.legs
            # só passou pela porta: segue o trajeto
            if not adrift and self._i + 1 < len(legs) and legs[self._i + 1].place == p:
                self._enter(self._i + 1, door=True)
                return True
            ks = [i for i, k in enumerate(legs) if k.place == p]
            hps = [h for h in party_hp(img) if h is not None]
            cured = self.trip.kind != "pokecenter" or (hps and min(hps) >= tr.FULL)
            later = [i for i in ks if i > self._i] if self._done_acts() or not cured else ks[-1:]
            self._enter((later or ks)[0])
            return True
        return False

    def rescue(self) -> bool:
        """A caça não reconhece onde ela está: talvez seja um dos lugares do trajeto. True = volta por ele."""
        if self.trip or not self.cfg.trips.enabled or (img := self.grab()) is None:
            return False
        w = self.bot.walker
        for t in filter(None, self._known.values()):
            self.trip, self._i = t, 0
            old = w.photo, w.zone
            if self._find(img, adrift=True):
                self.log(f"👣 ela está no caminho do {t.title}: sigo o trajeto gravado de volta à caça")
                return True
            w.photo, w.zone = old
            self.trip = None
        return False

    def _fail(self, why: str, img) -> None:
        kind = self.trip.kind
        if not self.trip.tested and self._done_acts():
            why += (". A volta igual à ida não deu certo aqui (um degrau, talvez): em “Ver o caminho”, escolha o "
                    "trecho da volta e use “Gravar a partir daqui”")
        self.trip, self.check_back = None, ""
        self._not_before[kind] = time.time() + AGAIN_S
        self.bot.walker.release()
        self.bot.walker.set_map(self._home)
        self.save_debug(img, "trajeto")
        self.attention_pause(f"{why}: leve-a de volta à zona de caça e clique em Retomar", img)
