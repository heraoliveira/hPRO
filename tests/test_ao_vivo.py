"""Opções mudadas com a caça andando (RN-150) e o que fica guardado no disco (RN-119)."""
import csv
import os
import time

import numpy as np
import pytest

from hpro import cleanup
from hpro.control.photomap import PhotoMap
from hpro.play.album import Album
from hpro.vision import hud
from hpro.vision.summary import read_summary

from .test_bot_flow import FakeWin, make_bot, sim_bot


# ------------------------------------------------------------ opções
def test_rn150_the_next_move_already_uses_the_new_threshold(tmp_path):
    from .test_brain import state
    bot, _, _ = make_bot(tmp_path, enabled=False)
    try:
        c = bot.cfg.catch
        c.enabled, c.targets, c.use_status, c.hp_threshold = True, ["pidgey"], False, 0.7
        st = state("pidgey", [("Tackle", 30)], enemy_hp=0.65)
        st.enemy_level, st.own_level = 40, 8                 # o golpe não tem como derrubar
        assert bot.battle.brain.decide(st, bot.battle.ctx).kind == "ball"
        c.hp_threshold = 0.6                                 # é isto que o HUD faz ao mudar o campo
        assert bot.battle.brain.decide(st, bot.battle.ctx).kind != "ball"
    finally:
        bot.vision.stop()


def test_rn150_window_and_ai_change_between_battles_only(tmp_path, monkeypatch):
    bot, logs, _ = make_bot(tmp_path, enabled=False)
    made = []

    def make(title, mode):
        w = FakeWin()
        w.background, w.find = mode == "background", lambda: True
        made.append(w)
        return w
    monkeypatch.setattr("hpro.bot.make_window", make)
    try:
        old, ai = bot.win, bot.vision
        bot.dialogs.due, bot.battle.active = False, True
        bot.cfg.window.input, bot.cfg.vision.model = "real", "outro:3b"
        bot._apply_changes()
        assert bot.win is old and bot.vision is ai           # no meio da batalha não troca nada
        bot.battle.active, bot.battle.ended_at = False, 0.0
        bot._apply_changes()
        assert bot.win is made[0] and bot.walker.win is made[0] and bot.battle.win is made[0]
        assert ("release_all",) in old.inputs and bot.win.halted() is False and bot._take_front
        assert bot.vision is not ai and bot.vision.client.model == "outro:3b" and bot.recovery.vision is bot.vision
        bot._apply_changes()
        assert len(made) == 1                                # uma troca só
    finally:
        ai.stop()
        bot.vision.stop()


def test_rn150_another_zone_without_stopping(tmp_path):
    bot, logs, _ = sim_bot(tmp_path)
    bot.dialogs.due = False
    b = PhotoMap.load(bot.cfg.zone)
    b.name = "outra"
    b.save()
    bot._in_use = bot._fixed()
    bot.cfg.zone = b.slug
    bot._apply_changes()
    assert bot.walker.photo.name == "outra" and any("caçando em “outra”" in x for x in logs)
    bot.cfg.zone = "não existe"
    bot._apply_changes()
    assert bot.walker.photo.name == "outra" and any("zona de antes" in x for x in logs)
    bot.vision.stop()


def test_rn150_waiting_time_changes_during_the_pause(tmp_path):
    bot, _, _ = make_bot(tmp_path, enabled=False)
    bot.cfg.safety.attention_resume_min = 30
    bot.attention_pause("teste", np.zeros((10, 10, 3), np.uint8))
    bot._alert_at -= 120
    bot._while_paused()
    assert bot.paused
    bot.cfg.safety.attention_resume_min = 1
    bot._while_paused()
    assert not bot.paused
    bot.vision.stop()


# ------------------------------------------------------------ batalha
def test_rn022_exp_right_after_the_ball_is_a_sure_catch(tmp_path):
    """27/12: Clefable, 2 bolas, e a frase “Success!” passou sem ser lida."""
    bot, _, _ = make_bot(tmp_path, enabled=False)
    try:
        for last, result in (("ball", "capturado"), ("attack", "")):
            bot.battle.start()
            bot.battle.ctx.balls_thrown, bot.battle.ctx.last_act = 2, last
            bot.battle._on_message("Poliwhirl gained 161 Exp.")
            assert bot.battle.ctx.result == result
        bot.battle.start()
        bot.battle.ctx.last_act = "ball"
        bot.battle._on_message("The opposing Clefable fainted!")         # caiu pelo veneno
        bot.battle._on_message("Poliwhirl gained 161 Exp.")
        assert bot.battle.ctx.result == "derrotado"
    finally:
        bot.vision.stop()


@pytest.mark.ocr
def test_rn134_reads_the_card_left_on_top_of_the_team_panel(fx):
    img = fx("ficha_hud_pequeno")
    hud._known.clear()
    hud.hud_scale(img)
    free = read_summary(img)
    card = img[190:434, 630:977].copy()
    img[190:434, 630:977] = 60
    img[4:4 + card.shape[0], 2:2 + card.shape[1]] = card
    got = read_summary(img)
    assert got is not None and got.moves == free.moves
    assert abs(got.close[0] - (free.close[0] - 628)) <= 2 and abs(got.close[1] - (free.close[1] - 186)) <= 2


# ------------------------------------------------------------ disco
def aged(path, days, size=0):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    os.utime(path, (time.time() - days * 86400,) * 2)
    return path


def test_rn119_old_pictures_leave_and_rare_ones_stay(tmp_path):
    a = Album(tmp_path / "encontros")
    for species in ("zubat", "geodude"):
        a.finish(a.add(np.zeros((9, 9, 3), np.uint8), species, 9, 1.0, [], "x"), "fugiu")
    old = next(a.folder.glob("*_zubat.jpg"))
    os.utime(old, (time.time() - 4 * 86400,) * 2)
    gone = aged(tmp_path / "20261220-101010_tela.png", 4)
    shiny, new = aged(tmp_path / "20261201-101010_shiny.png", 25), aged(tmp_path / "20261227-101010_lost.png", 1)
    hers = aged(tmp_path / "minha foto.png", 90)
    assert cleanup.tidy(tmp_path) == 2
    assert not old.exists() and not gone.exists() and shiny.exists() and new.exists() and hers.exists()
    with a.index.open(encoding="utf-8", newline="") as f:
        assert [r["especie"] for r in csv.DictReader(f)] == ["geodude"]
    assert [r["especie"] for r in a.rows()] == ["geodude"] and cleanup.tidy(tmp_path) == 0


def test_rn119_total_size_has_a_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(cleanup, "MAX_BYTES", 250)
    files = [aged(tmp_path / f"2026122{i}-101010_tela.png", 2 - i / 10, 100) for i in range(4)]
    shiny = aged(tmp_path / "20261201-101010_shiny.png", 20, 100)
    cleanup.tidy(tmp_path)
    assert [f.exists() for f in files] == [False, False, False, True] and shiny.exists()


def test_rn119_runs_once_an_hour(monkeypatch):
    now = [1e9]
    monkeypatch.setattr(cleanup.time, "time", lambda: now[0])
    monkeypatch.setattr(cleanup, "_next", 0.0)
    assert cleanup.due() and not cleanup.due()
    now[0] += 3601
    assert cleanup.due()


def test_rn076_does_not_ask_the_same_thing_forever(tmp_path, monkeypatch):
    from types import SimpleNamespace
    bot, _, _ = make_bot(tmp_path, enabled=False)
    asked = []
    monkeypatch.setattr(bot.vision, "submit", lambda *a: asked.append(a) or True)
    monkeypatch.setattr(bot.vision, "busy", lambda *_a: False)
    unknown = SimpleNamespace(situation="unknown", confidence=0.5, evidence="", action="wait", label="?")
    monkeypatch.setattr(bot.vision, "take", lambda k, t: SimpleNamespace(ok=True, value=unknown) if t % 2 else None)
    monkeypatch.setattr(bot, "grab", lambda: np.zeros((9, 9, 3), np.uint8))
    for _ in range(20):
        bot.recovery._ask_rescue("lost")
        bot.recovery._token += 1
    assert len(asked) == 3
    bot.recovery.found()
    bot.recovery._token = 0
    bot.recovery._ask_rescue("lost")
    assert len(asked) == 4
    bot.vision.stop()


def test_rn013_trainer_battle_is_fought_without_balls_or_running(tmp_path):
    from .test_brain import state
    bot, _, _ = make_bot(tmp_path, enabled=False)
    try:
        bot.cfg.catch.enabled, bot.cfg.catch.targets = True, ["pidgey"]
        bot.cfg.battle.run_from_all_others = True
        for enemy in ("pidgey", "rattata"):
            act = bot.battle.brain.decide(state(enemy, [("Tackle", 30)], wild=False), bot.battle.ctx)
            assert act.kind == "attack"
    finally:
        bot.vision.stop()


def test_rn114_a_short_loss_does_not_wake_the_ai(tmp_path, monkeypatch):
    bot, _, _ = make_bot(tmp_path, enabled=False)
    asked = []
    r = bot.recovery
    monkeypatch.setattr(r, "_ask_rescue", lambda kind: asked.append(kind) or True)
    monkeypatch.setattr(bot, "wait", lambda _s: None)
    monkeypatch.setattr(bot.dialogs, "check", lambda *_a: False)
    monkeypatch.setattr("hpro.play.recovery.time.sleep", lambda _s: None)
    for _ in range(5):
        r.handle("lost")
    assert not asked
    r.since -= 20
    r.handle("lost")
    assert asked == ["lost"]
    bot.vision.stop()
