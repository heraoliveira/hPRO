"""Falhas achadas na revisão geral da 0.9: cada uma com o caso que a mostrava."""
import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

from hpro.brain import BattleContext, RuleBrain
from hpro.calibration import Calibration
from hpro.config import Config
from hpro.gamedata import get_data
from hpro.vision.battle import AnchorFinder, BattleState, MoveSlot

from .test_bot_flow import make_bot
from .test_brain import PIKA, state

FIX = Path(__file__).parent / "fixtures"


# ---------------------------------------------------------------- batalha
def test_rn011_immune_enemy_is_not_out_of_pp():
    """Terra x golpes elétricos com PP cheio: foge, mas não pausa o bot dizendo “sem PP”."""
    b = RuleBrain(Config())
    a = b.decide(state("sandshrew", [("Thunder Shock", 30), ("Growl", 40)]), BattleContext())
    assert a.kind == "run" and not a.no_pp
    a = b.decide(state("rattata", [("Thunder Shock", 0), ("Growl", 40)]), BattleContext(no_pp_items=True))
    assert a.kind == "run" and a.no_pp


def test_rn011_unreadable_move_is_read_again_before_anything_else():
    b, ctx = RuleBrain(Config()), BattleContext()
    st = state("rattata", [("Growl", 40)])
    st.moves.append(MoveSlot(1, "Th#nd%r", None, None, None))
    kinds = [b.decide(st, ctx).kind for _ in range(6)]
    assert kinds[:4] == ["wait"] * 4 and kinds[4] == "attack"          # não pausa nem foge por erro de leitura


@pytest.mark.parametrize(("kw", "paused"), [({}, False), ({"no_pp": True}, True)])
def test_rn011_only_pauses_when_pp_is_really_over(tmp_path, fx, kw, paused):
    from hpro.brain import Action
    from hpro.vision.layout import Anchor
    bot, _, _ = make_bot(tmp_path, enabled=False)
    st = BattleState(True, anchor=Anchor(0, 0, 1.0))
    bot.battle.choose = lambda *_a: True
    bot.battle._execute(Action("run", reason="sem golpes de dano com PP", **kw), st)
    assert bot._pause.is_set() is paused
    bot.vision.stop()


def test_rn021_turn_keeps_the_confirmed_mark_and_enemy(tmp_path):
    """No meio do turno a tela é relida: uma leitura solta da marca (ou o nome que falhou) não pode decidir."""
    bot, _, _ = make_bot(tmp_path, enabled=False)
    bot.battle.start()
    bot.battle.ctx.caught_stable, bot.battle.ctx.enemy = True, "furret"
    bot.battle.reader.read = lambda img, want_moves=True, anchor=None: BattleState(True, enemy=None, caught=False)
    st = bot.battle._reread(want_moves=True)
    assert st.caught is True and st.enemy == "furret"
    bot.vision.stop()


@pytest.mark.parametrize("gone", ["janela fechou", "minimizado"])
def test_turn_survives_the_battle_closing_in_the_middle(tmp_path, gone):
    from hpro.vision.layout import Anchor
    bot, _, _ = make_bot(tmp_path, enabled=False)
    bot.battle.start()
    if gone == "minimizado":
        bot.grab = lambda: None
    bot.battle.reader.read = lambda img, want_moves=True, anchor=None: BattleState(False)
    bot.battle._take_turn(BattleState(True, anchor=Anchor(0, 0, 1.0), panel="attack"))     # antes: AttributeError
    assert bot.battle.ctx.turns == 0
    bot.vision.stop()


def test_rn022_win_after_a_missed_ball_is_not_a_capture(tmp_path):
    bot, _, _ = make_bot(tmp_path, enabled=False)
    bot.battle.start()
    bot.battle.ctx.enemy, bot.battle.ctx.balls_thrown = "pidgey", 1
    bot.battle._on_message("You have won the battle!")
    bot.battle.end()
    assert bot.stats.defeated == 1 and bot.stats.caught == 0 and "pidgey" not in bot.cfg.catch.owned
    bot.vision.stop()


def test_rn118_resuming_gives_the_battle_more_time(tmp_path):
    bot, _, _ = make_bot(tmp_path, enabled=False)
    bot.battle.start()
    bot.battle.progress_at = time.time() - 121
    assert bot.battle.impasse.due()
    bot.resume()
    assert not bot.battle.impasse.stuck()
    bot.vision.stop()


# ---------------------------------------------------------------- laço do bot
def _run_with(bot, tick):
    bot._tick, bot._load_zone = tick, lambda: True
    bot._run()


def test_rn118_one_error_does_not_end_the_session(tmp_path, monkeypatch):
    bot, logs, _ = make_bot(tmp_path, enabled=False)
    monkeypatch.setattr("hpro.bot.time.sleep", lambda s: None)
    calls = []

    def tick():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("OCR caiu")
        bot.stop("teste")
    _run_with(bot, tick)
    assert len(calls) == 2 and any("OCR caiu" in x for x in logs) and "parado" in logs[-1]


def test_rn118_repeated_errors_stop_the_bot(tmp_path, monkeypatch):
    bot, logs, _ = make_bot(tmp_path, enabled=False)
    monkeypatch.setattr("hpro.bot.time.sleep", lambda s: None)
    calls = []

    def tick():
        calls.append(1)
        raise RuntimeError("sempre")
    _run_with(bot, tick)
    assert len(calls) == 5 and any("parei" in x for x in logs)


def test_session_clock_stops_with_the_bot(tmp_path):
    from hpro.bot import Stats
    s = Stats(started=1000.0, ended=1600.0)
    assert s.minutes() == 10


def test_rn119_old_diagnostic_frames_are_limited_but_shiny_stays(tmp_path, monkeypatch):
    from hpro import bot as botmod
    monkeypatch.setattr(botmod, "KEEP_FRAMES", 3)
    bot, _, _ = make_bot(tmp_path, enabled=False)
    bot.frames_dir.mkdir(exist_ok=True)
    for i in range(6):
        for tag in ("travou", "shiny", "fora_travou"):
            (bot.frames_dir / f"20260101-00000{i}_{tag}.png").write_bytes(b"x")
    for tag in ("travou", "shiny"):
        bot.save_debug(np.zeros((4, 4, 3), np.uint8), tag)
    count = {t: len(list(bot.frames_dir.glob(f"????????-??????_{t}.png"))) for t in ("travou", "shiny", "fora_travou")}
    assert count == {"travou": 3, "shiny": 7, "fora_travou": 6}
    bot.vision.stop()


# ---------------------------------------------------------------- visão
@pytest.mark.parametrize("name", ["battle_mankey_uncaught.png", "battle_poliwag_caught.png", "battle_furret_idle.jpg"])
def test_battle_window_is_found_at_the_exact_size(name):
    """Busca rápida (meia resolução + confirmação) = busca completa: 2% de erro na escala já erra cliques."""
    img = cv2.imread(str(FIX / name))
    f = AnchorFinder()
    a = f.find(img)
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    score, loc, s = max((*f._match(g, a.scale + d / 100), a.scale + d / 100) for d in range(-6, 7))
    assert abs(a.scale - s) < 0.011 and (a.x, a.y) == loc and score > 0.95


def test_battle_window_resized_in_game_is_found_again():
    big, normal = (cv2.imread(str(FIX / n)) for n in ("battle_mankey_uncaught.png", "battle_poliwag_caught.png"))
    f = AnchorFinder()
    assert f.find(big).scale > 1.7
    assert f.find(normal).scale < 1.4                                # antes: ficava preso no tamanho antigo


# ---------------------------------------------------------------- arquivos
def test_rn120_broken_config_opens_with_defaults_and_keeps_a_copy(tmp_path):
    p = tmp_path / "config.yaml"
    p.write_text("walk: [isto: não\n  é yaml", "utf-8")
    cfg, warn = Config.load_or_default(p)
    assert cfg == Config() and "estragado" in warn and not p.exists()
    assert len(list(tmp_path.glob("config.estragado-*.yaml"))) == 1
    cfg.save(p)
    assert Config.load_or_default(p) == (Config(), "")


def test_rn120_broken_calibration_is_relearned(tmp_path):
    for text in ("{pela met", "[]", "null"):
        (tmp_path / "calibration.json").write_text(text, "utf-8")
        assert Calibration.load(tmp_path) == Calibration()


def test_rn120_two_threads_saving_never_leave_half_a_file(tmp_path):
    import threading
    p = tmp_path / "config.yaml"
    c = Config()
    c.catch.owned = list(get_data().pokemon)
    c.save(p)
    errors = []

    def save():
        try:
            for _ in range(8):
                c.save(p)
        except OSError as e:
            errors.append(e)
    ts = [threading.Thread(target=save) for _ in range(3)]
    for t in ts:
        t.start()
    while any(t.is_alive() for t in ts):
        assert len(Config.load(p).catch.owned) == len(c.catch.owned)
    assert not errors and not list(tmp_path.glob("*.tmp"))


def test_diag_option_runs(tmp_path):
    """`python -m hpro --diag` quebrava com NameError antes de fazer qualquer coisa."""
    out = subprocess.run([sys.executable, "-m", "hpro", "--diag"], cwd=tmp_path, capture_output=True, text=True,
                         env={**__import__("os").environ, "PYTHONPATH": str(Path(__file__).parent.parent)}, timeout=120)
    assert out.returncode == 0, out.stderr
    assert "janela nao encontrada" in (tmp_path / "frames" / "diag.txt").read_text("utf-8")


def test_unused_pika_moves_still_pick_damage():
    assert RuleBrain(Config()).decide(state("rattata", PIKA), BattleContext()).kind == "attack"
