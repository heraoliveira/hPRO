"""RN-176 a RN-179: compras no Pokémart, gente no caminho, False Swipe e tipos de caça."""
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from hpro.config import Config
from hpro.control.photomap import WALK, PhotoMap, list_areas
from hpro.control.trip import Track
from hpro.items import PRICES, SHOP, shop_item
from hpro.play.shop import Shop
from hpro.play.stock import Stock
from hpro.play.team import Team
from hpro.vision.shop import read_amount, read_shop

from .test_walker import make

ITEMS = [("Pokéball", 200), ("Great Ball", 600), ("Ultra Ball", 1200), ("Potion", 300), ("Super Potion", 700),
         ("Antidote", 100), ("Escape Rope", 550)]
SEEN = 5                                             # itens à vista por vez
FONT = cv2.FONT_HERSHEY_SIMPLEX


class FakeShop:
    """Uma loja que responde a cliques e teclas, com as medidas da do jogo (gravação da Route 5)."""

    def __init__(self, money=100000):
        self.money, self.top, self.pick, self.n, self.step, self.opened = money, 0, None, "1", "", True
        self.bought: list[tuple[str, int]] = []
        self.deaf = False                            # o campo da quantidade não aceita o que se digita

    def capture(self):
        img = np.full((900, 1400, 3), (40, 34, 36), np.uint8)
        if not self.opened:
            return img
        for i, (name, price) in enumerate(ITEMS[self.top:self.top + SEEN]):
            y = 330 + 48 * i
            cv2.putText(img, name.replace("é", "e"), (750, y), FONT, 0.6, (230, 230, 230), 1, cv2.LINE_AA)
            cv2.putText(img, f"${price}", (750, y + 22), FONT, 0.55, (200, 200, 200), 1, cv2.LINE_AA)
        if self.pick:
            cv2.putText(img, self.n, (1100 - 6 * len(self.n), 453), FONT, 0.6, (240, 240, 240), 1, cv2.LINE_AA)
            self._button(img, "Buy", (1100, 545), (40, 130, 30))
        if self.step == "ask":
            cv2.putText(img, f"Buy {self.n} {self.pick[0].replace('é', 'e')}?", (760, 610), FONT, 0.6, (240,) * 3, 1,
                        cv2.LINE_AA)
            self._button(img, "Yes", (1118, 664), (40, 130, 30))
        elif self.step:
            cv2.putText(img, self.step, (760, 590), FONT, 0.6, (240,) * 3, 1, cv2.LINE_AA)
            self._button(img, "Ok", (1118, 664), (60, 60, 60))
        return img

    @staticmethod
    def _button(img, text, at, color):
        x, y = at
        cv2.rectangle(img, (x - 64, y - 20), (x + 64, y + 20), color, -1)
        cv2.putText(img, text, (x - 22, y + 8), FONT, 0.8, (255, 255, 255), 2, cv2.LINE_AA)

    def click(self, x, y, jitter=2):
        def on(cx, cy, w=64, h=20):
            return abs(x - cx) <= w and abs(y - cy) <= h
        if self.step == "ask" and on(1118, 664):
            cost = int(self.n) * self.pick[1]
            if cost > self.money:
                self.step = "You do not have enough money."
            else:
                self.money -= cost
                self.bought.append((self.pick[0], int(self.n)))
                self.step = "Thank you!"
        elif self.step and on(1118, 664):
            self.step = ""
        elif self.step:
            return
        elif self.pick and on(1100, 545):
            self.step = "ask"
        elif self.pick and on(1228, 264, 14, 14):
            self.opened = False
        elif 740 < x < 1000 and 310 < y < 330 + 48 * SEEN:
            self.pick, self.n = ITEMS[self.top + int((y - 312) // 48)], "1"

    def hold(self, key, _s):
        if self.pick and not self.deaf:
            self.n = self.n[:-1] if key == "backspace" else self.n + key

    def scroll(self, _x, _y, way):
        self.top = max(0, min(len(ITEMS) - SEEN, self.top - way))


def shopping(monkeypatch, game, have=(), **groups):
    cfg, logs = Config(), []
    for k, v in groups.items():
        setattr(cfg.shop, k, v)
    now = [1000.0]
    monkeypatch.setattr("hpro.play.shop.time", SimpleNamespace(time=lambda: now[0],
                                                               sleep=lambda s: now.__setitem__(0, now[0] + s)))
    bot = SimpleNamespace(cfg=cfg, win=game, log=logs.append, trace=lambda _t: None, grab=game.capture,
                          save_debug=lambda *_a: None, should_stop=lambda: False)
    bot.trips = SimpleNamespace(ready=lambda _k: True)
    bot.stock = Stock(bot)
    bot.stock.have, bot.stock.known = dict(have), True
    return Shop(bot), logs


def test_rn176_reads_the_shop_window():
    g = FakeShop()
    v = read_shop(g.capture())
    assert v.open and v.prices == dict(ITEMS[:SEEN]) and v.buy is None
    g.click(800, 380)
    v = read_shop(g.capture())
    assert v.buy and abs(v.width - 128) < 8 and read_amount(g.capture(), v) == 1
    assert abs(v.close[0] - 1228) < 12 and abs(v.close[1] - 264) < 12
    assert not read_shop(np.zeros((900, 1400, 3), np.uint8)).open


def test_rn176_buys_each_item_with_its_amount_and_closes(monkeypatch):
    g = FakeShop()
    shop, logs = shopping(monkeypatch, g, have={"Pokéball": 47, "Great Ball": 80, "Escape Rope": 1},
                          balls={"Pokéball": [50, 100], "Great Ball": [10, 60], "Ultra Ball": [0, 10]},
                          cures={"Awakening": [1, 3]}, others={"Escape Rope": [1, 3]})
    assert shop.visit() == "" and not g.opened, logs
    assert g.bought == [("Pokéball", 53), ("Ultra Ball", 10), ("Escape Rope", 2)]       # a última só rolando a lista
    assert shop.unsold == {"Awakening"} and any("53× Pokéball por $10.600 (agora 100)" in x for x in logs)


def test_rn176_wrong_amount_is_never_bought(monkeypatch):
    g = FakeShop()
    g.deaf = True
    shop, logs = shopping(monkeypatch, g, balls={"Great Ball": [5, 30]})
    assert shop.visit() == "" and not g.bought and not g.opened and "não comprei" in logs[0]


def test_rn176_stops_when_the_money_runs_out(monkeypatch):
    g = FakeShop(money=3000)
    shop, logs = shopping(monkeypatch, g, balls={"Pokéball": [1, 10], "Ultra Ball": [1, 5]},
                          potions={"Potion": [0, 1]})
    assert shop.visit() == "" and g.bought == [("Pokéball", 10)] and any("dinheiro" in x for x in logs)
    assert not g.opened and shop.broke


def test_rn180_the_list_is_saved_and_a_bad_one_falls_back(tmp_path):
    c = Config()
    c.shop.balls = {"Ultra Ball": [2, 10]}
    c.save(tmp_path / "c.yaml")
    assert Config.load(tmp_path / "c.yaml").shop.balls == {"Ultra Ball": [2, 10]}
    (tmp_path / "c.yaml").write_text("shop:\n  balls: {Ultra Ball: [10, 2]}\n", "utf-8")
    d = Config.load(tmp_path / "c.yaml")
    assert d.shop.balls == {} and d.bad == ("shop.balls",)
    assert shop_item("Super Potlon") == "Super Potion" and shop_item("Potion") == "Potion"
    assert shop_item("ParlyzHeal") == "Paralyze Heal" and shop_item("Heraoliveira") is None
    assert list(SHOP["balls"]) == ["Pokéball", "Great Ball", "Ultra Ball", "Beast Ball"]      # só o que se vende
    assert PRICES["Hyper Potion"] == 1200 and sum(map(len, SHOP.values())) == len(PRICES) >= 50


def test_rn180_goes_at_the_minimum_and_not_before(monkeypatch):
    shop, _ = shopping(monkeypatch, FakeShop(), have={"Pokéball": 51, "Potion": 9}, balls={"Pokéball": [50, 100]},
                       potions={"Potion": [5, 20]})
    s = shop.bot.stock
    assert s.short() == ""
    s.used("Pokéball")
    assert s.short() == "Pokéball" and s.missing() == {"Pokéball": 50, "Potion": 11}      # completa os outros também
    assert s.short({"Pokéball"}) == ""                           # esta loja não vende: não é motivo para voltar
    s.known = False
    assert s.short() == ""                                       # sem ter visto a mochila, não vai à toa
    s.saw([SimpleNamespace(name="great ball", qty=3)], whole=True)
    assert s.have["Great Ball"] == 3 and s.have["Pokéball"] == 0 and s.have["Potion"] == 9


def test_rn180_counts_the_backpack_tab_by_tab(monkeypatch):
    from hpro.play import stock
    from hpro.vision.bag import Backpack
    tabs = {(1, 1): [{"Escape Rope": 2}],
            (1, 2): [{"Pokéball": 47, "Great Ball": 8}, {"Great Ball": 8, "Ultra Ball": 5}],
            (1, 3): [{"Potion": 3}]}
    now = {"open": False, "tab": (1, 3), "page": 0}

    def pack(*_a):
        pages = tabs[now["tab"]]
        return Backpack([], (9, 9), (1, 3), (5, 5), list(tabs), pages[min(now["page"], len(pages) - 1)],
                        list=(0, 0, 40, 40)) if now["open"] else None

    def screen():                                    # cada aba e cada página, com um desenho diferente
        page = min(now["page"], len(tabs[now["tab"]]) - 1)
        return np.full((50, 50, 3), 60 * now["tab"][1] + 45 * page, np.uint8)

    def click(x, y):
        now.update(open=(x, y) != (9, 9)) if (x, y) in ((0, 0), (9, 9)) else now.update(tab=(x, y), page=0)
    game = SimpleNamespace(click=click, scroll=lambda *_a: now.update(page=now["page"] + 1), capture=screen)
    shop, logs = shopping(monkeypatch, game, balls={"Pokéball": [50, 100]}, potions={"Hyper Potion": [0, 5]})
    s = shop.bot.stock
    s.restart()
    clock = iter(range(1000, 9000))
    monkeypatch.setattr(stock, "time", SimpleNamespace(time=lambda: next(clock), sleep=lambda _s: None))
    monkeypatch.setattr(stock, "hud_scale", lambda _i: 1.0)
    monkeypatch.setattr(stock, "read_backpack", pack)
    monkeypatch.setattr(stock, "find_backpack_button", lambda *_a: (0, 0))
    shop.bot.walker, shop.bot.stats = SimpleNamespace(reset=lambda: None), SimpleNamespace(state="")
    assert s.look(1) and not now["open"]
    assert s.have == {"Escape Rope": 2, "Pokéball": 47, "Great Ball": 8, "Ultra Ball": 5, "Potion": 3}
    assert s.short() == "Pokéball" and "47× Pokéball, 0× Hyper Potion" in logs[0] and not s.look(1)


def test_rn180_reads_amounts_and_tabs_of_the_real_backpack(fx):
    from hpro.vision.bag import read_backpack
    from hpro.vision.hud import hud_scale
    img = fx("mochila_no_mapa")
    p = read_backpack(img, hud_scale(img))
    assert p.counts == {"Antidote": 1, "Potion": 1, "Super Potion": 1}
    assert [y for _, y in p.tabs] == pytest.approx([198, 229, 260], abs=3)


def test_rn176_the_real_shop_window(fx):
    """29/12, Cerulean: a primeira compra de verdade."""
    img = fx("loja_aberta")
    v = read_shop(img, 157)
    assert v.prices == {"Pokéball": 200, "Escape Rope": 550, "Potion": 300, "Revive": 1500, "Repel": 350, "Ether": 600}
    assert v.buy == pytest.approx((834, 414), abs=4) and v.close == pytest.approx((930, 200), abs=6)
    assert v.amount == pytest.approx((832, 338), abs=4)
    again = read_shop(img, 157, v.area)                          # a olhada seguinte, só no pedaço da janela
    assert again.prices == v.prices and again.buy == pytest.approx(v.buy, abs=3)
    assert (v.area[2] - v.area[0]) * (v.area[3] - v.area[1]) < 0.3 * img.shape[0] * img.shape[1]


def test_rn180_the_real_backpack_again_only_where_it_is(fx):
    from hpro.vision.bag import read_backpack
    from hpro.vision.hud import hud_scale
    img = fx("mochila_misc")
    s = hud_scale(img)
    p = read_backpack(img, s)
    assert p.counts == {"Escape Rope": 11, "Repel": 10} == read_backpack(img, s, p.area).counts
    x1, _, x2, _ = p.list
    assert x2 < p.side[0] < p.close[0]               # rola na beirada: a dica de um item não cobre os outros


# ---------------------------------------------------------------- alguém no caminho
ROAD = ["#" * 22] + ["#" + "." * 20 + "#"] * 6 + ["#" * 22]
HALL = ["#" * 22] * 3 + ["#" + "." * 20 + "#"] + ["#" * 22] * 3


def trip(layout, row, person):
    g, w, a, _ = make((3, row), layout=layout, tps=4)
    w.photo, w.zone = a, Track(a, [(x, 0) for x in range(15)])
    g.people = {person}
    return g, w


def test_rn177_goes_around_someone_standing_in_the_way():
    g, w = trip(ROAD, 3, (9, 3))
    for _ in range(6):
        r = w.step()
        if w.cell == (14, 0):
            break
        assert not r.trouble
    assert w.cell == (14, 0) and g.clock.now() < 1000 + 14
    assert not w.lessons.walls


def test_rn177_in_a_narrow_place_steps_back_to_let_them_pass():
    """Só há um corredor, e quem está nele só sai quando ela dá passagem."""
    g, w = trip(HALL, 3, (9, 3))
    back = []

    def look(capture=g.capture):
        x = g.here[0]
        if g.people and max(c[0] for c in g.visited) == 8 and x <= 6:
            back.append(x)
            g.people = set()
        return capture()
    g.capture = look
    for _ in range(12):
        w.step()
        if w.cell == (14, 0):
            break
    assert w.cell == (14, 0) and back and g.clock.now() < 1000 + 40


# ---------------------------------------------------------------- False Swipe
def test_rn178_out_of_false_swipe_asks_for_the_pokecenter():
    team, two = Team(SimpleNamespace(cfg=Config())), [1.0, 1.0, None, None, None, None]
    team.moves[0] = {"slash": 5}
    team.moves[1] = {"false-swipe": 0, "slash": 5}
    assert team.no_false_swipe(two)
    assert not team.no_false_swipe([1.0] * 3 + [None] * 3)       # o 3º ainda não foi lido: pode ter
    team.moves[2] = {"false-swipe": 12}
    assert not team.no_false_swipe([1.0] * 3 + [None] * 3)
    team.moves[1] = {"tackle": 0}
    team.moves[2] = {}
    assert not team.no_false_swipe(two)                          # ninguém tem o golpe


# ---------------------------------------------------------------- tipos de caça
def test_rn179_each_kind_of_hunt_keeps_its_own_zone(tmp_path):
    c = Config(zone="route_5")
    c.switch_mode("surf")
    assert c.zone == "" and c.zones == {"walk": "route_5"}
    c.zone = "lago"
    c.switch_mode("walk")
    assert c.zone == "route_5" and c.zones == {"surf": "lago"}
    c.save(tmp_path / "c.yaml")
    d = Config.load(tmp_path / "c.yaml")
    d.switch_mode("surf")
    assert d.zone == "lago" and not d.bad
    for name, mode in (("Route 5", "walk"), ("Lago", "surf")):
        a = PhotoMap(name, folder=tmp_path, mode=mode)
        a.cells = {(0, 0): WALK}
        a.save_paint()
    assert list_areas(tmp_path, "walk") == {"route_5": "Route 5"} and list_areas(tmp_path, "surf") == {"lago": "Lago"}
    assert len(list_areas(tmp_path)) == 2


@pytest.mark.parametrize("mode", ["surf", "fish"])
def test_rn179_kinds_not_ready_do_not_start(mode):
    from hpro.bot import Bot
    logs = []
    fake = SimpleNamespace(cfg=Config(hunt_mode=mode, zone="lago"), log=logs.append)
    assert Bot._load_zone(fake) is False and "ainda não está pronta" in logs[0]

