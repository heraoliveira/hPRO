"""OCR de linhas curtas (RapidOCR / ONNX, roda em CPU).

Gasto de CPU (RN-129): o RapidOCR vem ajustado para fotos. Ele ampliava qualquer recorte até 736 pixels de altura (uma
frase de batalha custava 25× mais) e usava todos os núcleos, que ficavam girando à espera de trabalho."""
from __future__ import annotations

import hashlib
import threading
from collections import OrderedDict

import cv2
import numpy as np

_engine = None
_lock = threading.Lock()
_memo: OrderedDict[tuple, str] = OrderedDict()     # recorte idêntico -> texto (títulos, nomes, painel parados)
_MEMO_MAX = 256
THREADS = 1                # duas seriam só um pouco mais rápidas gastando quase o dobro


def _get():
    global _engine
    with _lock:
        if _engine is None:
            from rapidocr_onnxruntime import RapidOCR
            _rest_when_idle()
            _engine = RapidOCR(det_limit_type="max", det_limit_side_len=960, intra_op_num_threads=THREADS,
                               inter_op_num_threads=1)
        return _engine


def _rest_when_idle() -> None:
    """As threads do ONNX dormem entre uma leitura e outra (o padrão é girar em falso, gastando CPU)."""
    from rapidocr_onnxruntime.utils.infer_engine import OrtInferSession
    make = OrtInferSession._init_sess_opts
    if getattr(make, "rests", False):
        return

    def quiet(config):
        opts = make(config)
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
        opts.add_session_config_entry("session.inter_op.allow_spinning", "0")
        return opts
    quiet.rests = True
    OrtInferSession._init_sess_opts = staticmethod(quiet)


def _texts(result) -> list[str]:
    out = []
    for item in result or []:
        if isinstance(item, (list, tuple)):
            if len(item) >= 2 and isinstance(item[1], str):
                out.append(item[1])
            elif item and isinstance(item[0], str):
                out.append(item[0])
    return out


def read_line(img: np.ndarray, upscale: float = 3.0, detect: bool = False) -> str:
    """Lê o texto de um recorte (BGR). detect=False é mais rápido para uma linha só.

    Recorte igual, pixel a pixel, a um já lido devolve o mesmo texto sem rodar o OCR de novo."""
    if img is None or img.size == 0:
        return ""
    key = (img.shape, upscale, detect, hashlib.blake2b(np.ascontiguousarray(img), digest_size=16).digest())
    with _lock:
        if key in _memo:
            _memo.move_to_end(key)
            return _memo[key]
    if upscale != 1.0:
        img = cv2.resize(img, None, fx=upscale, fy=upscale, interpolation=cv2.INTER_CUBIC)
    res, _ = _get()(img, use_det=detect, use_cls=False, use_rec=True)
    text = " ".join(_texts(res)).strip()
    with _lock:
        _memo[key] = text
        while len(_memo) > _MEMO_MAX:
            _memo.popitem(last=False)
    return text


def read_boxes(img: np.ndarray, upscale: float = 1.5) -> list[tuple[str, tuple[int, int, int, int]]]:
    """Lê várias linhas; devolve (texto, (x1, y1, x2, y2)) em coordenadas do recorte original."""
    if img is None or img.size == 0:
        return []
    big = cv2.resize(img, None, fx=upscale, fy=upscale, interpolation=cv2.INTER_CUBIC) if upscale != 1 else img
    res, _ = _get()(big, use_cls=False)
    out = []
    for box, text, *_ in res or []:
        xs, ys = [p[0] / upscale for p in box], [p[1] / upscale for p in box]
        out.append((text, (int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys)))))
    return out


def read_block(img: np.ndarray, upscale: float = 1.5) -> list[tuple[str, tuple[int, int]]]:
    """Como `read_boxes`, com o centro de cada linha."""
    return [(t, ((x1 + x2) // 2, (y1 + y2) // 2)) for t, (x1, y1, x2, y2) in read_boxes(img, upscale)]
