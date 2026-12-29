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
def _tk_dies_in_its_own_thread(request):
    """Uma janela fechada que o Python só recolhe depois, numa thread de outro teste, derruba o processo."""
    yield
    windows = ("test_ui.py", "test_ciclo.py", "test_telegram.py", "test_discord.py", "test_update.py",
               "test_remoto.py")
    if "tkinter" in sys.modules and request.node.path.name in windows:
        gc.collect()
