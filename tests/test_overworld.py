import cv2
import numpy as np

from hpro.vision.hud import party_hp
from hpro.vision.motion import world_shift

ORIGIN = (960, 525)  # personagem nesta captura (1080p, tile de 70 px)


def test_world_shift(fx):
    img = fx("overworld_day_grass_1080")
    m = np.float32([[1, 0, -70], [0, 1, 0]])          # cenário foi 70 px p/ esquerda = andou p/ direita
    cur = cv2.warpAffine(img, m, (img.shape[1], img.shape[0]), borderMode=cv2.BORDER_REFLECT)
    dx, dy, conf = world_shift(img, cur)
    assert abs(dx - 70) < 4 and abs(dy) < 4 and conf > 0.3


def test_party_hp(fx):
    hp = party_hp(fx("overworld_day_grass_1080"))
    assert hp[3:] == [None, None, None]
    assert 0.25 < hp[0] < 0.45 and hp[1] > 0.9 and hp[2] > 0.9


def test_locate_by_step_ignores_npc_walking_elsewhere():
    """Câmera parada: o personagem anda 1 tile e volta; um NPC maior anda ao mesmo tempo, longe dele."""
    from hpro.vision.player import locate_by_step

    class Win:
        def __init__(self):
            rng = np.random.default_rng(1)
            self.bg = rng.integers(60, 90, (1080, 1920, 3), dtype=np.uint8)
            self.player = [300, 700]
            self.npc = 0

        def hold(self, key, s):
            dx, dy = {"right": (70, 0), "left": (-70, 0), "down": (0, 70), "up": (0, -70)}[key]
            self.player[0] += dx
            self.player[1] += dy
            self.npc += 1

        def capture(self):
            img = self.bg.copy()
            x, y = self.player
            img[y - 40:y + 30, x - 22:x + 22] = (40, 200, 230)
            nx = 300 + (self.npc % 2) * 70                       # NPC maior, andando lá em cima
            img[80:200, nx - 50:nx + 50] = (230, 60, 60)
            return img

    w = Win()
    x, y = locate_by_step(w, 70.0, 0.0)
    assert abs(x - 300) < 20 and abs(y - 695) < 30


def test_locate_by_step_camera_scrolls():
    from hpro.vision.player import locate_by_step

    class Win:   # a câmera segue: o cenário inteiro desloca, o personagem fica no centro
        def __init__(self):
            rng = np.random.default_rng(2)
            self.world = rng.integers(0, 255, (2000, 3000, 3), dtype=np.uint8)
            self.cam = [500, 400]

        def hold(self, key, s):
            dx, dy = {"right": (70, 0), "left": (-70, 0), "down": (0, 70), "up": (0, -70)}[key]
            self.cam[0] += dx
            self.cam[1] += dy

        def capture(self):
            x, y = self.cam
            return self.world[y:y + 1080, x:x + 1920].copy()

    x, y = locate_by_step(Win(), 70.0, 0.0)
    assert (x, y) == (960, 540)
