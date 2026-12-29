"""Grava um trajeto enquanto a jogadora anda: cada tile, cada troca de lugar e o que ela faz parada (RN-135).

Pode passar por quantos mapas for preciso (rota, cidade, Pokécenter): cada um vira um lugar, com o nome que o jogo
mostra sob o relógio. Também grava só um pedaço, para encaixar num trajeto que já existe (RN-165).
Batalha no caminho não faz parte do trajeto: as teclas dela não são gravadas e o lugar continua o mesmo (RN-149)."""
from __future__ import annotations

import numpy as np

from ..vision.hud import hud_scale, party_hp, place_name, place_tag, same_tag
from .photomap import Cell, PhotoMap
from .recorder import SHOTS_S, MapRecorder, crossed
from .trip import FULL, KINDS, Act, Leg, Trip, fill, patch, straighten
from .winapi import InputWatch
from .zone import DIRS

ACT_KEYS = ("space", "enter", "esc", "backspace", *"0123456789")
ARROWS = {**{k: k for k in DIRS}, "w": "up", "a": "left", "s": "down", "d": "right"}
LOST_S = 0.6                      # sem se reconhecer por isso tudo: mudou de lugar (porta, outro mapa)...
RENAMED_S = 0.08                  # ... e quase na hora, se o jogo também mostra outro nome: há mapas de passagem
SURE = 0.7                        # com outro nome de lugar na tela, só um encaixe bom vale como o mapa de antes
NEIGHBOR_S = 2.0                  # outro nome com o mesmo cenário por isso tudo: é um vizinho, a pé. Menos, é uma porta
UNDO_S = 2.5                      # “lugar novo” seguido de batalha: era só a janela dela abrindo


class TripRecorder(MapRecorder):
    def __init__(self, walker, zone: PhotoMap, kind: str, log=print, interval: float = SHOTS_S, watch=None,
                 into: tuple[Trip, int] | None = None):
        """`into`: (trajeto, trecho) = grava só o que falta depois deste trecho, a partir do lugar dele."""
        self.into = into
        if into:
            old, i = into
            trip = Trip(kind, old.places, [Leg(old.legs[i].place)], list(old.names))
        else:                                    # uma cópia da foto da zona: a gravação não mexe na da caça
            trip = Trip(kind, [PhotoMap.load(zone.slug, zone.folder)], [Leg(0)])
        super().__init__(walker, trip.places[trip.legs[0].place], log, new=False, interval=interval)
        self.zone, self.trip = zone, trip
        win = walker.win
        self.watch = watch or InputWatch((*ACT_KEYS, *ARROWS),
                                         lambda: win.client_rect() if self._front() else None)
        self._dir, self._dir_at = "", 0.0        # última seta apertada
        self._events: list[tuple] = []           # teclas de depois da tela que está sendo analisada
        self._arrows: list[tuple[float, str]] = []
        self._lost_at = 0.0                      # a primeira tela em que não se reconheceu (0 = se reconhece)
        self._guess: list[Cell] = []             # por onde deve ter passado, se não foi vista nenhuma vez neste lugar
        self._shots = 0
        self._poor = False                       # já avisei que este lugar tem poucos detalhes
        self._act_at = 0.0
        self._other_at = 0.0                     # último clique ou tecla que não anda: pode ter aberto uma janela
        self._before: np.ndarray | None = None   # a tela da olhada anterior: como estava antes do clique
        self.last_look: np.ndarray | None = None # a última tela do mapa, sem batalha
        self._seen = 0.0                         # última vez em que se reconheceu
        self._talk_from = 0.0                    # as teclas de antes disto ainda eram da batalha
        self.tags: dict[int, list[np.ndarray]] = {}          # {lugar: nomes que o jogo mostrou nele}
        self._named: set[int] = set()            # lugares cujo nome já foi lido
        self._spots: list[tuple[float, float]] = []          # por onde passou neste trecho, com fração de tile
        self._open: set[int] = set()             # eixos em que ainda não sei onde os tiles do lugar novo começam
        self._undo: tuple | None = None
        self._other: tuple[float, np.ndarray] | None = None  # outro nome, com este cenário: (desde quando, qual)

    # ------------------------------------------------------------ começo e fim
    def _begin(self) -> bool:
        if not super()._begin():
            return False
        if not self.path and self.into:
            where = self.trip.name_of(self.leg.place, self.zone.name)
            return self._fail(f"comece em {where}, num ponto que está na foto deste trecho")
        if not self.path:
            return self._fail("comece dentro da zona de caça, num lugar que está na foto dela")
        if self.into:
            self.log("👣 gravando um pedaço: ande por onde precisa e, já de volta ao caminho que existe, "
                     "clique em “Concluir gravação”")
            self.watch.start()
            return True
        self.log(f"👣 gravando o trajeto: vá até o {KINDS[self.trip.kind]}, faça o que precisa no balcão, volte à "
                 "zona de caça e clique em “Concluir gravação”. Se a volta é pelo mesmo caminho, conclua já no balcão")
        self.watch.start()
        return True

    def stop(self) -> bool:
        got = super().stop()
        self.watch.stop()
        return got

    def finish(self) -> int:
        """Fecha o trajeto. Devolve quantos passos ele tem."""
        self._arrive()
        k = self.leg
        if not self.into and k.acts and k.place != 0 and not k.counter and self.last_look is not None:
            k.counter = self._served(self.last_look)     # concluiu ali mesmo, de frente para o balcão: só a ida
        self._close()
        self.trip.legs = [k for k in self.trip.legs if k.path]
        served = [k for k in self.trip.legs if k.counter]
        for k in served:                             # uma só: a última cura, ou a conversa mais longa (a compra)
            k.counter = k is (served[-1] if self.trip.kind == "pokecenter" else max(served, key=lambda s: len(s.acts)))
        for k in self.trip.legs:
            k.path = straighten(fill(k.path))
            if k.acts and self.now - self._act_at < 1.0 and k is self.trip.legs[-1]:
                k.acts.pop()                     # o clique que a trouxe de volta ao hPRO
        self.trace("trajeto: " + " · ".join(f"lugar {k.place + 1}, {len(k.path)} passos" + (
            f", {len(k.acts)} ações{' no balcão' if k.counter else ''}" if k.acts else "") for k in self.trip.legs))
        return self.trip.tiles()

    def _arrive(self) -> None:
        """Clicou em Concluir assim que chegou: confere com calma se ela já está de volta à zona."""
        if self.into or self.leg.place == 0 or self.last_look is None or not any(k.counter for k in self.trip.legs):
            return
        pos = self.walker.find_player(self.last_look, near=False)
        fix = self.trip.places[0].locate(self.last_look, pos)
        if fix is not None and self.walker.sure and self._may_be(0, self.last_look, fix.score):
            at = self.trip.places[0].world(fix, pos)
            self._go(0)
            self.path = [(round(at[0]), round(at[1]))]

    # ------------------------------------------------------------ andando
    @property
    def leg(self) -> Leg:
        return self.trip.legs[-1]

    def _close(self) -> None:
        self.leg.path = list(self.path or self._guess)

    def _next(self, place: int) -> None:
        self._close()
        self.trip.legs.append(Leg(place))
        self.path, self._spots, self._guess = [], [], []

    def _pressed(self) -> list[tuple]:
        """As teclas até a hora desta tela: a análise pode estar atrasada em relação ao que ela já fez."""
        self._events += self.watch.take()
        now = [e for e in self._events if e[0] <= self.now + 0.05]
        self._events = self._events[len(now):]
        return now

    def tick(self, shot=None) -> None:
        shot = shot or self._shot()
        if shot is None or not self.begun:
            self._before = None
            self._events = []
            self.watch.take()
            if shot is not None:
                super().tick(shot)
            return
        if self._covered(*shot):
            return
        n, w, img = len(self.path), self.walker, shot[1]
        w.led = self._dir
        super().tick(shot)
        if self.at is not None:
            self._lost_at = 0.0
        elif not self._lost_at:
            self._lost_at = self.now
        if self.fighting:
            self._battle()
            return
        tag = place_tag(img)
        if self.at is None:
            self._other = None
        elif tag is not None and self._known(self.leg.place, tag):
            self._other = None
            if self.leg.place not in self._named:
                self._name(img)
        elif tag is not None:
            if w.fix.score >= SURE:
                # o nome muda um instante antes de o lugar sumir da tela: só depois de um tempo é que se sabe que ela
                # foi a pé para o vizinho e o mapa continua o mesmo. Aprender já escondia a porta do Pokécenter
                if self._other is None or not same_tag(self._other[1], tag):
                    self._other = self.now, tag
                elif self.now - self._other[0] >= NEIGHBOR_S:
                    self.tags.setdefault(self.leg.place, []).append(tag)
            else:                                # outro mapa, parecido com este (duas cavernas)
                del self.path[n:]
                self._waiting.clear()
                self.at, self._spot, w.fix, self.lost, self._lost_at = None, None, None, 1, self.now
        moved = self.at is not None and len(self.path) > n
        if moved and self.leg.acts:              # voltou a andar: a conversa acabou
            self.leg.counter = self._served(img)
            if self.leg.counter:
                self.log("✅ atendimento gravado: agora " + (
                    "leve-a de volta ao caminho" if self.into else "leve-a de volta à zona de caça"))
            c = self.path.pop()
            self._next(self.leg.place)
            self.path = [c]
        self._inputs(img)
        if self.at is not None:
            self._seen = self.now
            if w.sure:
                self._align(self.at)
            elif not self.path:
                c = round(self.at[0]), round(self.at[1])
                if self._guess[-1:] != [c]:
                    self._guess.append(c)
        elif self.calm() and self._walked_out(tag):
            new = tag is not None and not self._known(self.leg.place, tag)
            if self.now - self._lost_at >= (RENAMED_S if new else LOST_S) and (new or self.lost % 3 == 0):
                self._elsewhere(img, new)
        self._before = self.last_look = img

    def _covered(self, now: float, img: np.ndarray) -> bool:
        """Uma janela tampa o mapa há tempo (a loja): procurar o lugar em toda tela atrasava a análise em minutos.
        Olha uma em cada quatro; das outras, só guarda o que ela fez."""
        self._shots += 1
        if self.lost <= 10 or self._shots % 4 == 0 or self.fighting:
            return False
        tag = place_tag(img)
        if tag is None or not self._known(self.leg.place, tag):
            return False
        self.now = now
        self._inputs(img)
        self._before = self.last_look = img
        return True

    def _walked_out(self, tag: np.ndarray | None) -> bool:
        """Saiu andando do lugar? Se o último comando foi outro (loja, mochila, conversa), é uma janela que tampa o
        mapa, a não ser que o nome do lugar tenha mudado."""
        if tag is not None and not self._known(self.leg.place, tag):
            return True
        return self._dir_at > self._seen - 4.0 and self._other_at < max(self._seen - 2.0, self._dir_at)

    def _battle(self) -> None:
        """Batalha no caminho: nada dela é do trajeto, nem as teclas apertadas enquanto a janela abria."""
        now = self.now
        self._pressed()
        self._talk_from = now + 1.5
        self.leg.acts = [a for a in self.leg.acts if a.when < now - UNDO_S]
        self._before = None
        self.lost = 0
        if self._undo and now - self._undo[0] < UNDO_S:
            _, path, spots, axes, fix = self._undo
            self.trip.legs.pop()
            self.trip.places.pop()
            gone = len(self.trip.places)
            self.tags.pop(gone, None)
            self._named.discard(gone)
            del self.trip.names[gone:]
            self.leg.exit = ""
            self.path, self._spots, self._open = path, spots, axes
            self.map = self.walker.photo = self.trip.places[self.leg.place]
            self.walker.fix, self.walker._last = None, fix
            self.trace("trajeto: não era outro lugar, era a batalha abrindo")
        self._undo = None

    def _align(self, at: tuple[float, float]) -> None:
        """Lugar novo visto no meio de um passo: descobre onde os tiles começam. No eixo em que ela não está
        andando (ou parada, nos dois), ela está sempre no centro de um tile."""
        before = self._spots[-1] if self._spots else None
        self._spots.append(at)
        if not self._open or before is None:
            return
        w, moved = self.walker, [0.0, 0.0]
        for k in tuple(self._open):
            if abs(at[k] - before[k]) < 0.02:
                moved[k] = at[k] - round(at[k])
                self._open.discard(k)
        if max(map(abs, moved)) < 0.03:
            return
        m = self.map
        m.origin = (m.origin[0] + moved[0] * m.tile, m.origin[1] + moved[1] * m.tile)
        self._waiting = [(t, i, p, x - moved[0] * m.tile, y - moved[1] * m.tile, s)
                         for t, i, p, x, y, s in self._waiting]
        self._spots = [(x - moved[0], y - moved[1]) for x, y in self._spots]
        self.path = []
        for a, b in zip([None, *self._spots], self._spots, strict=False):
            self.path += [c for c in crossed(a, b) if not self.path or self.path[-1] != c]
        self._spot = self._spots[-1]
        w.doubt()

    def _name(self, img: np.ndarray) -> None:
        """O nome do lugar, lido uma vez, para o editor dizer em que mapa está cada trecho."""
        self._named.add(self.leg.place)
        if name := place_name(img):
            self.trip.names += [""] * (self.leg.place + 1 - len(self.trip.names))
            self.trip.names[self.leg.place] = name

    def _known(self, place: int, tag: np.ndarray) -> bool:
        """O nome que o jogo mostra agora já apareceu neste lugar? (o primeiro que aparece é o dele)"""
        have = self.tags.setdefault(place, [])
        if not have:
            have.append(tag)
        return any(same_tag(t, tag) for t in have)

    def _may_be(self, place: int, img: np.ndarray, score: float) -> bool:
        """Este encaixe serve? Com outro nome de lugar na tela, só se for bom: duas cavernas se parecem."""
        tag, have = place_tag(img), self.tags.get(place)
        if tag is not None and have and not any(same_tag(t, tag) for t in have) and any(
                same_tag(t, tag) for p, tags in self.tags.items() if p != place for t in tags):
            return False                         # o nome é o de outro lugar deste trajeto
        return score >= SURE or tag is None or not have or any(same_tag(t, tag) for t in have)

    def _served(self, img: np.ndarray) -> bool:
        """A conversa foi a do balcão? No Pokécenter, a equipe sai dela cheia."""
        if self.leg.place == 0:
            return False
        hps = [h for h in party_hp(img) if h is not None]
        return self.trip.kind != "pokecenter" or bool(hps) and min(hps) >= FULL

    def _inputs(self, img: np.ndarray) -> None:
        for t, key, at in self._pressed():
            if key in ARROWS:
                self._dir, self._dir_at = ARROWS[key], t
                self._arrows = [*self._arrows[-20:], (t, self._dir)]
                continue
            self._other_at = t
            # clique solto (mexer na mochila, no chat) não é do trajeto: vale o que vem depois de falar com alguém
            if t < self._talk_from or not self.path or (not key and not self.leg.acts):
                continue
            wait = min(8.0, t - self._act_at) if self.leg.acts else 0.5
            look = None if key else patch(self._before if self._before is not None else img, at)
            self.leg.acts.append(Act(key, at, wait, look, t))
            self.leg.facing = self._dir
            self._act_at = t

    def _elsewhere(self, img: np.ndarray, renamed: bool = False) -> None:
        """Não é mais o mesmo lugar: volta a um já visto, ou começa a foto de um novo. Pode ser andando: quem já
        entra correndo não para para ser reconhecida."""
        w = self.walker
        if hud_scale(img) is None and self.trip.places[0].same_size(img) and img.mean() < 25:
            return                               # tela preta entre um lugar e outro
        away = self.now - self._lost_at
        light = [float(i[::8, ::8].mean()) for i in (self._before, img) if i is not None]
        if max(light) - min(light) > 4 and away < 4:
            return                               # ainda aparecendo
        pos = w.find_player(img, near=False)
        if not w.sure and not renamed and away < 4:
            return                               # ainda não a vi: a posição sairia errada
        for i, p in enumerate(self.trip.places):
            fix = p.locate(img, pos)
            if fix is not None and self._may_be(i, img, fix.score):
                if i != self.leg.place:
                    x, y = p.world(fix, pos)
                    self._go(i)
                    self._guess = [(round(x), round(y))]     # mesmo que ela saia antes da próxima olhada
                return
        new = PhotoMap(f"lugar-{len(self.trip.places)}")
        new.begin(img, pos, w.calib.tile_for(img))
        if new.locate(img, pos) is None:
            if away > 5 and not self._poor:
                self._poor = True
                self.log("⚠ este lugar tem poucos detalhes para eu me localizar: ande um pouco")
            return
        self.trip.places.append(new)
        self._undo = (self.now, self.path, self._spots, self._open, w._last)
        self._go(len(self.trip.places) - 1)
        self._guess = [(0, 0)]
        self._open = {0, 1}

    def _go(self, place: int) -> None:
        # a seta que abriu a porta é a última de antes de este lugar sumir; a de depois já é de andar no outro
        self.leg.exit = next((k for t, k in reversed(self._arrows) if t <= self._lost_at + 0.05), self._dir)
        self._next(place)
        w = self.walker
        self.map = w.photo = self.trip.places[place]
        w.fix = w._last = w._jump = self._spot = None
        self._waiting.clear()
        self._open, self._other = set(), None
        self.lost, self._warned, self._poor, self._lost_at, self.at_before = 0, False, False, 0.0, None
        self.trace(f"trajeto: lugar {place + 1}")
        if self.into:
            self.log("📍 entrou em outro lugar: anotado")
        elif place == 0 and any(k.counter for k in self.trip.legs):
            self.log("✅ de volta à zona de caça: já pode clicar em “Concluir gravação”")
        else:
            self.log("📍 entrou em outro lugar: anotado")

    def trace(self, text: str) -> None:
        self.walker.trace(text)
