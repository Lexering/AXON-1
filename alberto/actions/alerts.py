"""
alerts.py — Alberto te avisa (y te llama) cuando hay errores o cosas importantes en tus proyectos.

Canales, del más suave al más fuerte (todos gratis menos Twilio):
  1. Voz en el PC y Telegram (lo de siempre).
  2. ntfy: notificación URGENTE en el móvil que suena como una alarma aunque esté en silencio
     (app gratis «ntfy» para Android/iPhone, sin cuenta: te suscribes a tu canal y listo).
  3. Llamada: la de phone_call.py (CallMeBot por Telegram gratis, o Twilio por céntimos).
Lo importante va por todos los canales; si no estás delante del PC, además te llama.

Vigilancia (cada minuto, en segundo plano):
  · archivos de log  -> avisa si aparece ERROR, Traceback, Exception, CRITICAL o FATAL
  · webs/APIs        -> avisa si dejan de responder o dan error (500, 502…)
  · programas        -> avisa si un proceso deja de estar en marcha (p. ej. tu bot o tu servidor)
  · bots de trading  -> avisa si un bot da error
  «Alberto, vigila el log C:\\proyectos\\bot\\bot.log», «vigila alberto-bot.com», «avísame si se cierra node.exe»
"""
from __future__ import annotations

import re
import secrets
import threading
import time
from pathlib import Path

import requests

from actions import suite_util as U

CFG = "alerts.json"
ERR = re.compile(r"\b(ERROR|Traceback|Exception|CRITICAL|FATAL|Unhandled)\b")
_started = False
_state = {"offsets": {}, "down": set(), "missing": set(), "bot_err": set()}


def cfg() -> dict:
    c = U.load(CFG)
    changed = False
    if not c.get("ntfy_topic"):
        c["ntfy_topic"] = U.api_key("ntfy_topic") or f"alberto-{secrets.token_hex(6)}"
        changed = True
    for k in ("logs", "urls", "processes"):
        if k not in c:
            c[k] = []
            changed = True
    c.setdefault("call_when_away", True)
    if changed:
        U.save(CFG, c)
    return c


def ntfy(text: str, title: str = "Alberto", urgent: bool = True) -> bool:
    c = cfg()
    try:
        r = requests.post(f"{c.get('ntfy_server', 'https://ntfy.sh')}/{c['ntfy_topic']}", data=text.encode("utf-8"),
                          headers={"Title": title.encode("utf-8").decode("latin-1", "ignore"),
                                   "Priority": "urgent" if urgent else "default",
                                   "Tags": "rotating_light" if urgent else "bell"}, timeout=10)
        return r.ok
    except Exception:
        return False


def call(text: str) -> bool:
    try:
        from actions import phone_call
        if phone_call.configured():
            ok, _ = phone_call.call([text])
            return ok
    except Exception:
        pass
    return False


def urgent(text: str, title: str = "⚠️ Alberto", force_call: bool = False) -> str:
    """Aviso importante por todos los canales."""
    sent = []
    try:
        from actions import notify
        notify.say(text)
        if notify.telegram(f"🚨 {text}"):
            sent.append("Telegram")
        present = notify.user_present()
    except Exception:
        present = True
    if ntfy(text, title):
        sent.append("alarma en el móvil (ntfy)")
    if force_call or (cfg().get("call_when_away", True) and not present):
        if call(text):
            sent.append("llamada")
    return ", ".join(sent) or "voz"


# ───────────── vigilancia ─────────────
def _check_logs(c: dict):
    for path in c.get("logs", []):
        p = Path(path)
        if not p.exists():
            continue
        size = p.stat().st_size
        off = _state["offsets"].get(path)
        if off is None or off > size:              # primera vez o archivo rotado: empezar desde el final
            _state["offsets"][path] = size
            continue
        if size == off:
            continue
        with open(p, "r", encoding="utf-8", errors="ignore") as f:
            f.seek(off)
            new = f.read(200_000)
        _state["offsets"][path] = size
        hits = [l.strip() for l in new.splitlines() if ERR.search(l)]
        if hits:
            urgent(f"Error en {p.name}: {hits[-1][:220]}" + (f" (+{len(hits) - 1} más)" if len(hits) > 1 else ""),
                   title=f"Error en {p.parent.name}")


def _check_urls(c: dict):
    for url in c.get("urls", []):
        u = url if url.startswith("http") else "https://" + url
        try:
            r = requests.get(u, timeout=15)
            ok = r.status_code < 500
            why = f"responde {r.status_code}"
        except Exception as e:
            ok, why = False, f"no responde ({type(e).__name__})"
        if not ok and u not in _state["down"]:
            _state["down"].add(u)
            urgent(f"{u} {why}.", title="Web caída")
        elif ok and u in _state["down"]:
            _state["down"].discard(u)
            U.notify(f"{u} vuelve a funcionar.")


def _check_processes(c: dict):
    if not c.get("processes"):
        return
    import psutil
    running = {(p.info.get("name") or "").lower() for p in psutil.process_iter(["name"])}
    for name in c["processes"]:
        n = name.lower()
        if n not in running and n not in _state["missing"]:
            _state["missing"].add(n)
            urgent(f"El programa {name} ya no está en marcha.", title="Proceso parado")
        elif n in running:
            _state["missing"].discard(n)


def _check_bots():
    try:
        st = U.load("trading_lab.json")
        for b in (st.get("bots") or {}).values():
            k = str(b.get("id"))
            if b.get("error") and b.get("mode") == "live" and k not in _state["bot_err"]:
                _state["bot_err"].add(k)
                urgent(f"El bot real {b.get('name')} tiene un error: {b['error'][:150]}", title="Bot de trading")
            elif not b.get("error"):
                _state["bot_err"].discard(k)
    except Exception:
        pass


def start(jarvis=None, log=print):
    global _started
    if _started:
        return
    _started = True

    def loop():
        time.sleep(60)
        while True:
            c = cfg()
            for fn in (_check_logs, _check_urls, _check_processes):
                try:
                    fn(c)
                except Exception as e:
                    print(f"[ALBERTO] Vigilancia ({fn.__name__}): {e}")
            _check_bots()
            time.sleep(60)

    threading.Thread(target=loop, daemon=True, name="alerts-watch").start()


def tool(args: dict, jarvis=None) -> str:
    a = (args.get("action") or "setup").lower()
    c = cfg()
    if a == "setup":
        return (f"Para que te suene el móvil como una alarma: instala la app gratis «ntfy», pulsa + y suscríbete al "
                f"canal «{c['ntfy_topic']}» (servidor ntfy.sh). En Android activa «sobrescribir No molestar» en ese "
                "canal. Para llamadas: python actions\\phone_call.py (CallMeBot gratis o Twilio). "
                "Luego dime «prueba el aviso urgente».")
    if a == "test":
        return "Aviso de prueba enviado por: " + urgent("Esto es una prueba de aviso urgente de Alberto.", force_call=bool(args.get("call")))
    if a in ("call_me", "urgent"):
        return "Avisado por: " + urgent(args.get("text") or "Aviso importante", force_call=a == "call_me")
    if a in ("watch_log", "watch_url", "watch_process"):
        key = {"watch_log": "logs", "watch_url": "urls", "watch_process": "processes"}[a]
        target = (args.get("target") or "").strip()
        if not target:
            return "Dime qué vigilo (ruta del log, web o nombre del programa)."
        if a == "watch_log" and not Path(target).exists():
            return f"No encuentro el archivo {target}."
        if target not in c[key]:
            c[key].append(target)
            U.save(CFG, c)
        return f"Vigilando {target}. Si hay problemas te aviso al momento."
    if a == "unwatch":
        t = (args.get("target") or "").strip()
        for k in ("logs", "urls", "processes"):
            c[k] = [x for x in c[k] if x != t]
        U.save(CFG, c)
        return f"Dejo de vigilar {t}."
    if a == "list":
        return (f"Vigilo — logs: {', '.join(c['logs']) or 'ninguno'}; webs: {', '.join(c['urls']) or 'ninguna'}; "
                f"programas: {', '.join(c['processes']) or 'ninguno'}. Canal ntfy: {c['ntfy_topic']}.")
    if a in ("calls_on", "calls_off"):
        c["call_when_away"] = a == "calls_on"
        U.save(CFG, c)
        return "Llamadas cuando no estás: " + ("activadas." if c["call_when_away"] else "desactivadas.")
    return "Acciones: setup, test, urgent, call_me, watch_log, watch_url, watch_process, unwatch, list, calls_on, calls_off."
