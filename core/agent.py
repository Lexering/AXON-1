"""Bucle principal de AXON: mensaje -> cerebro -> herramientas -> respuesta."""
import json
import re
import threading
import traceback
from core import brain, memory, self_repair, tools
from core.log import log
from core.personality import system_prompt

MAX_STEPS = 8
HISTORY = int(__import__("core.config", fromlist=["get"]).get("AXON_HISTORY", "12"))
_TOOL_RE = re.compile(r"```tool\s*(\{.*?\})\s*```", re.S)
_lock = threading.Lock()


def _parse_tool(text):
    m = _TOOL_RE.search(text)
    raw = m.group(1) if m else None
    if raw is None:
        s = text.strip()
        if s.startswith("{") and '"tool"' in s:
            raw = s
    if raw is None:
        return None
    try:
        data = json.loads(raw)
        return data.get("tool"), data.get("args") or {}
    except json.JSONDecodeError:
        return None


def run_tool(name, args):
    t = tools.REGISTRY.get(name)
    if not t:
        return f"ERROR: la herramienta '{name}' no existe."
    module = t["module"]
    path = tools.module_file(module)
    repaired = False
    for attempt in range(2):
        try:
            return str(t["fn"](**args))[:4000]
        except TypeError as e:
            if "argument" in str(e):
                return f"ERROR de argumentos en {name}: {e}"
            tb = traceback.format_exc()
        except Exception:
            tb = traceback.format_exc()
        log(f"[agent] {name} falló:\n{tb}")
        if attempt == 0 and path and self_repair.repair_file(path, tb, f"Herramienta: {name}, args: {args}"):
            repaired = True
            try:
                tools.reload_module(module)
                t = tools.REGISTRY.get(name)
                if t:
                    continue
            except Exception:
                pass
        if repaired:  # el arreglo no sirvió: vuelta a la versión buena
            self_repair.restore_last(path)
            try:
                tools.reload_module(module)
            except Exception:
                pass
        return f"ERROR ejecutando {name}:\n{tb[-1500:]}"
    return f"ERROR ejecutando {name}"


def chat(user_text: str, channel: str = "cli", on_step=None) -> str:
    """Procesa un mensaje del dueño y devuelve la respuesta final."""
    text = user_text.strip()
    if text.lower() in ("/reset", "olvida esta conversación", "reset"):
        memory.clear(channel)
        return "Borrón y cuenta nueva. Como si nunca hubieras dicho nada (ojalá)."
    with _lock:
        memory.add(channel, "user", text)
        msgs = [{"role": m["role"], "content": m["content"][:3000]} for m in memory.recent(channel, HISTORY)]
        system = system_prompt(tools.describe())
        if channel == "voice":
            system += "\nEstás hablando por voz: máximo 2 frases, sin markdown."
        for _ in range(MAX_STEPS):
            try:
                reply = brain.think(system, msgs)
            except brain.BrainError as e:
                return f"Me he quedado sin cerebro: {e}"
            call = _parse_tool(reply)
            if not call:
                memory.add(channel, "assistant", reply)
                return reply
            name, args = call
            if on_step:
                on_step(f"⚙️ {name} {json.dumps(args, ensure_ascii=False)[:120]}")
            result = run_tool(name, args)
            msgs = msgs + [{"role": "assistant", "content": reply},
                           {"role": "user", "content": f"[RESULTADO de {name}]\n{result}"}]
        final = "He dado demasiadas vueltas con las herramientas. Concreta un poco más."
        memory.add(channel, "assistant", final)
        return final
