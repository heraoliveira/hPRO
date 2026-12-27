"""Onde está o personagem na tela.

Nem todo mapa mantém o personagem no centro: perto das bordas a câmera para e ele anda
pela tela. Aqui localizamos o sprite uma vez (um passo para cada eixo), guardamos recortes dele e
depois o achamos por comparação com esses recortes.
"""
from __future__ import annotations

import time

import cv2
import numpy as np


def _ui_mask(h: int, w: int) -> np.ndarray:
    m = np.ones((h, w), np.uint8)
    m[: int(h * 0.62), : int(w * 0.09)] = 0       # equipe
    m[int(h * 0.72):, : int(w * 0.08)] = 0        # botões
    m[int(h * 0.80):, int(w * 0.78):] = 0         # chat
    m[: int(h * 0.09), int(w * 0.86):] = 0        # relógio / mapa
    m[int(h * 0.96):, :] = 0
    return m


CENTER_OFFSET = -0.014   # o centro do tile do personagem fica um pouco acima do meio da tela


def player_origin(img: np.ndarray, offset: tuple[float, float] = (0.0, CENTER_OFFSET)) -> tuple[float, float]:
    """Onde a personagem costuma estar: a câmera a centraliza (menos na borda do mapa)."""
    h, w = img.shape[:2]
    return w / 2 + offset[0] * w, h / 2 + offset[1] * h


def _diff_mask(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    d = cv2.absdiff(cv2.cvtColor(a, cv2.COLOR_BGR2GRAY), cv2.cvtColor(b, cv2.COLOR_BGR2GRAY))
    d = cv2.GaussianBlur(d, (5, 5), 0)
    return (d > 22).astype(np.uint8)


def _axis_test(win, tile: float, go: str, back: str, axis: int, in_battle=None,
               shots: list | None = None) -> tuple[bool, list[tuple[float, float, int]]] | None:
    """Anda 1 tile em `go` e volta. Devolve (câmera rolou?, manchas que mudaram NOS DOIS passos).

    Cada mancha é (x, y, área) já corrigida para a posição de partida. None = batalha começou."""
    from .motion import world_shift
    a = win.capture()
    win.hold(go, 0.2)
    time.sleep(0.45)
    b = win.capture()
    if in_battle and in_battle(b):
        return None
    win.hold(back, 0.2)
    time.sleep(0.45)
    c = win.capture()
    if in_battle and in_battle(c):
        return None
    h, w = a.shape[:2]
    sx, sy, _conf = world_shift(a, b)
    scrolled = abs(sx if axis == 0 else sy) > tile * 0.6
    cands: list[tuple[float, float, int]] = []
    if not scrolled:
        k = np.ones((max(3, int(tile * 0.3)),) * 2, np.uint8)
        m1 = cv2.dilate(_diff_mask(a, b) * _ui_mask(h, w), k)
        m2 = cv2.dilate(_diff_mask(b, c) * _ui_mask(h, w), k)
        n, _, stats, cents = cv2.connectedComponentsWithStats(m1 & m2)
        half = tile / 2 * (1 if go in ("right", "down") else -1)
        for i in range(1, n):
            x0, y0, bw, bh, area = stats[i]
            if bw > tile * 3.5 or bh > tile * 3.5 or area < tile * tile * 0.25:
                continue
            cx, cy = float(cents[i][0]), float(cents[i][1])
            # a mancha cobre a posição velha e a nova: volta meio tile no eixo do passo
            cands.append((cx - half, cy, int(area)) if axis == 0 else (cx, cy - half, int(area)))
    if shots is not None:
        sign = 1 if go in ("right", "down") else -1
        shots.append({"axis": axis, "go": go, "back": back, "after_go": b, "after_back": c,
                      "moved_on_screen": 0.0 if scrolled else sign * tile})
    return scrolled, cands


def _pick(xt, yt, w: int, h: int, tile: float, center_offset: float) -> tuple[float, float] | None:
    """Junta os dois testes. O personagem aparece nos dois na mesma coluna e na mesma linha;
    um NPC andando sozinho não forma esse par."""
    x_scroll, xs = xt
    y_scroll, ys = yt
    cx, cy = w / 2, h / 2 + center_offset * h
    if x_scroll and y_scroll:
        return cx, cy
    if x_scroll:
        return (cx, max(ys, key=lambda c: (-abs(c[0] - cx), c[2]))[1]) if ys else None
    if y_scroll:
        return (max(xs, key=lambda c: (-abs(c[1] - cy), c[2]))[0], cy) if xs else None
    pairs = []
    for ax, ay, _ in xs:
        for bx, by, _b in ys:
            err = abs(ax - bx) + abs(ay - by)
            if err <= tile * 1.5:
                pairs.append((err, ((ax + bx) / 2, (ay + by) / 2)))
    if not pairs:
        return None
    return min(pairs, key=lambda t: t[0])[1]


def locate_by_step(win, tile: float, center_offset: float = CENTER_OFFSET, in_battle=None,
                   shots: list | None = None) -> tuple[int, int] | None:
    """Localiza o personagem andando 1 tile em cada eixo (e voltando), nos dois sentidos.

    Só o personagem reage às duas sequências de teclas; NPCs e outros jogadores andando por conta
    própria raramente mudam no mesmo lugar nas duas vezes."""
    tests = []
    for gx, bx, gy, by in (("right", "left", "down", "up"), ("left", "right", "up", "down")):
        xt = _axis_test(win, tile, gx, bx, 0, in_battle, shots)
        if xt is None:
            return None
        yt = _axis_test(win, tile, gy, by, 1, in_battle, shots)
        if yt is None:
            return None
        tests.append((xt, yt))
    frame = win.capture()
    h, w = frame.shape[:2]
    (x1, y1), (x2, y2) = tests
    xt = (x1[0] and x2[0], _common(x1[1], x2[1], tile) or (x1[1] + x2[1]))
    yt = (y1[0] and y2[0], _common(y1[1], y2[1], tile) or (y1[1] + y2[1]))
    pos = _pick(xt, yt, w, h, tile, center_offset)
    if pos is None:
        return None
    return int(pos[0]), int(pos[1])


def _common(a: list, b: list, tile: float) -> list:
    """Manchas que aparecem no mesmo lugar nas duas sequências de teclas."""
    out = []
    for c in a:
        near = [d for d in b if abs(d[0] - c[0]) + abs(d[1] - c[1]) <= tile * 0.6]
        if near:
            d = min(near, key=lambda d: abs(d[0] - c[0]) + abs(d[1] - c[1]))
            out.append(((c[0] + d[0]) / 2, (c[1] + d[1]) / 2, c[2] + d[2]))
    return out


# ---------------------------------------------------------------- sprite da personagem
def sprite_box(x: int, y: int, tile: float) -> tuple[int, int, int, int]:
    """Retângulo do corpo do personagem em volta da posição medida (centro do sprite)."""
    hw = int(tile * 0.33)
    return x - hw, y - int(tile * 0.6), x + hw, y + int(tile * 0.5)


def crop_sprite(img: np.ndarray, pos: tuple[int, int], tile: float) -> np.ndarray | None:
    x1, y1, x2, y2 = sprite_box(*pos, tile)
    if x1 < 0 or y1 < 0 or x2 > img.shape[1] or y2 > img.shape[0]:
        return None
    return cv2.cvtColor(img[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY).copy()


def sprites_from_shots(shots: list, pos: tuple[int, int], tile: float) -> list[np.ndarray]:
    """Recortes do personagem virado para cada lado, tirados dos passos da localização."""
    out = []
    for sh in shots:
        dx = sh["moved_on_screen"] if sh["axis"] == 0 else 0.0
        dy = sh["moved_on_screen"] if sh["axis"] == 1 else 0.0
        for img, p in ((sh["after_go"], (int(pos[0] + dx), int(pos[1] + dy))), (sh["after_back"], pos)):
            c = crop_sprite(img, p, tile)
            if c is not None and c.std() > 12:
                out.append(c)
    return out


def find_sprite(img: np.ndarray, sprites: list[np.ndarray], tile: float,
                near: tuple[int, int] | None = None, radius_tiles: float = 0) -> tuple[tuple[int, int] | None, float]:
    """Procura o personagem na tela comparando com os recortes salvos (qualquer direção)."""
    if not sprites:
        return None, 0.0
    h, w = img.shape[:2]
    x1, y1, x2, y2 = 0, 0, w, h
    if near is not None and radius_tiles:
        r = int(tile * radius_tiles)
        x1, y1 = max(0, near[0] - r), max(0, near[1] - r - int(tile))
        x2, y2 = min(w, near[0] + r), min(h, near[1] + r)
    g = cv2.cvtColor(img[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)
    mask = _ui_mask(h, w)[y1:y2, x1:x2]
    # acha na metade do tamanho, que é bem mais leve, e confirma no tamanho certo, só ali
    small, small_mask = (cv2.resize(v, None, fx=0.5, fy=0.5, interpolation=i)
                         for v, i in ((g, cv2.INTER_AREA), (mask, cv2.INTER_NEAREST)))
    rough = _matches(small, small_mask, [cv2.resize(t, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
                                         for t in sprites])
    if not rough or rough[0][0] < 0.4:
        return None, rough[0][0] if rough else 0.0
    best, at = 0.0, None
    for _, i, (rx, ry) in rough[:3]:                   # os recortes são quase iguais dois a dois
        t, left, top = sprites[i], max(0, rx * 2 - 5), max(0, ry * 2 - 5)
        cut = slice(top, top + t.shape[0] + 11), slice(left, left + t.shape[1] + 11)
        hit = _matches(g[cut], mask[cut], [t])
        if hit and hit[0][0] > best:
            best, (x, y) = hit[0][0], hit[0][2]
            at = x1 + left + x, y1 + top + y
    bx1, by1, _, _ = sprite_box(0, 0, tile)
    return (None if at is None else (at[0] - bx1, at[1] - by1)), best


def _matches(g: np.ndarray, mask: np.ndarray, sprites: list[np.ndarray]) -> list[tuple[float, int, tuple[int, int]]]:
    """(nota, qual recorte, canto) do melhor lugar de cada um, do melhor para o pior; nada em cima da interface."""
    out = []
    for i, t in enumerate(sprites):
        if t.shape[0] > g.shape[0] or t.shape[1] > g.shape[1]:
            continue
        res = cv2.matchTemplate(g, t, cv2.TM_CCOEFF_NORMED)
        _, top, _, at = cv2.minMaxLoc(res, mask[:res.shape[0], :res.shape[1]])
        if top > 0:
            out.append((float(top), i, at))
    return sorted(out, reverse=True)
