"""A equipe: que golpes cada um tem, quem está em condições de lutar e quem vai na frente (RN-015, RN-134)."""
from __future__ import annotations

import time

import cv2
import numpy as np

from ..brain import Mate
from ..gamedata import FALSE_SWIPE_MOVES, FIELD_MOVES, PARALYZE_MOVES, SLEEP_MOVES, get_data
from ..vision.battle import MoveSlot
from ..vision.digits import party_levels
from ..vision.hud import SLOTS, hud_scale, name_box, party_hp, slot_box
from ..vision.summary import Summary, read_attack, read_summary
from .part import Part

HURTS = 20                        # dano esperado (poder × tipo × precisão) abaixo disso quase não tira HP
RETRY_S = 600                     # não conseguiu mudar a ordem: só tenta de novo depois disso
CARD_S = (3, 10, 60, 180, 600)    # ficha que não abriu: espera cada vez mais e tenta de novo
WAITS = 3                         # leituras que não deram certo antes de caçar sem conhecer a equipe toda
_SHIFTS = sorted(((y, x) for y in range(-2, 3) for x in range(-2, 3)), key=lambda s: abs(s[0]) + abs(s[1]))
HELPFUL = SLEEP_MOVES | PARALYZE_MOVES | FALSE_SWIPE_MOVES


def _name(img: np.ndarray) -> np.ndarray:
    """O nome como máscara de letras, sempre do mesmo tamanho: o cartão é translúcido e o cenário passa atrás."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return (cv2.resize(gray, (120, 26), interpolation=cv2.INTER_AREA) > 125).astype(np.uint8)


def _same(a: np.ndarray, b: np.ndarray) -> bool:
    """As letras de um caem em cima das do outro, com até dois pontos de desvio: a cada linha do painel elas caem um
    pouco diferente."""
    k = np.ones((3, 3), np.uint8)
    near_a, near_b, total = cv2.dilate(a, k), cv2.dilate(b, k), max(1, int(a.sum()) + int(b.sum()))
    for dy, dx in _SHIFTS:
        lost = (a & (1 - np.roll(near_b, (dy, dx), (0, 1)))).sum() + (np.roll(b, (dy, dx), (0, 1)) & (1 - near_a)).sum()
        if float(lost) <= 0.1 * total:
            return True
    return False


class Team(Part):
    def __init__(self, bot):
        super().__init__(bot)
        self.moves: list[dict[str, int | None]] = [{} for _ in range(SLOTS)]       # {golpe: PP}; {} = não sei
        self.attack: list[tuple[str, tuple[int, int]] | None] = [None] * SLOTS       # (espécie, (Atk., Sp. Atk.))
        self.drained: set[int] = set()   # lugares sem PP de dano, até recuperar
        self._names: list[np.ndarray] | None = None      # os nomes no painel quando as fichas foram lidas
        self._changed = 0                # olhadas seguidas com nomes diferentes: uma só pode ser engano
        self._card_at: tuple[float, float] | None = None      # onde a ficha abre
        self._looked_at = 0.0
        self._lowest = 1.0               # HP do mais fraco na olhada anterior
        self._not_before = 0.0
        self._unread: set[int] = set()   # fichas que faltam ler
        self._fails = 0                  # leituras seguidas em que faltou alguma
        self._no_order_before = 0.0

    # ------------------------------------------------------------ saber
    def helpers(self) -> dict[int, list[str]]:
        """Quem ajuda na captura (sono, paralisia, False Swipe): {lugar: golpes com PP}."""
        out = {i: [n for n, pp in m.items() if n in HELPFUL and pp != 0] for i, m in enumerate(self.moves)}
        return {i: names for i, names in out.items() if names}

    def no_false_swipe(self, hps: list[float | None]) -> bool:
        """A equipe tem False Swipe, e o PP dele acabou em todos que têm. Com alguém ainda por ler, não se sabe."""
        if any(hp is not None and not m for hp, m in zip(hps, self.moves, strict=False)):
            return False
        left = [pp for m in self.moves for n, pp in m.items() if n == "false-swipe"]
        return bool(left) and all(pp == 0 for pp in left)

    def mates(self) -> dict[int, Mate]:
        """{lugar: o que a ficha diz} de quem já foi lido."""
        return {i: Mate(a[0], [n for n, pp in self.moves[i].items() if n[0] != "?" and pp != 0], a[1])
                for i, a in enumerate(self.attack) if a}

    def attack_of(self, pokemon: str | None, moves: list[str]) -> tuple[int, int] | None:
        """(Atk., Sp. Atk.) lidos na ficha deste Pokémon. Com dois iguais na equipe, vale o que tem estes golpes."""
        same = [(len(set(moves) & set(self.moves[i])), -i) for i, a in enumerate(self.attack) if a and a[0] == pokemon]
        return self.attack[-max(same)[1]][1] if same else None

    def _slot_of(self, pokemon: str | None, moves: set[str]) -> int | None:
        """Que lugar da equipe é o deste Pokémon. Com dois iguais, o que tem estes golpes; None = não dá para dizer."""
        same = [i for i, a in enumerate(self.attack) if a and a[0] == pokemon]
        if len(same) > 1:
            score = sorted(((len(moves & set(self.moves[i])), i) for i in same), reverse=True)
            same = [score[0][1]] if score[0][0] > score[1][0] else []
        return same[0] if same else None

    def locked(self, pokemon: str | None, moves: list[str], img: np.ndarray | None) -> set[str]:
        """Dos golpes atuais dele, os de locomoção que ficam (RN-184): todos, menos os que outro da equipe também tem,
        com nível maior ou, no mesmo nível, mais acima na ordem."""
        names = {m.name for m in map(get_data().find_move, moves) if m}
        ways = names & FIELD_MOVES
        if not ways:
            return set()
        me, levels = self._slot_of(pokemon, names), [] if img is None else party_levels(img)

        def rank(i: int) -> tuple[int, int] | None:
            level = levels[i] if i < len(levels) else None
            return (level, -i) if level else None
        mine = None if me is None else rank(me)
        if mine is None:
            return ways
        return {m for m in ways if not any((other := rank(i)) and other > mine
                                           for i, known in enumerate(self.moves) if i != me and m in known)}

    def seen(self, slot: int, moves: list[MoveSlot]) -> None:
        """Os golpes do ativo, lidos na batalha."""
        old = self.moves[slot]
        now = {m.move.name: old.get(m.move.name) if m.pp is None else m.pp for m in moves if m.move}
        if len(now) < len(self.moves[slot]):         # leitura pela metade: só atualiza o que veio
            self.moves[slot].update({k: v for k, v in now.items() if k in self.moves[slot]})
        elif now:
            self.moves[slot] = now
        self._judge(slot)

    def look(self, img: np.ndarray) -> bool:
        """No mapa: lê a equipe se ela mudou e acerta quem vai na frente. True = mexeu na tela."""
        now = time.time()
        if self._unread and self._fails < WAITS and now < self._not_before:      # não caça sem conhecer a equipe
            self.stats.state = "conhecendo a equipe"
            time.sleep(0.2)
            return True
        if now - self._looked_at < 2.0 and self.bot.battle.ended_at < self._looked_at:
            return False
        self._looked_at = now
        hps = [hp for hp in party_hp(img) if hp is not None]
        if hps:
            if min(hps) > 0.97 and self._lowest < 0.9:       # todos cheios de uma vez: passou no Pokémon Center
                self.forget()
            self._lowest = min(hps)
        if self.due(img):
            self.bot.walker.reset()
            self.study(img)
            return True
        return self.arrange(img)

    def attacked(self, slot: int) -> None:
        """Atacou de novo quem estava sem PP: item, ou a equipe foi curada (pelo jogo ou por ela)."""
        if slot in self.drained:
            self.drained.clear()
            self.forget()

    def _judge(self, slot: int) -> None:
        """Sem PP em todos os golpes de dano?"""
        data = get_data()
        left = [pp for n, pp in self.moves[slot].items()
                if n[0] == "?" or data.moves[n]["category"] != "status" and n not in FALSE_SWIPE_MOVES]
        if self.moves[slot] and all(pp == 0 for pp in left):
            self.drained.add(slot)
        elif any(left):
            self.drained.discard(slot)

    def forget(self) -> None:
        """Alguém aprendeu um golpe ou evoluiu: lê as fichas de novo quando der."""
        self._names, self._not_before = None, 0.0

    # ------------------------------------------------------------ ler as fichas
    def _panel(self, img: np.ndarray) -> list[np.ndarray] | None:
        """Os nomes no painel, só o texto: muda quando ela troca alguém de lugar."""
        s = hud_scale(img)
        if s is None:
            return None
        out = []
        for i, hp in enumerate(party_hp(img)):
            x1, y1, x2, y2 = name_box(i, s)
            if hp is not None:
                out.append(_name(img[y1:y2, x1:x2]))
        return out

    def due(self, img: np.ndarray) -> bool:
        """A equipe mudou desde a última leitura, ou ficou ficha por ler?"""
        now = self._panel(img)
        if not now:
            return False
        old = self._names
        if old is None:
            return True
        same = len(old) == len(now) and all(_same(a, b) for a, b in zip(old, now, strict=True))
        self._changed = 0 if same else self._changed + 1
        return self._changed >= 2 or same and bool(self._unread) and time.time() >= self._not_before

    def study(self, img: np.ndarray) -> None:
        """Abre a ficha de cada um, anota golpes e PP e fecha. Uns 10 segundos, só quando a equipe muda.

        Se faltou alguma, a próxima leitura é só das que faltam."""
        self.stats.state = "conhecendo a equipe"
        s, hps, names = hud_scale(img), party_hp(img), self._panel(img)
        if self._names is None or self._changed or not self._unread:         # outra equipe: do começo
            self.moves, self.attack = [{} for _ in range(SLOTS)], [None] * SLOTS
            self.drained.clear()
            self._unread, self._fails = {i for i, hp in enumerate(hps) if hp is not None}, 0
        self._names, self._changed = names, 0
        for i in sorted(self._unread):
            if self.bot.should_stop():
                break
            x1, y1, x2, y2 = slot_box(i, s)
            for _ in range(2):                       # um clique que o jogo não viu não deixa ninguém sem ler
                self.win.click((x1 + x2) // 2, (y1 + y2) // 2)
                card = self._card(True)
                if card is not None or self.bot.should_stop():
                    break
            if card is None:
                self.trace(f"⚠ a ficha do {i + 1}º da equipe não abriu")
                continue
            self.moves[i] = card.moves
            self.attack[i] = (card.pokemon, card.attack) if card.pokemon and card.attack else None
            self._judge(i)
            self._unread.discard(i)
            self.win.click(*card.close)
            if self._card(False) is not None:
                self.trace("⚠ a ficha não fechou: tento de novo")
                self.win.click(*card.close)
                self._card(False)
        if self._unread:
            if self.bot.should_stop():               # interrompida (pausa, outra janela): continua assim que der
                return
            self._not_before = time.time() + CARD_S[min(self._fails, len(CARD_S) - 1)]
            self._fails += 1
            if self._fails == WAITS:
                self.log(f"⚠ não consegui ler a ficha de {len(self._unread)} da equipe: caço assim e tento de novo "
                         "daqui a pouco")
            return
        self._fails = 0
        data = get_data()
        best = max(((data.status_value(n, []), -i, n) for i, names in self.helpers().items() for n in names),
                   default=(0.0, 0, ""))
        self.log("👥 equipe lida: " + (f"nas capturas entra o {-best[1] + 1}º, com {best[2].replace('-', ' ').title()}"
                                       if best[2] in SLEEP_MOVES else
                                       "ninguém tem golpe de sono (Hypnosis ajudaria nas capturas)"))

    def _card(self, opened: bool) -> Summary | None:
        """Espera a ficha abrir (ou fechar) e devolve o que está na tela."""
        card = None
        last = 7 if self._card_at else 2             # sem saber onde ela abre, cada olhada lê a tela toda (~3 s)
        for look in range(last + 1):
            time.sleep(0.25)
            img = self.grab()
            if img is None:
                continue
            card = read_summary(img, self._card_at) if self._card_at else None
            if card is None and opened and (not self._card_at or look == last):
                card = read_summary(img)             # não sei onde ela abre, ou ela foi arrastada
            if card is not None:
                self._card_at = card.at
            if (card is not None) is opened:
                if card is not None:
                    card.pokemon, card.attack = read_attack(img, card)
                break
        return card

    # ------------------------------------------------------------ quem vai na frente
    def leader(self, hps: list[float | None]) -> int | None:
        """Quem deve ir para o 1º lugar. None = o atual serve, ou ninguém é melhor.

        Quem adormece fica guardado para as capturas, se houver outro."""
        b = self.cfg.battle
        if not b.switch_weak or not hps or hps[0] is None:
            return None
        sleepy = self._sleepy()
        reach = [self.reach(i) for i in range(len(hps))]
        fit = [(i not in sleepy, hp * reach[i], -i) for i, hp in enumerate(hps) if i and self._fit(i, hp)]
        if not self._weak_front(hps):                # aguenta, mas não acerta os daqui (Raichu na caverna dos de terra)
            fit = [f for f in fit if f[0] and reach[0] < 0.6 and reach[-f[2]] >= reach[0] + 0.3]
        return -max(fit)[2] if fit else None

    def reach(self, slot: int) -> float:
        """Que parte dos selvagens desta sessão ele consegue ferir de verdade, com os golpes que ainda têm PP (0..1).
        Sem a ficha, ou com poucos encontros, não se sabe: 1."""
        seen, mate = self.stats.seen, self.mates().get(slot)
        total = sum(seen.values())
        if mate is None or total < 8:
            return 1.0
        brain = self.bot.battle.brain
        return sum(n for enemy, n in seen.items() if brain.best_hit(mate, enemy) >= HURTS) / total

    def _sleepy(self) -> set[int]:
        return {i for i, n in self.helpers().items() if SLEEP_MOVES & set(n)}

    def _fit(self, i: int, hp: float | None) -> bool:
        return hp is not None and hp >= max(self.cfg.battle.switch_hp, 0.12) and i not in self.drained

    def _weak_front(self, hps: list[float | None]) -> bool:
        """O 1º não aguenta outra batalha, e a mochila não resolve."""
        b, items = self.cfg.battle, self.bot.battle.no_items
        if not hps or hps[0] is None:
            return False
        # a barra do mapa sai uns pontos acima da da batalha: sem a folga, ele ficava na frente e era trocado toda vez
        if hps[0] < b.switch_hp + 0.06 and (not b.use_hp_items or items("hp")):
            return True
        return 0 in self.drained and (not b.use_pp_items or items("pp"))

    def tired(self, hps: list[float | None]) -> bool:
        """Ninguém mais aguenta caçar: hora do Pokécenter. Quem adormece fica de fora da conta (é das capturas)."""
        return self._weak_front(hps) and not any(self._fit(i, hp) for i, hp in enumerate(hps)
                                                 if i and i not in self._sleepy())

    def arrange(self, img: np.ndarray) -> bool:
        """Põe na frente quem está em condições, arrastando no painel. True = mexeu na ordem."""
        if time.time() < self._no_order_before:
            return False
        hps = party_hp(img)
        best = self.leader(hps)
        before = self._panel(img)
        if best is None or not before or best >= len(before):
            return False
        s = hud_scale(img)
        spots = [((x1 + x2) // 2, (y1 + y2) // 2) for x1, y1, x2, y2 in (slot_box(best, s), slot_box(0, s))]
        self.win.drag(*spots)
        for _ in range(10):                          # o servidor às vezes demora a confirmar
            time.sleep(0.4)
            img = self.grab()
            after = None if img is None else self._panel(img)
            done = bool(after) and len(after) == len(before) and _same(after[0], before[best])
            if done:
                break
        if not done:
            self._no_order_before = time.time() + RETRY_S
            self.trace("⚠ a ordem da equipe não mudou: na batalha eu troco")
            return False
        why = "sem PP" if 0 in self.drained else f"com {hps[0]:.0%} de HP" if self._weak_front(hps) else \
            "sem golpe bom contra os daqui"
        self.log(f"🔁 o 1º da equipe está {why}: pus o {best + 1}º na frente")
        for known in (self.moves, self.attack):
            known[0], known[best] = known[best], known[0]
        self.drained, self._unread = ({best if i == 0 else 0 if i == best else i for i in s}
                                      for s in (self.drained, self._unread))
        self._names = after
        return True
