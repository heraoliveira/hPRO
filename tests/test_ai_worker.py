import threading
import time

from hpro.ai.client import ModelMissing, VisionTimeout, VisionUnavailable
from hpro.ai.schemas import InvalidResult
from hpro.ai.worker import Job, VisionWorker


def wait_for(fn, t=3.0):
    end = time.time() + t
    while time.time() < end:
        v = fn()
        if v is not None:
            return v
        time.sleep(0.01)
    return None


def test_result_bound_to_token_and_stale_discarded():
    w = VisionWorker(client=None, log=lambda *_: None)
    w.start()
    try:
        assert w.submit(Job("battle", 1, lambda c: "rattata"))
        time.sleep(0.2)
        assert w.take("battle", 2) is None          # outra batalha: resultado velho vai fora
        assert w.take("battle", 1) is None          # e não volta mais
        w.submit(Job("battle", 3, lambda c: "pidgey"))
        out = wait_for(lambda: w.take("battle", 3))
        assert out.ok and out.value == "pidgey"
    finally:
        w.stop()


def test_dedupe_and_replace_pending():
    gate = threading.Event()
    w = VisionWorker(client=None, log=lambda *_: None)
    w.start()
    try:
        w.submit(Job("question", 1, lambda c: gate.wait(2) and "a"))
        time.sleep(0.05)
        assert not w.submit(Job("question", 1, lambda c: "dup"))      # mesmo pedido rodando
        assert w.submit(Job("field", 1, lambda c: "velho"))
        assert not w.submit(Job("field", 1, lambda c: "dup"))          # mesmo pedido na fila
        assert w.submit(Job("field", 2, lambda c: "novo"))             # substitui (não acumula imagens)
        gate.set()
        out = wait_for(lambda: w.take("field", 2))
        assert out.value == "novo"
        assert w.take("field", 1) is None
    finally:
        w.stop()


def test_rn075_priority_question_first():
    order = []
    gate = threading.Event()
    w = VisionWorker(client=None, log=lambda *_: None)
    w.start()
    try:
        w.submit(Job("field_recheck", 0, lambda c: gate.wait(2)))
        time.sleep(0.05)
        w.submit(Job("field", 1, lambda c: order.append("field")))
        w.submit(Job("battle", 1, lambda c: order.append("battle")))
        w.submit(Job("question", 1, lambda c: order.append("question")))
        gate.set()
        wait_for(lambda: True if len(order) == 3 else None)
        assert order == ["question", "battle", "field"]
    finally:
        w.stop()


def test_failures_never_raise_and_states():
    logs = []
    w = VisionWorker(client=None, log=logs.append, retry_unavailable_s=30)
    w.start()
    try:
        def raise_(e):
            def f(c):
                raise e
            return f
        for i, e in enumerate([VisionTimeout("t"), InvalidResult("x"), RuntimeError("boom")]):
            w.submit(Job("battle", i, raise_(e)))
            out = wait_for(lambda i=i: w.take("battle", i))
            assert out is not None and not out.ok
        assert w.available
        w.submit(Job("battle", 9, raise_(VisionUnavailable("fora"))))
        wait_for(lambda: w.take("battle", 9))
        assert not w.available and not w.submit(Job("battle", 10, lambda c: 1))   # espera antes de tentar
        w._down_until = 0
        w.submit(Job("battle", 11, raise_(ModelMissing("sem modelo"))))
        wait_for(lambda: w.take("battle", 11))
        assert w.disabled_reason and not w.available        # desliga; não troca de modelo sozinho
    finally:
        w.stop()


def test_stop_during_slow_inference_does_not_hang():
    w = VisionWorker(client=None, log=lambda *_: None)
    w.start()
    w.submit(Job("battle", 1, lambda c: time.sleep(5)))
    time.sleep(0.05)
    t0 = time.time()
    w.stop(wait=0.3)
    assert time.time() - t0 < 1.0
    assert not w.available and not w.submit(Job("battle", 2, lambda c: 1))
