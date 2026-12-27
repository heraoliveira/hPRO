"""Gravar arquivos sem deixar metade no disco."""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

_lock = threading.Lock()


def write_atomic(path: Path, data: bytes | str) -> None:
    """Grava num arquivo ao lado e troca pelo definitivo: um travamento no meio não estraga o que existia.

    Uma gravação por vez: o bot e o HUD gravam o mesmo config.yaml."""
    path = Path(path)
    raw = data.encode("utf-8") if isinstance(data, str) else data
    with _lock:
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(raw)
        for i in range(5):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:              # Windows: antivírus ou editor com o arquivo aberto
                if i == 4:
                    raise
                time.sleep(0.05 * (i + 1))


def read_text(path: Path) -> str:
    """Lê um arquivo que outro pode estar trocando agora (no Windows isso dá “acesso negado” por um instante)."""
    for i in range(5):
        try:
            return Path(path).read_text("utf-8")
        except PermissionError:
            if i == 4:
                raise
            time.sleep(0.05 * (i + 1))
    raise AssertionError("inalcançável")
