"""Centro de control de todos los Albertos (solo para el AXON de administrador).
Cada Alberto envía un 'latido' (heartbeat) a AXON cada minuto con alberto_heartbeat.py.
AXON guarda su estado y puede dejarle órdenes que el Alberto recoge en el siguiente latido."""
import json
import threading
import time
from core.tools import tool
from core.config import DATA

FILE = DATA / "albertos.json"
_lock = threading.Lock()


def _load():
    if FILE.exists():
        return json.loads(FILE.read_text(encoding="utf-8"))
    return {}


def _save(d):
    FILE.write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")


def registrar_latido(payload: dict) -> list:
    """Lo llama el panel web al recibir un heartbeat. Devuelve órdenes pendientes."""
    nombre = payload.get("nombre", "desconocido")
    with _lock:
        d = _load()
        a = d.setdefault(nombre, {"ordenes": []})
        a.update({k: v for k, v in payload.items() if k != "ordenes"})
        a["ultimo_latido"] = time.time()
        ordenes, a["ordenes"] = a.get("ordenes", []), []
        _save(d)
    return ordenes


def estado():
    d = _load()
    ahora = time.time()
    out = []
    for n, a in d.items():
        hace = ahora - a.get("ultimo_latido", 0)
        out.append({"nombre": n, "online": hace < 180, "hace_seg": int(hace),
                    "dueno": a.get("dueno", "?"), "pc": a.get("pc", "?"),
                    "version": a.get("version", "?"), "errores": a.get("errores", []),
                    "pendientes": len(a.get("ordenes", []))})
    return out


@tool("Estado de todos los Albertos (online/offline, dueño, versión, últimos errores).")
def estado_albertos():
    e = estado()
    if not e:
        return "Ningún Alberto ha mandado latido todavía. Instala alberto_heartbeat.py en cada uno."
    return "\n".join(
        f"{'🟢' if a['online'] else '🔴'} {a['nombre']} ({a['dueno']}, {a['pc']}) v{a['version']} — "
        f"hace {a['hace_seg']}s" + (f" — errores: {a['errores'][-2:]}" if a["errores"] else "")
        for a in e)


@tool("Deja una orden para un Alberto (p.ej. 'actualizar', 'reiniciar', 'mensaje:texto'). "
      "La ejecuta en su próximo latido. nombre='todos' para todos.")
def orden_alberto(nombre: str, orden: str):
    with _lock:
        d = _load()
        destinos = list(d) if nombre == "todos" else [nombre]
        for n in destinos:
            if n not in d:
                return f"No conozco a '{n}'. Conocidos: {', '.join(d) or 'ninguno'}"
            d[n].setdefault("ordenes", []).append(orden)
        _save(d)
    return f"Orden '{orden}' en cola para: {', '.join(destinos)}"
