"""Encontro raro que o título e o chat não contam: janela de aviso e desenho diferente (RN-024).

26/12: um Metapod de Natal, com a pokébola de “já capturado” e o título “Wild Metapod”, foi derrubado."""
import cv2
import numpy as np
import pytest

from hpro.brain import BattleContext, RuleBrain
from hpro.config import Config
from hpro.vision.battle import BattleReader
from hpro.vision.dialogs import read_dialog
from hpro.vision.layout import Anchor
from hpro.vision.looks import ARENA, LEAD, SAME, Colors, LookBook, take_look

from .conftest import FIX
from .test_bot_flow import make_bot


def screen(name):
    img = np.zeros((1080, 1920, 3), np.uint8)
    img[240:790, 570:1390] = cv2.imread(str(FIX / f"{name}.png"))
    return img


def look(name):
    img = screen(name)
    return take_look(img, BattleReader().finder.find(img))


def notice(img, *lines, button="OK"):
    """Uma janela do jogo por cima da tela."""
    img = img.copy()
    cv2.rectangle(img, (640, 420), (1280, 660), (60, 55, 55), -1)
    for i, t in enumerate(lines):
        cv2.putText(img, t, (665, 470 + 40 * i), cv2.FONT_HERSHEY_DUPLEX, 0.8, (240, 240, 240), 1, cv2.LINE_AA)
    cv2.putText(img, button, (935, 635), cv2.FONT_HERSHEY_DUPLEX, 0.9, (240, 240, 240), 1, cv2.LINE_AA)
    return img


def test_rn024_christmas_metapod_does_not_look_like_the_usual_one(tmp_path):
    book = LookBook(tmp_path / "a.json")
    assert not book.is_odd("metapod", "", look("raro_metapod_natal"))          # sem referência, não inventa
    book.learn("metapod", "", look("raro_metapod_normal"))
    again = LookBook(tmp_path / "a.json")                                   # vale depois de fechar e abrir
    assert again.is_odd("metapod", "", look("raro_metapod_natal"))
    assert not again.is_odd("metapod", "", look("raro_metapod_normal"))


def test_rn024_same_pokemon_by_day_and_by_night_is_the_same():
    day, night = look("raro_snubbull_dia"), look("raro_snubbull_noite")
    assert day.likeness(night) > 0.9 and look("raro_metapod_normal").likeness(day) < SAME / 2
    assert take_look(screen("raro_sem_pokemon"), BattleReader().finder.find(screen("raro_sem_pokemon"))) is None


def test_rn024_a_hat_on_the_same_body_is_odd():
    plain, dressed = look("raro_snubbull_dia"), look("raro_snubbull_dia")
    ys, xs = np.nonzero(dressed.mask)
    x0, y0 = int(xs.mean()), int(ys.min())
    dressed.picture[y0 - 14:y0 + 12, x0 - 20:x0 + 20] = (20, 20, 200)
    dressed.mask[y0 - 14:y0 + 12, x0 - 20:x0 + 20] = 1
    assert plain.likeness(dressed) < SAME


def test_rn024_rare_seen_first_is_corrected_later(tmp_path):
    book = LookBook(tmp_path / "a.json")
    book.learn("metapod", "", look("raro_metapod_natal"))
    assert book.is_odd("metapod", "", look("raro_metapod_normal"))             # uma vez só: no pior caso, gasta bolas
    for _ in range(9):
        book.learn("metapod", "", look("raro_metapod_normal"))
    assert not book.is_odd("metapod", "", look("raro_metapod_normal"))
    assert book.is_odd("metapod", "", look("raro_metapod_natal"))


def test_rn120_broken_looks_file_starts_over(tmp_path):
    for text in ("{", "[]", '{"metapod": [{"picture": "x"}]}', '{"metapod": 3}'):
        (tmp_path / "a.json").write_text(text, "utf-8")
        assert LookBook(tmp_path / "a.json").known == {}


@pytest.fixture
def bot(tmp_path, monkeypatch):
    b, logs, _ = make_bot(tmp_path, enabled=False)
    monkeypatch.setattr("hpro.play.battle.time.sleep", lambda _s: None)
    b.logs = logs
    b.battle.start()
    yield b
    b.vision.stop()


def turn(bot, img):
    """Primeiro turno com esta tela: o que o bot decide."""
    bot.win.img = img
    st = bot.battle.reader.read(img, want_moves=False)
    st.caught, st.encounter = True, "wild"
    assert not bot.battle._settle_rare(st)
    return st, bot.battle.brain.decide(st, bot.battle.ctx)


def test_rn024_rare_is_caught_even_with_the_already_caught_ball(bot):
    bot.battle.looks.learn("metapod", "♀", look("raro_metapod_normal"))
    bot.cfg.catch.catch_uncaught = True
    bot.cfg.battle.run_from = ["metapod"]
    st, act = turn(bot, screen("raro_metapod_natal"))
    assert st.enemy == "metapod" and st.form == "Raro" and act.kind == "ball" and act.item == "shiny"
    assert any("desenho diferente" in m for m in bot.logs)


def test_rn024_usual_look_is_an_ordinary_encounter(bot):
    bot.battle.looks.learn("metapod", "♀", look("raro_metapod_normal"))
    st, act = turn(bot, screen("raro_metapod_normal"))
    assert not st.form and act.kind != "ball" and bot.battle.looks.known["metapod♀"][0].count == 2


@pytest.mark.ocr
@pytest.mark.parametrize(("lines", "form"), [
    (("You have encountered a", "rare Pokemon!"), "Raro"), (("You encountered a", "Christmas Metapod!"), "Christmas")])
def test_rn024_game_notice_marks_the_battle_and_is_closed(bot, monkeypatch, lines, form):
    plain = screen("raro_metapod_natal")
    bot.win.img = notice(plain, *lines)
    clicks = []

    def click(x, y, jitter=2):
        clicks.append((x, y))
        bot.win.img = plain
    monkeypatch.setattr(bot.win, "click", click)
    assert bot.battle._notice() and len(clicks) == 1 and abs(clicks[0][0] - 955) < 25 and abs(clicks[0][1] - 625) < 20
    st, act = turn(bot, plain)
    assert st.form == form and act.item == "shiny" and not bot.paused
    assert list(bot.frames_dir.glob("*_raro.png")) and "metapod" not in bot.battle.looks.known     # raro não ensina


@pytest.mark.ocr
@pytest.mark.parametrize("lines,hers", [(("Are you there?", "Rare check"), True), (("Your bag is full.",), False)])
def test_rn138_other_notices_in_battle(bot, monkeypatch, lines, hers):
    clicks = []
    monkeypatch.setattr(bot.dialogs, "_click", lambda pt: clicks.append(pt) or True)
    bot.win.img = notice(screen("raro_metapod_normal"), *lines)
    assert bot.battle._notice() and bool(clicks) is not hers and not bot.paused
    assert [c.asks == "resposta" for c in bot.contacts.found] == [hers]


@pytest.mark.ocr
def test_rn024_ordinary_battle_has_no_notice():
    for name in ("raro_metapod_natal", "raro_metapod_normal", "raro_snubbull_dia", "raro_sem_pokemon"):
        assert read_dialog(screen(name)) is None


def test_rn024_form_rule_can_be_turned_off(bot):
    cfg = Config()
    cfg.shiny.forms = False
    st = bot.battle.reader.read(screen("raro_metapod_natal"), want_moves=False)
    st.form, st.caught = "Raro", True
    assert RuleBrain(cfg).decide(st, bot.battle.ctx).item != "shiny"


# ---------------------------------------------------------------- o que passava despercebido
def test_rn024_a_misread_wild_is_not_a_special_form():
    """27/12: “WWild Ledyba” virou a forma “Wwild” e um Ledyba comum gastou bola."""
    from hpro.gamedata import get_data
    from hpro.vision.battle import split_form
    find = get_data().find_pokemon
    assert split_form("Wwild Ledyba", find)[1] == "" and split_form("Wiild Ledyba", find)[1] == ""
    assert split_form("Christmas Ledyba", find) == ("Ledyba", "Christmas")


def _titled(monkeypatch, bot, text, **sizes):
    """O título lido vira este texto; `sizes`: outro texto num dos tamanhos em que ele é conferido."""
    monkeypatch.setattr("hpro.vision.battle.fit", lambda _a, size: size)
    other = {1.5: sizes.get("small", text), 3.0: sizes.get("big", text)}
    monkeypatch.setattr("hpro.vision.battle.read_line", lambda _i, upscale=2.0, **_k: other.get(upscale, text))


def test_rn024_her_name_is_not_a_special_form(bot, monkeypatch):
    """28/12, 10:59: “Heraoliveirawild Mankey” numa leitura só, e um Mankey comum gastou bola."""
    bot.battle.looks.learn("metapod", "♀", look("raro_metapod_normal"))
    img = screen("raro_metapod_normal")
    for bad in ("Heraoliveirawild Metapod", "Heraoliveira Metapod", "Heraoliveiraild Metapod"):
        _titled(monkeypatch, bot, bad)
        assert bot.battle.reader.read(img, want_moves=False).form == ""
    bot.battle.ctx.form_heard = "Heraoliveirawild"                 # mesmo que uma leitura escape, ela não se confirma
    _titled(monkeypatch, bot, "Heraoliveira VS. Wild Metapod")
    st, act = turn(bot, img)
    assert not st.form and act.item != "shiny" and bot.battle.ctx.form_denied == ["Heraoliveirawild"]


def test_rn024_real_form_in_the_title_is_confirmed_however_it_is_read(bot, monkeypatch):
    img = screen("raro_metapod_normal")
    for good in ("Heraoliveira VS. Wild Christmas Metapod", "HeraoliveiraVS.  wild Christmas Metapod",
                 "HeraoliveiraV.  ild Christmas Metapod", "Heraoliveira VS. Christmas Metapod"):
        bot.battle.ctx = BattleContext(started=1.0)
        _titled(monkeypatch, bot, good, small="Heraoliveira VS. Wild Chrlstmas Metapod", big="borrão")
        st, act = turn(bot, img)
        assert st.form == "Christmas" and act.item == "shiny", good


def test_rn024_another_window_size_proves_nothing():
    """27/12: dois Rattatas comuns viraram “raros” e gastaram bolas: a referência era de uma janela menor."""
    book = LookBook(FIX / "aparencias_rattata.json")
    book._save = lambda: None
    old, now = book.known.pop("antiga")[0], book.known.pop("agora")[0]
    assert old.likeness(now) < SAME                                         # era isto que enganava
    book.known["rattata"] = [old]
    assert not book.is_odd("rattata", "♂", now) and book.likeness("rattata", "♂", now) is None
    book.learn("rattata", "♂", now)
    assert book.likeness("rattata", "♂", now) == 1.0 and not book.is_odd("rattata", "♂", now)


def test_rn024_half_a_pixel_aside_is_the_same_drawing():
    """27/12, 13:23: outro Rattata comum, meio ponto ao lado da referência, na mesma janela, dava 0,68."""
    book = LookBook(FIX / "aparencias_rattata.json")
    book._save = lambda: None
    now, aside = book.known["agora"][0], book.known["meio_ponto"][0]
    assert now.likeness(aside) > 0.9
    book.known = {"rattata♀": [now]}
    assert not book.is_odd("rattata", "♀", aside)


def drawings():
    """Desenhos tirados do jogo, e os mesmos com as cores do shiny."""
    return {k: v[0] for k, v in LookBook(FIX / "aparencias_shiny.json").known.items()}


@pytest.mark.parametrize("name", ["clefairy", "spearow", "mankey", "natu", "sandshrew"])
def test_rn024_shiny_colors_are_noticed_even_the_subtle_ones(tmp_path, name):
    """O Clefairy shiny só troca o verde e um tom de rosa: com a regra antiga, passava por comum."""
    usual, shiny = drawings()[name], drawings()[f"{name}_shiny"]
    book, colors = LookBook(tmp_path / "a.json"), Colors()
    book.learn(name, "♀", usual)
    assert book.is_odd(name, "♀", shiny) and usual.likeness(shiny) < 0.7
    assert colors.is_shiny(name, shiny) and not colors.is_shiny(name, usual)            # sem ter visto a espécie antes
    assert colors.lead(name, shiny) > 3 * LEAD and colors.lead(name, usual) < 0


def test_rn024_a_pidgey_a_few_points_aside_is_the_same():
    """28/12: metade dos Pidgeys dava 0,73, no limite de virar “raro”: o jogo o punha 5 pontos ao lado."""
    a, b = drawings()["pidgey"], drawings()["pidgey_ao_lado"]
    assert a.likeness(b) > 0.98 and b.likeness(a) > 0.98


SHINY_PIDGEOTTO = {"ffe68b": "ffff7b", "e6bd5a": "e6bd00", "ffac73": "f6ffac", "ac7b5a": "949c52", "835231": "738331",
                   "412920": "526210", "ee6241": "ffd500", "c53129": "ee9400", "7b3120": "bd6200"}


def _pidgeotto(shiny=False):
    """Um encontro guardado pelo registro (RN-140), de volta ao lugar dele na janela da batalha."""
    img, a = np.zeros((400, 800, 3), np.uint8), Anchor(0, 0, 1.5)
    img[72:285, 18:588] = cv2.imread(str(FIX / "pidgeotto_no_barranco.jpg"))
    seen = take_look(img, a)
    if not shiny or seen is None:
        return seen
    x1, y1, x2, y2 = a.rect(ARENA)                                          # só nele, cada cor vira a do shiny
    area = img[y1:y2, x1:x2]
    there = cv2.resize(seen.mask, (x2 - x1, y2 - y1), interpolation=cv2.INTER_NEAREST) > 0
    old, new = (np.array([[int(c[i:i + 2], 16) for i in (4, 2, 0)] for c in side], np.int16)
                for side in (SHINY_PIDGEOTTO, SHINY_PIDGEOTTO.values()))
    gap = np.abs(area[:, :, None].astype(np.int16) - old).max(3)
    area[there] = new[gap.argmin(2)][there]
    return take_look(img, a)


def test_rn024_a_wing_over_the_cliff_behind_is_still_seen(tmp_path):
    """29 e 30/12: a asa do Pidgeotto encosta no barranco do fundo, e o desenho não foi conferido em 246 encontros."""
    usual, shiny = _pidgeotto(), _pidgeotto(shiny=True)
    assert usual is not None and shiny is not None
    book = LookBook(tmp_path / "a.json")
    book.learn("pidgeotto", "♂", usual)
    assert not book.is_odd("pidgeotto", "♂", _pidgeotto()) and not Colors().is_shiny("pidgeotto", usual)
    assert book.is_odd("pidgeotto", "♂", shiny) and Colors().is_shiny("pidgeotto", shiny)      # e sem ter visto antes


def test_rn024_colors_say_nothing_about_an_unknown_species():
    assert Colors().lead("chespin", drawings()["natu"]) is None and not Colors().is_shiny("chespin", drawings()["natu"])


def _look_is(monkeypatch, drawing):
    monkeypatch.setattr("hpro.play.battle.take_look", lambda *_a: drawing)


def test_rn024_first_shiny_of_a_species_is_caught_and_not_taken_as_the_usual(bot, monkeypatch):
    _look_is(monkeypatch, drawings()["natu_shiny"])
    img = screen("raro_metapod_normal")
    bot.win.img = img
    st = bot.battle.reader.read(img, want_moves=False)
    st.enemy, st.caught, st.encounter = "natu", True, "wild"
    assert not bot.battle._settle_rare(st) and st.form == "Raro"
    assert bot.battle.brain.decide(st, bot.battle.ctx).item == "shiny"
    assert not any(k.startswith("natu") for k in bot.battle.looks.known)


def test_rn024_a_drawing_seen_many_times_is_not_shiny_whatever_the_colors_say(bot, monkeypatch):
    seen = drawings()["natu_shiny"]
    for _ in range(8):
        bot.battle.looks.learn("natu", "", seen)
        bot.battle.looks.learn("natu", "♀", seen)
    _look_is(monkeypatch, seen)
    img = screen("raro_metapod_normal")
    bot.win.img = img
    st = bot.battle.reader.read(img, want_moves=False)
    st.enemy, st.caught, st.encounter = "natu", True, "wild"
    bot.battle._settle_rare(st)
    assert not st.form


def test_rn024_the_other_sex_is_not_a_rare(tmp_path):
    book = LookBook(tmp_path / "a.json")
    male, female = look("raro_metapod_normal"), look("raro_metapod_natal")  # dois desenhos bem diferentes
    for _ in range(9):
        book.learn("metapod", "♂", look("raro_metapod_normal"))
    assert not book.is_odd("metapod", "♀", female)                          # a primeira fêmea só ensina
    assert book.is_odd("metapod", "♂", female) and not book.is_odd("metapod", "♂", male)
    old = LookBook(tmp_path / "b.json")                                     # guardado antes, sem o sexo
    old.learn("metapod", "", male)
    assert not old.is_odd("metapod", "♀", female) and old.likeness("metapod", "♂", male) == 1.0


def test_rn024_a_drawing_seen_often_is_just_another_normal_one(tmp_path):
    book = LookBook(tmp_path / "a.json")
    for _ in range(4):
        book.learn("metapod", "♂", look("raro_metapod_normal"))
    assert book.is_odd("metapod", "♂", look("raro_metapod_natal"))
    book.learn("metapod", "♂", look("raro_metapod_natal"))
    assert not book.is_odd("metapod", "♂", look("raro_metapod_natal"))      # 1 em 5: não é raro


@pytest.mark.parametrize("name, sex", [("raro_metapod_normal", "♀"), ("raro_snubbull_dia", "♀")])
def test_rn024_reads_the_sex_mark(name, sex):
    from hpro.vision import layout as L
    from hpro.vision.battle import crop, sex_mark
    img = screen(name)
    assert sex_mark(crop(img, BattleReader().finder.find(img).rect(L.ENEMY_LABEL))) == sex


def test_rn024_unnamed_announcement_counts_only_for_this_battle(bot):
    import time

    from hpro.chat import anonymous_encounter
    at = lambda t: time.strftime("[%H:%M:%S]", time.localtime(t))  # noqa: E731
    now = time.time()
    rares = bot.rares
    rares.reader.anonymous = [anonymous_encounter(f"{at(now - 1)} A player encountered a Christmas Metapod."),
                            anonymous_encounter(f"{at(now - 400)} A player encountered a Christmas Pidgey.")]
    rares._announced()
    assert rares.unnamed_rare("metapod", now) == "Christmas"
    assert not rares.unnamed_rare("pidgey", now) and not rares.unnamed_rare("zubat", now)
    assert anonymous_encounter("[10:00:00] Fulana encountered a Christmas Metapod.") == ("", "")


def test_rn024_a_hidden_drawing_is_looked_at_again(bot, monkeypatch):
    bot.battle.looks.learn("metapod", "♀", look("raro_metapod_normal"))
    seen = [None, None, look("raro_metapod_natal"), look("raro_metapod_natal")]
    monkeypatch.setattr("hpro.play.battle.take_look", lambda *_a: seen.pop(0))
    st, _ = turn(bot, screen("raro_metapod_natal"))
    assert st.form == "Raro" and not seen


# ---------------------------------------------------------------- registro
def test_rn140_every_encounter_is_kept(bot):
    bot.battle.looks.learn("metapod", "♀", look("raro_metapod_normal"))
    for name, result in (("raro_metapod_normal", "derrotado"), ("raro_metapod_natal", "capturado")):
        bot.battle.ctx = BattleContext(started=1.0)
        turn(bot, screen(name))
        bot.battle.ctx.enemy, bot.battle.ctx.result = "metapod", result
        bot.battle.end()
    album = bot.battle.album
    rare, usual = album.rows()
    assert rare["sinais"] == "Raro" and rare["resultado"] == "capturado" and float(rare["parecido"]) < 0.5
    assert not usual["sinais"] and float(usual["parecido"]) > 0.9
    assert (album.folder / usual["imagem"]).stat().st_size < 40_000
    text = album.page().read_text("utf-8")
    assert "Metapod" in text and "✨ Raro" in text and "Raros, diferentes ou vistos pela 1ª vez (1)" in text


@pytest.mark.ocr
def test_rn011_a_dimmed_move_has_no_pp():
    """O jogo apaga o golpe sem PP, e o “0/10” apagado podia sair com outro número."""
    img = cv2.imread(str(FIX / "raro_snubbull_dia.png"))
    reader = BattleReader()
    moves = reader.read_moves(img, reader.finder.find(img))
    assert [m.pp for m in moves] == [9, 8, 3, 0]
