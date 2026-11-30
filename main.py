"""AXON — IA de administrador de Ouail. Arranca todas las interfaces activadas."""
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

# Importamos log aquí para que esté disponible para el bloque try-except de nowindow
from core.log import log  # noqa: E402

try:
    import core.nowindow  # noqa: E402,F401  (lo primero: nada de ventanas negras)
except ModuleNotFoundError:
    log("Advertencia: El módulo 'core.nowindow' no se encontró. La ventana de la consola podría aparecer.")
except Exception as e:
    log(f"Error inesperado al importar 'core.nowindow': {e!r}")

from core import config, tools                     # noqa: E402
from interfaces import cli, telegram_bot, voice, web  # noqa: E402
from core import updater                           # noqa: E402


def _thread(fn, name):
    def wrapper():
        try:
            fn()
        except Exception as e:
            log(f"[{name}] se cayó: {e!r}")
            raise
    t = threading.Thread(target=wrapper, name=name, daemon=True)
    t.start()
    return t


def main():
    errs = tools.load_plugins()
    if errs and config.SELF_REPAIR:
        from core import self_repair
        for path, e in errs.items():
            if self_repair.repair_file(path, repr(e)):
                tools.load_plugins()
    log(f"AXON arrancando con {len(tools.REGISTRY)} herramientas")
    if config.ENABLE_WEB:
        _thread(web.run, "web")
    if config.ENABLE_TELEGRAM:
        _thread(telegram_bot.run, "telegram")
    if config.get_bool("AXON_LIVE", True):
        from core import live
        _thread(live.run, "voz-live")      # voz en tiempo real como Alberto
    elif config.ENABLE_VOICE:
        _thread(voice.run, "voz")
    if config.get_bool("AXON_AUTO_UPDATE", True):
        _thread(updater.run, "updater")
    headless = "--headless" in sys.argv or not config.ENABLE_CLI
    if headless:
        threading.Event().wait()  # modo segundo plano: vive para siempre
    else:
        cli.run()


if __name__ == "__main__":
    main()
