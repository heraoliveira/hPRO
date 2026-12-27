"""Cliente multimodal do Ollama (/api/chat) com HTTP simulado: nada aqui precisa do Ollama de verdade."""
import base64
import io
import json
import socket
import urllib.error

import cv2
import numpy as np
import pytest

from hpro.ai.client import (
    BadResponse,
    ImageError,
    ModelMissing,
    OllamaClient,
    VisionTimeout,
    VisionUnavailable,
    encode_image,
)


class Resp:
    def __init__(self, body, status=200):
        self.body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.status = status

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def opener(reply=None, exc=None, calls=None):
    def _open(req, timeout=None):
        if calls is not None:
            calls.append({"url": req.full_url, "method": req.get_method(), "timeout": timeout,
                          "body": json.loads(req.data) if req.data else None})
        if exc is not None:
            raise exc
        return reply
    return _open


def chat_reply(content, **extra):
    body = {"model": "qwen2.5vl:7b", "message": {"role": "assistant", "content": content}, "done": True,
            "total_duration": 2_000_000_000, "load_duration": 100_000_000, "prompt_eval_count": 800,
            "prompt_eval_duration": 900_000_000, "eval_count": 40, "eval_duration": 500_000_000}
    body.update(extra)
    return Resp(body)


IMG = np.full((60, 80, 3), 128, np.uint8)
SCHEMA = {"type": "object", "properties": {"a": {"type": "integer"}}, "required": ["a"]}


def test_request_format_and_content_extraction():
    calls = []
    c = OllamaClient("http://127.0.0.1:11434/", "qwen2.5vl:7b", 30, "30m", 4096,
                     opener=opener(chat_reply('{"a": 1}'), calls=calls))
    out = c.chat("teste", "olhe", [IMG], SCHEMA, system="sys")
    assert out == {"a": 1}
    call = calls[0]
    assert call["url"] == "http://127.0.0.1:11434/api/chat" and call["method"] == "POST"
    body = call["body"]
    assert body["model"] == "qwen2.5vl:7b" and body["stream"] is False
    assert body["format"] == SCHEMA and body["keep_alive"] == "30m"
    assert body["options"]["num_ctx"] == 4096 and body["options"]["temperature"] == 0
    assert body["messages"][0] == {"role": "system", "content": "sys"}
    user = body["messages"][1]
    assert user["role"] == "user" and user["content"] == "olhe" and len(user["images"]) == 1
    png = base64.b64decode(user["images"][0])
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR).shape == IMG.shape
    st = c.metrics.last
    assert st.ok and st.prompt_tokens == 800 and st.out_tokens == 40 and abs(st.load_s - 0.1) < 1e-6


def test_text_only_uses_json_format():
    calls = []
    c = OllamaClient(opener=opener(chat_reply('{"kind": "run"}'), calls=calls))
    assert c.chat("turno", "oi")["kind"] == "run"
    assert calls[0]["body"]["format"] == "json" and "images" not in calls[0]["body"]["messages"][0]


@pytest.mark.parametrize("img", [None, np.zeros((0, 0, 3), np.uint8), np.zeros((4, 4, 3), np.uint8),
                                 np.zeros((50, 50, 3), np.float32), np.zeros((50, 50, 5), np.uint8), "x"])
def test_invalid_images(img):
    with pytest.raises(ImageError):
        encode_image(img)


def test_empty_image_list_never_calls_ollama():
    calls = []
    c = OllamaClient(opener=opener(chat_reply('{"a":1}'), calls=calls))
    with pytest.raises(ImageError):
        c.chat("x", "p", [], SCHEMA)
    with pytest.raises(ImageError):
        c.chat("x", "p", [None], SCHEMA)
    assert calls == []


def test_encode_failure(monkeypatch):
    monkeypatch.setattr(cv2, "imencode", lambda *a, **k: (False, None))
    with pytest.raises(ImageError):
        encode_image(IMG)


def test_large_image_is_reduced_small_kept():
    big = np.zeros((2000, 3000, 3), np.uint8)
    dec = cv2.imdecode(np.frombuffer(base64.b64decode(encode_image(big, 1280)), np.uint8), cv2.IMREAD_COLOR)
    assert max(dec.shape[:2]) == 1280
    dec = cv2.imdecode(np.frombuffer(base64.b64decode(encode_image(IMG, 1280)), np.uint8), cv2.IMREAD_COLOR)
    assert dec.shape == IMG.shape


def http_error(code, body):
    return urllib.error.HTTPError("http://x/api/chat", code, "err", {}, io.BytesIO(json.dumps(body).encode()))


def test_rn070_model_missing():
    c = OllamaClient(model="qwen2.5vl:7b", opener=opener(exc=http_error(404, {"error": "model 'qwen2.5vl:7b' "
                                                                                     "not found"})))
    with pytest.raises(ModelMissing) as e:
        c.chat("x", "p", [IMG], SCHEMA)
    assert "ollama pull qwen2.5vl:7b" in str(e.value)


def test_ollama_down():
    c = OllamaClient(opener=opener(exc=urllib.error.URLError(ConnectionRefusedError(10061, "refused"))))
    with pytest.raises(VisionUnavailable):
        c.chat("x", "p", [IMG], SCHEMA)
    assert c.metrics.failures == 1


@pytest.mark.parametrize("exc", [socket.timeout("timed out"), TimeoutError(),
                                 urllib.error.URLError(socket.timeout("timed out"))])
def test_timeout(exc):
    c = OllamaClient(opener=opener(exc=exc))
    with pytest.raises(VisionTimeout):
        c.chat("x", "p", [IMG], SCHEMA)
    assert c.metrics.timeouts == 1


@pytest.mark.parametrize("reply", [
    Resp(b"<html>oops</html>"),                          # HTTP sem JSON
    Resp({"done": True}),                               # sem message
    Resp({"message": {"content": ""}}),                 # vazio
    chat_reply("isto não é json"),                      # message.content malformado
    chat_reply("[1, 2]"),                               # JSON que não é objeto
    Resp({"message": {"content": "{}"}}, status=500),   # status inesperado
    Resp({"response": '{"a": 1}'}),                     # formato antigo do /api/generate
])
def test_bad_responses(reply):
    with pytest.raises(BadResponse):
        OllamaClient(opener=opener(reply)).chat("x", "p", [IMG], SCHEMA)


def test_http_500():
    with pytest.raises(BadResponse):
        OllamaClient(opener=opener(exc=http_error(500, {"error": "out of memory"}))).chat("x", "p", [IMG], SCHEMA)


def test_installed_models():
    c = OllamaClient(model="qwen2.5vl:7b", opener=opener(Resp({"models": [{"name": "qwen2.5vl:7b"},
                                                                          {"name": "qwen2.5vl:3b"}]})))
    models = c.installed_models()
    assert c.has_model(models)
    c.model = "qwen2.5vl:32b"
    assert not c.has_model(models)       # sem troca automática para outro modelo


def test_rn074_unload_and_memory_split():
    calls = []
    ps = Resp({"models": [{"name": "qwen2.5vl:7b", "size": 7_000_000_000, "size_vram": 4_500_000_000}]})

    def _open(req, timeout=None):
        calls.append((req.full_url, json.loads(req.data) if req.data else None))
        return ps if req.full_url.endswith("/api/ps") else Resp({"done": True})
    c = OllamaClient(model="qwen2.5vl:7b", opener=_open)
    gpu, ram = c.memory_split()
    assert abs(gpu - 4.5) < 0.01 and abs(ram - 2.5) < 0.01
    c.unload()
    assert calls[-1] == ("http://127.0.0.1:11434/api/generate", {"model": "qwen2.5vl:7b", "keep_alive": 0})


def test_rn144_images_go_straight_to_ollama_without_a_proxy(monkeypatch):
    """Com um proxy no Windows, as telas do jogo passariam por outro computador."""
    import http.server
    import threading
    seen = []

    class Ollama(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"models": [{"name": "m"}]}')

        def log_message(self, *_a):
            pass
    server = http.server.HTTPServer(("127.0.0.1", 0), Ollama)
    threading.Thread(target=server.handle_request, daemon=True).start()
    for name in ("http_proxy", "HTTP_PROXY", "all_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)
    try:
        assert OllamaClient(f"http://127.0.0.1:{server.server_port}", "m").installed_models() == ["m"]
    finally:
        server.server_close()
    assert seen == ["/api/tags"]                                    # caminho simples: não foi um pedido de proxy
    assert OllamaClient("file:///C:/segredo", "m").url.startswith("http://")
