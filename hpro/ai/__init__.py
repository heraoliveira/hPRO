"""IA visual local (Ollama): devolve leituras validadas."""
from __future__ import annotations

import threading
import time

from .client import Metrics, OllamaClient, VisionError
from .worker import Job, Outcome, VisionWorker


def start_ollama(log=print) -> bool:
    """Abre o Ollama do Windows se ele estiver instalado e fechado. True = mandou abrir."""
    import os
    import shutil
    import subprocess
    import sys
    if sys.platform != "win32":
        return False
    base = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama")
    app = os.path.join(base, "ollama app.exe")
    exe = os.path.join(base, "ollama.exe")
    if not os.path.exists(exe):
        exe = shutil.which("ollama")
    try:
        if os.path.exists(app):
            subprocess.Popen([app], creationflags=0x08000000)            # ícone da lhama na bandeja
        elif exe:
            subprocess.Popen([exe, "serve"], creationflags=0x08000000)   # sem janela
        else:
            log("🧠 não achei o Ollama instalado (como instalar: README, “IA local”)")
            return False
    except OSError as e:
        log(f"🧠 não consegui abrir o Ollama: {e}")
        return False
    log("🧠 o Ollama estava fechado: abrindo…")
    return True


__all__ = ["VisionService", "OllamaClient", "Metrics", "Job", "Outcome", "VisionWorker"]


class VisionService:
    """Ponto único do bot para a IA visual: liga/desliga por tarefa, verifica o modelo e mede tudo."""

    def __init__(self, cfg, log=print, client: OllamaClient | None = None, trace=None):
        self.cfg = cfg
        self.log = log                   # o que interessa a quem joga
        self.trace = trace or log        # tempos e detalhes: só no arquivo de registro
        self.metrics = Metrics()
        self.client = client or OllamaClient(cfg.url, cfg.model, cfg.timeout_s, cfg.keep_alive, cfg.num_ctx,
                                             self.metrics)
        self.worker = VisionWorker(self.client, self.trace)
        self.started = False
        self._memory_logged = False
        self._stopping = threading.Event()

    @property
    def active(self) -> bool:
        return bool(self.cfg.enabled) and self.started and self.worker.available

    def start_async(self) -> None:
        """Liga sem segurar o bot: abrir o Ollama leva até meio minuto e a caça não precisa esperar."""
        if self.cfg.enabled:
            self._stopping.clear()
            threading.Thread(target=self.start, daemon=True, name="hpro-ia-inicio").start()

    def start(self) -> bool:
        if not self.cfg.enabled:
            return False
        try:
            models = self._models_or_start_ollama()
        except VisionError as e:
            self.log(f"🧠 IA local indisponível ({e}): sigo sem ela e tento de novo depois")
            self.worker._down_until = time.time() + self.worker.retry_unavailable_s
            self.worker.start()
            self.started = True
            return False
        if self._stopping.is_set():              # pararam o bot enquanto o Ollama abria
            return False
        if not self.client.has_model(models):
            self.worker.disabled_reason = (f"modelo '{self.cfg.model}' não está instalado "
                                           f"(rode no terminal: ollama pull {self.cfg.model})")
            self.log(f"🧠 IA visual desligada: {self.worker.disabled_reason}")
            return False
        self.worker.start()
        self.started = True
        self.log(f"🧠 IA local pronta ({self.cfg.model})")
        return True

    def _models_or_start_ollama(self) -> list[str]:
        try:
            return self.client.installed_models(timeout=4.0)
        except VisionError:
            if self._stopping.is_set() or not start_ollama(self.log):
                raise
        deadline = time.time() + 25
        while True:                       # o Ollama leva alguns segundos para subir
            time.sleep(1.0)
            try:
                return self.client.installed_models(timeout=3.0)
            except VisionError:
                if self._stopping.is_set() or time.time() > deadline:
                    raise

    def stop(self) -> None:
        self._stopping.set()
        self.worker.stop()
        if self.metrics.calls:
            self.trace(f"🧠 resumo da IA visual: {self.metrics.summary()}")
        if self.started:
            try:
                self.client.unload()
                self.trace("🧠 modelo descarregado do Ollama (memória liberada)")
            except VisionError:
                pass
        self.started = False

    def report_memory(self) -> None:
        """Uma vez por sessão, depois da 1ª consulta: quanto do modelo foi para a placa de vídeo e para a RAM."""
        if self._memory_logged:
            return
        self._memory_logged = True
        try:
            split = self.client.memory_split()
        except VisionError:
            return
        if split is None:
            return
        gpu, ram = split
        self.trace(f"🧠 memória do modelo: {gpu:.1f} GB na placa de vídeo, {ram:.1f} GB na RAM")
        if ram > 1.5:                     # a 8b deixa uns 0,7 GB na RAM, e isso já está nos tempos de espera
            self.log("⚠ a IA não coube toda na placa de vídeo junto com o jogo e vai responder mais devagar: "
                     "experimente o modelo qwen2.5vl:3b em Ajustes")

    def submit(self, kind: str, token, run) -> bool:
        return self.active and self.worker.submit(Job(kind, token, run))

    def take(self, kind: str, token) -> Outcome | None:
        out = self.worker.take(kind, token)
        if out is not None and out.ok and out.stats is not None:
            self.trace(f"🧠 {out.stats.line()}")
            self.report_memory()
        return out

    def cancel(self, kind: str) -> None:
        self.worker.cancel(kind)

    def busy(self, kind: str, token) -> bool:
        return self.worker.busy(kind, token)
