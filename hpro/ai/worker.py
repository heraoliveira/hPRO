"""Uma thread só para as consultas à IA visual, para o laço do bot nunca esperar por ela à toa.

- Uma consulta por vez (a GPU é uma só); a fila tem no máximo um pedido por tipo:
  um pedido novo do mesmo tipo substitui o antigo (não acumula imagens velhas).
- Prioridade: pergunta > impasse > resgate > batalha > resposta no chat.
- Cada pedido leva um `token` (id do encontro, tentativa de resgate...). Quem lê o resultado
  informa o token atual; resultado de outro token é descartado (resposta atrasada).
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .client import ModelMissing, OllamaClient, VisionError, VisionUnavailable
from .schemas import InvalidResult

PRIORITY = {"question": 0, "impasse": 1, "rescue": 2, "battle": 3, "answer": 4}


@dataclass
class Job:
    kind: str
    token: Any
    run: Callable[[OllamaClient], Any]      # faz a consulta e devolve o resultado já validado
    created: float = field(default_factory=time.time)


@dataclass
class Outcome:
    kind: str
    token: Any
    ok: bool
    value: Any = None
    error: str = ""
    stats: Any = None          # CallStats desta consulta (tempos e tokens)


class VisionWorker:
    def __init__(self, client: OllamaClient, log=print, retry_unavailable_s: float = 60.0):
        self.client = client
        self.log = log
        self.retry_unavailable_s = retry_unavailable_s
        self._cv = threading.Condition()
        self._pending: dict[str, Job] = {}
        self._running: Job | None = None
        self._results: dict[str, Outcome] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.disabled_reason = ""            # modelo ausente: desliga a IA na sessão (sem trocar de modelo)
        self._down_until = 0.0               # Ollama fora do ar: espera antes de tentar de novo

    # -------------------------------------------------------- ciclo de vida
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="hpro-vision")
        self._thread.start()

    def stop(self, wait: float = 1.0) -> None:
        """Não espera a consulta em andamento terminar (o HTTP só cai no timeout): o resultado é descartado."""
        self._stop.set()
        with self._cv:
            self._pending.clear()
            self._results.clear()
            self._cv.notify_all()
        if self._thread:
            self._thread.join(timeout=wait)

    @property
    def available(self) -> bool:
        return not self.disabled_reason and time.time() >= self._down_until and not self._stop.is_set()

    # -------------------------------------------------------- pedidos
    def submit(self, job: Job) -> bool:
        """False se a IA está fora ou se o mesmo pedido (tipo + token) já está na fila/rodando."""
        if not self.available:
            return False
        with self._cv:
            run = self._running
            if run is not None and run.kind == job.kind and run.token == job.token:
                return False
            old = self._pending.get(job.kind)
            if old is not None and old.token == job.token:
                return False
            self._pending[job.kind] = job          # substitui pedido antigo do mesmo tipo
            self._results.pop(job.kind, None)
            self._cv.notify()
        return True

    def busy(self, kind: str, token: Any) -> bool:
        with self._cv:
            run = self._running
            if run is not None and run.kind == kind and run.token == token:
                return True
            p = self._pending.get(kind)
            return p is not None and p.token == token

    def take(self, kind: str, token: Any) -> Outcome | None:
        """Resultado do pedido `kind` para o estado `token`; resultados de outro estado são jogados fora."""
        with self._cv:
            out = self._results.get(kind)
            if out is None:
                return None
            del self._results[kind]
            if out.token != token:
                return None
            return out

    def cancel(self, kind: str) -> None:
        with self._cv:
            self._pending.pop(kind, None)
            self._results.pop(kind, None)

    # -------------------------------------------------------- thread
    def _next(self) -> Job | None:
        with self._cv:
            while not self._stop.is_set() and not self._pending:
                self._cv.wait(timeout=0.5)
            if self._stop.is_set():
                return None
            kind = min(self._pending, key=lambda k: (PRIORITY.get(k, 9), self._pending[k].created))
            job = self._pending.pop(kind)
            self._running = job
            return job

    def _loop(self) -> None:
        while not self._stop.is_set():
            job = self._next()
            if job is None:
                break
            out = self._execute(job)
            metrics = getattr(self.client, "metrics", None)
            out.stats = metrics.last if metrics is not None else None
            with self._cv:
                self._running = None
                if not self._stop.is_set() and job.kind not in self._pending:
                    self._results[job.kind] = out   # um pedido mais novo do mesmo tipo invalida este
        with self._cv:
            self._running = None

    def _execute(self, job: Job) -> Outcome:
        try:
            value = job.run(self.client)
            return Outcome(job.kind, job.token, True, value)
        except ModelMissing as e:
            self.disabled_reason = str(e)
            self.log(f"🧠 IA visual desligada nesta sessão: {e}")
            return Outcome(job.kind, job.token, False, error=str(e))
        except VisionUnavailable as e:
            self._down_until = time.time() + self.retry_unavailable_s
            self.log(f"🧠 {e} — sigo só com a leitura tradicional; tento de novo em "
                     f"{self.retry_unavailable_s:.0f}s")
            return Outcome(job.kind, job.token, False, error=str(e))
        except InvalidResult as e:
            self.log(f"🧠 resposta da IA ({job.kind}) rejeitada: {e}")
            return Outcome(job.kind, job.token, False, error=f"inválida: {e}")
        except VisionError as e:
            self.log(f"🧠 IA ({job.kind}) falhou: {e}")
            return Outcome(job.kind, job.token, False, error=str(e))
        except Exception as e:  # noqa: BLE001 - nada da IA pode derrubar o bot
            self.log(f"🧠 erro inesperado na IA ({job.kind}): {e!r}")
            return Outcome(job.kind, job.token, False, error=repr(e))
