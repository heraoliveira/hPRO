from hpro.config import Config
from hpro.gamedata import get_data


def test_roundtrip(tmp_path):
    c = Config()
    c.catch.targets = ["Ponyta", "Furret"]
    c.zone = "route_2"
    p = tmp_path / "c.yaml"
    c.save(p)
    d = Config.load(p)
    assert d.catch.targets == ["Ponyta", "Furret"] and d.zone == "route_2"
    assert Config.load(tmp_path / "missing.yaml").window.title


def test_rn080_old_config_still_loads(tmp_path):
    p = tmp_path / "old.yaml"
    p.write_text("zone: route_2\nsecao_que_saiu:\n  chave: 1\nsafety:\n  max_minutes: 90\n  opcao_que_saiu: true\n"
                 "algo_que_nao_existe: 1\n", "utf-8")
    c = Config.load(p)
    assert c.zone == "route_2" and c.safety.max_minutes == 90 and c.window.title
    assert c.vision.enabled is False and c.vision.model == "qwen3-vl:8b-instruct"   # padrões seguros
    assert c.safety.attention_resume_min == 30
    c.save(p)
    assert "saiu" not in p.read_text("utf-8") and "existe" not in p.read_text("utf-8") and Config.load(p) == c


def test_rn081_example_matches_code():
    from pathlib import Path

    import yaml

    from hpro.config import _to_plain
    path = Path(__file__).parent.parent / "config.example.yaml"
    assert Config.load(path) == Config()
    # sem chaves velhas sobrando no exemplo (ex.: a antiga seção heal)
    assert yaml.safe_load(path.read_text("utf-8")) == _to_plain(Config())


def test_rn032_large_pokemon_lists_survive_config_roundtrip(tmp_path):
    c = Config()
    names = list(get_data().pokemon)
    c.catch.targets = names
    c.catch.owned = names
    c.battle.run_from = names
    p = tmp_path / "large-config.yaml"
    c.save(p)
    loaded = Config.load(p)
    assert loaded.catch.targets == names
    assert loaded.catch.owned == names
    assert loaded.battle.run_from == names


def test_window_title_comes_from_the_chosen_program():
    c = Config()
    assert "Ajustes" in c.window.title
    c.window.exe_path = r"C:\Games\Fulano\Jogo.exe"
    assert c.window.title == "Jogo"


def test_rn120_a_bad_value_goes_back_to_default_and_the_rest_stays(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("zone: route_3\ncatch: [1, 2]\nbattle:\n  potion_hp: muito\n  hp_items_per_battle: 2.0\n"
                 "  use_hp_items: 'sim'\n  switch_hp: .nan\nwindow:\n  input: teclado\n  share_wait_s: 45\n"
                 "evolve: no\nlearn_moves: 3\nshiny:\n  balls:\nsafety:\n", "utf-8")
    c, warn = Config.load_or_default(p)
    d = Config()
    assert c.zone == "route_3" and c.window.share_wait_s == 45 and c.battle.hp_items_per_battle == 2
    assert c.evolve == "no" and c.shiny.balls == []                       # `no` sem aspas é a palavra, não “falso”
    assert (c.battle.potion_hp, c.battle.switch_hp, c.battle.use_hp_items) == (
        d.battle.potion_hp, d.battle.switch_hp, True)
    assert c.window.input == "background" and c.catch == d.catch and c.learn_moves == "smart"
    assert set(c.bad) == {"catch", "battle.potion_hp", "battle.use_hp_items", "battle.switch_hp", "window.input",
                          "learn_moves"}
    assert "battle.potion_hp" in warn and "zone" not in warn
    c.save(p)
    assert Config.load_or_default(p) == (c, "")
