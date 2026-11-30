"""
Replica HQ para A.L.B.E.R.T.O (Mark-XXXIX)

Deja que Alberto vigile y maneje la oficina de Replica HQ:
  - consultar el estado de los departamentos de un proyecto
  - encargar trabajo a un departamento (abre Claude Code con su skill)
  - crear proyectos
  - leer y escribir en la bitacora del equipo
  - avisar cuando un departamento termina (vigilancia en segundo plano)

Instalacion: copia este archivo en la carpeta `plugins` de Alberto
(p. ej. C:\\Windows\\System32\\Mark-XXXIX\\plugins\\replica_hq.py) y reinicia Alberto.
Si tu version no tiene carpeta `plugins`, ponlo en `actions` (tambien funciona).

Solo usa la libreria estandar. La clave la lee sola de
%USERPROFILE%\\claude-work\\replica\\.hq-key, que crea Replica HQ al arrancar.
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
try:
    from actions.owner_profile import OWNER
except Exception:
    OWNER = "Ouail"


HQ_URL = "http://localhost:47821"
AGENT_NAME = os.environ.get("REPLICA_HQ_AGENT", "Alberto")
BASE = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "claude-work" / "replica"
KEY_FILE = BASE / ".hq-key"
SERVER_SCRIPT = Path(os.environ.get(
    "REPLICA_HQ_SERVER",
    str(Path(os.environ.get("USERPROFILE", str(Path.home()))) / "claude-work" / "replica-hq" / "server.ps1"),
))
WATCH_SECONDS = 20

DEPTS = {
    "recon":        ("Inteligencia",       ["inteligencia", "recon", "investigacion", "analisis"]),
    "entrepreneur": ("Clientes y Mercado", ["clientes", "mercado", "resenas", "entrepreneur", "usuarios"]),
    "architect":    ("Arquitectura",       ["arquitectura", "architect", "stack"]),
    "design":       ("Diseño",             ["diseno", "design"]),
    "brand":        ("Marca",              ["marca", "brand", "nombre", "branding"]),
    "build":        ("Desarrollo",         ["desarrollo", "build", "frontend", "programacion", "construir"]),
    "backend":      ("Backend",            ["backend", "servidor", "base de datos", "pagos", "login"]),
    "test":         ("QA",                 ["qa", "test", "pruebas", "bugs", "calidad"]),
    "diff":         ("Auditoría",          ["auditoria", "paridad", "diff", "comparar"]),
    "launch":       ("Marketing",          ["marketing", "lanzamiento", "landing", "precios", "launch"]),
    "deploy":       ("Operaciones",        ["operaciones", "despliegue", "deploy", "publicar", "dominio"]),
}
STATUS_ES = {"idle": "libre", "working": "trabajando", "done": "entregado"}

_lock = threading.Lock()
_player = None
_news: list[str] = []
_last_status: dict[str, dict[str, str]] = {}
_watcher_started = False


# ── utilidades ────────────────────────────────────────────────────────────────
def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    return text.lower().strip()


def _find_dept(name: str) -> str | None:
    n = _norm(name)
    if not n:
        return None
    if n in DEPTS:
        return n
    for key, (title, aliases) in DEPTS.items():
        if n == _norm(title) or any(a in n or n in a for a in aliases):
            return key
    return None


def _key() -> str:
    try:
        return KEY_FILE.read_text(encoding="ascii").strip()
    except OSError:
        return ""


def _request(path: str, body: dict | None = None, timeout: float = 8) -> dict:
    headers = {"X-HQ-Key": _key(), "X-HQ-Agent": AGENT_NAME}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(HQ_URL + path, data=data, headers=headers,
                                 method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode("utf-8")).get("error", str(e))
        except Exception:
            msg = str(e)
        raise RuntimeError(msg)


def _is_up() -> bool:
    try:
        urllib.request.urlopen(HQ_URL + "/", timeout=2).close()
        return True
    except Exception:
        return False


def _start_server() -> bool:
    """Arranca Replica HQ si esta cerrada (abre tambien el navegador)."""
    if _is_up():
        return True
    if not SERVER_SCRIPT.exists():
        return False
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
         "-WindowStyle", "Hidden", "-File", str(SERVER_SCRIPT)],
        creationflags=flags,
    )
    for _ in range(20):
        time.sleep(0.5)
        if _is_up():
            return True
    return False


def _state(project: str = "") -> dict:
    return _request("/api/state?project=" + urllib.parse.quote(project or ""))


def _resolve_project(name: str) -> str:
    """Devuelve el id del proyecto pedido, o el ultimo si no se indica."""
    st = _state("")
    projects = st.get("projects") or []
    if not projects:
        raise RuntimeError("No hay proyectos en Replica HQ todavia.")
    if not name:
        return (st.get("project") or projects[-1])["id"]
    n = _norm(name)
    for p in projects:
        if n in (_norm(p.get("id")), _norm(p.get("name"))):
            return p["id"]
    for p in projects:
        if n in _norm(p.get("name")) or n in _norm(p.get("id")):
            return p["id"]
    names = ", ".join(p.get("name", p["id"]) for p in projects)
    raise RuntimeError(f"No encuentro el proyecto '{name}'. Tengo: {names}.")


def _log(msg: str) -> None:
    print(f"[ReplicaHQ] {msg}")
    if _player:
        try:
            _player.write_log(f"ALBERTO: {msg}")
        except Exception:
            pass


def _toast(title: str, text: str) -> None:
    """Notificacion de Windows, sin bloquear y sin ventana."""
    if os.name != "nt":
        return
    def esc(s: str) -> str:
        return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                 .replace("'", "''"))
    ps = (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] > $null;"
        "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType=WindowsRuntime] > $null;"
        "$x = New-Object Windows.Data.Xml.Dom.XmlDocument;"
        f"$x.LoadXml('<toast><visual><binding template=\"ToastGeneric\"><text>{esc(title)}</text><text>{esc(text)}</text></binding></visual></toast>');"
        "$t = New-Object Windows.UI.Notifications.ToastNotification $x;"
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
        "'{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe').Show($t)"
    )
    try:
        subprocess.Popen(["powershell.exe", "-NoProfile", "-Command", ps],
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:
        pass


# ── vigilancia en segundo plano ───────────────────────────────────────────────
def _watch_once() -> None:
    try:
        projects = _state("").get("projects") or []
    except Exception:
        return  # oficina cerrada: no pasa nada
    for p in projects:
        try:
            st = _state(p["id"])
        except Exception:
            continue
        current = {k: v.get("status", "idle") for k, v in (st.get("depts") or {}).items()}
        before = _last_status.get(p["id"])
        if before is not None:
            for key, status in current.items():
                was = before.get(key)
                title = DEPTS.get(key, (key,))[0]
                if was == "working" and status != "working":
                    msg = f"{title} ha terminado en el proyecto {p.get('name', p['id'])}."
                    if status != "done":
                        msg += " No veo su entregable; revisa su ventana por si hubo un error."
                    with _lock:
                        _news.append(msg)
                    _log(msg)
                    _toast("Replica HQ", msg)
        _last_status[p["id"]] = current


def _watcher() -> None:
    while True:
        _watch_once()
        time.sleep(WATCH_SECONDS)


def _ensure_watcher() -> None:
    global _watcher_started
    if not _watcher_started:
        _watcher_started = True
        threading.Thread(target=_watcher, name="replica-hq-watch", daemon=True).start()


# ── acciones ──────────────────────────────────────────────────────────────────
def _summary(project: str) -> str:
    pid = _resolve_project(project)
    st = _state(pid)
    p = st.get("project") or {}
    depts = st.get("depts") or {}
    by = {"done": [], "working": [], "idle": []}
    for key, (title, _) in DEPTS.items():
        by.setdefault(depts.get(key, {}).get("status", "idle"), []).append(title)
    parts = [f"Proyecto {p.get('name', pid)} ({p.get('target') or 'sin referencia'}): "
             f"{len(by['done'])} de 11 departamentos han entregado."]
    if by["working"]:
        parts.append("Trabajando ahora: " + ", ".join(by["working"]) + ".")
    if by["done"]:
        parts.append("Entregados: " + ", ".join(by["done"]) + ".")
    ready = [DEPTS[k][0] for k in _next_ready(depts)]
    if ready:
        parts.append("Pueden empezar ya: " + ", ".join(ready) + ".")
    events = st.get("events") or []
    if events:
        parts.append(f"Ultimo en la bitacora ({events[0].get('who')}): {events[0].get('text')}")
    return " ".join(parts)


NEEDS = {
    "entrepreneur": ["recon"], "architect": ["recon"], "design": ["recon"], "brand": ["recon"],
    "build": ["architect", "design"], "backend": ["architect"], "test": ["build"], "diff": ["build"],
    "launch": ["brand", "entrepreneur"], "deploy": ["test", "brand"],
}


def _next_ready(depts: dict) -> list[str]:
    status = lambda k: depts.get(k, {}).get("status", "idle")
    return [k for k in DEPTS if status(k) == "idle"
            and all(status(n) == "done" for n in NEEDS.get(k, []))]


def _assign(project: str, dept: str, brief: str) -> str:
    key = _find_dept(dept)
    if not key:
        return f"No conozco el departamento '{dept}'. Tengo: " + ", ".join(t for t, _ in DEPTS.values()) + "."
    pid = _resolve_project(project)
    st = _state(pid)
    info = (st.get("depts") or {}).get(key, {})
    title = DEPTS[key][0]
    if info.get("status") == "working":
        return f"{title} ya esta trabajando en {pid}. Espera a que termine."
    missing = [DEPTS[n][0] for n in NEEDS.get(key, [])
               if (st.get("depts") or {}).get(n, {}).get("status") != "done"]
    if not brief and key == "recon":
        brief = (st.get("project") or {}).get("target", "")
    _request("/api/run", {"project": pid, "dept": key, "brief": brief or ""})
    msg = f"Encargado a {title} en el proyecto {pid}. Se ha abierto su ventana de Claude Code."
    if missing:
        msg += " Ojo: aun no han entregado " + ", ".join(missing) + ", y le vendria bien tenerlo."
    return msg


def run(parameters: dict, player=None, session_memory=None) -> str:
    global _player
    if player is not None:
        _player = player
    _ensure_watcher()

    action = _norm(parameters.get("action", "estado"))
    project = str(parameters.get("project") or "").strip()
    try:
        if action in ("abrir", "abrir_panel", "open"):
            if _is_up():
                if os.name == "nt":
                    os.startfile(HQ_URL)
            elif not _start_server():
                return f"No he podido abrir Replica HQ. Busco el servidor en {SERVER_SCRIPT}."
            return "Replica HQ abierta en el navegador."

        if not _is_up() and not _start_server():
            return "Replica HQ esta cerrada y no he podido arrancarla. Abrela con el acceso directo del escritorio."

        if action in ("estado", "status", "resumen"):
            return _summary(project)

        if action in ("encargar", "assign", "run"):
            return _assign(project, str(parameters.get("department", "")), str(parameters.get("instructions", "")).strip())

        if action in ("crear_proyecto", "crear", "nuevo_proyecto"):
            name = str(parameters.get("name") or project).strip()
            if not name:
                return "Dime un nombre para el proyecto."
            r = _request("/api/project", {"name": name,
                                          "target": str(parameters.get("reference", "")).strip(),
                                          "notes": str(parameters.get("instructions", "")).strip()})
            return f"Proyecto {r.get('id', name)} creado en Replica HQ. Lo siguiente es encargarle el analisis a Inteligencia."

        if action in ("nota", "note", "escribir"):
            text = str(parameters.get("instructions") or parameters.get("text") or "").strip()
            if not text:
                return "¿Que quieres que apunte en la bitacora?"
            _request("/api/note", {"project": _resolve_project(project), "text": text})
            return "Apuntado en la bitacora del equipo."

        if action in ("novedades", "news"):
            with _lock:
                items, _news[:] = list(_news), []
            if items:
                return " ".join(items)
            st = _state(_resolve_project(project))
            ev = (st.get("events") or [])[:3]
            if not ev:
                return "Sin novedades en la oficina."
            return "Sin avisos nuevos. Lo ultimo en la bitacora: " + " | ".join(f"{e.get('who')}: {e.get('text')}" for e in ev)

        if action in ("ver_entregable", "entregable", "abrir_entregable"):
            key = _find_dept(str(parameters.get("department", "")))
            if not key:
                return "¿De que departamento quieres ver el entregable?"
            pid = _resolve_project(project)
            out = (_state(pid).get("depts") or {}).get(key, {}).get("output", "")
            _request("/api/open", {"project": pid, "path": out})
            return f"Abierto el entregable de {DEPTS[key][0]}."

        if action in ("proyectos", "listar"):
            ps = _state("").get("projects") or []
            if not ps:
                return "No hay proyectos todavia."
            return "Proyectos en Replica HQ: " + ", ".join(f"{p.get('name')} ({p.get('target') or '-'})" for p in ps) + "."

        return f"No conozco la accion '{action}'."
    except Exception as e:
        return f"Replica HQ: {e}"


_DESCRIPTION = (
    "REPLICA HQ ('la oficina', 'Replica', 'los departamentos', 'el equipo'): la oficina virtual de "
    "" + OWNER + " donde 11 departamentos de IA (Claude Code) construyen apps, por ejemplo el proyecto kindle. "
    "Departamentos: Inteligencia, Clientes y Mercado, Arquitectura, Diseño, Marca, Desarrollo, Backend, "
    "QA, Auditoría, Marketing y Operaciones. Llama SIEMPRE a esta herramienta cuando " + OWNER + " diga "
    "'cómo va la oficina', 'qué tal la oficina', 'estado de la oficina', 'novedades de la oficina', "
    "'encarga a <departamento>', 'qué están haciendo los departamentos' o mencione Replica o un proyecto "
    "de la oficina. 'La oficina' NUNCA se refiere a la tienda de Shopify ni a Virel Shop: para eso NO "
    "uses esta herramienta, y para la oficina NO hables de la tienda. Responde con lo que devuelva."
)

_PARAMETERS = {
    "type": "OBJECT",
    "properties": {
        "action": {
            "type": "STRING",
            "description": "Una de: estado, encargar, crear_proyecto, nota, novedades, "
                           "ver_entregable, proyectos, abrir.",
        },
        "project": {"type": "STRING", "description": "Nombre del proyecto. Vacío = el último."},
        "department": {"type": "STRING", "description": "Departamento, p. ej. Diseño, Marca, QA."},
        "instructions": {"type": "STRING",
                         "description": "Instrucciones del encargo, texto de la nota o notas del proyecto nuevo."},
        "name": {"type": "STRING", "description": "Nombre del proyecto nuevo (crear_proyecto)."},
        "reference": {"type": "STRING", "description": "App de referencia del proyecto nuevo (crear_proyecto)."},
    },
    "required": ["action"],
}

# Formato plugin (carpeta plugins/)
PLUGIN = {
    "name": "replica_hq",
    "description": _DESCRIPTION,
    "parameters": _PARAMETERS,
}

# Formato action (carpeta actions/), por si tu version no tiene plugins/
TOOL = {
    "name": "replica_hq",
    "description": _DESCRIPTION,
    "parameters": _PARAMETERS,
    "handler": run,
}

# Empieza a vigilar en cuanto Alberto carga el plugin.
_ensure_watcher()


if __name__ == "__main__":
    # Prueba rapida desde consola:  python replica_hq.py estado
    import sys
    args = sys.argv[1:] or ["estado"]
    params = {"action": args[0]}
    if len(args) > 1:
        params["department"] = args[1]
    if len(args) > 2:
        params["instructions"] = " ".join(args[2:])
    print(run(params))
