"""O hPRO no menu Iniciar, com ícone próprio e uma janela só (RN-161)."""
import struct
import subprocess
import sys

import cv2
import numpy as np
import pytest

from hpro import calibration, shortcut
from tools import icone

from .test_ui import needs_display, open_app

windows = pytest.mark.skipif(sys.platform != "win32", reason="só no Windows")


def test_rn161_icon_is_a_white_h_on_red_in_every_size():
    raw = shortcut.ICON.read_bytes()
    _, kind, n = struct.unpack("<3H", raw[:6])
    assert kind == 1 and n == len(icone.SIZES)
    for i, size in enumerate(icone.SIZES):
        w, h, *_, length, at = struct.unpack("<4B2H2I", raw[6 + 16 * i:22 + 16 * i])
        img = cv2.imdecode(np.frombuffer(raw[at:at + length], np.uint8), cv2.IMREAD_UNCHANGED)
        assert img.shape == (size, size, 4) and w == h == size % 256
        assert img[0, 0, 3] < 90 and img[size // 2, 2, 3] > 200         # cantos redondos, sem fundo
        b, g, r = (int(v) for v in img[round(size * .85), round(size * .5), :3])
        assert r > 2 * max(b, g)                                        # vermelho
        assert img[round(size * .4), round(size * .36), :3].min() > 200  # a haste do h, branca
        corner = img[round(size * .3), round(size * .66)]
        assert int(corner[2]) > int(corner[0]) + 60                     # sem a 2ª haste: não é o H do HDeck


@needs_display
def test_rn161_the_window_shows_the_icon(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    from hpro import gui
    monkeypatch.setattr(gui, "CFG_PATH", tmp_path / "c.yaml")
    app = open_app(gui)
    try:
        app._show_icon()
    finally:
        app.destroy()


def read(lnk):
    """O que o Windows entende do atalho."""
    ps = f"""$s = (New-Object -ComObject WScript.Shell).CreateShortcut('{lnk}')
$s.TargetPath; $s.Arguments; $s.WorkingDirectory; $s.IconLocation
$f = (New-Object -ComObject Shell.Application).Namespace('{lnk.parent}').ParseName('{lnk.name}')
$f.ExtendedProperty('System.AppUserModel.ID')"""
    return subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                          check=True).stdout.split("\n")


@windows
def test_rn161_shortcut_opens_this_folder_and_is_written_once(tmp_path, monkeypatch):
    monkeypatch.setattr(calibration, "CALIB_DIR", tmp_path / "calib")
    lnk, said = tmp_path / "hPRO.lnk", []
    assert shortcut.keep(said.append, lnk), said
    target, args, folder, icon, app_id = (line.strip() for line in read(lnk)[:5])
    assert target.lower().endswith("pythonw.exe") and args == "-m hpro"
    assert folder.lower() == str(shortcut.ROOT).lower() and icon.lower() == f"{shortcut.ICON},0".lower()
    assert app_id == shortcut.APP_ID
    assert not shortcut.keep(said.append, lnk)                          # já está certo: não mexe no que ela fixou
    lnk.unlink()
    assert shortcut.keep(said.append, lnk) and lnk.exists()
    monkeypatch.setattr(shortcut, "write", lambda *_a: (_ for _ in ()).throw(OSError("não")))
    lnk.unlink()
    assert not shortcut.keep(said.append, lnk) and "não consegui" in said[-1]


@windows
def test_rn161_a_second_one_shows_the_first(monkeypatch):
    shown = []
    monkeypatch.setattr(shortcut, "_show_open_one", lambda: shown.append(1) or True)
    assert shortcut.only_one("teste.hPRO")
    try:
        code = ("from hpro import shortcut as s; s._show_open_one = lambda: True; "
                "import sys; sys.exit(0 if s.only_one('teste.hPRO') else 7)")
        run = [sys.executable, "-c", code]
        assert subprocess.run(run, cwd=shortcut.ROOT).returncode == 7
    finally:
        shortcut.leave()
    assert subprocess.run(run, cwd=shortcut.ROOT).returncode == 0        # fechou: o próximo abre
    assert not shown


def test_rn161_nothing_to_do_outside_windows(monkeypatch):
    monkeypatch.setattr(shortcut, "IS_WIN", False)
    assert shortcut.only_one() and not shortcut.keep()
    shortcut.claim_taskbar()
    shortcut.leave()
