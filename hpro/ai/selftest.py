"""Teste real da IA visual: Ollama no ar, modelo instalado e uma imagem com resposta conhecida."""
from __future__ import annotations

import random
import time

import cv2
import numpy as np

from .client import OllamaClient, VisionError
from .schemas import InvalidResult, _conf, _obj, _str

COLORS = {"red": (40, 40, 220), "green": (60, 180, 60), "blue": (220, 90, 40), "yellow": (40, 220, 230)}

SCHEMA = {
    "type": "object",
    "properties": {"code": {"type": "string"}, "color": {"type": "string", "enum": list(COLORS)},
                   "confidence": {"type": "number", "minimum": 0, "maximum": 1}},
    "required": ["code", "color", "confidence"],
}


def make_test_image(code: str, color: str) -> np.ndarray:
    img = np.full((240, 480, 3), 235, np.uint8)
    cv2.rectangle(img, (20, 60), (140, 180), COLORS[color], -1)
    cv2.putText(img, code, (170, 145), cv2.FONT_HERSHEY_SIMPLEX, 2.2, (20, 20, 20), 5)
    return img


def run_selftest(client: OllamaClient, log=print, image: np.ndarray | None = None) -> bool:
    """Passo a passo com mensagens claras. True = visão funcionando."""
    try:
        models = client.installed_models()
    except VisionError as e:
        log(f"🧠 ❌ não consegui falar com o Ollama em {client.url}: {e}. O Ollama está aberto?")
        return False
    log(f"🧠 Ollama encontrado. Modelos: {', '.join(models) or 'nenhum'}")
    if not client.has_model(models):
        log(f"🧠 ❌ o modelo configurado '{client.model}' não está instalado. No terminal: ollama pull {client.model}")
        return False
    code = f"HP{random.randint(10, 99)}"
    color = random.choice(list(COLORS))
    img = image if image is not None else make_test_image(code, color)
    log(f"🧠 enviando uma imagem de teste para {client.model} (a 1ª vez carrega o modelo na GPU, pode demorar)…")
    t0 = time.time()
    try:
        out = _obj(client.chat("teste", "Read the black text code in the image and say the color of the square. "
                               "Answer JSON: code, color (red/green/blue/yellow), "
                               "confidence (a number from 0 to 1, e.g. 0.9).", [img], SCHEMA,
                               max_side=640, num_predict=64))
        got_code, got_color = _str(out, "code", 20).upper().replace(" ", ""), _str(out, "color", 10).lower()
        _conf(out)
    except (VisionError, InvalidResult) as e:
        log(f"🧠 ❌ a consulta visual falhou: {e}")
        return False
    dt = time.time() - t0
    st = client.metrics.last
    log(f"🧠 resposta em {dt:.1f}s: código {got_code!r} (esperado {code!r}), cor {got_color!r} (esperado {color!r})")
    if st is not None:
        log(f"   {st.line()}")
    try:
        split = client.memory_split()
        if split:
            log(f"   memória do modelo: {split[0]:.1f} GB na placa de vídeo, {split[1]:.1f} GB na RAM"
                + ("  ⚠ parte na RAM: mais lento; o qwen2.5vl:3b cabe inteiro na placa" if split[1] > 1.5 else ""))
    except VisionError:
        pass
    ok = image is not None or (got_code == code and got_color == color)
    log("🧠 ✅ visão funcionando" if ok else "🧠 ⚠ o modelo respondeu, mas leu a imagem errado")
    return ok
