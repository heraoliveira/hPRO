"""Atualizar o hPRO sem sair dele: baixar do GitHub, conferir e reabrir (RN-143).

Usa o Git que já está no PC, com o acesso que ele já tem: nenhuma senha passa por aqui. Só avança para a versão
publicada (nunca mistura nem apaga mudanças) e, se a versão nova não abrir, volta para a que estava."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from . import __version__
from .files import read_text

ROOT = Path(__file__).resolve().parent.parent
BRANCH = "main"
_VERSION = re.compile(r'__version__\s*=\s*"([\d.]+)"')


class UpdateError(Exception):
    """Por que não deu, já em palavras para mostrar a ela."""


def newer(a: str, b: str) -> bool:
    """A versão `a` é mais nova que `b`?"""
    def parts(v: str) -> tuple[int, ...]:
        return tuple(int(n) for n in re.findall(r"\d+", v))
    return parts(a) > parts(b)


class Updater:
    def __init__(self, root: Path = ROOT, running: str = __version__, trace=print):
        self.root, self.running, self.trace = Path(root), running, trace
        self._needs = self._requirements()       # o que estava instalado quando o programa abriu
        self._seen = (0.0, running)              # (data do arquivo, versão): só lê de novo se ele mudou

    # ------------------------------------------------------------ o que há de novo
    def on_disk(self) -> str:
        """A versão que está na pasta: pode ser mais nova que a que está aberta."""
        path = self.root / "hpro" / "__init__.py"
        try:
            when = path.stat().st_mtime
            if when != self._seen[0]:
                found = _VERSION.search(read_text(path))
                self._seen = (when, found[1] if found else self.running)
        except OSError:
            pass
        return self._seen[1]

    def published(self) -> str:
        """A versão que está no GitHub. UpdateError se não der para ver."""
        self._git("fetch", "--quiet", "origin", BRANCH, why="não consegui falar com o GitHub")
        found = _VERSION.search(self._git("show", "FETCH_HEAD:hpro/__init__.py"))
        return found[1] if found else self.running

    # ------------------------------------------------------------ atualizar
    def install(self) -> str:
        """Deixa na pasta a versão mais nova e confere se ela abre. Devolve a versão. Pode levar alguns minutos."""
        before = ""
        if not newer(self.on_disk(), self.running):
            version = self.published()
            if not newer(version, self.running):
                return self.running
            before = self._git("rev-parse", "HEAD").strip()
            self._git("merge", "--ff-only", "--quiet", "FETCH_HEAD",
                      why="há arquivos do programa mudados nesta pasta, e não quis passar por cima deles")
        try:
            changed = self._requirements() != self._needs
            if changed:
                self._libraries()
            if not self._opens() and (changed or not self._libraries() or not self._opens()):
                raise UpdateError("a versão nova não abriu neste PC")
        except UpdateError:
            if before:
                self._git("reset", "--keep", before)         # volta ao que funcionava, sem tocar em mais nada
            raise
        return self.on_disk()

    def _opens(self) -> bool:
        """O programa novo carrega inteiro? Testado à parte, antes de fechar o que está aberto."""
        out = self._run([_python(), "-c", "import hpro.gui, hpro.bot, hpro.control.win"], 120)
        if out.returncode:
            self.trace("⚠ a versão nova não abriu: " + " | ".join(out.stderr.strip().splitlines()[-4:]))
        return out.returncode == 0

    def _libraries(self) -> bool:
        out = self._run([_python(), "-m", "pip", "install", "--quiet", "-r", "requirements.txt"], 900)
        if out.returncode:
            self.trace("⚠ pip: " + " | ".join(out.stderr.strip().splitlines()[-4:]))
            raise UpdateError("não consegui instalar as bibliotecas da versão nova")
        return True

    def _requirements(self) -> str:
        try:
            return read_text(self.root / "requirements.txt")
        except OSError:
            return ""

    # ------------------------------------------------------------ programas de fora
    def _git(self, *args: str, why: str = "o Git não respondeu como esperado") -> str:
        exe = shutil.which("git")
        if exe is None:
            raise UpdateError("o Git não está instalado neste PC (git-scm.com)")
        if not (self.root / ".git").exists():
            raise UpdateError("esta pasta não veio do GitHub")
        out = self._run([exe, *args], 90)
        if out.returncode:
            self.trace(f"⚠ git {args[0]}: " + " | ".join(out.stderr.strip().splitlines()[-4:]))
            raise UpdateError(why)
        return out.stdout

    def _run(self, cmd: list[str], seconds: float) -> subprocess.CompletedProcess:
        """Sem janela, sem perguntas e com prazo."""
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "PYTHONIOENCODING": "utf-8"}
        try:
            return subprocess.run(cmd, cwd=self.root, env=env, timeout=seconds, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired as e:
            raise UpdateError("demorou demais: tente de novo daqui a pouco") from e
        except OSError as e:
            raise UpdateError(f"não consegui rodar {Path(cmd[0]).name}: {e}") from e


def _python() -> str:
    """O Python deste ambiente, na forma que responde pelo terminal (o HUD roda no pythonw)."""
    exe = Path(sys.executable)
    console = exe.with_name("python.exe")
    return str(console if exe.name.lower() == "pythonw.exe" and console.exists() else exe)


def reopen(config: str, hunting: bool) -> None:
    """Abre o hPRO de novo, na mesma pasta; com `hunting`, ele volta a caçar sozinho."""
    subprocess.Popen([sys.executable, "-m", "hpro", "--config", config, *(["--hunt"] if hunting else [])],
                     stdin=subprocess.DEVNULL, close_fds=True)
