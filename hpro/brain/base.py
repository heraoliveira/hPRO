"""Tipos comuns aos "cérebros" (regras fixas ou IA local)."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field


@dataclass
class Action:
    kind: str                 # attack | ball | item | heal | restore_pp | switch | run | wait | pause
    index: int = 0            # golpe (0-3) ou slot da equipe (0-5)
    item: str = ""            # item a usar; em "ball", "shiny" = usar as bolas do shiny
    reason: str = ""
    no_pp: bool = False       # em "run": acabou o PP de tudo que causa dano (pode pausar o bot)

    def __str__(self) -> str:
        extra = {"attack": f" #{self.index + 1}", "switch": f" slot {self.index + 1}",
                 "item": f" {self.item}"}.get(self.kind, "")
        return f"{self.kind}{extra} ({self.reason})" if self.reason else f"{self.kind}{extra}"


@dataclass
class Mate:
    """O que se sabe de alguém da equipe, pela ficha dele."""
    species: str
    moves: list[str] = field(default_factory=list)          # só os que ainda têm PP
    attack: tuple[int, int] | None = None                    # (Atk., Sp. Atk.)


@dataclass
class BattleContext:
    """Memória de uma batalha (zera a cada encontro)."""
    enemy: str | None = None
    wild: bool = False        # encontro selvagem (a personagem estava na grama)
    mark_votes: list = field(default_factory=list)   # leituras da pokébola sob o nível (tela pronta)
    caught_stable: bool | None = None                # leitura confirmada (2 iguais seguidas)
    own: str | None = None    # Pokémon ativo (pela mensagem "Go X!" quando o OCR do nome falha)
    turns: int = 0
    balls_thrown: int = 0
    last_act: str = ""        # a última jogada que o jogo aceitou
    status_tries: int = 0
    spared: int = 0           # False Swipes já usados
    spare_hp: float | None = None     # HP do selvagem antes do último; None = o efeito já foi visto
    spare_stuck: int = 0      # quantos seguidos não mexeram na barra
    may_return: set = field(default_factory=set)  # saiu para o False Swipe entrar: pode voltar para dar o status
    used_moves: dict[int, int] = field(default_factory=dict)  # PP gasto por slot (quando o OCR falha)
    refused: dict = field(default_factory=dict)  # {(lugar da equipe, golpe): vezes em que ele não saiu ou falhou}
    move_now: tuple | None = None     # (lugar, golpe) do último ataque
    status_now: str = ""      # o golpe de status que o meu Pokémon acabou de usar, até se saber no que deu
    blocked: set = field(default_factory=set)    # golpes de status que não funcionam neste adversário
    mine: bool = False        # a última mensagem de ataque foi do meu Pokémon
    result: str = ""          # capturado | fugiu | derrotado
    last_msg: str = ""
    title_logged: bool = False
    unread_turns: int = 0     # vezes seguidas em que não deu para ler nenhum golpe que serve
    hp_items_used: int = 0
    no_hp_items: bool = False
    no_pp_items: bool = False
    no_balls: bool = False    # nenhuma bola permitida na mochila (não tenta de novo nesta batalha)
    shiny_alerted: bool = False
    rare_kind: str = ""       # “Shiny”, “Christmas”… como foi anunciado a ela
    team: list = field(default_factory=list)     # HP (0..1) de cada um da equipe; None = lugar vazio
    drained: set = field(default_factory=set)    # lugares da equipe sem PP de dano (vale para a sessão toda)
    helpers: dict = field(default_factory=dict)  # {lugar: golpes de captura com PP} da equipe
    mates: dict = field(default_factory=dict)    # {lugar: Mate}
    enemy_hits: set = field(default_factory=set)  # tipos dos ataques que o adversário já usou
    own_seen: tuple = (0, None)                  # (lugar, HP) do ativo na decisão anterior
    last_loss: float = 0.0                       # quanto HP o ativo perdeu desde a decisão anterior
    notes: list = field(default_factory=list)    # o que explicar no registro sobre esta decisão
    hurry: bool = False       # a caminho do Pokécenter ou do Pokémart: foge do que não é para capturar
    left: set = field(default_factory=set)       # quem já saiu, ou não pode entrar, nesta batalha
    active_slot: int = 0      # slot da equipe em campo (muda quando o bot troca)
    level: int | None = None           # do adversário: a leitura que mais se repetiu
    levels: Counter = field(default_factory=Counter)  # {nível do adversário: vezes lido}
    names: Counter = field(default_factory=Counter)   # {espécie do adversário: vezes lida}
    catching: bool = False    # a captura começou: vai até o fim, mesmo que uma leitura diga o contrário
    own_level: int | None = None
    # shiny e formas raras (RN-024)
    shiny_votes: list = field(default_factory=list)   # “S” dourado em cada leitura com a tela pronta
    form: str = ""            # forma especial, já confirmada (título, chat, janela do jogo ou desenho)
    form_heard: str = ""      # lida no título, ainda por confirmar
    form_denied: list = field(default_factory=list)   # lidas no título e desmentidas
    notice_checked: bool = False      # já olhou se o jogo abriu a janela de encontro raro
    started: float = 0.0
    likeness: float | None = None     # quanto o desenho se parece com o normal da espécie; None = não deu para comparar
    record: dict | None = None        # linha do registro de encontros, à espera do resultado
    announced: str = ""       # "Christmas Dunsparce" anunciado no chat
    announced_old: bool = False       # 1ª leitura do chat na sessão: pode ser de um encontro anterior
    # IA na dúvida (no máximo uma consulta por encontro)
    triage_requested: bool = False
    triage_vision: object = None      # ai.schemas.BattleVision (None = não chegou)
    triage: object = None             # ai.battle.Triage consolidada
    owned_synced: bool = False        # 'Já tenho' já conferido com a marca do jogo neste encontro
