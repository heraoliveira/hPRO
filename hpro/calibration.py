"""O que o bot aprende sozinho e guarda em calib/calibration.json (fora do git).

Tamanho do tile, recortes da personagem, tamanho da janela de batalha e velocidade dela.
"""
from __future__ import annotations

import base64
import json
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from .files import write_atomic
from .vision.player import player_origin

CALIB_DIR = Path("calib")


@dataclass
class Calibration:
    tile: float = 0.0                 # pixels por tile na resolução atual
    resolution: tuple[int, int] = (0, 0)
    player_offset: tuple[float, float] = (0.0, -0.014)
    sprites: list[str] = field(default_factory=list)      # recortes da personagem (PNG base64)
    battle_scale: float = 0.0         # tamanho da janela de batalha (ela pode ser aumentada no jogo)
    walk_speed: float = 0.0           # tiles por segundo, da última caça (0 = nunca medida)

    # ------------------------------------------------------------ IO
    @classmethod
    def load(cls, folder: Path | None = None) -> "Calibration":
        p = (folder or CALIB_DIR) / "calibration.json"
        if not p.exists():
            return cls()
        try:
            d = json.loads(p.read_text("utf-8"))
            if not isinstance(d, dict):
                raise ValueError("formato inesperado")
        except (OSError, ValueError):
            return cls()                      # estragado: o bot reaprende sozinho
        return cls(d.get("tile", 0.0), tuple(d.get("resolution", (0, 0))),
                   tuple(d.get("player_offset", (0.0, -0.014))), d.get("sprites", []), d.get("battle_scale", 0.0),
                   float(d.get("walk_speed", 0.0)))

    def save(self, folder: Path | None = None) -> Path:
        folder = folder or CALIB_DIR
        folder.mkdir(parents=True, exist_ok=True)
        p = folder / "calibration.json"
        write_atomic(p, json.dumps({"tile": self.tile, "resolution": list(self.resolution),
                                    "player_offset": list(self.player_offset), "sprites": self.sprites,
                                    "battle_scale": self.battle_scale, "walk_speed": self.walk_speed}, indent=1))
        return p

    def remember_scale(self, scale: float) -> None:
        """O tamanho da janela de batalha mudou: guarda (sem disco, vale até fechar)."""
        if abs(self.battle_scale - scale) <= 0.005:
            return
        self.battle_scale = round(scale, 4)
        try:
            self.save()
        except OSError:
            pass

    # ------------------------------------------------------------ uso
    def tile_for(self, img: np.ndarray) -> float:
        """Reescala o tile se a resolução mudou depois da calibração."""
        if not self.tile:
            return img.shape[1] / 1920 * 70  # palpite (1080p ≈ 70 px)
        if self.resolution[0] and img.shape[1] != self.resolution[0]:
            return self.tile * img.shape[1] / self.resolution[0]
        return self.tile

    def sprite_images(self) -> list[np.ndarray]:
        if getattr(self, "_sprite_cache", None) is None:
            imgs = []
            for b in self.sprites:
                buf = np.frombuffer(base64.b64decode(b), np.uint8)
                im = cv2.imdecode(buf, cv2.IMREAD_GRAYSCALE)
                if im is not None:
                    imgs.append(im)
            self._sprite_cache = imgs
        return self._sprite_cache

    def set_sprites(self, imgs: list[np.ndarray]) -> None:
        self.sprites = [base64.b64encode(cv2.imencode(".png", i)[1].tobytes()).decode() for i in imgs][:8]
        self._sprite_cache = None

    def origin(self, img: np.ndarray) -> tuple[float, float]:
        return player_origin(img, self.player_offset)
