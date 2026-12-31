"""Configuração do bot (config.yaml)."""
from __future__ import annotations

import math
import time
from dataclasses import asdict, dataclass, field, fields, is_dataclass
from pathlib import Path, PureWindowsPath
from typing import Any, ClassVar

import yaml

from .files import read_text, write_atomic


# O que é escolha da jogadora é campo (vai para o config.yaml e para o HUD). O que é técnico, ou tem um
# valor certo, é constante da classe (ClassVar): o código usa igual, mas ninguém precisa configurar.
@dataclass
class WindowCfg:
    exe_path: str = ""                       # o programa do jogo (Ajustes → Jogo)
    input: str = "background"         # background (só a janela do jogo; dá para usar o PC) | real (teclado e mouse)
    share_wait_s: int = 30            # cliques reais: ela está em outra janela, volta a caçar N s depois de parar de
                                      # mexer (0 = só quando voltar ao jogo)

    @property
    def title(self) -> str:
        """Parte do título da janela do jogo: o nome do programa escolhido."""
        return PureWindowsPath(self.exe_path).stem or "escolha o executável em Ajustes → Jogo"


@dataclass
class ReopenCfg:
    """Fechar e abrir o jogo de tempos em tempos (ele fica lento depois de horas aberto)."""
    enabled: bool = False
    server: str = "gold"              # gold | silver: o botão da tela de entrada
    min_minutes: ClassVar[int] = 30   # cada vez num momento sorteado entre os dois
    max_minutes: ClassVar[int] = 90
    min_closed: ClassVar[int] = 1     # e fica fechado um tempo sorteado entre estes dois (minutos)
    max_closed: ClassVar[int] = 5


@dataclass
class RestCfg:
    """Descanso: de tantas em tantas batalhas ela fica parada um pouco, sem o bot mandar nada ao jogo (RN-164)."""
    enabled: bool = True
    min_battles: ClassVar[int] = 10   # cada vez um número sorteado entre os dois
    max_battles: ClassVar[int] = 30
    min_minutes: ClassVar[float] = 1.0
    max_minutes: ClassVar[float] = 3.0
    min_rare_minutes: ClassVar[float] = 3.0       # capturou um shiny ou raro: sempre descansa, e mais (RN-169)
    max_rare_minutes: ClassVar[float] = 5.0


@dataclass
class CatchCfg:
    enabled: bool = True
    targets: list[str] = field(default_factory=list)    # sempre capturar estes
    catch_uncaught: bool = False      # capturar qualquer espécie que ainda não tenho
    owned: list[str] = field(default_factory=list)      # já capturados (o bot mantém)
    balls: list[str] = field(default_factory=list)      # bolas permitidas; vazio = qualquer uma (menos as raras)
    ball_order: str = "worst"         # worst = pior (mais barata) primeiro | best = maior chance agora
    use_status: bool = True           # paralisar/adormecer antes de jogar a bola, menos nos raros
    max_balls: int = 15               # por batalha


@dataclass
class BattleCfg:
    run_from: list[str] = field(default_factory=list)   # sempre fugir destes
    run_from_all_others: bool = False  # fugir de tudo que não for capturar
    use_hp_items: bool = True          # usa poções/berries da mochila (o bot escolhe a menor que basta)
    potion_hp: float = 0.35            # cura quando o HP do ativo cair abaixo disso
    hp_items_per_battle: int = 2
    use_pp_items: bool = True          # Ether/Elixir/Leppa quando acabar o PP do golpe de dano
    cure_status: bool = False          # depois da batalha, cura paralisia, veneno, sono... com item da mochila
    switch_weak: bool = True           # sem PP ou com HP baixo, e sem item para resolver: entra outro da equipe
    switch_hp: float = 0.30            # HP do ativo que já pede a troca
    finish_enemy_below: ClassVar[float] = 0.15   # o selvagem está quase caindo: ataca em vez de curar


@dataclass
class ShinyCfg:
    always_catch: bool = True         # shiny é sempre capturado (ignora listas de fuga)
    forms: bool = True                # formas de evento (ex.: Christmas) valem como shiny
    balls: list[str] = field(default_factory=list)
    ball_order: str = "best"          # no shiny vale a maior chance
    use_status: bool = True           # paralisar/adormecer antes de jogar a bola, só nos raros
    max_balls: ClassVar[int] = 200


@dataclass
class SafetyCfg:
    max_battles: int = 0               # 0 = sem limite
    max_minutes: int = 0
    stop_at: str = ""                  # "22:30": para na próxima vez que o relógio chegar aí ("" = não), uma vez só
    decline_invites: bool = True          # recusa convites de outros jogadores (batalha, troca, amizade, grupo)
    attention_resume_min: float = 30.0    # depois de uma pausa com aviso, volta sozinho em N min (0 = não)
    chat_check_s: ClassVar[float] = 12.0            # de quantos em quantos segundos lê o chat


@dataclass
class ChatCfg:
    gz: bool = True                   # dar “gz” no chat All a quem encontra um shiny (RN-183)
    replies: bool = False             # responder às mensagens privadas, e na All a quem a chama (RN-185)
    replies_ai: bool = True           # e, quando as regras não sabem, perguntar à IA local (se vision.enabled)
    per_person: ClassVar[int] = 3     # respostas à mesma pessoa em 10 minutos
    per_hour: ClassVar[int] = 12      # e ao todo, por hora


@dataclass
class VisionCfg:
    """IA local (Ollama): só entra na dúvida e quando a automação trava."""
    enabled: bool = False
    model: str = "qwen3-vl:8b-instruct"        # o bot nunca troca sozinho
    url: str = "http://127.0.0.1:11434"
    battle_wait_s: ClassVar[float] = 60.0        # numa dúvida de batalha, espera a IA até N s antes do 1º golpe
    timeout_s: ClassVar[float] = 90.0            # com o jogo aberto, carregar e responder já levou 37 s
    keep_alive: ClassVar[str] = "2m"             # sem uso, o modelo sai da placa de vídeo
    num_ctx: ClassVar[int] = 4096                # 2 imagens + texto em 8 GB de VRAM
    min_confidence: ClassVar[float] = 0.5


@dataclass
class NotifyCfg:
    """Avisos no celular, pelo Telegram e pelo Discord. As chaves dos robôs não ficam aqui: ver hpro/messenger.py."""
    enabled: bool = False
    rare: bool = True                 # apareceu um shiny ou raro, e como terminou
    photo: bool = True                # junto, a foto da batalha com ele
    needs: bool = True                # a caça parou ou está esperando por ela
    commands: bool = True             # obedecer ao que ela manda na conversa com o robô (RN-158)


@dataclass
class TripsCfg:
    enabled: bool = True              # usar os trajetos gravados da zona (Pokécenter e Pokémart)
    no_false_swipe: bool = True       # acabou o PP do False Swipe da equipe: vai ao Pokécenter


@dataclass
class ShopCfg:
    """Lista de compras: {item: [mínimo, até ter]}. Chegou ao mínimo, vai ao Pokémart e completa (RN-180)."""
    balls: dict[str, list[int]] = field(default_factory=dict)
    potions: dict[str, list[int]] = field(default_factory=dict)
    cures: dict[str, list[int]] = field(default_factory=dict)
    others: dict[str, list[int]] = field(default_factory=dict)
    training: dict[str, list[int]] = field(default_factory=dict)      # vitaminas, pedras e itens de segurar


MODES = {"walk": "andando", "surf": "surfando", "fish": "pescando"}       # tipos de caça
READY = ("walk", "fish")                 # os que já dão para usar


@dataclass
class Config:
    hunt_mode: str = "walk"           # walk (andando) | surf (na água) | fish (pescando)
    zone: str = ""                    # mapa fotografado e pintado (pasta em calib/areas), do tipo de caça escolhido
    zones: dict[str, str] = field(default_factory=dict)      # a zona dos outros tipos, para quando ela voltar a eles
    window: WindowCfg = field(default_factory=WindowCfg)
    reopen: ReopenCfg = field(default_factory=ReopenCfg)
    rest: RestCfg = field(default_factory=RestCfg)
    catch: CatchCfg = field(default_factory=CatchCfg)
    battle: BattleCfg = field(default_factory=BattleCfg)
    shiny: ShinyCfg = field(default_factory=ShinyCfg)
    trips: TripsCfg = field(default_factory=TripsCfg)
    shop: ShopCfg = field(default_factory=ShopCfg)
    safety: SafetyCfg = field(default_factory=SafetyCfg)
    chat: ChatCfg = field(default_factory=ChatCfg)
    vision: VisionCfg = field(default_factory=VisionCfg)
    notify: NotifyCfg = field(default_factory=NotifyCfg)
    learn_moves: str = "smart"        # smart (decide pelos dados) | skip (nunca aprende) | pause (você decide)
    evolve: str = "yes"               # yes (deixa evoluir) | no (não deixa) | pause (você decide)
    hud_geometry: str = ""            # posição/tamanho do HUD (lembrado ao fechar)
    hotkey_stop: str = "F8"
    bad: ClassVar[tuple[str, ...]] = ()    # chaves do arquivo com um valor que não serve (preenchido por `load`)

    def switch_mode(self, mode: str) -> None:
        """Muda o tipo de caça. Cada um tem a sua zona."""
        if mode != self.hunt_mode:
            self.zones[self.hunt_mode] = self.zone
            self.hunt_mode, self.zone = mode, self.zones.pop(mode, "")

    # ---------- IO ----------
    @classmethod
    def load_or_default(cls, path: str | Path) -> tuple[Config, str]:
        """(config, aviso). Arquivo estragado não impede de abrir: vira cópia e começa do padrão."""
        try:
            cfg = cls.load(path)
            return cfg, "não entendi no config.yaml, e usei o padrão: " + ", ".join(cfg.bad) if cfg.bad else ""
        except (yaml.YAMLError, ValueError, TypeError, AttributeError, OSError) as e:
            p = Path(path)
            bad = p.with_name(f"{p.stem}.estragado-{time.strftime('%Y%m%d-%H%M%S')}{p.suffix}")
            try:
                p.replace(bad)
            except OSError:
                return cls(), f"não consegui ler {p.name} ({e}): usando o padrão"
            return cls(), f"não consegui ler {p.name} ({e}): usando o padrão. O arquivo antigo ficou em {bad.name}"

    @classmethod
    def load(cls, path: str | Path) -> Config:
        p = Path(path)
        raw = yaml.safe_load(read_text(p)) if p.exists() else {}
        if raw is not None and not isinstance(raw, dict):
            raise ValueError("o arquivo de configuração não tem o formato esperado")
        bad: list[str] = []
        cfg = _from_dict(cls, raw or {}, bad)
        cfg.bad = tuple(bad)
        _tidy_balls(cfg)
        return cfg

    def save(self, path: str | Path) -> None:
        write_atomic(Path(path), yaml.safe_dump(_to_plain(self), allow_unicode=True, sort_keys=False))


def _tidy_balls(cfg: Config) -> None:
    """Cada bola com o nome que tem na mochila, sem repetir."""
    from .items import ball_name
    for obj in (cfg.catch, cfg.shiny):
        obj.balls = list(dict.fromkeys(ball_name(b) for b in obj.balls if str(b).strip()))
        if obj.ball_order not in ("worst", "best"):
            obj.ball_order = "worst"


def _to_plain(obj: Any) -> Any:
    if is_dataclass(obj):
        return {k: _to_plain(v) for k, v in asdict(obj).items()}
    if isinstance(obj, tuple):
        return list(obj)
    if isinstance(obj, dict):
        return {k: _to_plain(v) for k, v in obj.items()}
    return obj


CHOICES = {"hunt_mode": ("walk", "surf", "fish"), "window.input": ("background", "real"),
           "reopen.server": ("gold", "silver"),
           "learn_moves": ("smart", "skip", "pause"), "evolve": ("yes", "no", "pause")}


def _from_dict(cls, data: dict, bad: list[str], where: str = "") -> Any:
    """O que está no arquivo, por cima do padrão. Valor que não serve fica no padrão e entra em `bad` (RN-120)."""
    kwargs = {}
    for f in fields(cls):
        if f.name not in data:
            continue
        key, val = where + f.name, data[f.name]
        default = f.default_factory() if callable(f.default_factory) else f.default  # type: ignore[misc]
        try:
            if is_dataclass(default):
                if not isinstance(val, dict | None):
                    raise ValueError
                kwargs[f.name] = _from_dict(type(default), val or {}, bad, key + ".")
            else:
                kwargs[f.name] = _fits(key, default, val)
        except ValueError:
            bad.append(key)
    return cls(**kwargs)


def _fits(key: str, default: Any, val: Any) -> Any:
    """O valor, no tipo que o código espera. ValueError se não der."""
    number = isinstance(val, int | float) and not isinstance(val, bool) and math.isfinite(val)
    if isinstance(default, dict):
        if val is None:
            return {}
        if isinstance(val, dict):
            if key == "zones":
                return {str(k): str(v) for k, v in val.items() if v}
            if all(isinstance(v, list) and [type(n) for n in v] == [int, int] and 0 <= v[0] < v[1]
                   for v in val.values()):
                return {str(k): list(v) for k, v in val.items()}
    elif isinstance(default, list):
        if val is None or isinstance(val, list):
            return [str(v) for v in val or []]
    elif isinstance(default, bool):
        if isinstance(val, bool):
            return val
    elif isinstance(default, int):
        if number and val == int(val):
            return int(val)
    elif isinstance(default, float):
        if number:
            return val
    else:
        if isinstance(val, bool) and key in CHOICES:          # no YAML, yes e no sem aspas viram verdadeiro e falso
            val = "yes" if val else "no"
        if isinstance(val, str) and val in CHOICES.get(key, (val,)):
            return val
    raise ValueError(key)
