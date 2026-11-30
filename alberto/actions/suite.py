"""
suite.py — Pack de herramientas v18 de A.L.B.E.R.T.O (todo gratis).

Cada herramienta vive en su propio módulo y se carga solo la primera vez que se usa, para que Alberto
arranque igual de rápido. Si a un PC le falta algún paquete, esa herramienta lo dice al usarla y el resto
sigue funcionando: nunca quita nada de lo que ya tenía Alberto.

  code_studio     crear proyectos de código, ejecutarlos y arreglar errores solo
  project_scout   mirar la pantalla (ChatGPT u otros), hacer un PDF del proyecto, ejecutarlo y analizarlo
  doc_analyst     resumen + análisis de documentos (PDF, Word, Excel, PowerPoint, TXT)
  trading_lab     15 bots de trading locales (cripto y bolsa), ranking y modo real opcional
  market          mercado y finanzas: cotizaciones, análisis técnico, calculadoras, presupuesto, cartera
  mail_hub        todos tus correos (Gmail, iCloud, Outlook…): leer, buscar, resumir, enviar
  icloud          iCloud: Drive, Fotos, Buscar mi iPhone, contactos, calendario
  alerts          avisos urgentes: notificación que suena como una alarma, Telegram y llamada; vigila errores
  automation      rutinas programadas, ordenar carpetas, renombrar en lote, copias de seguridad
  media_edit      editar imágenes, vídeo y audio (Pillow + ffmpeg)
  hacking_lab     hacking ético: solo tu red y los dominios que autorices
"""
from __future__ import annotations

import importlib

# nombre de herramienta -> (módulo, función que recibe (args, jarvis))
_TOOLS = {
    "code_studio":   ("actions.code_studio", "tool"),
    "project_scout": ("actions.project_scout", "tool"),
    "doc_analyst":   ("actions.doc_analyst", "tool"),
    "trading_lab":   ("actions.trading_lab", "tool"),
    "market":        ("actions.market_finance", "tool"),
    "mail_hub":      ("actions.mail_hub", "tool"),
    "icloud":        ("actions.icloud_hub", "tool"),
    "alerts":        ("actions.alerts", "tool"),
    "automation":    ("actions.automation_kit", "tool"),
    "media_edit":    ("actions.media_editor", "tool"),
    "hacking_lab":   ("actions.ethical_hacking", "tool"),
    "alberto_settings": ("actions.alberto_settings", "tool"),
    "gestion":       ("actions.gestion", "tool"),
    "ai_media":      ("actions.media_ai", "tool"),
    "toolbox":       ("actions.toolbox", "tool"),
    "second_brain":  ("actions.second_brain", "tool"),
    "web_agent":     ("actions.web_agent", "tool"),
}

# Acciones que solo puede pedir el dueño con su voz (se suman a las de main.py)
SENSITIVE_ACTIONS = {
    "trading_lab": {"go_live", "live_off", "set_keys", "reset", "withdraw"},
    "mail_hub": {"send", "reply", "delete", "add_account"},
    "icloud": {"login", "upload", "delete", "play_sound", "lost_mode"},
    "hacking_lab": {"authorize", "scan_ports", "scan_network"},
    "code_studio": {"run", "fix"},
    "project_scout": {"run"},
    "web_agent": {"run"},
}

DECLARATIONS: list[dict] = []
HANDLERS: dict = {}
_mods: dict = {}


def _load(name: str):
    if name not in _mods:
        mod, fn = _TOOLS[name]
        _mods[name] = getattr(importlib.import_module(mod), fn)
    return _mods[name]


def _declarations() -> list[dict]:
    """Las descripciones se leen sin importar los módulos pesados (están en suite_decls)."""
    from actions.suite_decls import DECLS
    return [d for d in DECLS if d["name"] in _TOOLS]


# Tareas largas: Alberto contesta al momento y sigue hablando contigo; cuando acaba te avisa.
SLOW = {
    "code_studio": {"create", "fix", "improve", "review", "run"},
    "project_scout": {"run"},
    "trading_lab": {"backtest", "report", "informe"},
    "doc_analyst": {"analyze", "compare"},
    "market": {"report", "overview"},
    "media_edit": {"compress", "merge", "merge_audio", "subtitles", "speed", "resize_video", "rotate_video", "gif"},
    "hacking_lab": {"scan_ports", "subdomains", "network"},
    "automation": {"backup", "clean"},
    "ai_media": {"image", "video", "voice"},
    "toolbox": {"transcribe", "translate_doc", "youtube", "web_summary", "ocr"},
    "gestion": {"export"},
    "second_brain": {"index"},
    "web_agent": {"run"},
}


def _report_back(name: str, args: dict, jarvis, label: str):
    r = run(name, args, jarvis, background=False)
    try:
        from actions import notify
        present = notify.user_present()
    except Exception:
        present = True
    if jarvis is not None and hasattr(jarvis, "speak") and present:
        jarvis.speak(f"[SISTEMA — no lo leas literal] Ha terminado la tarea «{label}». Resultado: {r[:1500]} "
                     "Díselo al usuario en 1-3 frases, con tu estilo. No llames a herramientas.")
    else:
        try:
            from actions import notify
            notify.telegram(f"✅ {label}: {r[:3500]}")
        except Exception:
            pass


def run(name: str, args: dict, jarvis=None, background: bool = True) -> str:
    act = str((args or {}).get("action") or "").lower()
    if background and jarvis is not None and act in SLOW.get(name, ()):
        import threading
        label = f"{name} {act}"
        threading.Thread(target=_report_back, args=(name, dict(args or {}), jarvis, label), daemon=True).start()
        return (f"[Tarea en segundo plano: {label}] Dile al usuario en una frase que te pones con ello y que le "
                "avisas cuando termine; mientras, puede seguir hablando contigo.")
    try:
        fn = _load(name)
    except ModuleNotFoundError as e:
        return (f"A esta herramienta le falta un paquete ({e.name}). Se instala solo en la próxima "
                "actualización; si corre prisa, ejecuta tools\\post_update.py.")
    except Exception as e:
        return f"No he podido cargar {name}: {e}"
    try:
        r = fn(args or {}, jarvis)
        return r if isinstance(r, str) else str(r)
    except ModuleNotFoundError as e:
        return (f"A esta herramienta le falta un paquete ({e.name}). Se instala solo después de la actualización; "
                "si corre prisa, ejecuta tools\\post_update.py.")
    except Exception as e:
        return f"{name} ha fallado: {e}"


def start_background(jarvis=None, log=print):
    """Servicios en segundo plano de las herramientas nuevas (bots, rutinas, vigilancia de errores)."""
    for mod in ("actions.trading_lab", "actions.automation_kit", "actions.alerts", "actions.gestion",
                "actions.second_brain"):
        try:
            m = importlib.import_module(mod)
            if hasattr(m, "start"):
                m.start(jarvis=jarvis, log=log)
        except Exception as e:
            log(f"{mod.split('.')[-1]} en segundo plano no disponible: {e}")


try:
    DECLARATIONS.extend(_declarations())
    for _n in _TOOLS:
        HANDLERS[_n] = (lambda n: (lambda args, j=None: run(n, args, j)))(_n)
except Exception as _e:
    print(f"[ALBERTO] Pack de herramientas v18 no disponible: {_e}")
