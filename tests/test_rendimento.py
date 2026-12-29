"""Rendimento da sessão (RN-146), 1º golpe sem espera (RN-148) e lugares difíceis da zona (RN-147)."""
import time
from types import SimpleNamespace

import pytest

from hpro.control.lessons import Lessons
from hpro.control.walker import Walker
from hpro.play.ledger import Ledger, dropped, gained, lines
from hpro.play.part import Stats
from hpro.vision.battle import AnchorFinder, BattleReader

from .test_bot_flow import make_bot


@pytest.fixture
def bot(tmp_path):
    b, logs, _ = make_bot(tmp_path, enabled=False)
    b.logs = logs
    yield b
    b.vision.stop()


# ------------------------------------------------------------ rendimento
def test_rn146_reads_what_the_game_announces():
    assert gained("Raichu gained 74 Exp.") == ("Raichu", 74)
    assert gained("Nidoran F gained 1,204 Exp") == ("Nidoran F", 1204)
    assert gained("Raichu attacks Zubat.") is None and gained("Raichu gained Exp.") is None
    assert dropped("Jigglypuff dropped $1,052!") == 1052 and dropped("Go Raichu!") == 0


def test_rn146_adds_up_by_pokemon_and_counts_each_message_once(bot):
    for msg in ("Raichu gained 74 Exp.", "Raichu gained 74 Exp.", "Xatu gained 81 Exp.", "Zubat dropped $33!",
                "Raichu gained 26 Exp."):
        bot.battle._on_message(msg)
    s = bot.stats
    assert (s.exp, s.exp_by, s.money) == (181, {"raichu": 100, "xatu": 81}, 33)


def test_rn146_pauses_do_not_count_and_the_zone_average_is_kept(tmp_path):
    s = Stats(started=time.time() - 3600, encounters=60, exp=9000, exp_by={"raichu": 6000, "xatu": 3000}, money=500,
              waited=1800)
    assert abs(s.active() - 30) < 0.1
    rate, who = lines(s, 12000)
    assert "120 batalhas por hora" in rate and "18.000 por hora" in rate and "média desta zona: 12.000" in rate
    assert who == "Raichu 6.000  ·  Xatu 3.000"
    book = Ledger(tmp_path / "sessoes.csv")
    assert book.usual("route_3") == 0 and book.add("route_3", s) and book.add("route_2", s)
    assert book.usual("route_3") == 18000 and len(book.rows()) == 2
    assert not book.add("route_3", Stats(started=time.time() - 60, encounters=3))          # curta demais
    (tmp_path / "sessoes.csv").write_text("quando,zona\nlixo", "utf-8")
    assert book.usual("route_3") == 0 and book.add("route_3", s) and book.usual("route_3") == 18000


def test_rn146_first_minutes_show_no_rate_per_hour():
    assert "por hora" not in lines(Stats(encounters=1, exp=80))[0]


# ------------------------------------------------------------ 1º golpe
def read(bot, monkeypatch, img, msg, turns=0, after=0.0):
    """Mostra a mesma mensagem parada; devolve se ele foi jogar."""
    b, went = bot.battle, []
    monkeypatch.setattr("hpro.play.battle.read_line", lambda *_a, **_k: msg)
    monkeypatch.setattr("hpro.play.battle.time.sleep", lambda _s: None)
    monkeypatch.setattr(b, "_take_turn", lambda st: went.append(st.buttons_ready))
    b.ctx.turns, b._msg_since, b._msg_crop, b._msg_text = turns, None, None, ""
    st = b.reader.read(img, want_moves=False)
    assert st.message_visible
    for _ in range(3):
        b._read_message(img, st)
        if b._msg_since:
            b._msg_since -= after
    return went


def test_rn148_go_with_the_controls_free_plays_at_once(bot, fx, monkeypatch):
    go = fx("battle_furret_go")
    assert not BattleReader().buttons_red(go, AnchorFinder().find(go))
    assert not read(bot, monkeypatch, go, "Go Pikachu!")                          # botões ainda cinzas: espera
    lit = fx("battle_rattata_msg")                                                # os mesmos controles, acesos
    assert read(bot, monkeypatch, lit, "Go Pikachu!")[0] is True
    assert not read(bot, monkeypatch, lit, "Go Pikachu!", turns=1)                # trocou no meio: não é a vez dela
    assert not read(bot, monkeypatch, lit, "It's super effective!")


def test_rn148_after_her_own_hit_waits_for_the_game_to_tell_the_rest(bot, fx, monkeypatch):
    lit = fx("battle_rattata_msg")
    assert not read(bot, monkeypatch, lit, "Pikachu attacks Rattata with Tackle.", 1, after=2.0)
    assert read(bot, monkeypatch, lit, "Pikachu attacks Rattata with Tackle.", 1, after=6.1)
    assert read(bot, monkeypatch, lit, "The opposing Rattata attacks Pikachu with Tackle.", 1, after=3.1)


def test_rn148_rare_notice_is_read_before_any_attack(bot, fx, monkeypatch):
    """A leitura vai em paralelo, mas a resposta sai antes da decisão."""
    img, b, seen = fx("battle_rattata_moves"), bot.battle, []
    bot.win.img = img
    st = b.reader.read(img)
    monkeypatch.setattr("hpro.play.battle.read_dialog", lambda _i: time.sleep(0.3) or "janela")
    monkeypatch.setattr(b, "_notice", lambda: seen.append("fechou") or True)
    assert b._ready(st) is None and seen == ["fechou"]
    b.ctx.notice_checked = False
    monkeypatch.setattr("hpro.play.battle.read_dialog", lambda _i: None)
    assert b._ready(st).panel == "attack" and seen == ["fechou"]


# ------------------------------------------------------------ lugares difíceis
def test_rn147_lessons_need_repetition_and_survive_closing(tmp_path):
    a = Lessons(tmp_path / "l.json", "pintura")
    assert [a.hit((4, 0), "left") for _ in range(3)] == [False, False, True] and a.wall((4, 0), "left")
    assert not a.missed((5, 0), "up", "left") and not a.corner((5, 0), "up", "left")
    assert a.missed((5, 0), "up", "left") and a.corner((5, 0), "up", "left")
    a.save()
    b = Lessons(tmp_path / "l.json", "pintura")
    assert b.wall((4, 0), "left") and b.corner((5, 0), "up", "left") and not b.wall((4, 0), "right")
    assert not Lessons(tmp_path / "l.json", "outra pintura").walls
    b.doubt()
    assert not b.wall((4, 0), "left") and b.corner((5, 0), "up", "left")
    (tmp_path / "l.json").write_text("[1", "utf-8")
    assert not Lessons(tmp_path / "l.json", "pintura").corners


def walker(monkeypatch, wrong):
    """Anda de (5,3) a (5,0) e vira para a esquerda; `wrong`: nas curvas sem parar, vira um tile antes."""
    w = Walker(SimpleNamespace(key_up=lambda _k: None, key_down=lambda _k: None), SimpleNamespace(), lambda _t: None)
    w.cell, w.settled, w.where = (5, 3), 0, (5, 3)

    def leg(key, n, edge=False):
        dx, dy = {"up": (0, -1), "left": (-1, 0)}[key]
        if key == "left" and w.settled == 0 and wrong:
            w.where = (5, 1)
            return "blocked"
        w.where = (w.cell[0] + dx * n, w.cell[1] + dy * n)
        return "done"

    def settle(goal=None):
        w.settled, w.cell = w.settled + 1, w.where
        return True

    def route(here, _wall):
        return [("up", here[1]), ("left", 3)] if here[1] else [("left", here[0] - 2)] if here[0] > 2 else []
    field = {(x, y) for x in range(-20, 21) for y in range(-20, 21)}
    w.zone = SimpleNamespace(next_legs=route, reset=lambda: None, walk=field, shut=set(),
                             edge=lambda c, k: False, tight=lambda c, came, k: False)
    monkeypatch.setattr(w, "_leg", leg)
    monkeypatch.setattr(w, "_settle", settle)
    monkeypatch.setattr(w, "clock", lambda: 0.0)
    return w


def test_rn147_corner_taken_too_early_is_taken_slowly_next_time(monkeypatch):
    w = walker(monkeypatch, wrong=True)
    for _ in range(2):
        w.cell, w.settled = (5, 3), 0
        assert w._follow([("up", 3), ("left", 3)], 99)[0] == "blocked" and w.cell == (5, 1)
    assert not w.walls and not w._bumps                                   # não é uma parede
    w.cell, w.settled = (5, 3), 0
    assert w._follow([("up", 3), ("left", 3)], 99)[0] == "done" and w.cell == (2, 0)


def test_rn147_good_corners_stay_fast(monkeypatch):
    w = walker(monkeypatch, wrong=False)
    assert w._follow([("up", 3), ("left", 3)], 99)[0] == "done" and w.settled == 1       # só a parada do fim


def test_rn147_wall_met_three_times_is_avoided_for_good(monkeypatch):
    w = walker(monkeypatch, wrong=False)
    now = [0.0]
    monkeypatch.setattr(w, "clock", lambda: now[0])
    for _ in range(3):
        w.walls.clear()                                                   # passou o minuto: tentou de novo
        for _ in range(2):
            now[0] += 5
            w._bump((4, 0), "left")
        now[0] += 100
    w.walls.clear()
    assert w._wall((4, 0), "left") and w._wall((3, 0), "right") and not w._wall((4, 0), "up")
