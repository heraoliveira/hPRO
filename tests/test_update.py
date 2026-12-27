"""Atualizar pelo HUD (RN-143), com repositórios Git de verdade numa pasta temporária."""
import shutil
import subprocess
from pathlib import Path

import pytest

from hpro import update
from hpro.update import UpdateError, Updater, newer

from .test_ui import needs_display, open_app

PUBLISHED = Updater.published                  # o conftest desliga a rede: aqui o “GitHub” é uma pasta
needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="sem o Git")


def git(where, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=where, check=True,
                          capture_output=True, text=True).stdout


def publish(repo: Path, version: str, **files):
    (repo / "hpro").mkdir(exist_ok=True)
    for name in ("gui", "bot"):
        (repo / "hpro" / f"{name}.py").write_text("", "utf-8")
    (repo / "hpro" / "control").mkdir(exist_ok=True)
    for name in ("__init__", "win"):
        (repo / "hpro" / "control" / f"{name}.py").write_text("", "utf-8")
    (repo / "hpro" / "__init__.py").write_text(f'__version__ = "{version}"\n', "utf-8")
    (repo / "requirements.txt").write_text(files.pop("needs", "numpy\n"), "utf-8")
    for name, text in files.items():
        (repo / "hpro" / f"{name}.py").write_text(text, "utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", version)


@pytest.fixture
def pair(tmp_path, monkeypatch):
    """(o que está publicado, a pasta dela)"""
    monkeypatch.setattr(Updater, "published", PUBLISHED)
    origin, hers = tmp_path / "origin", tmp_path / "hers"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    publish(origin, "1.0.0")
    git(tmp_path, "clone", "-q", str(origin), str(hers))
    return origin, hers


def updater(hers, running="1.0.0"):
    u = Updater(hers, running, lambda _t: None)
    u.pip = []
    u._libraries = lambda: u.pip.append(1) or True
    return u


def test_rn143_versions_compare_as_numbers():
    assert newer("1.10.0", "1.9.3") and newer("2.0", "1.99.99")
    assert not newer("1.9.3", "1.10.0") and not newer("1.2.3", "1.2.3") and not newer("", "1.0.0")


@needs_git
def test_rn143_downloads_checks_and_keeps_her_files(pair):
    origin, hers = pair
    (hers / "config.yaml").write_text("zone: minha\n", "utf-8")
    u = updater(hers)
    assert u.published() == "1.0.0" and u.install() == "1.0.0"          # nada de novo
    publish(origin, "1.1.0")
    assert u.published() == "1.1.0" and u.on_disk() == "1.0.0"          # ver não muda a pasta
    assert u.install() == "1.1.0" == u.on_disk() and not u.pip
    assert (hers / "config.yaml").read_text("utf-8") == "zone: minha\n"


@needs_git
def test_rn143_new_libraries_are_installed(pair):
    origin, hers = pair
    u = updater(hers)
    publish(origin, "1.1.0", needs="numpy\nmss\n")
    assert u.install() == "1.1.0" and u.pip == [1]


@needs_git
def test_rn143_a_version_that_does_not_open_is_undone(pair):
    origin, hers = pair
    publish(origin, "1.1.0", gui="import biblioteca_que_nao_existe\n")
    u = updater(hers)
    with pytest.raises(UpdateError, match="não abriu"):
        u.install()
    assert u.on_disk() == "1.0.0" and git(hers, "status", "--porcelain", "-uno") == ""


@needs_git
def test_rn143_changed_program_files_are_not_overwritten(pair):
    origin, hers = pair
    publish(origin, "1.1.0", gui="x = 1\n")
    (hers / "hpro" / "gui.py").write_text("mudei = 1\n", "utf-8")
    with pytest.raises(UpdateError, match="mudados nesta pasta"):
        updater(hers).install()
    assert (hers / "hpro" / "gui.py").read_text("utf-8") == "mudei = 1\n"


@needs_git
def test_rn143_version_already_in_the_folder_needs_no_network(pair):
    origin, hers = pair
    u = updater(hers)
    shutil.rmtree(origin, ignore_errors=True)
    (hers / "hpro" / "__init__.py").write_text('__version__ = "1.2.0"\n', "utf-8")
    assert u.on_disk() == "1.2.0" and u.install() == "1.2.0"


@needs_git
def test_rn143_missing_library_is_installed_before_giving_up(pair):
    origin, hers = pair
    publish(origin, "1.1.0", gui="import extra\n")
    u = updater(hers)
    u._libraries = lambda: (hers / "extra.py").write_text("", "utf-8") is not None      # o pip trouxe a que faltava
    assert u.install() == "1.1.0"
    (hers / "extra.py").unlink()

    def fails():
        raise UpdateError("não consegui instalar as bibliotecas da versão nova")
    publish(origin, "1.2.0", gui="import outra\n")
    u = updater(hers, "1.1.0")
    u._libraries = fails
    with pytest.raises(UpdateError, match="bibliotecas"):
        u.install()
    assert u.on_disk() == "1.1.0"


def test_rn143_uses_the_console_python_of_the_same_environment(tmp_path, monkeypatch):
    for name in ("pythonw.exe", "python.exe"):
        (tmp_path / name).write_text("")
    monkeypatch.setattr(update.sys, "executable", str(tmp_path / "pythonw.exe"))
    assert update._python() == str(tmp_path / "python.exe")
    (tmp_path / "python.exe").unlink()
    assert update._python() == str(tmp_path / "pythonw.exe")


def test_rn143_says_why_it_could_not(tmp_path, monkeypatch):
    monkeypatch.setattr(Updater, "published", PUBLISHED)
    u = Updater(tmp_path, "1.0.0", lambda _t: None)
    monkeypatch.setattr(update.shutil, "which", lambda _n: None)
    with pytest.raises(UpdateError, match="Git não está instalado"):
        u.published()
    monkeypatch.setattr(update.shutil, "which", lambda _n: "git")
    with pytest.raises(UpdateError, match="não veio do GitHub"):
        u.published()
    (tmp_path / ".git").mkdir()

    def slow(*_a, **_k):
        raise subprocess.TimeoutExpired("git", 90)
    monkeypatch.setattr(update.subprocess, "run", slow)
    with pytest.raises(UpdateError, match="demorou"):
        u.published()


def test_rn143_never_asks_for_a_password(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr(update.subprocess, "run", lambda cmd, **k: seen.update(k, cmd=cmd)
                        or subprocess.CompletedProcess(cmd, 0, "", ""))
    Updater(tmp_path, "1.0.0", lambda _t: None)._run(["git", "fetch"], 5)
    assert seen["env"]["GIT_TERMINAL_PROMPT"] == "0" and seen["env"]["GCM_INTERACTIVE"] == "never"
    assert seen["stdin"] == subprocess.DEVNULL and "shell" not in seen


def test_rn143_reopens_with_the_same_settings(monkeypatch):
    calls = []
    monkeypatch.setattr(update.subprocess, "Popen", lambda cmd, **_k: calls.append(cmd[1:]))
    update.reopen("c.yaml", True)
    update.reopen("c.yaml", False)
    assert calls == [["-m", "hpro", "--config", "c.yaml", "--hunt"], ["-m", "hpro", "--config", "c.yaml"]]


class FakeBot:
    running, paused, alert, resume_at, busy, stopped = True, False, "", 0.0, True, False

    class stats:
        state = "batalha"

    def between(self):
        return not self.busy

    def stop(self, _why):
        self.stopped = True

    def join(self, _s):
        pass

    class win:
        release_all = staticmethod(lambda: None)


@needs_display
def test_rn143_button_waits_for_the_battle_and_reopens_hunting(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    from hpro import gui
    monkeypatch.setattr(gui, "CFG_PATH", tmp_path / "c.yaml")
    app = open_app(gui)
    closed = []
    try:
        monkeypatch.setattr(app, "background", lambda fn: fn())
        monkeypatch.setattr(app, "_on_close", lambda: closed.append(app.reopen_hunting))
        monkeypatch.setattr(app.home, "refresh", lambda: None)
        b = app.update_button
        above, below = b.widget.pack_info(), app.lbl_key.pack_info()
        assert above["in"] == below["in"] and b.widget.master.pack_slaves().index(b.widget) == 0
        assert "Procurar" in b.widget["text"]
        b.look()
        b.refresh()                                             # sem rede: calado, e segue procurável
        assert "Procurar" in b.widget["text"] and not b.busy
        monkeypatch.setattr(b.updater, "install", lambda: (_ for _ in ()).throw(UpdateError("sem rede")))
        b.click()
        assert "sem rede" in app.logq.queue[-1] and not b.busy
        monkeypatch.setattr(b.updater, "install", lambda: 1 / 0)
        b.click()
        assert not b.busy and not closed                        # erro que ninguém previu não prende o botão

        app.bot = bot = FakeBot()
        b.found = "99.0.0"
        b.refresh()
        assert "Atualizar para 99.0.0" in b.widget["text"]
        monkeypatch.setattr(b.updater, "install", lambda: "99.0.0")
        b.click()
        assert b.ready and not closed                           # no meio da batalha: espera
        b.click()
        assert not b.ready                                      # desistiu
        b.click()
        bot.busy = False
        b.refresh()
        assert closed == [True] and not b.ready                 # volta a caçar sozinho
        bot.paused = True
        b.click()
        assert closed == [True, False]                          # pausado: abre parado
        app.bot = None
    finally:
        app.destroy()


def test_rn143_between_battles_and_trips(tmp_path):
    from .test_bot_flow import make_bot
    bot, _, _ = make_bot(tmp_path, enabled=False)
    try:
        assert bot.between()
        bot.battle.active = True
        assert not bot.between()
        bot.battle.active, bot.trips.trip = False, object()
        assert not bot.between()
        bot.trips.trip, bot.dialogs.due = None, True                # acabou agora: falta ver se ficou janela aberta
        assert not bot.between()
        bot.dialogs.due, bot.stats.state = False, "curando a equipe"
        assert not bot.between()
        bot.stats.state = "caçando"
        assert bot.between()
    finally:
        bot.vision.stop()
