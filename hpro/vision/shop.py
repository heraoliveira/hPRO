"""A janela da loja do Pokémart: a lista do que vende, a quantidade, e os botões Buy, Yes, Ok e X (RN-176)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import cv2
import numpy as np

from ..items import shop_item
from .ocr import read_boxes, read_line

Point = tuple[int, int]
# medidas a partir do centro do botão Buy, em larguras dele: a loja muda de tamanho com o HUD
AMOUNT = (0.0, -0.78)
CLOSE = (1.0, -2.2)
BUTTONS = {"buy": "buy", "yes": "yes", "ok": "ok", "0k": "ok"}


@dataclass
class ShopView:
    items: dict[str, Point] = field(default_factory=dict)       # nome do item -> onde clicar
    prices: dict[str, int] = field(default_factory=dict)
    buy: Point | None = None
    yes: Point | None = None
    ok: Point | None = None
    amount: Point | None = None
    close: Point | None = None
    area: tuple[int, int, int, int] | None = None
    width: float = 0.0                                          # largura do botão Buy
    said: str = ""                                              # o que mais está escrito, para o registro

    @property
    def open(self) -> bool:
        return bool(self.buy or len(self.prices) >= 2)

    def middle(self) -> Point | None:
        """Um ponto da lista, para rolar."""
        spots = list(self.items.values())
        return spots[len(spots) // 2] if spots else None


def read_shop(img: np.ndarray, left: int = 0, area: tuple[int, int, int, int] | None = None) -> ShopView:
    """`left`: onde acaba o painel da equipe, que não interessa. `area`: onde a loja estava na última leitura."""
    x0, y0, right, low = area or (left, 0, img.shape[1], img.shape[0])
    out, boxes = ShopView(), [(t.strip(), (x1 + x0, y1 + y0, x2 + x0, y2 + y0))
                              for t, (x1, y1, x2, y2) in read_boxes(img[y0:low, x0:right], 1.0)]
    rest = []
    for text, (x1, y1, x2, y2) in boxes:
        at = (x1 + x2) // 2, (y1 + y2) // 2
        kind = BUTTONS.get(re.sub(r"[^a-z0-9]", "", text.lower()))
        if kind == "ok" or kind and _green(img, (x1, y1, x2, y2)):
            setattr(out, kind, at)
            if kind == "buy":
                out.width = _button_width(img, at)
                out.amount, out.close = (tuple(round(c + d * out.width) for c, d in zip(at, off, strict=True))
                                         for off in (AMOUNT, CLOSE))
            continue
        name = shop_item(text)
        price = name and next((int(re.sub(r"\D", "", t)) for t, b in boxes if re.fullmatch(r"\D{0,2}[\d.,]+", t)
                               and abs(b[0] - x1) < 2.5 * (y2 - y1) and 0 < b[1] - y1 < 2.5 * (y2 - y1)), None)
        if name and price is not None and name not in out.items:
            out.items[name], out.prices[name] = at, price
        else:
            rest.append(text)
    if out.buy and out.items:
        w, (x, y) = out.width, out.buy
        out.area = (max(0, round(min(p[0] for p in out.items.values()) - 1.2 * w)), max(0, round(y - 2.6 * w)),
                    round(x + 1.4 * w), round(y + 2.6 * w))
    out.said = " · ".join(rest)[:300]
    return out


def read_amount(img: np.ndarray, shop: ShopView) -> int | None:
    """O número no campo da quantidade."""
    if not shop.amount:
        return None
    (x, y), w = shop.amount, shop.width
    text = read_line(img[max(0, round(y - 0.13 * w)):round(y + 0.13 * w),
                         max(0, round(x - 0.36 * w)):round(x + 0.36 * w)], 4.0, detect=True)
    digits = re.sub(r"\D", "", text)
    return int(digits) if digits else None


def _green(img: np.ndarray, box: tuple[int, int, int, int]) -> bool:
    """O botão é verde? “Buy” também pode estar escrito numa aba ou numa frase."""
    x1, y1, x2, y2 = box
    m = (x2 - x1) // 4
    part = img[y1:y2, max(0, x1 - m):x2 + m].reshape(-1, 3).astype(int)
    b, g, r = part[:, 0], part[:, 1], part[:, 2]
    return bool(((g > r + 30) & (g > b + 30)).mean() > 0.3)


def _button_width(img: np.ndarray, at: Point) -> float:
    """De ponta a ponta do verde, na altura do texto."""
    x, y = at
    band = img[max(0, y - 14):y + 14].astype(int)
    green = (band[..., 1] > band[..., 2] + 30) & (band[..., 1] > band[..., 0] + 30)
    on = cv2.morphologyEx(green.any(0).astype(np.uint8)[None], cv2.MORPH_CLOSE, np.ones((1, 25), np.uint8))[0]
    lo, hi = x, x
    while lo > 0 and on[lo - 1]:
        lo -= 1
    while hi < len(on) - 1 and on[hi + 1]:
        hi += 1
    return float(hi - lo + 1)
