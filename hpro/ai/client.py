"""Cliente do Ollama local (POST /api/chat), com imagens e saída em JSON Schema.

Só fala com o Ollama da própria máquina (configurável em vision.url). Nada vai para a nuvem.
"""
from __future__ import annotations

import base64
import json
import socket
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np


# ---------------------------------------------------------------- erros
class VisionError(Exception):
    """Falha ao consultar a IA visual (o bot segue sem ela)."""


class VisionUnavailable(VisionError):
    """O Ollama não respondeu (fechado, porta errada)."""


class ModelMissing(VisionError):
    """O modelo configurado não está instalado no Ollama."""


class VisionTimeout(VisionError):
    pass


class BadResponse(VisionError):
    """HTTP inesperado, corpo sem message.content ou JSON malformado."""


class ImageError(VisionError):
    """Imagem ausente, vazia ou impossível de codificar."""


# ---------------------------------------------------------------- imagens
def encode_image(img: np.ndarray | None, max_side: int = 1280, fmt: str = ".png") -> str:
    """BGR/cinza do OpenCV -> base64. Reduz só o que passa de `max_side` (preserva texto pequeno)."""
    if img is None or not isinstance(img, np.ndarray) or img.size == 0:
        raise ImageError("imagem ausente ou vazia")
    if img.ndim not in (2, 3) or (img.ndim == 3 and img.shape[2] not in (1, 3, 4)):
        raise ImageError(f"formato de imagem inválido {img.shape}")
    if img.dtype != np.uint8:
        raise ImageError(f"tipo de pixel inválido {img.dtype}")
    h, w = img.shape[:2]
    if min(h, w) < 8:
        raise ImageError(f"imagem pequena demais ({w}x{h})")
    if max(h, w) > max_side:
        s = max_side / max(h, w)
        img = cv2.resize(img, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA)
    params = [cv2.IMWRITE_JPEG_QUALITY, 90] if fmt == ".jpg" else []
    ok, buf = cv2.imencode(fmt, img, params)
    if not ok:
        raise ImageError("falha ao codificar a imagem")
    return base64.b64encode(buf.tobytes()).decode("ascii")


def upscale(img: np.ndarray, factor: float) -> np.ndarray:
    """Amplia recortes pequenos (nome, selo do shiny) para o modelo enxergar o detalhe."""
    if img is None or img.size == 0 or factor == 1:
        return img
    return cv2.resize(img, None, fx=factor, fy=factor, interpolation=cv2.INTER_CUBIC)


# ---------------------------------------------------------------- métricas
@dataclass
class CallStats:
    task: str
    ok: bool
    wall_s: float
    load_s: float = 0.0
    prompt_s: float = 0.0        # avaliação do prompt (inclui o processamento das imagens)
    gen_s: float = 0.0
    prompt_tokens: int = 0
    out_tokens: int = 0
    error: str = ""

    def line(self) -> str:
        if not self.ok:
            return f"{self.task}: falhou em {self.wall_s:.1f}s ({self.error})"
        return (f"{self.task}: {self.wall_s:.1f}s (carga {self.load_s:.1f}s, entrada {self.prompt_tokens} tok/"
                f"{self.prompt_s:.1f}s, saída {self.out_tokens} tok/{self.gen_s:.1f}s)")


@dataclass
class Metrics:
    calls: int = 0
    failures: int = 0
    timeouts: int = 0
    total_s: float = 0.0
    started: float = field(default_factory=time.time)
    last: CallStats | None = None
    by_task: dict[str, int] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def add(self, st: CallStats, timeout: bool = False) -> None:
        with self._lock:
            self.calls += 1
            self.total_s += st.wall_s
            self.by_task[st.task] = self.by_task.get(st.task, 0) + 1
            if not st.ok:
                self.failures += 1
            if timeout:
                self.timeouts += 1
            self.last = st

    def summary(self) -> str:
        mins = max(1e-6, (time.time() - self.started) / 60)
        avg = self.total_s / self.calls if self.calls else 0.0
        tasks = ", ".join(f"{k} {v}" for k, v in sorted(self.by_task.items())) or "nenhuma"
        return (f"{self.calls} consultas ({self.calls / mins:.2f}/min, média {avg:.1f}s; {tasks}); "
                f"{self.failures} falhas, {self.timeouts} timeouts")


def _ns(v: Any) -> float:
    return float(v) / 1e9 if isinstance(v, (int, float)) else 0.0


# ---------------------------------------------------------------- cliente
class OllamaClient:
    def __init__(self, url: str = "http://127.0.0.1:11434", model: str = "qwen3-vl:8b-instruct",
                 timeout: float = 45.0, keep_alive: str | int = "30m", num_ctx: int = 4096,
                 metrics: Metrics | None = None, opener=None):
        self.url = url.rstrip("/")
        if not self.url.lower().startswith(("http://", "https://")):
            self.url = "http://" + self.url.split("://")[-1]
        self.model = model
        self.timeout = timeout
        self.keep_alive = keep_alive
        self.num_ctx = num_ctx
        self.metrics = metrics or Metrics()
        # `opener`: injetável nos testes. Sem proxy: as telas não passam por outro computador
        self._open = opener or urllib.request.build_opener(urllib.request.ProxyHandler({})).open

    # -------------------------------------------------------- HTTP
    def _request(self, path: str, body: dict | None, timeout: float) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.url + path, data, {"Content-Type": "application/json"},
                                     method="POST" if body is not None else "GET")
        try:
            with self._open(req, timeout=timeout) as r:
                status = getattr(r, "status", 200)
                raw = r.read()
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = json.loads(e.read() or b"{}").get("error", "")
            except (ValueError, AttributeError):
                pass
            if e.code == 404 and "model" in detail.lower():
                raise ModelMissing(f"modelo '{self.model}' não instalado (rode: ollama pull {self.model})") from e
            raise BadResponse(f"HTTP {e.code} {detail}".strip()) from e
        except (TimeoutError, socket.timeout) as e:
            raise VisionTimeout(f"sem resposta em {timeout:.0f}s") from e
        except urllib.error.URLError as e:
            if isinstance(e.reason, (TimeoutError, socket.timeout)):
                raise VisionTimeout(f"sem resposta em {timeout:.0f}s") from e
            raise VisionUnavailable(f"Ollama indisponível em {self.url} ({e.reason})") from e
        except (ConnectionError, OSError) as e:
            raise VisionUnavailable(f"Ollama indisponível em {self.url} ({e})") from e
        if status != 200:
            raise BadResponse(f"HTTP {status}")
        try:
            out = json.loads(raw)
        except ValueError as e:
            raise BadResponse("resposta HTTP não é JSON") from e
        if not isinstance(out, dict):
            raise BadResponse("resposta HTTP inesperada")
        return out

    def installed_models(self, timeout: float = 5.0) -> list[str]:
        out = self._request("/api/tags", None, timeout)
        models = out.get("models")
        if not isinstance(models, list):
            raise BadResponse("lista de modelos inválida")
        return [m.get("name", "") for m in models if isinstance(m, dict)]

    def loaded(self, timeout: float = 4.0) -> list[dict]:
        """Modelos carregados agora (GET /api/ps): nome, tamanho total e quanto está na placa de vídeo."""
        out = self._request("/api/ps", None, timeout)
        models = out.get("models")
        return [m for m in models if isinstance(m, dict)] if isinstance(models, list) else []

    def memory_split(self, timeout: float = 4.0) -> tuple[float, float] | None:
        """(GB na placa de vídeo, GB na RAM) do modelo configurado, ou None se não está carregado."""
        want = self.model if ":" in self.model else self.model + ":latest"
        for m in self.loaded(timeout):
            if m.get("name") == want or m.get("model") == want:
                size = float(m.get("size") or 0)
                vram = float(m.get("size_vram") or 0)
                return vram / 1e9, max(0.0, size - vram) / 1e9
        return None

    def unload(self, timeout: float = 5.0) -> None:
        """Descarrega o modelo agora (keep_alive 0): libera a RAM/VRAM do processo do Ollama."""
        self._request("/api/generate", {"model": self.model, "keep_alive": 0}, timeout)

    def has_model(self, models: list[str] | None = None) -> bool:
        models = self.installed_models() if models is None else models
        want = self.model if ":" in self.model else self.model + ":latest"
        return want in models

    def chat(self, task: str, prompt: str, images: list[np.ndarray] | None = None,
             schema: dict | None = None, system: str = "", max_side: int = 1280,
             num_predict: int = 512, timeout: float = 0.0) -> dict:
        """Uma consulta. Devolve o JSON (dict) de message.content; nunca o texto livre."""
        enc = [encode_image(i, max_side) for i in images] if images else []
        if images is not None and not enc:
            raise ImageError("nenhuma imagem para analisar")
        msgs: list[dict] = []
        if system:
            msgs.append({"role": "system", "content": system})
        user: dict = {"role": "user", "content": prompt}
        if enc:
            user["images"] = enc
        msgs.append(user)
        body = {"model": self.model, "messages": msgs, "stream": False,
                "format": schema if schema is not None else "json",
                "keep_alive": self.keep_alive,
                "options": {"temperature": 0, "num_ctx": self.num_ctx, "num_predict": num_predict}}
        t0 = time.time()
        try:
            out = self._request("/api/chat", body, timeout or self.timeout)
            msg = out.get("message")
            content = msg.get("content") if isinstance(msg, dict) else None
            if not isinstance(content, str) or not content.strip():
                raise BadResponse("resposta sem message.content")
            try:
                parsed = json.loads(content)
            except ValueError as e:
                raise BadResponse("message.content não é JSON válido") from e
            if not isinstance(parsed, dict):
                raise BadResponse("JSON da resposta não é um objeto")
        except VisionError as e:
            self.metrics.add(CallStats(task, False, time.time() - t0, error=str(e)),
                             timeout=isinstance(e, VisionTimeout))
            raise
        st = CallStats(task, True, time.time() - t0, _ns(out.get("load_duration")),
                       _ns(out.get("prompt_eval_duration")), _ns(out.get("eval_duration")),
                       int(out.get("prompt_eval_count") or 0), int(out.get("eval_count") or 0))
        self.metrics.add(st)
        return parsed
