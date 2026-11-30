"""
web_agent.py — Agente de navegador de A.L.B.E.R.T.O: hace tareas en webs por ti, paso a paso, y tú lo ves.

  «Alberto, busca vuelos de Aberdeen a Madrid para el 20 de diciembre y dime el más barato»
  «compara el precio de este producto en Amazon, eBay y AliExpress»
  «rellena el formulario de contacto de esta web con mis datos»
  «entra en mi banco y dime el saldo»  (solo lectura: nunca hace transferencias)

Cómo funciona: abre un navegador propio (Edge o Chromium) con SU perfil (si entras una vez en una web, recuerda la
sesión), mira la página, decide el siguiente paso con la IA, lo hace, y así hasta acabar (máx. 30 pasos).
SEGURIDAD:
  · Antes de PAGAR, COMPRAR, ENVIAR, PUBLICAR, BORRAR, CONFIRMAR un pedido o cualquier cosa irreversible, se para
    y te pregunta. Solo sigue si le dices «confirma»; con «cancela» lo deja.
  · Nunca escribe contraseñas, números de tarjeta ni códigos: si una web los pide, te deja el navegador delante para
    que los pongas tú y luego le dices «sigue».
  · No hace transferencias ni movimientos de dinero en bancos, aunque se lo pidas.
"""
from __future__ import annotations

import re
import threading
import time
from pathlib import Path

from actions import suite_util as U

PROFILE = U.CONFIG / "web_agent_profile"
MAX_STEPS = 30
RISKY = re.compile(r"(?i)\b(pagar|pago|pay|buy|comprar|compra ya|checkout|finalizar (compra|pedido)|realizar pedido|"
                   r"place order|confirm(ar)? (pedido|compra|pago|order)|submit order|enviar|send|publicar|post|tweet|"
                   r"borrar|eliminar|delete|remove account|transfer|transferir|bizum|suscrib|subscribe|firmar|sign)\b")
SENSITIVE_FIELD = re.compile(r"(?i)(password|contrase|passwd|card|tarjeta|cvv|cvc|iban|pin|otp|código de verificación|security code|2fa)")
BANK_MOVE = re.compile(r"(?i)(transfer|transferenc|bizum|enviar dinero|send money|pay someone|nuevo beneficiario)")

_job: dict = {}
_lock = threading.Lock()

JS_ELEMENTS = r"""
() => {
  const out = []; let i = 0;
  const vis = e => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    return r.width > 2 && r.height > 2 && s.visibility !== 'hidden' && s.display !== 'none' && r.bottom > 0 && r.top < innerHeight * 2.5; };
  document.querySelectorAll('[data-alb]').forEach(e => e.removeAttribute('data-alb'));
  const els = document.querySelectorAll('a[href], button, input, select, textarea, [role=button], [role=link], [role=tab], [role=menuitem], [role=checkbox], [contenteditable=true], summary, label[for]');
  for (const e of els) {
    if (!vis(e) || i >= 140) continue;
    e.setAttribute('data-alb', i);
    const t = (e.innerText || e.value || e.getAttribute('aria-label') || e.getAttribute('placeholder') || e.getAttribute('title') || e.getAttribute('name') || e.getAttribute('alt') || '').trim().replace(/\s+/g, ' ').slice(0, 80);
    out.push({i: i++, tag: e.tagName.toLowerCase(), type: e.getAttribute('type') || '', text: t,
              href: e.tagName === 'A' ? (e.getAttribute('href') || '').slice(0, 80) : '',
              name: e.getAttribute('name') || e.id || '', value: (e.tagName==='SELECT' ? [...e.options].map(o=>o.text).slice(0,12).join(' | ') : '')});
  }
  return out;
}
"""

PROMPT = """Eres un agente que maneja un navegador para cumplir el OBJETIVO del usuario. Decide SOLO el siguiente paso.
OBJETIVO: {goal}
PÁGINA ACTUAL: {title} — {url}
TEXTO VISIBLE (resumen): {text}
ELEMENTOS (índice: etiqueta tipo «texto» href/name):
{elements}
PASOS HECHOS:
{history}
Reglas: no inventes datos; si la página pide contraseña, tarjeta o código, usa "need_user". Si hay un banner de cookies,
acéptalo o ciérralo. Para buscar en Google usa goto con https://www.google.com/search?q=... . Cuando tengas la respuesta,
usa "done" con el resultado completo y concreto (precios, enlaces, datos). Si algo es irreversible (pagar, enviar, publicar,
borrar, confirmar pedido), pon "risky": true.
Devuelve SOLO JSON: {{"thought": "breve", "action": "goto|click|type|select|press|scroll|back|wait|extract|need_user|done",
"index": null, "text": "", "url": "", "risky": false, "answer": ""}}"""


def _browser(p, headless: bool):
    PROFILE.mkdir(parents=True, exist_ok=True)
    opts = dict(user_data_dir=str(PROFILE), headless=headless, viewport={"width": 1280, "height": 860},
                locale="es-ES", args=["--disable-blink-features=AutomationControlled"])
    for channel in ("msedge", "chrome", None):
        try:
            return p.chromium.launch_persistent_context(channel=channel, **opts) if channel else \
                p.chromium.launch_persistent_context(**opts)
        except Exception as e:
            last = e
    raise RuntimeError(f"No puedo abrir el navegador: {last}")


def _snapshot(page) -> tuple[list, str]:
    try:
        els = page.evaluate(JS_ELEMENTS)
    except Exception:
        els = []
    try:
        text = page.evaluate("() => document.body ? document.body.innerText.slice(0, 6000) : ''")
    except Exception:
        text = ""
    return els, re.sub(r"\s+", " ", text)[:3500]


def _fmt(els: list) -> str:
    rows = []
    for e in els:
        extra = f" href={e['href']}" if e["href"] else ""
        extra += f" name={e['name']}" if e["name"] and not e["text"] else ""
        extra += f" opciones=[{e['value']}]" if e["value"] else ""
        rows.append(f"{e['i']}: {e['tag']}{('/' + e['type']) if e['type'] else ''} «{e['text']}»{extra}")
    return "\n".join(rows) or "(ninguno)"


def _wait_user(job: dict, question: str, kind: str) -> str:
    """Se para y espera a que el usuario diga confirma / cancela / sigue (máx. 10 min)."""
    job.update(waiting=kind, question=question)
    job["event"].clear()
    U.notify(f"Agente web: {question}", important=False)
    if job.get("jarvis") is not None and hasattr(job["jarvis"], "speak"):
        job["jarvis"].speak(f"[SISTEMA — no lo leas literal] El agente de navegador necesita al usuario: {question} "
                            "Pregúntaselo en una frase (debe decir confirma, cancela o sigue).")
    ok = job["event"].wait(600)
    reply = job.get("reply", "") if ok else "cancel"
    job.update(waiting="", question="")
    return reply


def run(goal: str, start_url: str = "", jarvis=None, headless: bool = False) -> str:
    from playwright.sync_api import sync_playwright
    job = {"goal": goal, "event": threading.Event(), "jarvis": jarvis, "waiting": "", "steps": [], "running": True}
    with _lock:
        _job.clear()
        _job.update(job)
    job = _job
    shots = U.out_dir("Agente web")
    history: list[str] = []
    try:
        with sync_playwright() as p:
            ctx = _browser(p, headless)
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(start_url or "https://www.google.com", timeout=45000, wait_until="domcontentloaded")
            for step in range(1, MAX_STEPS + 1):
                if job.get("cancel"):
                    return "Agente web cancelado."
                time.sleep(1.2)
                els, text = _snapshot(page)
                d = U.ai_json(PROMPT.format(goal=goal, title=page.title()[:120], url=page.url[:200], text=text,
                                            elements=_fmt(els), history="\n".join(history[-12:]) or "(ninguno)"))
                act = (d.get("action") or "").lower()
                el = next((e for e in els if e["i"] == d.get("index")), None) if d.get("index") is not None else None
                label = (el or {}).get("text", "") + " " + (d.get("text") or "")
                history.append(f"{step}. {act} {d.get('index') if d.get('index') is not None else ''} {d.get('url') or ''} "
                               f"{(d.get('text') or '')[:60]} — {d.get('thought', '')[:100]}")
                job["steps"] = history
                if act == "done":
                    path = shots / f"final_{U.stamp()}.png"
                    page.screenshot(path=str(path))
                    return (d.get("answer") or "Hecho.") + f" (captura: {path.name})"
                if act == "need_user":
                    r = _wait_user(job, f"Necesito que hagas tú esto en el navegador: {d.get('thought') or d.get('text')}. "
                                        "Cuando acabes, di «sigue».", "user")
                    if r != "continue":
                        return "Lo dejo aquí, como me has pedido."
                    history.append(f"{step}b. el usuario lo hizo")
                    continue
                if BANK_MOVE.search(goal + " " + label) and act in ("click", "type", "press"):
                    return "No hago transferencias ni movimientos de dinero. Puedo consultarte saldos o movimientos."
                risky = d.get("risky") or (act in ("click", "press") and RISKY.search(label or ""))
                if risky:
                    r = _wait_user(job, f"Voy a hacer algo irreversible: {act} en «{label.strip()[:80]}» "
                                        f"({page.url[:80]}). ¿Confirmas?", "confirm")
                    if r != "confirm":
                        return "Cancelado antes de hacer nada irreversible."
                try:
                    loc = page.locator(f"[data-alb='{d.get('index')}']").first if el else None
                    if act == "goto":
                        page.goto(d.get("url") or "about:blank", timeout=45000, wait_until="domcontentloaded")
                    elif act == "click" and loc:
                        loc.click(timeout=10000)
                    elif act == "type" and loc:
                        if SENSITIVE_FIELD.search(f"{el.get('type')} {el.get('name')} {el.get('text')}") or el.get("type") == "password":
                            history.append(f"{step}b. NO escribo en un campo sensible")
                            r = _wait_user(job, "Esta web pide una contraseña, tarjeta o código. Escríbelo tú en el navegador y "
                                                "di «sigue».", "user")
                            if r != "continue":
                                return "Lo dejo aquí."
                            continue
                        loc.fill(d.get("text") or "", timeout=10000)
                    elif act == "select" and loc:
                        loc.select_option(label=d.get("text"), timeout=10000)
                    elif act == "press":
                        page.keyboard.press(d.get("text") or "Enter")
                    elif act == "scroll":
                        page.mouse.wheel(0, 900)
                    elif act == "back":
                        page.go_back(timeout=20000)
                    elif act == "wait":
                        time.sleep(3)
                    elif act == "extract":
                        history.append(f"{step}b. datos: {text[:900]}")
                    else:
                        history.append(f"{step}b. acción no válida")
                except Exception as e:
                    history.append(f"{step}b. falló: {str(e)[:120]}")
                try:
                    page.wait_for_load_state("domcontentloaded", timeout=15000)
                except Exception:
                    pass
            path = shots / f"final_{U.stamp()}.png"
            page.screenshot(path=str(path))
            summary = U.ai(f"Objetivo: {goal}\nPasos: {history[-15:]}\nTexto de la página final: {_snapshot(page)[1][:2500]}\n"
                           "Resume en español lo conseguido y lo que falta, en 2-4 frases.")
            return f"He llegado al límite de pasos. {summary} (captura: {path.name})"
    finally:
        job["running"] = False


def tool(args: dict, jarvis=None) -> str:
    a = (args.get("action") or "run").lower()
    if a == "run":
        goal = args.get("goal") or args.get("task") or ""
        if not goal:
            return "Dime qué quieres que haga en internet."
        if _job.get("running"):
            return "Ya estoy con otra tarea en el navegador. Dime «cancela» si quieres que la deje."
        return run(goal, args.get("url", ""), jarvis, headless=bool(args.get("hidden")))
    if a in ("confirm", "continue", "cancel"):
        if not _job.get("running"):
            return "No hay ninguna tarea del navegador en marcha."
        if a == "cancel":
            _job["cancel"] = True
        _job["reply"] = a
        _job["event"].set()
        return {"confirm": "Confirmado, sigo.", "continue": "Sigo.", "cancel": "Cancelado."}[a]
    if a == "status":
        if not _job.get("running"):
            return "No hay ninguna tarea del navegador en marcha."
        w = f" Esperando: {_job['question']}" if _job.get("waiting") else ""
        return f"Trabajando en «{_job['goal']}». Último paso: {(_job.get('steps') or ['empezando'])[-1]}.{w}"
    return "Acciones: run, confirm, continue, cancel, status."
