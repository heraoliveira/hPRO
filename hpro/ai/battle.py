"""Triagem visual de um encontro: só na dúvida, para confirmar o que o OCR leu.

A IA não escolhe golpes. Ela só ajuda a responder: qual Pokémon é, se é shiny, se é selvagem.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from ..vision import layout as L
from ..vision.battle import BattleState, crop
from .client import OllamaClient, upscale
from .schemas import BATTLE_SCHEMA, BattleVision, parse_battle

SYSTEM = ("Você analisa capturas de tela de um jogo online de Pokémon. Responda apenas com o JSON pedido. "
          "Use 'unknown' quando não tiver certeza; nunca invente.")

PROMPT = """Imagem 1: janela de batalha. Imagem 2: ampliação do rótulo do adversário (canto superior esquerdo).
Neste jogo o Pokémon shiny tem um "S" dourado logo à esquerda do nome do adversário; a cor do sprite também muda.
O título da janela é "Jogador VS. Wild <Pokémon>" em batalha selvagem, ou "Jogador VS. <Nome>" contra treinador/jogador.

Leitura tradicional (OCR, pode estar errada):
- título: {title!r}
- adversário: {enemy}
- nível: {level}
- selvagem pelo título: {wild}
- selo shiny detectado pela cor: {shiny}

Diga: species (nome do Pokémon adversário, em inglês), shiny (true/false/unknown), encounter
(wild/trainer/player/unknown), confidence (número de 0 a 1, ex.: 0.8), evidence (o que você viu) e disagreements
(cada ponto em que discorda da leitura tradicional)."""


def battle_images(img: np.ndarray, st: BattleState) -> list[np.ndarray]:
    a = st.anchor
    window = crop(img, a.rect((-8, -4, 590, 352)))
    label = crop(img, a.rect((L.SHINY_MARK[0] - 4, L.SHINY_MARK[1] - 6, L.ENEMY_LABEL[2] + 6, L.ENEMY_HP[3] + 4)))
    return [window, upscale(label, 3.0)]


def make_battle_job(img: np.ndarray, st: BattleState):
    """Monta a consulta já com as imagens copiadas (a thread da IA não toca no frame original)."""
    images = [i.copy() for i in battle_images(img, st)]
    prompt = PROMPT.format(title=st.title, enemy=st.enemy or "não reconhecido", level=st.enemy_level or "?",
                           wild="sim" if st.encounter == "wild" else ("não" if st.encounter == "other" else "?"),
                           shiny="sim" if st.shiny else "não")

    def run(client: OllamaClient) -> BattleVision:
        return parse_battle(client.chat("batalha", prompt, images, BATTLE_SCHEMA, SYSTEM, max_side=900,
                                        num_predict=256))
    return run


# ---------------------------------------------------------------- consolidação
@dataclass
class Triage:
    species: str | None          # slug do Pokémon (dados do jogo) ou None
    species_source: str          # ocr | ia | ocr+ia | conflito | nenhuma
    shiny: bool | None           # True / False / None (incerto)
    shiny_source: str
    encounter: str               # wild | other | unknown
    divergences: list[str] = field(default_factory=list)


def merge(st: BattleState, vis: BattleVision | None, find_pokemon,
          min_conf: float = 0.5) -> Triage:
    """Junta OCR e IA. A IA só complementa: em conflito, o dado fica marcado como incerto."""
    div: list[str] = []
    ocr_sp = st.enemy
    ai_sp = find_pokemon(vis.species, cutoff=0.8) if vis and vis.species else None
    trusted = vis is not None and vis.confidence >= min_conf
    if ocr_sp and ai_sp and ocr_sp != ai_sp:
        div.append(f"espécie: OCR={ocr_sp} IA={ai_sp}")
        species, src = ocr_sp, "conflito"          # o texto do título costuma ser mais confiável
    elif ocr_sp:
        species, src = ocr_sp, "ocr+ia" if ai_sp == ocr_sp else "ocr"
    elif ai_sp and trusted:
        species, src = ai_sp, "ia"
    else:
        species, src = None, "nenhuma"

    # shiny: qualquer evidência positiva conta; um "não" duvidoso não apaga um "sim"
    ai_shiny = vis.shiny if vis else "unknown"
    if st.shiny and ai_shiny == "false":
        div.append("shiny: selo dourado detectado, IA diz que não")
        shiny, ssrc = True, "cor (IA discorda)"
    elif st.shiny:
        shiny, ssrc = True, "cor" + (" + IA" if ai_shiny == "true" else "")
    elif ai_shiny == "true":
        div.append("shiny: IA viu shiny, selo dourado não detectado")
        shiny, ssrc = (True, "IA") if trusted else (None, "IA (pouca confiança)")
    elif ai_shiny == "false" or vis is None:
        shiny, ssrc = False, "cor + IA" if vis else "cor"
    else:
        shiny, ssrc = False, "cor (IA incerta)"

    # tipo de encontro: título com "Wild" é a prova; sem ele, a IA pode confirmar
    enc = st.encounter
    ai_enc = vis.encounter if vis else "unknown"
    if enc == "unknown" and trusted and ai_enc != "unknown":
        enc = "wild" if ai_enc == "wild" else "other"
    elif enc == "wild" and ai_enc in ("trainer", "player") and trusted:
        div.append(f"encontro: título diz selvagem, IA diz {ai_enc}")
    elif enc == "other" and ai_enc == "wild" and trusted:
        div.append("encontro: título não é de selvagem, IA diz selvagem")
    if vis:
        div += [f"IA: {d}" for d in vis.disagreements[:3]]
    return Triage(species, src, shiny, ssrc, enc, div)
