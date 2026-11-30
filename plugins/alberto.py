"""Puente con Alberto: AXON usa TODAS las acciones de Alberto tal cual (carpeta alberto/).
- alberto/actions, agents, agent, memory = copia del código de Lexering/alberto
- alberto/declaraciones.json y despacho.json = sacados automáticamente del main.py de Alberto
- Las claves se cogen del .env de AXON (alberto/config/api_keys.json se crea solo)
- Los avisos de Alberto (parte del día, seguridad, correo, agenda...) llegan por Telegram de AXON y por voz."""
import importlib
import re
import inspect
import json
import sys
import threading
from pathlib import Path
from core.tools import tool
from core import config
from core.log import log, notify

BASE = config.ROOT / "alberto"
if str(BASE) not in sys.path:
    sys.path.append(str(BASE))

# Herramientas de Alberto que dependen de su ventana/voz en directo y no tienen sentido en AXON
NO_DISPONIBLES = {"screen_process", "alberto_window", "shutdown_jarvis", "update_alberto", "widget", "desktop_note"}


# ---------- configuración compartida ----------
def _prepare_config():
    cfg = BASE / "config"
    cfg.mkdir(exist_ok=True)
    keys_f = cfg / "api_keys.json"
    try:
        keys = json.loads(keys_f.read_text(encoding="utf-8-sig")) if keys_f.exists() else {}
    except Exception:
        keys = {}
    if config.GEMINI_KEY and keys.get("gemini_api_key") != config.GEMINI_KEY:
        keys["gemini_api_key"] = config.GEMINI_KEY
    if config.OPENROUTER_KEY:
        keys.setdefault("openrouter_api_key", config.OPENROUTER_KEY)
    keys_f.write_text(json.dumps(keys, indent=2, ensure_ascii=False), encoding="utf-8")
    owner_f = cfg / "owner.json"
    if not owner_f.exists():
        owner_f.write_text(json.dumps({"name": config.OWNER, "language": "es", "creator": "Ouail"},
                                      ensure_ascii=False, indent=2), encoding="utf-8")


_prepare_config()


# ---------- objetos que Alberto espera (player / speak / jarvis) ----------
def speak(text):
    """Alberto «habla». Los avisos [SISTEMA] se los pasa a AXON para que los cuente a su manera."""
    text = str(text or "").strip()
    if not text:
        return
    if text.startswith("[SISTEMA"):
        def _aviso():
            msg = re.sub(r"^\[SISTEMA[^\]]*\]\s*(Aviso para el usuario:)?\s*", "", text)
            msg = re.split(r"\s*(Díselo|Dile al usuario|No lo leas)", msg)[0].strip() or text
            if config.get_bool("AXON_AVISOS_IA", False):   # gasta cerebro: desactivado por defecto
                try:
                    from core import agent
                    msg = agent.chat(text + " (Responde en una o dos frases.)", "avisos")
                except Exception:
                    pass
            notify(msg)
            _voz(msg)
        threading.Thread(target=_aviso, daemon=True).start()
        return
    log(f"[alberto] {text[:300]}")
    _voz(text)


def _voz(text):
    try:
        from core import live
        if live.decir_aviso(text):
            return
    except Exception:
        pass
    if not config.ENABLE_VOICE:
        return
    try:
        from core import tts
        threading.Thread(target=tts.say, args=(text,), daemon=True).start()
    except Exception:
        pass


class _Player:
    """Sustituye a la ventana de Alberto: lo que escribiría en su registro va al log de AXON."""
    muted = False
    current_file = None
    state = "LISTENING"

    def write_log(self, t, *a, **k):
        log(f"[alberto] {str(t)[:300]}")

    def set_state(self, *a, **k):
        pass

    def __getattr__(self, name):          # cualquier otro método de la ventana: no hace nada
        return lambda *a, **k: None


class _Jarvis:
    ui = _Player()

    def speak(self, text):
        speak(text)


PLAYER, JARVIS = _Player(), _Jarvis()


# ---------- declaraciones ----------
def _load_decls():
    decls = {}
    try:
        for d in json.loads((BASE / "declaraciones.json").read_text(encoding="utf-8")):
            decls[d["name"]] = d
    except Exception as e:
        log(f"[alberto] sin declaraciones: {e}")
    extra = [("actions.alberto_agents", "TOOL_DECLARATIONS"), ("actions.trading_bot", "TOOL_DECLARATION"),
             ("actions.libreoffice", "TOOL_DECLARATION"), ("actions.boards", "TOOL_DECLARATION"),
             ("actions.world_monitor", "TOOL_DECLARATION"), ("actions.suite", "DECLARATIONS"),
             ("actions.replica_hq", "TOOL")]
    for mod, attr in extra:
        try:
            v = getattr(importlib.import_module(mod), attr)
            for d in (v if isinstance(v, list) else [v]):
                decls[d["name"]] = d
        except Exception as e:
            log(f"[alberto] {mod} no disponible: {e!r}")
    for n in NO_DISPONIBLES:
        decls.pop(n, None)
    return decls


DECLS = _load_decls()
try:
    DESPACHO = json.loads((BASE / "despacho.json").read_text(encoding="utf-8"))
except Exception:
    DESPACHO = {}


def _call(fn, args):
    """Llama a una acción de Alberto pasándole solo lo que acepta."""
    params = inspect.signature(fn).parameters
    disponibles = {"parameters": args, "player": PLAYER, "speak": speak, "response": None,
                   "session_memory": None, "current_file": None}
    kw = {k: v for k, v in disponibles.items() if k in params}
    if not kw and params:                      # firma tipo fn(args)
        return fn(args)
    return fn(**kw)


def _ejecutar(name, args):
    if name in NO_DISPONIBLES:
        return f"«{name}» solo existe en la ventana de Alberto, no en AXON."
    # 1) pack v18 (suite)
    try:
        from actions import suite
        if name in suite.HANDLERS:
            return suite.run(name, args, JARVIS)
    except ImportError:
        pass
    # 2) acciones normales sacadas del main.py de Alberto
    if name in DESPACHO:
        d = DESPACHO[name]
        fn = getattr(importlib.import_module(d["module"]), d["attr"])
        return _call(fn, args)
    # 3) casos especiales
    if name == "save_memory":
        from core import memory
        memory.remember(f"{args.get('category', 'notas')}/{args.get('key', '')}", str(args.get("value", "")))
        return "Guardado."
    if name == "specialist_agent":
        mod = importlib.import_module(f"agents.{args.get('agent', 'investigador')}")
        return mod.run(args.get("query", ""), speak)
    if name == "agent_task":
        from agent.task_queue import get_queue, TaskPriority
        pr = {"low": TaskPriority.LOW, "high": TaskPriority.HIGH}.get(str(args.get("priority", "")).lower(),
                                                                      TaskPriority.NORMAL)
        return f"Tarea en marcha (ID {get_queue().submit(goal=args.get('goal', ''), priority=pr, speak=speak)})."
    if name == "send_file":
        from actions import documents
        documents.DOC_EXTS.update({".xlsx", ".xls", ".png", ".jpg", ".pptx"})
        path = documents.find_document(args.get("name", ""))
        if path is None:
            return "No encuentro ese archivo."
        return enviar_archivo_telegram(str(path))
    if name == "protocol":
        return _protocolo(args)
    if name == "autopilot":
        from actions.autopilot import autopilot_tool
        return autopilot_tool(parameters=args, run_tool=lambda n, a: str(_ejecutar(n, a)), speak=speak,
                              log=lambda t: log(f"[autopilot] {t}"))
    if name == "voice_id":
        from actions import voice_id
        return voice_id.voice_id_tool(parameters=args, player=PLAYER, speak=speak)
    try:  # agentes gratis (alberto_agents)
        from actions.alberto_agents import TOOL_DECLARATIONS as AG, handle_tool
        if name in {d["name"] for d in AG}:
            return handle_tool(name, args, player=PLAYER)
    except ImportError:
        pass
    for mod, fn in (("actions.trading_bot", "trading_action"), ("actions.libreoffice", "office_tool"),
                    ("actions.boards", "boards_tool"), ("actions.world_monitor", "world_tool"),
                    ("actions.replica_hq", "run")):
        m = importlib.import_module(mod)
        decl = getattr(m, "TOOL_DECLARATION", None) or getattr(m, "TOOL", None) or {}
        if decl.get("name") == name:
            return _call(getattr(m, fn), args)
    return f"No sé ejecutar «{name}»."


def _protocolo(args):
    from actions import protocols
    action = (args.get("action") or "run").lower()
    if action == "list":
        return protocols.list_text()
    if action == "cancel_shutdown":
        return protocols.cancel_shutdown()
    if action == "delete":
        return "Protocolo eliminado." if protocols.delete(args.get("name", "")) else "No encuentro ese protocolo."
    if action == "create":
        p = protocols.create(args.get("name", "nuevo"), args.get("description", ""), list(DECLS))
        return f"Protocolo creado: {protocols.describe(p)}"
    found = protocols.find(args.get("name", ""))
    if not found:
        return f"No conozco ese protocolo. {protocols.list_text()}"
    _, proto = found
    hecho = []
    for i, step in enumerate(proto.get("steps", [])):
        try:
            if "tool" in step:
                hecho.append(f"{step['tool']}: {str(_ejecutar(step['tool'], dict(step.get('args') or {})))[:80]}")
            elif "say" in step or "ask" in step:
                hecho.append(step.get("say") or step.get("ask"))
            else:
                r = protocols.run_local(step)
                if r:
                    hecho.append(r)
        except Exception as e:
            hecho.append(f"paso {i + 1} falló: {e}")
    return "Protocolo ejecutado:\n" + "\n".join(hecho)


def enviar_archivo_telegram(ruta: str, texto: str = ""):
    import requests
    if not (config.TELEGRAM_TOKEN and config.TELEGRAM_ADMIN_ID):
        return "Telegram de AXON no configurado."
    with open(ruta, "rb") as f:
        r = requests.post(f"https://api.telegram.org/bot{config.TELEGRAM_TOKEN}/sendDocument",
                          data={"chat_id": config.TELEGRAM_ADMIN_ID, "caption": texto or Path(ruta).name},
                          files={"document": f}, timeout=120)
    return "Enviado a tu Telegram." if r.ok else f"Telegram no lo aceptó: {r.text[:150]}"


# ---------- herramientas que ve AXON ----------
def _resumen():
    return ", ".join(sorted(DECLS))


GUIA = ("Reglas: música (poner, pausar, siguiente, volumen) -> music_player (YouTube de fondo, nunca Spotify). "
        "Escribir documento -> create_document; resumir archivo -> summarize_document; dictar -> dictation. "
        "Tareas, pendientes, proyectos -> boards. Qué pasa en el mundo -> world_monitor. Convertir/unir PDFs, "
        "Word, Excel -> office_pdf. Rutinas («buenas noches», estudio, trading, gaming) -> protocol action=run. "
        "Consultar a agentes/otra IA -> agente. ")


@tool("Ejecuta una acción de ALBERTO. Usa alberto_ayuda(accion) antes si no conoces sus parámetros. "
      + GUIA + "Acciones disponibles: " + _resumen())
def alberto(accion: str, parametros: dict = None):
    if accion not in DECLS and accion not in DESPACHO:
        return f"No existe «{accion}». Usa alberto_ayuda para ver la lista."
    return _ejecutar(accion, dict(parametros or {}))


@tool("Explica una acción de Alberto: para qué sirve y qué parámetros lleva.")
def alberto_ayuda(accion: str):
    d = DECLS.get(accion)
    if not d:
        return "Acciones: " + ", ".join(sorted(DECLS))
    return json.dumps(d, ensure_ascii=False, indent=1)[:5000]


@tool("Envía un archivo del PC a tu Telegram.")
def enviar_archivo(ruta: str, texto: str = ""):
    return enviar_archivo_telegram(ruta, texto)


# ---------- servicios de fondo de Alberto ----------
def _servicios():
    if not config.get_bool("AXON_ALBERTO_SERVICIOS", True):
        return
    lg = lambda t: log(f"[alberto] {t}")
    arranques = [
        ("avisos", lambda: importlib.import_module("actions.notify").set_speaker(speak, log=lg)),
        ("parte del día y alertas", lambda: importlib.import_module("actions.watchdog").start(log=lg)),
        ("pack v18", lambda: importlib.import_module("actions.suite").start_background(jarvis=JARVIS, log=lg)),
        ("seguridad", lambda: importlib.import_module("actions.security").start(log=lg)),
        ("centinela", lambda: importlib.import_module("actions.cyber_watch").start(log=lg)),
        ("red", lambda: importlib.import_module("actions.net_monitor").start(log=lg)),
        ("gmail", lambda: importlib.import_module("actions.gmail_box").start(log=lg)),
        ("tienda", lambda: importlib.import_module("actions.shopify_store").start(hour=9, log=lg)),
        ("agenda", lambda: importlib.import_module("actions.agenda").start(log=lg)),
    ]
    for nombre, fn in arranques:
        try:
            fn()
            log(f"[alberto] servicio «{nombre}» en marcha")
        except Exception as e:
            log(f"[alberto] servicio «{nombre}» no disponible: {e!r}")


if not getattr(sys.modules.get("core.config"), "_alberto_servicios", False):
    config._alberto_servicios = True   # solo una vez aunque se recarguen los plugins
    _t = threading.Timer(15, _servicios)
    _t.daemon = True
    _t.start()
