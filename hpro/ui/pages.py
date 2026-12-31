"""As páginas de opções do HUD. Cada opção do config.yaml aparece aqui uma única vez (RN-052)."""
from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from ..config import MODES, READY
from ..pokemon_catalog import pokemon_catalog
from . import choices as ch
from .fields import (
    BoolField,
    ChoiceField,
    ClockField,
    Field,
    ModeField,
    NumberField,
    PathField,
    PercentField,
    PickerField,
    ShopField,
    ZoneField,
    pokemon_summary,
)
from .robot_card import DiscordCard, TelegramCard
from .theme import C
from .window import put, wrap


class OptionPages:
    """Monta as páginas e guarda os campos: {chave do config: campo}."""

    def __init__(self, app, parent):
        self.app = app
        self.fields: dict[str, Field] = {}
        self.bars: list[tuple[ttk.Frame, ttk.Frame]] = []       # (parada, gravando)
        self.frames = {}
        for key, page in (("hunt", self._page_hunt), ("catch", self._page_catch), ("battle", self._page_battle),
                          ("trips", self._page_trips), ("alerts", self._page_alerts), ("setup", self._page_setup)):
            self.frames[key] = ttk.Frame(parent)
            page(self.frames[key])

    def recording(self, on: bool) -> None:
        """Gravando a zona ou um trajeto: só o que faz sentido agora."""
        for idle, busy in self.bars:
            (idle if on else busy).grid_remove()
            (busy if on else idle).grid()

    def show_mode(self, mode: str) -> None:
        put(self.mode_note, text="" if mode == "walk" else
            "Deixe a vara de pesca no atalho 1 do jogo. Em Pintar, marque cada ponto de pesca com o lado da água."
            if mode in READY else
            f"A caça {MODES[mode]} ainda não está pronta para usar. Dá para fotografar e pintar a zona dela.")

    def show_trips(self, text: str) -> None:
        put(self.trip_state, text=text)

    def _header(self, page, title: str, hint: str) -> None:
        ttk.Label(page, text=title, style="Page.TLabel").pack(anchor="w", pady=(4, 0))
        ttk.Label(page, text=hint, style="PageHint.TLabel").pack(anchor="w", pady=(2, 14))

    def _card(self, page, title: str, hint: str = "") -> ttk.Frame:
        card = ttk.Frame(page, style="Round.TFrame", padding=(22, 18))
        card.pack(fill="x", pady=(0, 14))
        ttk.Label(card, text=title, style="CardTitle.TLabel").grid(row=0, column=0, columnspan=2, sticky="w")
        if hint:
            lbl = ttk.Label(card, text=hint, style="Hint.TLabel", justify="left")
            lbl.grid(row=1, column=0, columnspan=2, sticky="we", pady=(4, 0))
            wrap(lbl)
        card.columnconfigure(0, weight=1)
        card._row = 2  # type: ignore[attr-defined]
        return card

    def _row(self, card, label: str, key: str, field: Field, help: str = "") -> Field:
        """Uma opção por linha: o que é à esquerda, o controle à direita, um fio separando da anterior."""
        r = card._row
        if r > 2:
            tk.Frame(card, bg=C["line"], height=1).grid(row=r, column=0, columnspan=2, sticky="we")
        cell = ttk.Frame(card, style="Card.TFrame")
        cell.grid(row=r + 1, column=0, sticky="we", pady=10, padx=(0, 24))
        for text, style in ((label, "Card.TLabel"), (help, "Hint.TLabel")):
            if text:
                lbl = ttk.Label(cell, text=text, style=style, justify="left")
                lbl.pack(fill="x")
                wrap(lbl)
        field.widget.grid(row=r + 1, column=1, sticky="e", pady=10)
        card._row = r + 2
        self.fields[key] = field
        return field

    def _check(self, card, text: str, key: str, help: str = "") -> None:
        self._row(card, text, key, BoolField(card), help)

    def _buttons(self, card, *buttons: tuple[str, Callable[[], None]]) -> ttk.Frame:
        bar = ttk.Frame(card, style="Card.TFrame")
        bar.grid(row=card._row, column=0, columnspan=2, sticky="w", pady=(8, 2))
        for text, cmd in buttons:
            ttk.Button(bar, text=text, command=cmd, takefocus=False).pack(side="left", padx=(0, 10))
        card._row += 1
        return bar

    def _pokemon(self, card, label: str, key: str, title: str, help: str = "",
                 can_edit: Callable[[], bool] = lambda: True) -> None:
        self._row(card, label, key, PickerField(card, self.app, title, pokemon_catalog, True, pokemon_summary,
                                                hint="Digite parte do nome (ex.: “pika”). Clique para marcar; "
                                                     "a lista tem só espécies que existem no jogo.",
                                                can_edit=can_edit, noun="Pokémon"), help)

    def _balls(self, card, sect: str, help: str = "") -> None:
        """Bolas permitidas (várias) + ordem de uso. Vale para captura e shiny (RN-026)."""
        self._row(card, "Pokébolas permitidas", f"{sect}.balls",
                  PickerField(card, self.app, "Pokébolas permitidas", ch.ball_options, True,
                              lambda v: ch.summarize(v, "Qualquer uma da mochila", 2),
                              hint="Marque as bolas que o bot pode usar. Nenhuma marcada = qualquer uma da "
                                   "mochila, menos Master, Cherish e Beast (essas só se você marcar).",
                              noun="bolas"), help)
        self._row(card, "Ordem de uso", f"{sect}.ball_order", ChoiceField(card, ch.BALL_ORDER, 44))

    def _page_hunt(self, p) -> None:
        self._header(p, "🎯  Caça", "Como e onde caçar, quando descansar e quando parar.")
        c = self._card(p, "Zona de caça", "Fotografe o lugar andando por ele e pinte de verde onde ela vai caçar. "
                                          "O verde é uma cerca: ela percorre ele todo e não sai de lá.")
        self._row(c, "Tipo de caça", "hunt_mode", ModeField(c, self.app, ch.HUNT_MODES), "cada tipo guarda a sua zona")
        self._row(c, "Zona", "zone", ZoneField(c, self.app))
        self.mode_note = ttk.Label(c, style="Hint.TLabel", justify="left")
        self.mode_note.grid(row=c._row, column=0, columnspan=2, sticky="we")
        wrap(self.mode_note)
        c._row += 1
        self._recorder(c, ("📷  Fotografar lugar novo", self.app.maps.new_photo),
                       ("🖌  Pintar", self.app.maps.edit), ("🚶  Marcar andando", self.app.maps.mark))

        c = self._card(p, "Descanso")
        self._check(c, "Ficar parada um pouco entre as batalhas", "rest.enabled",
                    "a cada 10 a 30 batalhas, de 1 a 3 min sem o hPRO mandar nada ao jogo; os dois são sorteados")

        c = self._card(p, "Parar sozinho", "0 = sem limite.")
        self._row(c, "Depois de quantas batalhas", "safety.max_battles", NumberField(c, 0, 100000, 50))
        self._row(c, "Depois de quantos minutos", "safety.max_minutes", NumberField(c, 0, 10000, 15))
        self._row(c, "Às (hora)", "safety.stop_at", ClockField(c), "ex.: 22:30. Vale uma vez; vazio = não parar")

    def _recorder(self, card, *buttons: tuple[str, Callable[[], None]]) -> None:
        """Botões que, durante uma gravação, dão lugar a um só: Concluir."""
        idle = self._buttons(card, *buttons)
        card._row -= 1
        busy = self._buttons(card, ("⏹  Concluir gravação", self.app.maps.finish))
        busy.grid_remove()
        self.bars.append((idle, busy))

    def _page_catch(self, p) -> None:
        self._header(p, "🔴  Captura", "Quem capturar, com que bolas, e o que muda quando aparece um raro.")
        c = self._card(p, "Pokémon comuns")
        self._check(c, "Capturar Pokémon", "catch.enabled")
        self._pokemon(c, "Quero capturar", "catch.targets", "Pokémon para capturar")
        self._check(c, "E todo Pokémon que ainda não tenho", "catch.catch_uncaught",
                    "quem diz é o jogo: a pokébola que aparece embaixo do nível")
        self._pokemon(c, "Já tenho", "catch.owned", "Pokémon que já tenho", "preenchida sozinha",
                      can_edit=self.app.owned_editable)
        self._balls(c, "catch")
        self._row(c, "Máximo de bolas por batalha", "catch.max_balls", NumberField(c, 1, 99))
        self._check(c, "Paralisar/adormecer antes de jogar a bola", "catch.use_status",
                    "só nas capturas comuns; os raros têm a deles, logo abaixo")

        c = self._card(p, "✨  Shiny e raros", "Antes do primeiro golpe o bot confere o “S” dourado, o título e o "
                                               "anúncio no chat. Um shiny nunca é derrubado.")
        self._check(c, "Sempre capturar shiny (mesmo se estiver na lista de fuga)", "shiny.always_catch")
        self._check(c, "Tratar formas de evento como shiny (ex.: Christmas)", "shiny.forms")
        self._balls(c, "shiny")
        self._check(c, "Paralisar/adormecer antes de jogar a bola", "shiny.use_status", "só nos shinies e raros")
        self._buttons(c, ("🖼  Ver os encontros guardados", self.app.open_album))

    def _page_trips(self, p) -> None:
        self._header(p, "🏥  Pokécenter e Pokémart", "Quando ir curar a equipe, quando ir às compras e o que trazer.")
        maps = self.app.maps
        c = self._card(p, "Trajetos", "Leve-a uma vez da zona de caça até o balcão e de volta: o hPRO guarda o caminho "
                                      "e repete quando precisar. Se a volta é pelo mesmo caminho, conclua no "
                                      "balcão: grave só a ida. Batalha no caminho não atrapalha. Cada zona de caça "
                                      "tem os seus.")
        self._check(c, "Ir sozinha quando precisar", "trips.enabled")
        self.trip_state = ttk.Label(c, style="Hint.TLabel", justify="left")
        self.trip_state.grid(row=c._row, column=0, columnspan=2, sticky="we", pady=(4, 0))
        c._row += 1

        c = self._card(p, "🏥  Pokécenter", "Ela vai sempre que ninguém da equipe aguenta mais lutar.")
        self._check(c, "Ir também quando acabar o PP do False Swipe", "trips.no_false_swipe",
                    "se alguém da equipe tem o golpe")
        self._recorder(c, ("👣  Gravar o caminho", lambda: maps.record_trip("pokecenter")),
                       ("🗺  Ver o caminho", lambda: maps.edit_trip("pokecenter")))

        c = self._card(p, "🛒  Pokémart", "Ela vai quando um item da lista de compras chega ao mínimo. Na gravação "
                                          "basta abrir a loja: o que comprar quem diz é a lista.")
        self._recorder(c, ("👣  Gravar o caminho", lambda: maps.record_trip("pokemart")),
                       ("🗺  Ver o caminho", lambda: maps.edit_trip("pokemart")))

        c = self._card(p, "Lista de compras", "Para cada item, o mínimo e até quanto ter. Ex.: mínimo 50 e ter 100: "
                                              "com 47 na mochila, ela vai e compra 53. Na mesma ida completa os "
                                              "outros da lista. Lista vazia: ela não vai às compras.")
        for key, title, help in (("balls", "Pokébolas", ""),
                                 ("potions", "Poções", "de HP, de PP e para levantar quem desmaiou"),
                                 ("cures", "Cura de status", "veneno, paralisia, sono…"),
                                 ("others", "Viagem", "Escape Rope, Repel e outros"),
                                 ("training", "Treino e evolução", "vitaminas, pedras e itens de segurar")):
            self._row(c, title, f"shop.{key}", ShopField(c, self.app, title, key), help)

    def _page_battle(self, p) -> None:
        self._header(p, "⚔  Batalha", "De quem fugir, itens, trocas e golpes. O golpe de cada turno sai dos tipos, "
                                       "poder, precisão e PP.")
        c = self._card(p, "Fuga")
        self._check(c, "Fugir de tudo que não for para capturar", "battle.run_from_all_others")
        self._pokemon(c, "Sempre fugir de", "battle.run_from", "Pokémon dos quais fugir")

        c = self._card(p, "Itens", "Usa sempre o item mais barato que resolve.")
        self._check(c, "Usar poções e berries de HP", "battle.use_hp_items")
        self._row(c, "Curar quando o meu HP cair abaixo de", "battle.potion_hp", PercentField(c))
        self._row(c, "Máximo de curas por batalha", "battle.hp_items_per_battle", NumberField(c, 0, 20))
        self._check(c, "Usar Ether/Elixir/Leppa quando o PP acabar", "battle.use_pp_items")
        self._check(c, "Curar status depois da batalha", "battle.cure_status",
                    "paralisia, veneno, sono, queimadura e congelamento, com o item que houver na mochila")

        c = self._card(p, "Troca", "Para a caça não parar: quem está fraco ou sem PP, e sem item na mochila para "
                                   "resolver, dá lugar ao mais saudável da equipe.")
        self._check(c, "Trocar de Pokémon quando o ativo não aguenta mais", "battle.switch_weak")
        self._row(c, "Trocar quando o HP dele cair abaixo de", "battle.switch_hp", PercentField(c))

        c = self._card(p, "Golpes e evolução")
        self._row(c, "Quando puder aprender um golpe novo", "learn_moves", ChoiceField(c, ch.LEARN_MOVES, 46))
        self._row(c, "Quando um Pokémon for evoluir", "evolve", ChoiceField(c, ch.EVOLVE, 24))

    def _page_alerts(self, p) -> None:
        self._header(p, "🔔  Avisos", "O que fazer quando o jogo precisar de você, e o que mandar para o celular.")
        c = self._card(p, "Quando precisar de você", "O bot pausa, apita e avisa no topo.")
        self._check(c, "Recusar convites de outros jogadores", "safety.decline_invites",
                    "batalha, troca, amizade, grupo: clica em No e segue caçando. Desligado: pausa e você escolhe")
        self._row(c, "Se eu não responder, voltar sozinho em", "safety.attention_resume_min",
                  NumberField(c, 0, 600, 5, float, "min"), "0 = só volta quando você mandar")

        c = self._card(p, "Chat do jogo")
        self._check(c, "Dar “gz” a quem encontra um shiny", "chat.gz",
                    "no chat All, quando o jogo anuncia o shiny de outro jogador; formas de evento não contam")
        self._check(c, "Responder a quem fala comigo", "chat.replies",
                    "no chat All, com o seu nome na mensagem: o que está caçando, onde, há quanto tempo… Equipe do "
                    "jogo, troca, convite e “você é um bot?” nunca são respondidos: ficam no registro para você")
        self._check(c, "Perguntar à IA deste PC quando eu não souber", "chat.replies_ai",
                    "só com a IA local ligada em Ajustes")

        c = self._card(p, "Aviso no celular",
                       "Uma mensagem mandada por um robô que é só seu, no Telegram, no Discord ou nos dois. Vai só "
                       "texto e, se você quiser, a foto da batalha com um raro.")
        self._check(c, "Avisar no celular", "notify.enabled")
        self._check(c, "Quando aparecer um shiny ou raro", "notify.rare", "e como terminou a batalha com ele")
        self._check(c, "Com a foto da batalha", "notify.photo", "quando ele aparece e no fim; só a janela da batalha")
        self._check(c, "Quando a caça parar ou precisar de mim", "notify.needs")
        self._check(c, "Obedecer aos meus comandos", "notify.commands",
                    "ver a caça, pausar, mudar limites, conversar com a IA deste PC… Escreva  ajuda  para o robô")
        telegram = TelegramCard(self.app, self._card(p, "Telegram", ""), self.app.telegram)
        self.robots = [DiscordCard(self.app, self._card(p, "Discord", ""), self.app.discord), telegram]

    def _page_setup(self, p) -> None:
        self._header(p, "⚙  Ajustes", "Configure uma vez; depois não precisa mexer.")
        c = self._card(p, "Jogo")
        self._row(c, "Executável do jogo", "window.exe_path", PathField(c))
        self._row(c, "Como o bot joga", "window.input", ChoiceField(c, ch.INPUT_MODES, 42),
                  "Injetados: você usa o PC enquanto ele caça, mesmo com janelas por cima do jogo (só não minimize). "
                  "Seu mouse, seu teclado e a janela que você usa não são tocados.")
        self._row(c, "Nos cliques reais, voltar a caçar depois de", "window.share_wait_s",
                  NumberField(c, 0, 600, 5, int, "s"),
                  "O bot usa o mesmo teclado e mouse que você, então espera enquanto você mexe no PC e volta "
                  "depois desse tempo sem ninguém mexer. 0 = só volta quando você abrir o jogo.")
        self._row(c, "Tecla para parar", "hotkey_stop", ChoiceField(c, {f"F{i}": f"F{i}" for i in range(1, 13)}, 8))
        self._buttons(c, ("🔍  Testar leitura da tela", self.app.test_read))

        c = self._card(p, "Reabrir o jogo", "Depois de horas aberto o jogo fica lento. Num momento sorteado entre "
                                            "30 min e 1h30, nunca no meio de uma batalha, o bot fecha o jogo, deixa "
                                            "fechado de 1 a 5 min, abre, entra e volta a caçar. Se o jogo fechar "
                                            "sozinho ou congelar, o bot abre de novo na hora, com ou sem esta opção.")
        self._check(c, "Fechar e abrir o jogo de tempos em tempos", "reopen.enabled",
                    "deixe “Remember Password” marcado na entrada do jogo")
        self._row(c, "Servidor", "reopen.server", ChoiceField(c, ch.SERVERS, 10))

        c = self._card(p, "IA local (Ollama)", "Roda no seu PC e só entra quando precisa: a caminhada travou, uma "
                                               "leitura da batalha ficou em dúvida ou abriu uma janela que o hPRO não "
                                               "conhece. Sem ela o bot funciona igual, só resolve menos sozinho.")
        self._check(c, "Usar a IA local", "vision.enabled")
        self._row(c, "Modelo", "vision.model", ChoiceField(c, {m: m for m in ch.VISION_MODELS}, 24, editable=True),
                  "8b = entende melhor; 3b = mais leve")
        self._buttons(c, ("🧠  Testar a IA", self.app.test_ai))
