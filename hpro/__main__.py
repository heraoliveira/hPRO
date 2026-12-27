import argparse

from . import __version__


def main() -> None:
    p = argparse.ArgumentParser(prog="hpro", description="Caçador automático de Pokémon")
    p.add_argument("--nogui", action="store_true", help="roda no terminal com o config.yaml")
    p.add_argument("--config", default="config.yaml")
    p.add_argument("--hunt", action="store_true", help="começa a caçar assim que abrir (usado ao atualizar)")
    p.add_argument("--read", metavar="IMAGEM", help="só lê uma imagem/screenshot e mostra o estado")
    p.add_argument("--diag", action="store_true",
                   help="captura a janela do jogo, salva em frames/ e grava a leitura em frames/diag.txt")
    p.add_argument("--version", action="version", version=__version__)
    a = p.parse_args()
    if a.read:
        import cv2

        from .vision.battle import BattleReader
        st = BattleReader().read(cv2.imread(a.read))
        print(st)
        return
    if a.diag:
        _diag(a.config)
        return
    if a.nogui:
        import time

        from .bot import Bot
        from .config import Config
        cfg, warn = Config.load_or_default(a.config)
        if warn:
            print(warn)
        bot = Bot(cfg, persist=lambda: cfg.save(a.config))
        bot.start()
        try:
            while bot.running:
                time.sleep(0.5)
        except KeyboardInterrupt:
            bot.stop()
        return
    import os
    os.environ.setdefault("HPRO_CONFIG", a.config)
    from .gui import main as gui_main
    gui_main(a.hunt)


def _diag(config_path: str) -> None:
    import time
    from pathlib import Path

    import cv2

    from .config import Config
    from .control.win import GameWindow
    from .vision.battle import BattleReader

    cfg, _ = Config.load_or_default(config_path)
    out = Path("frames")
    out.mkdir(exist_ok=True)
    w = GameWindow(cfg.window.title)
    lines = []
    if not w.find():
        lines.append("janela nao encontrada")
    else:
        img = w.capture()
        stamp = time.strftime("%Y%m%d-%H%M%S")
        (out / f"diag_{stamp}.png").write_bytes(cv2.imencode(".png", img)[1].tobytes())
        t = time.time()
        st = BattleReader().read(img)
        lines += [f"rect={w.client_rect()} shape={img.shape} tempo={time.time() - t:.2f}s", repr(st)]
    (out / "diag.txt").write_text("\n".join(lines), "utf-8")


if __name__ == "__main__":
    main()
