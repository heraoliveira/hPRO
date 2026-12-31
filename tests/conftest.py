import gc
import sys
from pathlib import Path

import cv2
import pytest

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture
def fx():
    def load(name: str):
        img = cv2.imread(str(FIX / f"{name}.jpg"))
        assert img is not None, name
        return img
    return load


@pytest.fixture(autouse=True)
def _nothing_in_the_project_folder(tmp_path, monkeypatch):
    """Zonas e calibração dos testes ficam numa pasta temporária, nunca na do projeto."""
    from hpro import calibration
    from hpro.control import photomap
    from hpro.update import UpdateError, Updater

    def offline(_self):
        raise UpdateError("sem rede nos testes")
    monkeypatch.setattr(Updater, "published", offline)
    monkeypatch.setattr(photomap, "AREAS_DIR", tmp_path / "areas")
    monkeypatch.setattr(calibration, "CALIB_DIR", tmp_path / "calib")


@pytest.fixture(autouse=True)
def _hud_size_is_not_carried_over():
    """O tamanho do HUD visto numa tela de um teste não serve para a de outro."""
    from hpro.vision import hud
    hud._known.clear()


@pytest.fixture(autouse=True)
def _tk_dies_in_its_own_thread(request):
    """Uma janela fechada que o Python só recolhe depois, numa thread de outro teste, derruba o processo."""
    yield
    if "tkinter" in sys.modules and hasattr(request.module, "open_app"):
        gc.collect()


@pytest.fixture(autouse=True)
def _same_draw_every_time(monkeypatch):
    """O percurso é sorteado (RN-175): com o sorteio solto, 1 em cada 50 passava um pouco dos limites destes testes."""
    import random
    from types import SimpleNamespace

    from hpro.control import zone
    monkeypatch.setattr(zone, "random", SimpleNamespace(Random=lambda: random.Random(1)))
