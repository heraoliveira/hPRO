"""Uma batalha do começo ao fim: ler a janela, decidir com as regras, clicar e conferir se o jogo reagiu."""
from __future__ import annotations

import random
import re
import time

import cv2

from .. import calibration
from ..ai.battle import make_battle_job, merge
from ..brain import Action, BattleContext, RuleBrain
from ..brain.rules import REFUSED
from ..vision import layout as L
from ..vision.battle import (
    VERSUS,
    BattleReader,
    BattleState,
    crop,
    fit,
    message_box_visible,
    panel_open,
    party_slots,
    sex_mark,
)
from ..vision.dialogs import read_dialog
from ..vision.digits import party_levels
from ..vision.hud import party_hp
from ..vision.looks import Colors, LookBook, take_look
from ..vision.motion import same_picture
from ..vision.ocr import read_line
from .album import Album
from .bag import Bag
from .impasse import Impasse
from .ledger import dropped, gained
from .part import Part

# teclas do menu da batalha; com os golpes ou a equipe abertos, 1 a 6 escolhem da lista
MENU_KEYS, PANEL_BACK = {"fight": "1", "pokemon": "2", "items": "3", "run": "4"}, "7"
MESSAGE_S, MY_HIT_S = 3.0, 6.0     # a mensagem não sai da tela: já dá para jogar; depois do golpe dela vem mais texto
IDLE_S = 3.0                  # botões cinzas e painel vazio: na abertura é animação; depois disso, tenta assim mesmo
_ABILITY = re.compile(r"['’`]\s*s\s*(.{3,20}?)\s*activated", re.I)      # “Primeape's Vital Spirit activated!”
_NO_EFFECT = re.compile(r"doesnt?affect|noeffect|notaffect")            # as letras juntas: o OCR às vezes come espaços
_GO = re.compile(r"\bgo\s+([a-z' .-]+?)!?$", re.I)
PHOTO = (2, 8, 428, 348)          # título, cena e mensagem, sem o chat nem o resto da tela: vai para o celular dela
VIEW, VIEW_SIZE = (12, 48, 392, 190), (570, 213)         # o adversário, com o nome, o nível e as marcas dele


class Battle(Part):
    def __init__(self, bot):
        super().__init__(bot)
        self.reader = BattleReader()
        self.reader.finder.scale = bot.calib.battle_scale or None
        self.brain = RuleBrain(self.cfg)
        self.bag = Bag(self)
        self.impasse = Impasse(self)
        self.looks = LookBook(calibration.CALIB_DIR / "aparencias.json")
        self.colors = Colors()
        self.album = Album(bot.frames_dir / "encontros")
        self.ctx = BattleContext()
        self.encounter_id = 0
        self._shot = None                # a cena da batalha com um raro, na última olhada antes de ela acabar
        self.no_items_until = {"hp": 0.0, "pp": 0.0}      # a mochila não tinha: não abre de novo a cada batalha
        self._stale = ""                 # mensagem que já estava na tela na última jogada
        self._deaf = 0                   # teclas seguidas sem efeito: depois de 3, passa a clicar
        self.active = False
        self.seen_at = 0.0               # última vez que a janela da batalha foi vista
        self.ended_at = 0.0
        self.rare_at = 0.0               # quando ela encontrou o último raro
        self.progress_at = 0.0           # última ação ou mensagem nova
        self._unknown_since: float | None = None
        self._idle_since: float | None = None
        self._msg_since: float | None = None
        self._msg_text = ""
        self._msg_crop = None            # caixa de mensagem na olhada anterior

    def no_items(self, kind: str) -> bool:
        """A mochila não tinha cura (`hp`) ou item de PP (`pp`) da última vez que foi aberta, há pouco."""
        return time.time() < self.no_items_until[kind]

    def bottom(self) -> int:
        """Até que linha da tela vai a janela da batalha (0 = não há): ela pode cobrir parte do chat."""
        a = self.reader.finder.last if self.active else None
        return 0 if a is None else a.point((0, 358))[1]

    def forget_timers(self) -> None:
        """Ficou parado por outro motivo: o tempo de espera de antes não vale."""
        self._unknown_since = self._idle_since = self._msg_since = None

    def start(self) -> None:
        self.active = True
        self.encounter_id += 1
        self.ctx = BattleContext(drained=self.bot.team.drained, no_hp_items=self.no_items("hp"),
                                 no_pp_items=self.no_items("pp"), hurry=self.bot.trips.trip is not None)
        self.ctx.started = time.time()
        self._shot = None
        self.ctx.announced, self.ctx.announced_old = self.bot.rares.take_rare()
        self.bot.recovery.found()
        self.progress_at = time.time()
        self.forget_timers()
        self.bot.calib.remember_scale(self.reader.finder.scale or 0.0)      # já acha de primeira na próxima
        self.stats.encounters += 1
        self.stats.state = "batalha"
        self.bot.walker.reset()
        time.sleep(0.4)  # janela abrindo
        self.bot.rares.read_chat()                # encontro raro é anunciado no chat

    def drop(self) -> None:
        """O jogo fechou no meio: não há resultado para contar."""
        if self.active:
            self.trace(f"batalha vs {self.ctx.enemy or '?'} interrompida: o jogo fechou")
            self._note_find("o jogo fechou no meio")
            if self.ctx.shiny_alerted:
                self.bot.tell("rare", f"⚠ {(self.ctx.enemy or '?').replace('-', ' ').title()}: o jogo fechou no meio "
                                      "da batalha", self._shot)
            self.vision.worker.cancel("battle")
        self.active = False
        self.ended_at = time.time()
        self.forget_timers()

    def _note_find(self, result: str) -> None:
        """Raro (como quer que acabe) ou captura: fica anotado para ela consultar (RN-146)."""
        c = self.ctx
        if c.shiny_alerted or "capturado" in result:
            try:
                self.bot.finds.add(c.enemy or "", c.level, c.rare_kind if c.shiny_alerted else "", result)
            except OSError as e:                      # aberto no Excel, disco cheio
                self.trace(f"⚠ não consegui anotar o achado: {e!r}")

    def end(self) -> None:
        self.active = False
        self.ended_at = time.time()
        enemy = self.ctx.enemy or "?"
        result = self.ctx.result
        if not result:
            # não deu para ler o fim: a marca do próximo encontro corrige a lista se não foi captura (RN-021)
            result = "provavelmente capturado" if self.ctx.balls_thrown else "derrotado"
        self._note_find(result)
        if "capturado" in result:
            self.stats.caught += 1
            if enemy != "?" and enemy not in self.cfg.catch.owned:
                self.cfg.catch.owned.append(enemy)
                self._save_owned(enemy)
        elif result == "fugiu":
            self.stats.fled += 1
        else:
            self.stats.defeated += 1
        name = enemy.replace("-", " ").title()
        lv = f" Lv{self.ctx.level}" if self.ctx.level else ""
        self.log(f"{'🎉' if 'capturado' in result else '⚔'} {name}{lv}: {result}")
        if self.ctx.shiny_alerted:
            self.bot.tell("rare", f"{'🎉' if 'capturado' in result else '⚔'} {name}: {result}", self._shot)
            if "capturado" in result:
                self.bot.breaks.caught_rare()
        if "capturado" in result:                    # o raro já tocou no canal dele
            self.bot.pin("capturas", f"🎉 {name}{lv}: {result}", self._shot, quiet=self.ctx.shiny_alerted)
        self.trace(f"🏁 fim da batalha vs {enemy}: {result} ({self.ctx.turns} turnos)")
        if self.ctx.record is not None:
            try:
                self.album.finish(self.ctx.record, result)
            except OSError as e:                      # aberto no Excel, disco cheio
                self.trace(f"⚠ não consegui anotar o encontro: {e!r}")
        self.vision.worker.cancel("battle")
        self.bot.walker.reset()          # olha a tela de novo antes de andar
        self.bot.dialogs.due = True

    def _stable_mark(self, st: BattleState) -> None:
        """Só vale a marca lida com a batalha pronta (botões vermelhos) e igual em 2 leituras seguidas.

        Ao vivo, logo que a janela abre (animação, barras deslizando) a marca ainda não aparece e o
        bot achava que espécies já capturadas não estavam capturadas."""
        if st.caught is not None and (st.buttons_ready or (st.panel == "attack" and not st.message_visible)):
            v = self.ctx.mark_votes
            v.append(st.caught)
            if len(v) >= 2 and v[-1] == v[-2]:
                self.ctx.caught_stable = v[-1]
        st.caught = self.ctx.caught_stable

    def _sync_owned_mark(self, st: BattleState) -> None:
        """A marca do jogo (pokébola sob o nível) manda: 'Já tenho' acompanha o que o jogo diz (RN-021)."""
        if self.ctx.owned_synced or st.caught is None or not st.enemy or st.encounter != "wild":
            return
        votes = self.ctx.mark_votes
        if not st.caught and (len(votes) < 3 or any(votes[-3:])):
            return                     # tirar da lista pede 3 leituras "não capturado" seguidas
        self.ctx.owned_synced = True
        owned = self.cfg.catch.owned
        if (st.caught != (st.enemy in owned)):
            self.save_debug(self.grab(), "marca")      # a lista vai mudar: guarda a tela para conferir
        if st.caught and st.enemy not in owned:
            owned.append(st.enemy)
            self.trace(f"📒 o jogo marca {st.enemy} como já capturado")
            self._save_owned(st.enemy)
        elif not st.caught and st.enemy in owned:
            owned.remove(st.enemy)
            self.trace(f"📒 o jogo mostra {st.enemy} como não capturado: saiu de 'Já tenho'")
            self._save_owned(st.enemy)

    def _save_owned(self, enemy: str) -> None:
        """Grava catch.owned na hora (não depende de fechar o HUD)."""
        if self.bot.persist is None:
            return
        try:
            self.bot.persist()
            self.trace(f"📒 'Já tenho' gravado ({enemy})")
        except Exception as e:  # noqa: BLE001
            self.log(f"⚠ não consegui gravar o config.yaml ({e!r}); {enemy} fica só na memória")

    def step(self, img, anchor=None) -> None:
        if self.bot.dialogs.asking(img) and self._notice():      # convite ou pergunta por cima da batalha
            return
        st = self.reader.read(img, want_moves=False, anchor=anchor)
        if self.ctx.shiny_alerted and not self.ctx.result and st.anchor:      # a que mostra a frase do fim é a última
            self._shot = crop(img, st.anchor.rect(PHOTO)).copy()
        first = not self.ctx.enemy
        self._remember(st)
        if st.enemy and first:
            self.stats.last_enemy = st.enemy
            self.stats.seen[st.enemy] = self.stats.seen.get(st.enemy, 0) + 1
            lv = f" Lv{st.enemy_level}" if st.enemy_level else ""
            wild = {"wild": "selvagem", "other": "TREINADOR"}.get(st.encounter, "encontro")
            self.trace(f"⚔ {wild}: {st.enemy}{lv}")
        if st.enemy_level:
            self.ctx.levels[st.enemy_level] += 1
            self.ctx.level = self.ctx.levels.most_common(1)[0][0]
        if not self.bot.rares.reader.player_name and VERSUS.search(st.title):
            name = VERSUS.split(st.title, maxsplit=1)[0].strip()
            if 3 <= len(name) <= 20 and " " not in name:
                self.bot.rares.reader.player_name = name
        self._stable_mark(st)
        self._rare_vote(st)
        self._sync_owned_mark(st)

        if not self.impasse.stuck():
            self.impasse.over()
        elif self.impasse.due() and (
                not st.message_visible or same_picture(self._msg_crop, crop(img, st.anchor.rect(L.MESSAGE)))):
            self.impasse.solve(img, st)              # nada acontece há 20 s, e não é uma mensagem nova chegando
            return
        if st.message_visible:
            self._read_message(img, st)
            return
        self._msg_since = self._msg_crop = None
        if st.panel == "pokemon" and (st.own_hp == 0 or not st.buttons_ready):
            self.replace(img, st)
        elif self._my_turn(st):
            self._unknown_since = self._idle_since = None
            self._take_turn(st)
        else:
            self._wait_animation(img, st)

    def _read_message(self, img, st: BattleState) -> None:
        """A caixa de mensagem está à mostra: espera a frase inteira e anota o que ela diz."""
        box = crop(img, st.anchor.rect(L.MESSAGE))
        old, self._msg_crop = self._msg_crop, box
        if not same_picture(old, box):          # ainda escrevendo: lê quando parar
            self._unknown_since = None
            time.sleep(0.12)
            return
        msg = read_line(box, upscale=fit(st.anchor, 2.0), detect=True)
        # o jogo escreve a mensagem letra a letra: só vale a frase inteira (ponto final, ou parou de crescer)
        if msg and (msg == self._msg_text or msg.rstrip()[-1:] in ".!?"):
            self._on_message(msg)
        self._unknown_since = None
        if st.panel == "pokemon" and st.own_hp == 0:
            self.replace(img, st)                # “Natu has fainted!” fica na tela até ela escolher outro
            return
        # a última mensagem pode continuar na tela com os controles já liberados
        if self._msg_since is None or msg != self._msg_text:
            self._msg_since, self._msg_text = time.time(), msg
        first = self._my_first_turn(img, st, msg)
        st.buttons_ready = st.buttons_ready or first
        if first or time.time() - self._msg_since > (
                MY_HIT_S if self._mine(msg) else MESSAGE_S):
            self._msg_since = None
            again, self._stale = self._stale == msg, msg
            if again and self._notice():         # já jogou e a mensagem é a mesma: havia uma janela por cima
                return
            self._take_turn(st)
            return
        time.sleep(0.25)

    def _my_first_turn(self, img, st: BattleState, msg: str) -> bool:
        """“Go Ponyta!” fica na tela com os controles já livres: os botões, cinzas na abertura, ficam vermelhos."""
        return self.ctx.turns == 0 and bool(_GO.search(msg)) and (
            st.panel == "attack" or self.reader.buttons_red(img, st.anchor))

    def _mine(self, msg: str) -> bool:
        """“Ponyta attacks Zubat with Ember.”: falta o jogo contar o que o golpe fez."""
        return " attacks " in msg and not re.match(r"(the\s+)?(opposing|wild|foe)", msg, re.I)

    def _my_turn(self, st: BattleState) -> bool:
        """O jogo está esperando uma decisão."""
        now = time.time()
        if st.panel == "":
            # botões cinzas e painel vazio também = aguardando decisão; espera estabilizar
            if self._idle_since is None:
                self._idle_since = now
        else:
            self._idle_since = None
        idle_ready = self._idle_since is not None and now - self._idle_since > IDLE_S
        return st.buttons_ready or st.panel == "attack" or idle_ready

    def _wait_animation(self, img, st: BattleState) -> None:
        """Nada para fazer nesta tela: quase sempre é uma animação. Demorando, procura o que a prendeu."""
        now = time.time()
        if self._unknown_since is None:
            self._unknown_since = now
        elif st.panel == "items" and now - self._unknown_since > 3:
            self.bag.leave(st.anchor)               # a mochila ficou aberta (alguém clicou, ou um item não foi usado)
            self._unknown_since = None
        elif now - self._unknown_since > (6 if self.ctx.notice_checked else 1.5) and self._notice():
            self._unknown_since = None
        time.sleep(0.25)

    def _on_message(self, msg: str) -> None:
        low = msg.lower()
        if self.ctx.last_msg == msg:
            return
        self.ctx.last_msg = msg
        self.progress_at = time.time()
        self.trace(f"💬 {msg}")
        if "have any effect" in low and self.ctx.hp_items_used:
            # o item não foi gasto (HP já cheio / leitura errada): não insiste nesta batalha
            self.ctx.no_hp_items = True
        won = gained(msg)
        if won:
            who = self.reader.data.find_pokemon(won[0]) or won[0].lower()
            self.stats.exp += won[1]
            self.stats.exp_by[who] = self.stats.exp_by.get(who, 0) + won[1]
            if self.ctx.last_act == "ball" and not self.ctx.result:      # a Exp. é da captura: “Success!” passou rápido
                self.ctx.result = "capturado"
        self.stats.money += dropped(msg)
        go = _GO.search(low)
        if go:
            own = self.reader.data.find_pokemon(go.group(1))
            if own:
                self.ctx.own = own
        wild = re.search(r"wild\s+([a-z' .-]+?)\s+(?:appeared|attacks)", low)
        if wild and not self.ctx.enemy:
            enemy = self.reader.data.find_pokemon(wild.group(1))
            if enemy:
                self.ctx.enemy = self.stats.last_enemy = enemy
        hit = re.search(r"(?:opposing|wild|foe).+?attacks.+?with\s+([a-z' -]+)", low)
        if " attacks " in low:
            self.ctx.mine = not low.startswith("the opposing")
            used = re.search(r" with\s+([a-z' -]+)", low) if self.ctx.mine else None
            move = self.reader.data.find_move(used.group(1)) if used else None
            self.ctx.status_now = move.name if move and self.reader.data.status_value(move.name, []) else ""
        elif low.startswith("but it failed") and self.ctx.mine and self.ctx.move_now:    # é regra do golpe, não azar
            self._refuse(self.ctx.move_now, REFUSED)
            self.ctx.move_now = None
        elif self.ctx.status_now:
            self._status_result(msg)
        if hit and (move := self.reader.data.find_move(hit.group(1))) and move.is_damaging:
            self.ctx.enemy_hits.add(move.type)
        if re.search(r"caught|gotcha|captur|^success\b", low):
            self.ctx.result = "capturado"
        elif re.search(r"(opposing|wild|foe).*fainted|you have won", low) and self.ctx.result != "capturado":
            self.ctx.result = "derrotado"
        elif re.search(r"got away|fled|escaped|fugiu", low):
            self.ctx.result = "fugiu"

    def _status_result(self, msg: str) -> None:
        """O golpe de status não pegou: foi azar, ou não funciona neste adversário? (RN-186)

        “The attack missed” é azar: vale tentar de novo. Uma habilidade que o barra, ou “It doesn't affect…”, não: o
        resultado seria sempre o mesmo. 31/12: três Sleep Powder num Primeape com Vital Spirit."""
        c, move = self.ctx, self.ctx.status_now
        ability = _ABILITY.search(msg)
        stops = self.reader.data.stopped_by(ability.group(1)) if ability else set()
        if move not in stops:                        # outra habilidade, como Cute Charm, não diz nada
            stops = {move} if _NO_EFFECT.search(re.sub(r"[^a-z]", "", msg.lower())) else set()
        if not stops - c.blocked:
            return
        c.blocked |= stops
        name = move.replace("-", " ").title()
        why = f" ({ability.group(1).strip()})" if ability else ""
        self.log(f"🛡 {name} não funciona neste {(c.enemy or 'adversário').replace('-', ' ').title()}{why}: "
                 "não insisto nele nesta batalha")

    def _reread(self, want_moves: bool) -> BattleState | None:
        """Lê a tela de novo no meio do turno, mantendo o que já se sabe deste encontro."""
        img = self.grab()
        if img is None:
            return None
        self.reader.known = self.bot.team.moves[self.ctx.active_slot] if want_moves else {}
        st = self.reader.read(img, want_moves=want_moves)
        if not st.in_battle:
            return None
        self._stable_mark(st)                    # RN-021: uma leitura solta da marca não vale
        self._remember(st)
        return st

    def _take_turn(self, st: BattleState) -> None:
        st = self._ready(st)
        if st is None:
            return                               # a tela mudou no meio: decide na próxima olhada
        self._remember(st)
        self._settle_rare(st)
        self._apply_triage(st)
        self.ctx.enemy = self.ctx.enemy or st.enemy
        self.ctx.own = st.own = st.own or self.ctx.own
        if not self.ctx.enemy and not self.ctx.title_logged:
            self.trace(f"⚠ adversário não reconhecido; título lido: {st.title!r}")
            self.ctx.title_logged = True
        rare = st.shiny or (bool(st.form) and self.cfg.shiny.forms)
        if rare:
            self._celebrate(st)
        if rare or self.brain.wants_catch(st.enemy, st.caught):
            if st.enemy_hp is not None:
                self._settle_hp(st)
            self._see_team()
            self._levels(st)
        self._see_team()
        c = self.ctx
        before = (c.balls_thrown, c.status_tries, c.spared, c.spare_hp, c.spare_stuck)
        self.bot.team.seen(c.active_slot, st.moves)
        c.helpers, c.mates = self.bot.team.helpers(), self.bot.team.mates()
        st.own_attack = self.bot.team.attack_of(st.own, [m.move.name for m in st.moves if m.move])
        act = self.brain.decide(st, c)
        for note in c.notes:
            self.log(f"🎯 {note}")
        c.notes.clear()
        self.trace(f"→ {act}")
        if self._execute(act, st):
            if act.kind != "wait":
                c.last_act = act.kind
                self.progress_at = time.time()
        else:                                        # o jogo não viu o clique: a jogada não conta
            c.balls_thrown, c.status_tries, c.spared, c.spare_hp, c.spare_stuck = before
            self.trace("   o clique não pegou: tento de novo")
            if not self._notice() and act.kind == "attack":      # uma janela por cima, como um convite, não conta
                self._refuse((c.active_slot, act.index))

    def _refuse(self, move: tuple[int, int], times: int = 1) -> None:
        """O golpe não saiu, ou falhou: na segunda vez, escolhe outro (RN-011)."""
        seen = self.ctx.refused
        seen[move] = seen.get(move, 0) + times
        if seen[move] >= REFUSED > seen[move] - times:
            self.trace(f"   golpe #{move[1] + 1} não está funcionando: uso outro nesta batalha")

    def _remember(self, st: BattleState) -> None:
        """O selvagem não muda no meio da batalha: uma leitura ruim num turno não apaga o que já se sabia (RN-162).

        Sem isto, um título ilegível no 3º turno fazia o alvo deixar de ser alvo, e a jogada seguinte era atacar."""
        c = self.ctx
        if st.enemy:
            c.names[st.enemy] += 1
        if st.encounter == "wild":
            c.wild = True
        elif c.wild:
            st.encounter = "wild"
        if st.encounter == "other":                      # o treinador troca de Pokémon: vale quem está em campo
            st.enemy = c.enemy = st.enemy or c.enemy
        elif c.names:
            st.enemy = c.enemy = c.names.most_common(1)[0][0]
        else:
            st.enemy = c.enemy                           # soube pela mensagem do jogo ou pela IA

    def _levels(self, st: BattleState) -> None:
        """Os níveis contam para escolher a bola e para saber quando sobrou 1 de HP. O do selvagem vai pela maioria das
        leituras; o dela só vale se o painel, no canto da tela, mostra o mesmo número em quem está em campo (RN-162)."""
        c = self.ctx
        for look in range(4):
            if st.enemy_level:
                c.levels[st.enemy_level] += 1
            img = self.grab()
            mine = None if img is None else party_levels(img)[c.active_slot]
            c.own_level = st.own_level if st.own_level == mine else None
            if (c.own_level and c.levels.total() > 1) or look == 3:
                break
            time.sleep(0.3)
            new = self._reread(want_moves=True)
            if new is None:
                break
            st.enemy_level, st.own_level = new.enemy_level, new.own_level
        c.level = c.levels.most_common(1)[0][0] if c.levels else None
        st.enemy_level, st.own_level = c.level, c.own_level

    def _see_team(self) -> None:
        """HP da equipe, no canto da tela. Na primeira olhada, quem está em campo é o primeiro de pé."""
        img = self.grab()
        if img is None:
            return
        first = not self.ctx.team
        self.ctx.team = party_hp(img)
        if first and not self.ctx.left:
            self.ctx.active_slot = next((i for i, hp in enumerate(self.ctx.team) if hp), 0)

    def _ready(self, st: BattleState) -> BattleState | None:
        """Abre os golpes e relê a tela até ter tudo para decidir. None = não é mais a mesma tela."""
        a = st.anchor
        notice = self._look_for_notice() if self.ctx.turns == 0 and not self.ctx.notice_checked else None
        if st.panel != "attack":
            ready = st.buttons_ready
            keys = self.win.background
            if keys and ready:
                self.choose("fight", a)
            elif keys:                           # talvez ainda desligados: aperta sem esperar resposta
                if (img := self.grab()) is not None and not panel_open(img, a):
                    self.win.hold(MENU_KEYS["fight"], 0.07)
            else:
                self.win.click(*self.reader.click_point(a, "fight"))
            st = self._moves(quick=ready)
            if ready:                            # com os botões cinzas, não abrir não é culpa do clique
                if not keys:
                    self.win.landed(st is not None and st.panel == "attack")
                if st is not None and st.panel != "attack":
                    self._notice()               # os golpes não abriram: pode haver uma janela por cima
        elif not st.moves:
            st = self._reread(want_moves=True)
        if notice is not None and notice.result() is not None and self._notice():
            return None                          # havia uma janela por cima: lê a batalha de novo
        if st is None or st.panel != "attack":
            return None
        if st.encounter != "wild":  # confirma (OCR do título pode pegar a animação)
            time.sleep(0.5)
            st2 = self._reread(want_moves=False)
            if st2 is not None:
                if st2.encounter != "unknown":
                    st.encounter = st2.encounter
                st.enemy = st2.enemy or st.enemy
        for _ in range(3):                       # a marca de “já capturado” decide se vale gastar bola
            if self.ctx.caught_stable is not None:
                break
            time.sleep(0.15)
            self._reread(want_moves=False)
        st.caught = self.ctx.caught_stable
        self._sync_owned_mark(st)
        return st

    def _moves(self, quick: bool) -> BattleState | None:
        """Lê os golpes assim que o painel acaba de abrir, sem esperar mais do que ele leva."""
        t_end = time.time() + 0.6
        time.sleep(0.1 if quick else random.uniform(0.35, 0.55))
        while True:
            st = self._reread(want_moves=True)
            if st is None or (st.panel == "attack" and any(m.move for m in st.moves)) or time.time() > t_end:
                return st
            time.sleep(0.1)

    def _look_for_notice(self):
        """Lê o meio da tela em paralelo, enquanto os golpes abrem. A resposta sai antes de qualquer golpe (RN-024)."""
        self.ctx.notice_checked = True
        img = self.grab()
        return None if img is None else self.bot.rares.pool.submit(read_dialog, img)

    def _notice(self) -> bool:
        """O jogo avisa de encontro raro numa janela com “Ok”, por cima da batalha. True = havia uma janela."""
        self.ctx.notice_checked = True
        return self.bot.dialogs.check()

    def _odd_look(self, st: BattleState) -> bool:
        """O desenho não é o de sempre desta espécie, ou tem as cores do shiny? Duas olhadas têm de concordar; e aprende
        com o encontro, se ele for comum."""
        if not st.enemy or st.encounter != "wild":
            return False
        odd, look, sex, shiny = 0, None, "", False
        for _ in range(5):
            img = self.grab()
            new = None if img is None else take_look(img, st.anchor)
            if new is not None:
                look, sex = new, sex_mark(crop(img, st.anchor.rect(L.ENEMY_LABEL)))
                self.ctx.likeness = self.looks.likeness(st.enemy, sex, look)
                shiny = not self.looks.well_known(st.enemy, sex, look) and self.colors.is_shiny(st.enemy, look)
                if shiny:
                    self.trace(f"✨ as cores deste {st.enemy} são as do shiny")
                if not shiny and not self.looks.is_odd(st.enemy, sex, look):
                    odd = 0
                    break
                odd += 1
                if odd == 2:
                    break
            time.sleep(0.3)
        if look is None:
            self.trace(f"⚠ não consegui conferir o desenho deste {st.enemy}")
        elif not shiny:
            self.looks.learn(st.enemy, sex, look)
        return odd == 2

    def _record(self, st: BattleState) -> None:
        """Guarda a imagem do encontro, uma vez, com os sinais de raro que apareceram (RN-140)."""
        img, c = self.grab(), self.ctx
        if img is None or c.record is not None:
            return
        signs = [s for s, there in (("“S” dourado", sum(c.shiny_votes) >= 2), (c.form or st.form, c.form or st.form),
                                    (f"chat: {c.announced}", c.announced)) if there]
        view = crop(img, st.anchor.rect(VIEW))
        if view.size:
            view = cv2.resize(view, VIEW_SIZE, interpolation=cv2.INTER_AREA)
            try:
                c.record = self.album.add(view, st.enemy or "", st.enemy_level or c.level, c.likeness, signs, st.title)
            except OSError as e:
                self.trace(f"⚠ não consegui guardar o encontro: {e!r}")

    def _celebrate(self, st: BattleState) -> None:
        """Encontro raro: avisa uma vez e guarda a tela."""
        if self.ctx.shiny_alerted:
            return
        self.ctx.shiny_alerted, self.rare_at = True, time.time()
        self.ctx.rare_kind = "Shiny" if st.shiny else st.form or "Raro"
        self.stats.shinies += 1
        img = self.grab()
        if img is not None and st.anchor:
            self._shot = crop(img, st.anchor.rect(PHOTO)).copy()
        self.bot.tell("rare", f"✨ Apareceu um {'SHINY' if st.shiny else st.form or 'raro'}: "
                              f"{(st.enemy or '?').replace('-', ' ').title()}", self._shot)
        what = "SHINY" if st.shiny else (st.form or "").upper()
        self.log(f"✨✨✨ {what} {(st.enemy or '').replace('-', ' ').title()}! ✨✨✨")
        self.save_debug(img, "shiny")
        for _ in range(3):
            self.bot.beep()
            time.sleep(0.25)

    def _settle_hp(self, st: BattleState) -> None:
        """A barra de HP anima depois do golpe: espera parar antes de decidir a captura."""
        for _ in range(4):
            time.sleep(0.35)
            again = self._reread(want_moves=False)
            hp = again.enemy_hp if again is not None else None
            if hp is None or abs(hp - st.enemy_hp) < 0.02:
                break
            st.enemy_hp = hp

    def _rare_vote(self, st: BattleState) -> None:
        """O “S” dourado só conta com a batalha pronta: na abertura há brilhos na tela."""
        if st.buttons_ready:
            self.ctx.shiny_votes.append(bool(st.shiny))
        self.ctx.form_heard = self.ctx.form_heard or st.form

    def _title_form(self, st: BattleState) -> str:
        """A forma especial lida no título, se ela se confirma. Uma leitura só pode ser engano: em 28/12 o nome da
        jogadora virou forma, e um Mankey comum gastou bola (RN-024)."""
        ctx = self.ctx
        heard, ctx.form_heard = st.form or ctx.form_heard, ""
        if not heard or heard in ctx.form_denied:
            return ""
        img = self.grab()
        if img is None or self.reader.confirms_form(img, heard):
            return heard
        ctx.form_denied.append(heard)
        self.trace(f"título: “{heard}” foi engano de leitura, não é forma especial")
        return ""

    def _settle_rare(self, st: BattleState) -> None:
        """Antes do 1º golpe: junta “S” dourado, título e chat. Nada ataca antes disto (RN-024)."""
        ctx = self.ctx
        votes = ctx.shiny_votes
        if ctx.turns == 0:
            votes.append(bool(st.shiny))
            for _ in range(3):
                if len(votes) >= 2:
                    break
                time.sleep(0.2)
                again = self._reread(want_moves=False)
                if again is not None:
                    votes.append(bool(again.shiny))
                    ctx.form_heard = ctx.form_heard or again.form
            looked = len(votes)
            for _ in range(3):                       # um “S” visto uma vez só: olha de novo antes de acreditar
                if sum(votes) != 1:
                    break
                time.sleep(0.2)
                again = self._reread(want_moves=False)
                if again is not None:
                    votes.append(bool(again.shiny))
            if sum(votes) == 1 and len(votes) == looked:      # não deu para olhar: na dúvida, é shiny
                votes.append(True)
            ctx.form = ctx.form or self._title_form(st)
            self.bot.rares.finish_reading(1.5)
            self.bot.rares.check()
            ctx.form = ctx.form or self.bot.rares.unnamed_rare(st.enemy, ctx.started)
            known = sum(votes) >= 2 or ctx.form or ctx.announced      # raro já confirmado não ensina o normal
            if not known and self._odd_look(st):
                ctx.form = "Raro"
                self.log(f"✨ este {st.enemy.replace('-', ' ').title()} tem um desenho diferente do normal")
        form, _, who = ctx.announced.partition(" ")
        said = self.reader.data.find_pokemon(who) if who else None
        # anúncio de agora vale mesmo se o título foi mal lido; um que pode ser antigo, só se a espécie bater
        if form and (said == st.enemy or not ctx.announced_old):
            ctx.form = ctx.form or form
            st.enemy = st.enemy or said
        ctx.form = ctx.form or self._title_form(st)
        st.form = ctx.form
        st.shiny = sum(votes) >= 2 or st.form.lower() == "shiny"
        if ctx.turns == 0:
            self._record(st)

    def _apply_triage(self, st: BattleState) -> None:
        """Só pergunta à IA quando a leitura deixou dúvida (espécie ou tipo de encontro)."""
        ctx = self.ctx
        doubt = not st.enemy or st.encounter == "unknown"
        if doubt and ctx.turns == 0 and not ctx.triage_requested:
            img = self.grab()
            if img is not None and self.vision.submit("battle", self.encounter_id, make_battle_job(img, st)):
                ctx.triage_requested = True
                wait_until = time.time() + self.cfg.vision.battle_wait_s
                while (time.time() < wait_until and not self.bot.stopping
                       and self.vision.busy("battle", self.encounter_id)):
                    time.sleep(0.2)
                self.progress_at = time.time()         # esperar a IA não é a batalha parada
        if ctx.triage_requested and ctx.triage_vision is None:
            out = self.vision.take("battle", self.encounter_id)
            if out is not None and out.ok:
                ctx.triage_vision = out.value
        vis = ctx.triage_vision
        if vis is None:
            return
        tri = merge(st, vis, self.reader.data.find_pokemon, self.cfg.vision.min_confidence)
        if ctx.triage is None:
            self.trace(f"🧠 na dúvida, a IA disse: {tri.species or '?'} ({tri.species_source}), shiny {tri.shiny} "
                       f"({tri.shiny_source}), encontro {tri.encounter} {'; '.join(tri.divergences)}")
        ctx.triage = tri
        if tri.species and not st.enemy:
            st.enemy = tri.species
            ctx.enemy = ctx.enemy or tri.species
        if tri.shiny is not False:             # “talvez” da IA também conta: o pior caso é gastar bolas
            st.shiny = True
        if st.encounter == "unknown" and tri.encounter != "unknown":
            st.encounter = tri.encounter

    def choose(self, what: str, a, index: int = 0) -> bool:
        """Aperta um botão da batalha: pelo teclado, que não mexe em nada na tela; se não pegar, com um clique (RN-137).

        O mesmo número quer dizer coisas diferentes com o painel aberto e fechado, por isso ele é conferido antes."""
        point = self.reader.click_point(a, what, index)
        img = self.grab() if self.win.background and self._deaf < 3 else None
        if img is None:
            return self.press(point, a)
        opened, inside = panel_open(img, a), what in ("move", "party")
        if opened and not inside:                   # sai do painel que está aberto para chegar ao menu
            opened = not self._key(PANEL_BACK, a) or (img := self.grab()) is None or panel_open(img, a)
        if opened is inside and self._key(str(index + 1) if inside else MENU_KEYS[what], a):
            self._deaf = 0
            return True
        img = self.grab()
        if img is None or not self.reader.finder.quick(img) or self.bot.dialogs.asking(img):
            return False                            # a batalha fechou ou há uma janela por cima
        self._deaf += 1
        return self.press(point, a)

    def _key(self, key: str, a) -> bool:
        return self._reacts(lambda: self.win.hold(key, 0.07), a)

    def press(self, point: tuple[int, int], a) -> bool:
        """Clica no painel da batalha. False = o jogo não reagiu."""
        ok = self._reacts(lambda: self.win.click(*point), a)
        self.win.landed(ok)
        return ok

    def _reacts(self, act, a) -> bool:
        """Faz `act` e confere se o jogo reagiu (o painel muda ou vem uma mensagem)."""
        area = a.rect(L.PANEL_TITLE)                # o título: o resto do painel já muda só de passar o mouse
        img = self.grab()
        before = None if img is None else crop(img, area)
        said = None if img is None else crop(img, a.rect(L.MESSAGE))
        if said is not None and not message_box_visible(said):
            said = None                             # uma mensagem que já estava na tela não é resposta à jogada
        act()
        t_end, ok = time.time() + 3.0, before is None
        while not ok and time.time() < t_end:
            time.sleep(0.15)
            img = self.grab()
            if img is not None and self.bot.dialogs.asking(img):
                return False                    # abriu uma janela por cima: a jogada não chegou ao jogo
            now = None if img is None else crop(img, a.rect(L.MESSAGE))
            ok = img is None or not same_picture(before, crop(img, area), 0.03) or \
                (message_box_visible(now) and (said is None or not same_picture(said, now)))
        return ok

    def _execute(self, act: Action, st: BattleState) -> bool:
        """Faz a jogada. False = o clique não teve efeito."""
        a = st.anchor
        if act.kind == "attack":
            if not self.choose("move", a, act.index):
                return False
            self.ctx.turns += 1
            if not any(m.index == act.index and m.move and not m.move.is_damaging for m in st.moves):
                self.ctx.move_now = (self.ctx.active_slot, act.index)
                self.bot.team.attacked(self.ctx.active_slot)
            self.ctx.used_moves[act.index] = self.ctx.used_moves.get(act.index, 0) + 1
        elif act.kind == "run":
            if not self.choose("run", a):
                return False
            self.ctx.result = "fugiu"
            self.ctx.turns += 1
            if act.no_pp and not self.bot.trips.ask("pokecenter", "acabou o PP"):
                self.bot.rest("ninguém da equipe tem PP para atacar, e não há item de PP")
        elif act.kind in ("ball", "item"):
            if not self.bag.throw_ball(act, st):
                return False
        elif act.kind in ("heal", "restore_pp"):
            self.bag.use(act, st)
        elif act.kind == "switch":
            return self._switch(act, a)
        elif act.kind == "pause":
            self.attention_pause(act.reason, resume=False)
        time.sleep(random.uniform(0.3, 0.6))
        return True

    def _switch(self, act: Action, a) -> bool:
        """Troca por escolha do bot (RN-015). False = não trocou; a jogada não conta."""
        if act.no_pp:
            self.bot.team.drained.add(self.ctx.active_slot)
        if not self.choose("pokemon", a):
            return False
        time.sleep(0.4)
        img = self.grab()
        slots = [] if img is None else party_slots(img, a)
        if act.index >= len(slots) or not slots[act.index]["bright"]:      # apagado: o jogo não deixa entrar
            self.ctx.left.add(act.index)
            self.ctx.may_return.discard(act.index)
            self.choose("fight", a)
            return False
        if not self.choose("party", a, act.index):
            return False
        self.log(f"🔁 {act.reason}")
        self._entered(act.index)
        return True

    def _entered(self, slot: int) -> None:
        """Outro em campo: o nome e os golpes do anterior não valem mais."""
        self.ctx.left.add(self.ctx.active_slot)
        self.ctx.may_return.discard(slot)            # já voltou: é uma vez só
        self.ctx.active_slot, self.ctx.own, self.ctx.own_level = slot, None, None
        self.ctx.used_moves.clear()
        self.ctx.unread_turns = 0
        self.ctx.turns += 1
        time.sleep(random.uniform(0.3, 0.6))

    def replace(self, img, st: BattleState) -> None:
        """O Pokémon dela caiu e a lista está aberta: entra o mais saudável que ainda tem PP."""
        slots = party_slots(img, st.anchor)
        ok = [s for s in slots if s["occupied"] and s["bright"]]
        if not ok:
            self.bot.rest("nenhum Pokémon está de pé para lutar")
            return
        team = party_hp(img)
        c = self.ctx
        c.helpers, c.mates = self.bot.team.helpers(), self.bot.team.mates()
        # quem tem PP primeiro, e entre eles quem combina melhor com o adversário
        best = max((s["slot"] for s in ok), key=lambda i: (
            i not in self.bot.team.drained, self.brain.mate_score(i, team[i] or 0.0, c, st.enemy or c.enemy), -i))
        self.trace(f"🔁 trocando para o slot {best + 1}")
        if self.choose("party", st.anchor, best):
            self._entered(best)
            self.progress_at = time.time()
        time.sleep(0.8)
