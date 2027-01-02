"""As janelas que o jogo abre no mapa e travam a caminhada: aprender golpe, evolução e convites (RN-130)."""
from __future__ import annotations

import time

from ..ai.question import decide, make_question_job
from ..brain.moves import choose_forget, worth_forgetting
from ..gamedata import get_data
from ..vision.battle import crop
from ..vision.dialogs import LearnMoveDialog, QuestionDialog, asks_yes_no, dialog_window, read_dialog
from ..vision.hud import zoom
from ..vision.motion import same_picture
from .part import Part


def _keeper(move: str) -> bool:
    """False Swipe: entra sempre, então não é recusado por uma leitura incompleta (RN-157)."""
    m = get_data().find_move(move)
    return m is not None and m.name == "false-swipe"


class Dialogs(Part):
    def __init__(self, bot):
        super().__init__(bot)
        self.due = False                 # acabou uma batalha: conferir se ficou alguma aberta
        self.clear_at = 0.0              # última vez que se leu o meio da tela e não havia janela
        self._pick: tuple[str, str | None] | None = None         # (golpe novo, o que sai) já decidido
        self._tries = 0                  # respostas dadas à mesma janela sem ela sumir
        self._answered = ("", "")        # (pergunta, resposta) da janela aberta: não consulta a IA de novo
        self._misses = 0                 # leituras seguidas sem entender a janela que a cor mostra
        self._not_asking = 0.0           # parecia uma pergunta e não era: até quando não olhar de novo
        self._evolving = 0.0             # desde quando a tela de evolução está aberta

    def asking(self, img) -> bool:
        """Há uma janela com No e Yes aberta? Pela cor dos botões, na imagem que já foi capturada (RN-139)."""
        return time.time() >= self._not_asking and asks_yes_no(img)

    def check(self, img=None) -> bool:
        """Responde às janelas que travam a caminhada: aprender golpe (e a confirmação), evolução e convites.

        Emenda uma na outra sem voltar a andar. True = havia uma janela."""
        found = False
        for _ in range(6):
            img = img if img is not None else self.grab()
            heard: list[str] = []
            d = None if img is None else read_dialog(img, heard)
            if isinstance(d, QuestionDialog) and (d.personal or not (d.evolution or d.rare)):
                self.bot.contacts.window(d.text, True, d.invite)
            elif d is None and heard:
                self.bot.contacts.window(heard[0], False)
            if d is not None and isinstance(d, QuestionDialog) and d.notice and not self.bot.battle.active:
                d = None                            # no mapa, um “Ok” solto pode ser só parte do cenário
            if d is None:
                self._tries, self._evolving, self._pick, self._answered = 0, 0.0, None, ("", "")
                self.clear_at = time.time()
                if not found and img is not None and self.asking(img):
                    self._misses += 1
                    if self._misses < 4:            # ainda abrindo: fica parado e lê de novo já
                        time.sleep(0.2)
                        return True
                    self._not_asking = time.time() + 25
                self._misses = 0
                return found
            found = True
            self.stats.state = "respondendo ao jogo"
            self._tries += 1
            if self._tries > 12:
                self._tries = 0
                self.attention_pause("uma janela do jogo não fecha", img)
                return True
            go_on = self._answer_learn(d, img) if isinstance(d, LearnMoveDialog) else self._answer_question(d, img)
            if not go_on or self.bot.should_stop():
                return True
            img = None
        return found

    def _click(self, pt: tuple[int, int]) -> bool:
        """Clica num botão e espera a janela reagir (até 1,5 s)."""
        img = self.grab()
        x, y = pt
        k = 1.0 if img is None else zoom(img)
        area = (int(x - 330 * k), int(y - 260 * k), int(x + 330 * k), int(y + 120 * k))
        before = None if img is None else crop(img, area)
        self.win.click(*pt)
        t_end = time.time() + 1.5
        while before is not None and time.time() < t_end:
            time.sleep(0.15)
            img = self.grab()
            if img is not None and not same_picture(before, crop(img, area), 0.03):
                self.win.landed(True)
                time.sleep(0.2)                     # a animação da janela terminando
                return True
        self.win.landed(False)
        return True

    def _type_and_enter(self, text: str) -> bool:
        """Digita texto e pressiona Enter para responder caixas de input do jogo."""
        for char in text.lower():
            if char.isalpha():
                self.win.key_down(char)
                self.win.key_up(char)
            elif char.isdigit():
                vk = ord(char) - 32 if char != "0" else 0x30
                sc = 0x0B if char == "0" else ord(char) - 0x1F
                self.win.key_down(str(int(char)))
                self.win.key_up(str(int(char)))
            elif char == " ":
                self.win.key_down("space")
                self.win.key_up("space")
            elif char == ".":
                self.win.key_down(".")
                self.win.key_up(".")
            elif char == ",":
                self.win.key_down(",")
                self.win.key_up(",")
            elif char == "-":
                self.win.key_down("-")
                self.win.key_up("-")
        self.win.hold("enter", 0.07)
        time.sleep(0.3)
        return True

    def _answer_learn(self, d: LearnMoveDialog, img) -> bool:
        mode, new = self.cfg.learn_moves, d.new_move
        if mode == "pause":
            self.attention_pause("um Pokémon quer aprender um golpe: escolha no jogo", img, resume=False)
            return False
        if d.confirm:
            sure = self._sure(d)
            if sure and d.forgetting:
                self.bot.team.forget()              # golpes novos: lê a ficha de novo depois
            pt = d.yes if sure else d.no
            return self._click(pt) if pt else self._wait(img, "um golpe novo")
        if not new or not d.skip:
            return self._wait(img, "um golpe novo")
        if self._pick is None or self._pick[0] != new:
            if mode == "smart" and len(d.forget) < 4 and (self._tries < 4 or not d.forget and _keeper(new)):
                time.sleep(0.4)                     # leitura incompleta: olha de novo antes de decidir
                return True
            forget, why = self._choose(d)
            self.log(f"📘 {d.pokemon or '?'} quer aprender {new}: {why}")
            self._pick = (new, forget)
        return self._click(d.forget.get(self._pick[1], d.skip))

    def _choose(self, d: LearnMoveDialog) -> tuple[str | None, str]:
        """(golpe que sai ou None, por quê), com os atributos de quem vai aprender (RN-012)."""
        who, cur = d.pokemon or self.bot.battle.ctx.own, list(d.forget)
        if self.cfg.learn_moves == "skip":
            return None, "não aprende (opção em Batalha)"
        if len(cur) < 4 and not _keeper(d.new_move):
            return None, "não li os quatro golpes: fica com os atuais"
        team = self.bot.team
        return choose_forget(who, cur, d.new_move, team.attack_of(who, cur), team.locked(who, cur, self.grab()))

    def _sure(self, d: LearnMoveDialog) -> bool:
        """“Are you sure...?”: confirma só o que já foi decidido; sem decisão guardada, faz a conta de novo."""
        if self._pick and self._pick[0] == d.new_move:
            return self._pick[1] == (d.forgetting or None)
        if d.forgetting and len(d.forget) < 4:      # os outros três não estão à vista
            who = d.pokemon or self.bot.battle.ctx.own
            team, old = self.bot.team, [d.forgetting]
            return self.cfg.learn_moves == "smart" and worth_forgetting(
                who, d.forgetting, d.new_move, team.attack_of(who, old), team.locked(who, old, self.grab()))
        return self._choose(d)[0] == (d.forgetting or None)

    def _leave(self) -> bool:
        """Identificada junto com os outros contatos (RN-171): fica aberta como está, e a caça espera ela sair."""
        self.stats.state = "janela do jogo aberta"
        self._tries, self.due = 0, True
        b = self.bot.battle
        b.progress_at = time.time()
        b.forget_timers()
        time.sleep(2.0)
        return False

    def _answer_question(self, d, img) -> bool:
        if d.personal and not d.no:
            return self._leave()
        if d.personal:
            answer = self._ask_ai(d, img)
            if self.bot.should_stop():
                return False
            if answer == "skip":
                return self._leave()
            if answer == "reply":
                self.log(f"🧠 resposta textual necessária: {d.text[:120]}")
                return self._type_and_enter(answer)
            if answer == "solve":
                self.log(f"🧠 captcha visual resolvido: {d.text[:120]}")
                return self._click(d.yes)
            return self._click(d.yes if answer == "yes" else d.no)
        if d.rare:
            self.log(f"✨ o jogo avisou de um Pokémon raro: {d.text[:120]}")
            if self._tries == 1:
                self.save_debug(img, "raro")
            self.bot.rares.rare_notice(d.rare)
            return self._click(d.yes)
        if d.invite and self.cfg.safety.decline_invites:
            self.log("🚫 convite de outro jogador recusado")
            self.trace(f"   li: {d.text[:160]!r}")
            return self._click(d.no)
        if not d.evolution and not d.invite:
            if not d.no:                            # aviso só com “Ok”: não há o que escolher
                self.trace(f"   li: {d.text[:160]!r}: Ok")
                return self._click(d.yes)
            answer = self._ask_ai(d, img)
            if self.bot.should_stop():
                return False
            if answer == "skip":
                return self._click(d.yes)
            return self._click(d.yes if answer == "yes" else d.no)
        if not d.evolution:                         # convite com a recusa desligada
            return self._click(d.no)
        if not self._evolving:
            self._evolving = time.time()
            self.trace(f"   li: {d.text!r}")
            if d.no:
                self.log("🧬 um Pokémon quer evoluir: " + {"yes": "deixo", "no": "não deixo"}.get(
                    self.cfg.evolve, "é com você"))
            elif not d.yes:
                self.save_debug(img, "evolucao")   # tela que ainda não conheço
        if self.cfg.evolve == "pause" and (d.no or not d.yes):
            self.attention_pause("um Pokémon quer evoluir: escolha no jogo", img, resume=False)
            return False
        pt = d.no if self.cfg.evolve == "no" and d.no else d.yes       # o aviso só tem “Ok”
        if pt:
            return self._click(pt)
        self._tries -= 1                     # animação, sem botão: espera sem gastar tentativa
        return self._wait(img, "a evolução", 25)

    def _ask_ai(self, d, img) -> str:
        """Pergunta que o bot não conhece: a IA local escolhe (RN-138). Sem IA, responde No e segue."""
        if self._answered[0] == d.text:
            return self._answered[1]
        said = self.ask_ai("question", make_question_job(dialog_window(img), d.text))
        answer = decide(said, d.text)
        self._answered = (d.text, answer)
        self.trace(f"   li: {d.text[:160]!r}; IA: {said}")
        self.save_debug(img, "pergunta")
        self.log(f"🧠 o jogo fez uma pergunta: respondi {'Yes' if answer == 'yes' else 'No' if answer == 'no' else answer}"
                 + (f" ({said.reason})" if said is not None and said.reason else ""))
        return answer

    def _wait(self, img, what: str, limit: float = 0.0) -> bool:
        if limit and time.time() - self._evolving > limit:
            self.attention_pause(f"não sei responder à janela sobre {what}: escolha no jogo", img)
            return False
        time.sleep(0.6)
        return True
