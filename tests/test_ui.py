"""HUD: opções fechadas (sempre) e ida-e-volta do formulário (só com tela, ex.: xvfb-run)."""
import os

import pytest

from hpro.config import Config, _to_plain
from hpro.ui import choices as ch


def test_rn050_balls_are_picked_from_the_pro_list_with_order():
    values = [v for v, _ in ch.ball_options()]
    assert values[0] == "Pokéball" and len(values) == len(set(values)) == len(ch.BALLS) == 19
    assert all(b in ch.BALL_HINTS for b in ch.BALLS)
    assert set(ch.BALL_ORDER) == {"worst", "best"}


def test_rn051_percent_fields_round_trip():
    assert ch.percent(0.35) == 35 and ch.from_percent("35") == 0.35
    assert ch.from_percent("0,5") == 0.5 and ch.from_percent("120") == 1.0 and ch.from_percent("") == 0.0


def test_rn051_labeled_choices_store_technical_values():
    for opts in (ch.LEARN_MOVES, ch.BALL_ORDER):
        for k, label in opts.items():
            assert ch.value_for(opts, ch.label_for(opts, k)) == k
            assert label != ""
    assert ch.label_for(ch.LEARN_MOVES, "coisa_antiga") == "coisa_antiga"
    assert Config().learn_moves in ch.LEARN_MOVES


def again(make, tries: int = 4):
    """O Tcl do Windows da CI às vezes não consegue ler o próprio init.tcl por um instante: tenta de novo."""
    import time
    import tkinter as tk
    for i in range(tries):
        try:
            return make()
        except tk.TclError as e:
            if "init.tcl" not in str(e) or i == tries - 1:
                raise
            time.sleep(0.5)


def open_app(gui):
    return again(gui.App)


def _tk_ok() -> bool:
    if os.name != "nt" and not os.environ.get("DISPLAY"):
        return False
    try:
        import tkinter as tk
        r = tk.Tk()
        r.destroy()
        return True
    except Exception:  # noqa: BLE001
        return False


needs_display = pytest.mark.skipif(not _tk_ok(), reason="sem tela/tkinter (rode com xvfb-run)")


@needs_display
def test_rn052_every_setting_is_in_the_hud_once_and_saves_itself(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    from hpro import gui
    cfg = Config()
    cfg.catch.targets = ["Pikachu", "Legacy X"]
    cfg.catch.balls = ["Great Ball", "Ultra Ball"]
    cfg.battle.switch_hp = 0.4
    cfg.save(tmp_path / "c.yaml")
    monkeypatch.setattr(gui, "CFG_PATH", tmp_path / "c.yaml")
    app = open_app(gui)
    try:
        assert [k for k, _i, _l in gui.PAGES] == ["home", "hunt", "catch", "battle", "trips", "alerts",
                                                    "setup"]
        assert app.fields["catch.balls"].get() == ["Great Ball", "Ultra Ball"]
        assert app.fields["catch.ball_order"].var.get() == ch.BALL_ORDER["worst"]
        app.fields["shiny.ball_order"].var.set(ch.BALL_ORDER["best"])
        assert app.fields["battle.switch_hp"].var.get() == "40"
        assert app.fields["catch.targets"].get() == ["pikachu", "Legacy X"]
        app.fields["battle.switch_hp"].var.set("25")
        app._typed = 0.0
        app._autosave()                              # sem botão Salvar: mudou, gravou
        d = Config.load(tmp_path / "c.yaml")
        assert d.battle.switch_hp == 0.25
        assert d.catch.balls == ["Great Ball", "Ultra Ball"] and d.shiny.ball_order == "best"
        # o bot registrou uma captura: o seletor reflete sem apagar nada
        app.cfg.catch.owned = ["rattata"]
        app._sync_owned()
        assert app.fields["catch.owned"].get() == ["rattata"]
        # toda opção do config aparece no HUD (e só as que existem)
        hidden = {"hud_geometry", "vision.url", "zones"}
        keys = {f"{s}.{k}" if isinstance(v, dict) else s
                for s, v in _to_plain(app.cfg).items() for k in (v if isinstance(v, dict) else [None])}
        assert set(app.fields) == keys - hidden
    finally:
        app.destroy()


@needs_display
def test_rn052_select_dialog_filters_toggles_and_keeps_unknown():
    import tkinter as tk

    from hpro.pokemon_catalog import pokemon_catalog
    from hpro.ui import theme
    from hpro.ui.select_dialog import SelectDialog
    root = again(tk.Tk)
    theme.apply(root)
    try:
        d = SelectDialog(root, "t", pokemon_catalog(), ["pikachu", "Legacy X"], multi=True)
        d.query.set("pidg")
        assert d.visible[:3] == ["pidgeot", "pidgeotto", "pidgey"]
        d._choose(2)
        assert "pidgey" in d.selected
        d.query.set("")
        assert d.visible[0] == "Legacy X"            # valor antigo fica visível e marcado
        d._apply()
        assert d.result[0] == "Legacy X" and set(d.result) == {"Legacy X", "pikachu", "pidgey"}
        s = SelectDialog(root, "b", [("Poke Ball", "Poke Ball")], [], multi=False, allow_custom=True)
        s.query.set("Cherish Ball")
        assert s.visible == ["Cherish Ball"]
        s._enter()
        assert s.result == ["Cherish Ball"]
    finally:
        root.destroy()


@needs_display
def test_rn053_mouse_wheel_only_changes_a_focused_field(tmp_path, monkeypatch):
    """Rolar a página por cima de um número/lista não muda o valor; só depois de clicar no campo."""
    monkeypatch.chdir(tmp_path)
    from hpro import gui
    monkeypatch.setattr(gui, "CFG_PATH", tmp_path / "c.yaml")
    app = open_app(gui)
    try:
        app.show_page("hunt")
        app.update()
        field = app.fields["safety.max_battles"]
        spin = field.widget.winfo_children()[0]
        scrolled = []
        monkeypatch.setattr(app, "scroll_page", lambda d: scrolled.append(d))
        app.canvas.focus_force()
        app.update()
        before = field.get()
        spin.event_generate("<MouseWheel>", delta=-120)
        app.update()
        assert field.get() == before and scrolled == [-120]     # sem foco: rola a página
        combo = app.fields["learn_moves"].widget
        old = combo.get()
        combo.event_generate("<MouseWheel>", delta=-120)
        app.update()
        assert combo.get() == old
        spin.focus_force()
        app.update()
        scrolled.clear()
        spin.event_generate("<MouseWheel>", delta=-120)
        app.update()
        assert scrolled == []                                   # com foco: a página não rola
    finally:
        app.destroy()


@needs_display
def test_rn117_editor_paints_saves_and_selects_the_map(tmp_path, monkeypatch):
    import numpy as np

    from hpro.control import photomap
    monkeypatch.chdir(tmp_path)
    from hpro import gui
    from hpro.ui.area_editor import AreaEditor
    monkeypatch.setattr(gui, "CFG_PATH", tmp_path / "c.yaml")
    m = photomap.PhotoMap("Rota de teste")
    m.begin(np.random.default_rng(0).integers(0, 255, (1080, 1920, 3), np.uint8), (960, 525), 70)
    m.save()
    app = open_app(gui)
    try:
        app.maps.use(m.slug)
        app.update()
        app.home.refresh()
        assert app.home.mini.map is not None and not app.home.mini.map.cells
        app.maps.edit()                                                    # como pelo botão “Pintar”
        ed = next(w for w in app.winfo_children() if isinstance(w, AreaEditor))
        m = ed.map
        ed.update()

        def at(c):
            x, y = m.center(c)
            return {"x": int((x - ed.view[0]) * ed.zoom), "y": int((y - ed.view[1]) * ed.zoom)}
        ed.canvas.event_generate("<ButtonPress-1>", **at((1, 3)))
        ed.canvas.event_generate("<B1-Motion>", **at((5, 3)), state=0x100)
        ed.canvas.event_generate("<ButtonRelease-1>", **at((5, 3)), state=0x100)
        assert ed.cells == {(x, 3): "walk" for x in range(1, 6)}
        ed.tool.set("block")
        ed.canvas.event_generate("<ButtonPress-1>", state=1, **at((1, 4)))
        ed.canvas.event_generate("<B1-Motion>", **at((2, 5)), state=0x101)
        ed.canvas.event_generate("<ButtonRelease-1>", **at((2, 5)), state=0x101)
        assert sum(v == "block" for v in ed.cells.values()) == 4
        ed.undo_last()
        assert "block" not in ed.cells.values()
        green, ed.cells = ed.cells, {(1, 1): "walk"}
        assert not ed.save() and "2 tiles" in ed.status.cget("text")       # salva, mas diz o que falta
        ed.cells = green
        ed.save()
        assert app.home.mini.map.cells == green                                 # o mapa do painel acompanha
        ed.save_and_use()
        assert Config.load(tmp_path / "c.yaml").zone == "rota_de_teste"
        assert "Rota de teste" in app.fields["zone"].var.get() and app.maps.ready()
        assert photomap.PhotoMap.load("rota_de_teste").cells == green
    finally:
        app.destroy()


@needs_display
def test_rn155_trip_is_shown_and_corrected_on_the_map(tmp_path, monkeypatch):
    import numpy as np

    from hpro.control import photomap
    from hpro.control import trip as tr
    from hpro.ui.trip_editor import TripEditor
    monkeypatch.chdir(tmp_path)
    from hpro import gui
    monkeypatch.setattr(gui, "CFG_PATH", tmp_path / "c.yaml")

    def photo(name, seed):
        m = photomap.PhotoMap(name)
        m.begin(np.random.default_rng(seed).integers(0, 255, (1080, 1920, 3), np.uint8), (960, 525), 70)
        return m
    zone = photo("Rota de teste", 0)
    zone.cells = {(x, 4): "walk" for x in range(4)}
    zone.save()
    out, inside = photo("x", 0), photo("y", 1)
    legs = [tr.Leg(0, [(0, 2), (0, 1), (0, 0)], exit="up"),
            tr.Leg(1, [(0, 1), (0, 0)], "up", [tr.Act("space")], counter=True),
            tr.Leg(1, [(0, 1), (0, 2)], exit="left"), tr.Leg(0, [(0, 2)])]
    tr.Trip("pokecenter", [out, inside], legs).save(zone)
    app = open_app(gui)
    try:
        app.maps.use(zone.slug)
        app.maps.edit_trip("pokecenter")
        ed = next(w for w in app.winfo_children() if isinstance(w, TripEditor))
        ed.update()
        assert ed.approach() == ((0, 4), [(0, 3), (0, 2)]) and "sem buracos" in ed.status.cget("text")
        assert ed._image((300, 300)).shape == (300, 300, 3)
        ed.paint([(0, 1)], "erase")                              # um buraco no meio: não salva pela metade
        assert not ed.save() and "buraco" in ed.status.cget("text")
        ed.paint([(1, 2), (1, 1), (1, 0)], "path")               # contorna por fora
        assert ed.path(0) == ([(0, 2), (1, 2), (1, 1), (1, 0), (0, 0)], set())
        ed.which.set(2)
        ed._pick()
        ed.side_box.set("para baixo")
        ed._side_chosen()
        ed.undo_last()
        assert ed.sides[2] == "left"
        ed.side_box.set("para baixo")
        ed._side_chosen()
        assert ed.save()
        t = tr.load(zone, "pokecenter")
        assert t.legs[0].path == [(0, 2), (1, 2), (1, 1), (1, 0), (0, 0)] and t.legs[2].exit == "down"
        assert t.legs[1].path == legs[1].path and [a.key for a in t.legs[1].acts] == ["space"] and t.legs[1].counter
        assert t.places[0].image is not None
        # RN-165: a volta igual à ida, tirar um trecho, os pontos brancos e a linha que pula
        ed.mirror()
        assert [ed.trip.legs[i].place for i in ed.keep] == [0, 1, 1, 0]
        assert ed.path(ed.keep[3])[0] == [(0, 0), (1, 0), (1, 1), (1, 2), (0, 2)] and ed.sides[ed.keep[2]] == "down"
        assert ed.path(ed.keep[2])[0] == [(0, 0), (0, 1)] and not ed.cut()
        ed.undo_last()
        assert ed.keep == [0, 1, 2, 3]
        ed.which.set(3)
        ed._pick()
        ed.remove()
        assert len(ed.keep) == 4 and "não pode sair" in ed.status.cget("text")
        ed.which.set(2)
        ed._pick()
        ed.remove()
        assert not ed.save() and "Desfazer" in ed.status.cget("text")           # sem ele não há porta para a rota
        assert ed.keep == [0, 1, 3] and ed.list.size() == 3 and ed.list.get(1).startswith("2. Pokécenter: até o balcão")
        ed.undo_last()
        assert ed.keep == [0, 1, 2, 3] and ed.list.size() == 4
        ed.paint([(5, 5)], "lead")
        assert not ed.lead                                       # só no 1º trecho
        ed.which.set(0)
        ed._pick()
        ed.paint([(1, 3), (0, 3)], "lead")
        ed.paint([(0, 3)], "erase")
        assert ed.lead == [(1, 3)] and ed.approach() == ((1, 4), [(1, 3), (1, 2)])
        started = []
        monkeypatch.setattr("hpro.ui.trip_editor.messagebox.askokcancel", lambda *_a, **_k: True)
        ed._record = lambda i: started.append(i)
        ed.record_from()                                        # salva antes de gravar
        assert started == [0] and tr.load(zone, "pokecenter").lead == [(1, 3)]
        ed.trip.legs[2].path = ed.paths[2] = [(0, 0), (4, 2)]
        ed.ends[2] = (4, 2)
        ed.which.set(2)
        ed._pick()
        assert "pula 1" in ed.status.cget("text")
        # RN-166: um trecho novo, à mão, em outro mapa já fotografado
        ed.undo_last()
        ed.paths[2], ed.ends[2] = [(0, 1), (0, 2)], (0, 2)
        other = photo("Rota 25", 2)
        other.save()
        assert ed._photos() == {"rota_de_teste": "Rota de teste", "rota_25": "Rota 25"}
        ed.which.set(0)
        ed._pick()
        ed.add_leg("arota_25")
        assert ed.list.get(1) == "2. Rota 25: até Pokécenter" and not ed.save()          # falta pintar
        ed.paint([(0, 0), (1, 0)], "path")
        ed.paint([(1, 0)], "end")
        ed.undo_last()
        assert len(ed.keep) == 4
        ed.which.set(0)
        ed._pick()
        ed.add_leg("arota_25")
        ed.paint([(0, 0), (1, 0)], "path")
        ed.paint([(1, 0)], "end")
        assert ed.save(), ed.status.cget("text")
        t = tr.load(zone, "pokecenter")
        assert [k.place for k in t.legs] == [0, 2, 1, 1, 0] and t.legs[1].exit == "down" and t.names[2] == "Rota 25"
        assert t.legs[1].path == [(0, 0), (1, 0)] and t.places[2].image is not None
        ed._saved = ed._state()
        ed.close()
    finally:
        app.destroy()


@needs_display
def test_rn156_zone_is_picked_by_searching_one_at_a_time(tmp_path, monkeypatch):
    import json

    from hpro.control import photomap
    from hpro.ui.select_dialog import SelectDialog
    monkeypatch.chdir(tmp_path)
    from hpro import gui
    monkeypatch.setattr(gui, "CFG_PATH", tmp_path / "c.yaml")
    for name in ("Route 10", "Route 2", "Mt. Moon B1F"):
        p = photomap.AREAS_DIR / photomap.slug(name)
        p.mkdir(parents=True)
        (p / "area.json").write_text(json.dumps({"name": name}), "utf-8")
    trip = photomap.AREAS_DIR / "route_2" / "trajetos" / "pokecenter"
    trip.mkdir(parents=True)
    (trip / "trajeto.json").write_text("{}", "utf-8")
    app = open_app(gui)
    try:
        f = app.fields["zone"]
        labels = [label for _, label in f.options()]
        assert [x.split("   ")[0] for x in labels] == ["Mt. Moon B1F", "Route 2", "Route 10"]
        assert "Pokécenter" in labels[1] and "Pokécenter" not in labels[2]
        d = SelectDialog(app, "Zona", f.options(), [], multi=False)
        d.query.set("moon")
        assert d.visible == ["mt_moon_b1f"]
        d._enter()
        assert d.result == ["mt_moon_b1f"]
        f.set(d.result)
        assert f.get() == "mt_moon_b1f" and "Mt. Moon B1F" in f.var.get()
    finally:
        app.destroy()


@needs_display
def test_rn054_screen_log_is_for_the_player_and_the_file_has_everything(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    from hpro import gui
    monkeypatch.setattr(gui, "CFG_PATH", tmp_path / "c.yaml")
    app = open_app(gui)
    try:
        app.log("⚔ Zubat Lv12: derrotado")
        app.trace("3,4 right: blocked em 5,4")
        app._poll()
        shown = app.home.txt.get("1.0", "end")
        assert "Zubat" in shown and "blocked" not in shown
        assert "blocked" in (tmp_path / "hpro.log").read_text("utf-8")
    finally:
        app.destroy()


def test_rn056_hud_always_fits_the_monitor():
    from hpro.ui.window import SIZE, fit
    two = [(0, 0, 1920, 1032), (1920, 0, 3840, 1032)]
    w, h, x, y = map(int, fit("1920x1009+487+0", two).replace("x", "+").split("+"))     # 26/12: Iniciar sumiu
    assert (w, h) == SIZE and x >= 0 and x + w <= 1920 and y + h <= 1032
    assert fit("1140x800+2100+60", two) == "1140x800+2100+60"          # cabe: não mexe
    assert fit("1140x800+3000+60", two) == "1140x800+2684+60"          # passava da borda
    assert fit("1140x800+9000+9000", two).startswith("1140x800+")      # monitor que não existe mais
    assert fit("860x766+10+10", []) == "1140x800+10+10" and fit("estragado", two) == "1140x800"
