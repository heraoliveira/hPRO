"""Decisor por regras: escolhe golpe pelo dano esperado, captura, foge, troca, cura."""
from __future__ import annotations

from ..config import Config
from ..gamedata import FALSE_SWIPE_MOVES, SLEEP_MOVES, Move, get_data, slug
from ..items import estimate_max_hp
from ..vision.battle import BattleState, MoveSlot
from .base import Action, BattleContext, Mate
from .damage import CRITICAL, PENALTY, damage, fitness

ALIVE = 0.12                      # com menos HP que isso, quem entra cai no primeiro golpe
SPARES = 8                        # False Swipes por captura, no máximo
REFUSED = 2                       # o jogo não aceitou o golpe tantas vezes: não insiste nele nesta batalha


class RuleBrain:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.data = get_data()

    # ------------------------------------------------------------------ helpers
    def _names(self, items: list[str]) -> set[str]:
        out = set()
        for n in items:
            hit = self.data.find_pokemon(n, cutoff=0.8)
            out.add(hit or slug(n))
        return out

    def wants_catch(self, enemy: str | None, caught: bool | None = None) -> bool:
        """Alvo da lista sempre; 'não capturado' segue a marca do próprio jogo (pokébola sob o nível).

        `caught` vem da tela (RN-021); só quando a marca não pôde ser lida vale a lista 'Já tenho'."""
        c = self.cfg.catch
        if not c.enabled or not enemy:
            return False
        if enemy in self._names(c.targets):
            return True
        if not c.catch_uncaught:
            return False
        if caught is not None:
            return not caught
        return enemy not in self._names(c.owned)

    def expected_damage(self, m: MoveSlot, state: BattleState) -> float:
        return self._damage(m.move, state.own, state.own_attack, state.enemy)

    def _damage(self, mv: Move | None, own: str | None, attack: tuple[int, int] | None, enemy: str | None) -> float:
        if not mv or not mv.can_ko:                          # False Swipe não vence batalha (RN-157)
            return 0.0
        eff = self.data.effectiveness(mv.type, self.data.types_of(enemy))
        stab = 1.5 if mv.type in self.data.types_of(own) else 1.0
        good = max(0.02, PENALTY.get(mv.name, 1.0))          # sem outro, melhor este do que nenhum
        return good * mv.power * eff * stab * (mv.accuracy / 100) * fitness(self.data, mv, own, attack, enemy)

    def matchup(self, slot: int, ctx: BattleContext, enemy: str | None) -> float:
        """Quanto este da equipe serve contra este adversário (RN-015): o que ele tira, dividido pelo que ele sofre.

        1 = tanto faz, ou não se sabe. O perigo vem dos tipos do adversário e dos ataques que ele já mostrou."""
        mate = ctx.mates.get(slot)
        if mate is None or not enemy:
            return 1.0
        best = self.best_hit(mate, enemy)
        mine = self.data.types_of(mate.species)
        danger = max((self.data.effectiveness(t, mine) for t in {*self.data.types_of(enemy), *ctx.enemy_hits}),
                     default=1.0)
        return min(2.5, max(0.2, best / 100)) / max(0.5, danger)

    def cannot_hit(self, slot: int, ctx: BattleContext, enemy: str | None) -> bool:
        """A ficha dele mostra que nenhum golpe com PP serve contra este adversário? (sem ficha, não se sabe)"""
        mate = ctx.mates.get(slot)
        return bool(mate and enemy) and self.best_hit(mate, enemy) <= 0

    def best_hit(self, mate: Mate, enemy: str) -> float:
        """O dano esperado do melhor golpe dele, entre os que têm PP."""
        find = self.data.find_move
        return max((self._damage(find(n), mate.species, mate.attack, enemy) for n in mate.moves), default=0.0)

    def mate_score(self, slot: int, hp: float, ctx: BattleContext, enemy: str | None) -> float:
        """Quem adormece vale menos: fica guardado para as capturas, a não ser que combine bem melhor."""
        sleeper = SLEEP_MOVES & set(ctx.helpers.get(slot, ()))
        return hp * self.matchup(slot, ctx, enemy) * (0.4 if sleeper else 1.0)

    def usable(self, state: BattleState, ctx: BattleContext) -> list[MoveSlot]:
        """Golpes com PP (o que o OCR não leu conta como se tivesse), menos os que o jogo recusou nesta batalha."""
        able = [m for m in state.moves if m.pp is None or m.pp > 0]
        free = [m for m in able if ctx.refused.get((ctx.active_slot, m.index), 0) < REFUSED]
        return free if any(self.expected_damage(m, state) > 0 for m in free) else able

    # ------------------------------------------------------------------ decisão
    def decide(self, state: BattleState, ctx: BattleContext) -> Action:
        b = self.cfg.battle
        if not state.in_battle:
            return Action("wait", reason="fora de batalha")
        # treinador, ou título ilegível: luta normal, mas não captura nem foge (RN-013, RN-025)
        unsure = state.encounter != "wild"

        self._watch_hp(state, ctx)
        enemy = state.enemy
        rare = state.shiny or (bool(state.form) and self.cfg.shiny.forms)
        # raro só não é para capturar se for mesmo de alguém: com o título ilegível, atacar poderia derrubá-lo
        if rare and self.cfg.shiny.always_catch and state.encounter != "other":
            if self.cfg.shiny.pause_instead:
                return Action("pause", reason=f"✨ {'SHINY' if state.shiny else state.form} {enemy or ''} — sua vez!")
            return self._swap_hurt(state, ctx, [], True) or self._catch(state, ctx, self.usable(state, ctx), shiny=True)
        if enemy and enemy in self._names(b.run_from) and not unsure:
            return Action("run", reason=f"{enemy} na lista de fuga")

        catching = self.wants_catch(enemy, state.caught) and not unsure
        if not catching and b.run_from_all_others and enemy and not unsure:
            return Action("run", reason="não é alvo")

        if ctx.hurry and not catching and not unsure:
            return Action("run", reason="a caminho do balcão")

        moves = self.usable(state, ctx)

        return self._heal(state, ctx, moves, catching) or self._swap_hurt(state, ctx, moves, catching) \
            or (catching and self._catch(state, ctx, moves)) \
            or self._attack(state, ctx, moves)

    def _heal(self, state: BattleState, ctx: BattleContext, moves: list[MoveSlot], catching: bool) -> Action | None:
        """Cura com item da mochila (qual, o bot escolhe na hora, pelo que tiver) — RN-014."""
        b = self.cfg.battle
        if (b.use_hp_items and not ctx.no_hp_items and ctx.hp_items_used < b.hp_items_per_battle
                and state.own_hp is not None and 0 < state.own_hp < b.potion_hp
                and not self._can_finish(state, moves, catching)):
            return Action("heal", reason=f"HP {state.own_hp:.0%}")
        return None

    def _can_finish(self, state: BattleState, moves: list[MoveSlot], catching: bool) -> bool:
        """O selvagem está quase caindo e há golpe para isso: atacar resolve mais que curar ou trocar."""
        enemy_hp = state.enemy_hp if state.enemy_hp is not None else 1.0
        return enemy_hp <= self.cfg.battle.finish_enemy_below and not catching and any(
            self.expected_damage(m, state) >= 40 for m in moves)

    def _swap_hurt(self, state: BattleState, ctx: BattleContext, moves: list[MoveSlot],
                   catching: bool) -> Action | None:
        """HP baixo e sem cura, ou o próximo golpe derruba: entra outro (RN-015)."""
        hp = state.own_hp
        if hp is None or hp <= 0 or self._can_finish(state, moves, catching):
            return None
        if hp < self.cfg.battle.switch_hp:
            return self._swap(ctx, f"HP {hp:.0%}", hp, enemy=state.enemy)
        if ctx.last_loss >= 0.1 and hp - 1.5 * ctx.last_loss <= 0:      # há golpes que crescem a cada turno
            swap = self._swap(ctx, f"HP {hp:.0%} e o próximo golpe pode derrubar", hp, enemy=state.enemy)
            if swap and self.matchup(swap.index, ctx, state.enemy) >= self.matchup(ctx.active_slot, ctx, state.enemy):
                return swap                                             # só se quem entra combina tão bem ou melhor
        return None

    @staticmethod
    def _watch_hp(state: BattleState, ctx: BattleContext) -> None:
        """Quanto o último golpe do adversário tirou do ativo."""
        slot, before = ctx.own_seen
        if state.own_hp is not None:
            same = slot == ctx.active_slot and before is not None
            ctx.last_loss = max(0.0, before - state.own_hp) if same else 0.0
            ctx.own_seen = (ctx.active_slot, state.own_hp)

    def _swap(self, ctx: BattleContext, why: str, own_hp: float = 0.0, no_pp: bool = False,
              enemy: str | None = None, to_hit: bool = False) -> Action | None:
        """Quem combina melhor com o adversário, entre os que têm HP e PP e não saíram nesta batalha. None = ninguém.

        `to_hit`: a troca é por falta de golpe, então quem entra precisa ter um que sirva contra este adversário."""
        b = self.cfg.battle
        if not b.switch_weak:
            return None
        enough = ALIVE if no_pp or to_hit else b.switch_hp
        fit = [(self.mate_score(i, hp, ctx, enemy), hp, -i) for i, hp in enumerate(ctx.team)
               if hp is not None and hp >= max(enough, own_hp + 0.15)
               and i != ctx.active_slot and i not in ctx.drained and i not in ctx.left
               and not (to_hit and self.cannot_hit(i, ctx, enemy))]
        if not fit:
            return None
        _, hp, i = max(fit)
        return Action("switch", index=-i, reason=f"{why}: entra o {-i + 1}º da equipe ({hp:.0%})", no_pp=no_pp)

    def _attack(self, state: BattleState, ctx: BattleContext, moves: list[MoveSlot]) -> Action:
        """O golpe de maior dano esperado (RN-010); sem nenhum, recupera PP ou foge (RN-011)."""
        b = self.cfg.battle
        damaging = [(self.expected_damage(m, state), m) for m in moves]
        damaging = [(d, m) for d, m in damaging if d > 0 and self._eff_ok(m, state)]
        if not damaging:
            unread = [m for m in state.moves if m.move is None]
            if unread or not state.moves:
                # nome de golpe que o OCR não entendeu não é falta de PP: lê de novo algumas vezes
                ctx.unread_turns += 1
                if ctx.unread_turns <= 4 or not unread:
                    return Action("wait", reason="golpes não lidos")
                return Action("attack", index=unread[0].index, reason=f"golpe não reconhecido: {unread[0].text}")
            empty = [m for m in state.moves if m.move and m.move.can_ko and m.pp == 0
                     and self._eff_ok(m, state)]
            if empty and b.use_pp_items and not ctx.no_pp_items:
                best = max(empty, key=lambda m: self.expected_damage(m, state))
                return Action("restore_pp", index=best.index,
                              reason=f"{best.move.name} sem PP ({len(empty)} golpe(s) vazio(s))")
            # “nada serve contra este” não é “acabou o PP”: com Spark sobrando, só o Sandslash é problema (RN-011)
            spent = not any(m.move.can_ko and m.pp != 0 for m in state.moves if m.move)
            why = "sem PP" if spent else f"nenhum golpe com PP serve contra {state.enemy or 'este'}"
            swap = self._swap(ctx, why, no_pp=spent, enemy=state.enemy, to_hit=True) if empty or ctx.left else None
            if swap:
                return swap                      # quem acabou de entrar também pode não ter golpe que sirva
            others = any(hp is not None and hp >= ALIVE and i != ctx.active_slot and i not in ctx.drained
                         for i, hp in enumerate(ctx.team))
            if spent and not others:
                return Action("run", reason="ninguém da equipe tem PP para atacar", no_pp=True)
            return Action("run", reason=f"{why}, nem os da equipe")
        ctx.unread_turns = 0
        dmg, best = max(damaging, key=lambda t: t[0])
        return Action("attack", index=best.index, reason=f"{best.move.name} ~{dmg:.0f}")

    def _eff_ok(self, m: MoveSlot, state: BattleState) -> bool:
        if not m.move:
            return False
        eff = self.data.effectiveness(m.move.type, self.data.types_of(state.enemy))
        return eff > 0

    def _catch(self, state: BattleState, ctx: BattleContext, moves: list[MoveSlot],
               shiny: bool = False) -> Action:
        c = self.cfg.catch
        max_balls = self.cfg.shiny.max_balls if shiny else c.max_balls
        if ctx.no_balls:
            if shiny:
                return Action("pause", reason="✨ shiny: nenhuma pokébola permitida na mochila")
            return Action("run", reason="sem pokébola na mochila")
        if ctx.balls_thrown >= max_balls:
            if shiny:
                return Action("pause", reason="✨ shiny: acabaram as tentativas de bola")
            return Action("run", reason="limite de bolas")
        return self._weaken(state, ctx, moves, shiny) or self._status(state, ctx, moves, shiny) \
            or self._ball(state, ctx, shiny)

    def _weaken(self, state: BattleState, ctx: BattleContext, moves: list[MoveSlot], shiny: bool) -> Action | None:
        """1) False Swipe até sobrar 1 de HP, de quem estiver em campo ou de outro da equipe (RN-157). Sem ele, tira HP
        só com golpe que não derruba nem no pior caso; sem a certeza, não ataca.

        Em raro, só False Swipe: a conta depende de números lidos na tela, e um errado custou um Arbok de Natal."""
        hp = state.enemy_hp if state.enemy_hp is not None else 1.0
        if ctx.hp_seen and ctx.weaken_turns:
            ctx.last_hit = max(ctx.last_hit, ctx.hp_seen[-1] - hp)
        ctx.hp_seen.append(hp)
        if self._can_go_lower(state, ctx, hp):
            for m in moves:
                if m.move and m.move.name in FALSE_SWIPE_MOVES and self._eff_ok(m, state):
                    ctx.spared, ctx.spare_hp = ctx.spared + 1, hp
                    return Action("attack", index=m.index, reason=f"False Swipe: deixa com 1 de HP ({hp:.0%})")
            if swap := self._bring_false_swipe(state, ctx):
                return swap
        if ctx.spared or hp <= self.cfg.catch.hp_threshold or ctx.weaken_turns >= 6 or state.enemy_status == "slp":
            return None                              # dormindo, cada turno conta: vai direto para a bola
        if shiny:
            if not ctx.no_attack_said:
                ctx.no_attack_said = True
                ctx.notes.append("raro: não uso golpe que tira HP, só sono ou paralisia e a bola")
            return None
        if ctx.last_hit and hp - ctx.last_hit * 1.25 <= 0.04:
            return None                              # o golpe anterior já mostrou quanto tira
        safe, unsafe = [], []
        for m in moves:
            if not m.move or not m.move.is_damaging:
                continue
            d = damage(self.data, m.move, state.own, state.own_level, state.enemy, state.enemy_level)
            worst = None if d is None else d.most * CRITICAL
            if worst is None or hp - worst <= 0.05:
                unsafe.append(m.move.name)
            elif d.least >= 0.02:
                safe.append((d.least, m))
        if not safe:
            if unsafe and not ctx.no_attack_said:
                ctx.no_attack_said = True
                ctx.notes.append("não ataco: " + (
                    f"no nível {state.own_level}, qualquer golpe pode derrubar este nível {state.enemy_level}"
                    if state.own_level and state.enemy_level else "não consegui ler os níveis"))
            return None
        ctx.weaken_turns += 1
        d, m = max(safe, key=lambda t: t[0])
        return Action("attack", index=m.index, reason=f"enfraquecer sem derrubar ({hp:.0%}, tira ~{d:.0%})")

    def _can_go_lower(self, state: BattleState, ctx: BattleContext, hp: float) -> bool:
        """Ainda há o que o False Swipe tirar? Não, com 1 de HP: pela conta do HP dele, ou porque dois seguidos não
        mexeram na barra (o primeiro pode ter falhado)."""
        if ctx.spare_hp is not None:
            ctx.spare_stuck = ctx.spare_stuck + 1 if ctx.spare_hp - hp < 0.01 else 0
            ctx.spare_hp = None
        base = self.data.pokemon.get(state.enemy or "", {}).get("hp")
        most = estimate_max_hp(state.enemy, state.enemy_level, base) if state.enemy_level and base else 0
        return hp > max(0.03, 1.5 / most if most else 0.0) and ctx.spare_stuck < 2 and ctx.spared < SPARES

    def _bring_false_swipe(self, state: BattleState, ctx: BattleContext) -> Action | None:
        """Outro da equipe tem False Swipe: entra, bate, e quem saiu pode voltar uma vez para adormecer (RN-157)."""
        types = self.data.types_of(state.enemy)
        for i, names in ctx.helpers.items():
            spare = [self.data.find_move(n) for n in names if n in FALSE_SWIPE_MOVES]
            if (spare and i != ctx.active_slot and i not in ctx.left and i < len(ctx.team)
                    and (ctx.team[i] or 0.0) >= max(0.2, self.cfg.battle.switch_hp)
                    and self.data.effectiveness(spare[0].type, types) > 0):
                ctx.may_return.add(ctx.active_slot)
                return Action("switch", index=i, reason=f"captura: entra o {i + 1}º da equipe, que tem False Swipe")
        return None

    def _status(self, state: BattleState, ctx: BattleContext, moves: list[MoveSlot], shiny: bool) -> Action | None:
        """2) Sono é o que mais ajuda; depois, paralisia. Se outro da equipe tem um melhor, ele entra."""
        if not (self.cfg.catch.use_status or shiny) or state.enemy_status or ctx.status_tries >= 5:
            return None
        types = self.data.types_of(state.enemy)
        mine = [(self.data.status_value(m.move.name, types), m) for m in moves if m.move and not m.move.is_damaging]
        value, best = max(mine, key=lambda t: t[0], default=(0.0, None))
        others = [(max(self.data.status_value(n, types) for n in names), -i) for i, names in ctx.helpers.items()
                  if names and i != ctx.active_slot and (i not in ctx.left or i in ctx.may_return)
                  and i < len(ctx.team) and (ctx.team[i] or 0.0) >= max(0.2, self.cfg.battle.switch_hp)]
        theirs, slot = max(others, default=(0.0, 0))
        if theirs >= value + 60:                     # sono em vez de paralisia (ou de nada): vale o turno da troca
            return Action("switch", index=-slot, reason=f"captura: entra o {-slot + 1}º da equipe, que tem golpe de "
                                                        f"{'sono' if theirs >= 200 else 'paralisia'}")
        if not value:
            return None
        ctx.status_tries += 1
        return Action("attack", index=best.index, reason=f"status: {best.move.name}")

    @staticmethod
    def _ball(state: BattleState, ctx: BattleContext, shiny: bool) -> Action:
        hp = state.enemy_hp if state.enemy_hp is not None else 1.0
        ctx.balls_thrown += 1
        how = {"slp": ", dormindo", "par": ", paralisado"}.get(state.enemy_status, "")
        return Action("ball", item="shiny" if shiny else "",
                      reason=f"{'✨ shiny ' if shiny else ''}captura (HP {hp:.0%}{how})")
