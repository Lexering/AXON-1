"""Copia este archivo en la carpeta de cada Alberto (junto a main.py) y añade en main.py:

    import alberto_heartbeat; alberto_heartbeat.start()

Cada minuto avisa a AXON de que está vivo, le manda sus últimos errores y recoge órdenes.
Configura las 4 líneas de abajo en cada Alberto."""
import json
import os
import platform
import subprocess
import sys
import threading
import time
import urllib.request

AXON_URL = "http://100.x.x.x:7777"     # IP de Tailscale del PC donde vive AXON
AXON_TOKEN = "PON_AQUI_EL_AXON_WEB_TOKEN"
NOMBRE = "alberto-ouail-pc"            # único por Alberto: alberto-sergio, zar-aroa, lumi...
DUENO = "Ouail"
VERSION = "1.0"

BASE = os.path.dirname(os.path.abspath(__file__))


def _ultimos_errores():
    log = os.path.join(BASE, "alberto_errors.log")
    if not os.path.exists(log):
        return []
    with open(log, encoding="utf-8", errors="replace") as f:
        return [l.strip()[:200] for l in f.readlines()[-3:]]


def _ejecutar(orden):
    if orden == "actualizar" and os.path.isdir(os.path.join(BASE, ".git")):
        subprocess.run(["git", "pull"], cwd=BASE)
        os.execv(sys.executable, [sys.executable] + sys.argv)  # reinicia con la versión nueva
    elif orden == "reiniciar":
        os.execv(sys.executable, [sys.executable] + sys.argv)
    elif orden.startswith("mensaje:"):
        print("[AXON]", orden[8:])


def _loop():
    while True:
        try:
            data = json.dumps({"nombre": NOMBRE, "dueno": DUENO, "pc": platform.node(),
                               "version": VERSION, "errores": _ultimos_errores()}).encode()
            req = urllib.request.Request(f"{AXON_URL}/api/heartbeat", data=data, method="POST",
                                         headers={"Content-Type": "application/json", "X-Axon-Token": AXON_TOKEN})
            with urllib.request.urlopen(req, timeout=10) as r:
                for o in json.loads(r.read()).get("ordenes", []):
                    _ejecutar(o)
        except Exception:
            pass  # AXON apagado o sin red: no molestar a Alberto
        time.sleep(60)


def start():
    threading.Thread(target=_loop, daemon=True).start()
