"""
trading_bot.py — Control por voz del bot de Binance (alberto-bot.com/live) desde A.L.B.E.R.T.O

Consultas (sin confirmación):
  estado       → saldo, PnL de hoy, posiciones abiertas, kill switch
  operaciones  → operaciones cerradas (hoy por defecto)
  estadisticas → winrate, PnL total, drawdown… (lo que calcule el bot)
  radar        → qué está viendo el bot en cada par
  eventos      → últimos avisos/logs del bot
  config       → configuración actual (riesgo, pares, timeframe…)
  analizar     → el agente analista (modelos gratis) revisa operaciones y estadísticas

Acciones con dinero real (SIEMPRE en dos pasos):
  parar        → prepara el KILL SWITCH (cierra todas las posiciones y deja de operar)
  reanudar     → prepara volver a operar
  confirmar    → ejecuta la acción pendiente (solo si el usuario dijo "confirmo", en <60 s)
  cancelar     → descarta la acción pendiente

Configuración (variables de entorno en tu PC, nunca en el código):
  ALBERTO_BOT_TOKEN  = el ADMIN_TOKEN del .env del servidor   (obligatorio)
  ALBERTO_BOT_URL    = https://alberto-bot.com/live/api        (por defecto)

Prueba desde terminal:
  python actions\\trading_bot.py estado
  python actions\\trading_bot.py operaciones
"""

import json
import os
import sys
import threading
import time
from datetime import datetime, timezone

import requests
try:
    from actions.owner_profile import OWNER
except Exception:
    OWNER = "Ouail"


BASE_URL = os.getenv("ALBERTO_BOT_URL", "https://alberto-bot.com/live/api").rstrip("/")
TIMEOUT = 20
CONFIRM_WINDOW_S = 60     # la confirmación caduca a los 60 s
CONFIRM_MIN_DELAY_S = 3   # evita que Gemini "confirme" en la misma respuesta

_pending = {"action": None, "ts": 0.0}


class BotError(Exception):
    pass


# ─────────────────────────── HTTP ───────────────────────────

def _token() -> str:
    tok = os.getenv("ALBERTO_BOT_TOKEN", "").strip()
    if not tok:
        raise BotError("Falta la variable ALBERTO_BOT_TOKEN en este PC (el ADMIN_TOKEN del servidor).")
    return tok


def _call(method: str, path: str, **kw):
    try:
        r = requests.request(method, f"{BASE_URL}{path}", headers={"X-Admin-Token": _token()},
                             timeout=kw.pop("timeout", TIMEOUT), **kw)
    except requests.RequestException as e:
        raise BotError(f"No puedo conectar con el bot ({BASE_URL}): {e}")
    if r.status_code == 401:
        raise BotError("El token no es válido (401). Revisa ALBERTO_BOT_TOKEN.")
    if r.status_code == 503:
        raise BotError("El servidor no tiene ADMIN_TOKEN configurado en su .env.")
    if r.status_code >= 400:
        raise BotError(f"El bot respondió {r.status_code}: {r.text[:200]}")
    return r.json()


# ─────────────────────────── Formato ───────────────────────────

def _n(x, d=2):
    try:
        return f"{float(x):,.{d}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except (TypeError, ValueError):
        return "—"


def _sym(s: str) -> str:
    return (s or "?").split(":")[0]


def _ts(v) -> datetime | None:
    if v is None:
        return None
    try:
        if isinstance(v, (int, float)) or str(v).replace(".", "", 1).isdigit():
            v = float(v)
            return datetime.fromtimestamp(v / 1000 if v > 1e12 else v, tz=timezone.utc)
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except Exception:
        return None


def _is_today(t: dict) -> bool:
    d = _ts(t.get("closed_at") or t.get("exit_time") or t.get("opened_at"))
    return bool(d) and d.astimezone(timezone.utc).date() == datetime.now(timezone.utc).date()


# ─────────────────────────── Consultas ───────────────────────────

def _tf_s(tf):
    tf = str(tf or "1h")
    return int(tf[:-1] or 1) * {"m": 60, "h": 3600, "d": 86400, "w": 604800}.get(tf[-1], 3600)


def estado() -> str:
    s = _call("GET", "/status")
    q = s.get("quote", "USDT")
    out = [f"Bot en {s.get('exchange')} · modo {s.get('mode')} · {s.get('timeframe')} · "
           f"{', '.join(_sym(x) for x in s.get('symbols', []))}"]
    if s.get("kill_switch"):
        out.append("⛔ KILL SWITCH ACTIVADO: el bot está parado y no abre operaciones.")
    last = s.get("last_tick")
    if last:
        age = time.time() - float(last) if str(last).replace(".", "", 1).isdigit() else None
        if age is not None:
            out.append(f"Último ciclo del bot hace {int(age // 60)} min" +
                       (" ⚠️ (¿se ha colgado?)" if age > _tf_s(s.get("timeframe")) + 900 else ""))
    for m, d in (s.get("markets") or {}).items():
        line = f"{m}: saldo {_n(d.get('equity'))} {q}, PnL hoy {_n(d.get('pnl_today'))} {q}"
        if d.get("halted_today"):
            line += " (parado hoy por límite de pérdida diaria)"
        out.append(line)
    pos = s.get("open_positions") or []
    if pos:
        out.append(f"{len(pos)} posición(es) abierta(s):")
        for p in pos:
            u = p.get("unrealized")
            out.append(f"  • {_sym(p.get('symbol'))} {p.get('side')} ({p.get('market')}): entrada "
                       f"{_n(p.get('entry'), 4)}, ahora {_n(p.get('price'), 4)}, stop {_n(p.get('stop'), 4)}, "
                       f"no realizado {_n(u) if u is not None else '—'} {q}")
    else:
        out.append("Sin posiciones abiertas.")
    cc = s.get("closed_count", 0)
    if cc:
        out.append(f"Histórico: {cc} operaciones cerradas, {s.get('closed_wins', 0)} ganadoras "
                   f"({100 * s.get('closed_wins', 0) / cc:.0f}%), PnL total {_n(s.get('closed_pnl'))} {q}")
    out.append(f"Riesgo por operación {_n(100 * float(s.get('risk_per_trade') or 0), 1)}%, "
               f"límite de pérdida diaria {_n(100 * float(s.get('daily_loss_limit') or 0), 1)}%")
    return "\n".join(out)


def operaciones(periodo: str = "hoy", limite: int = 20) -> str:
    trades = _call("GET", "/trades", params={"limit": 500})
    if periodo == "hoy":
        trades = [t for t in trades if _is_today(t)]
        if not trades:
            return "Hoy no se ha cerrado ninguna operación."
    trades = trades[:limite]
    if not trades:
        return "Todavía no hay operaciones cerradas."
    total = sum(float(t.get("pnl") or 0) for t in trades)
    wins = sum(1 for t in trades if float(t.get("pnl") or 0) > 0)
    out = [f"{len(trades)} operaciones ({periodo}): {wins} ganadoras, PnL {_n(total)}"]
    for t in trades:
        d = _ts(t.get("closed_at") or t.get("opened_at"))
        when = d.astimezone().strftime("%d/%m %H:%M") if d else ""
        out.append(f"  • {when} {_sym(t.get('symbol'))} {t.get('side', '')}: {_n(t.get('pnl'))}"
                   + (f" ({t.get('reason') or t.get('exit_reason')})" if t.get("reason") or t.get("exit_reason") else ""))
    return "\n".join(out)


def estadisticas() -> str:
    st = _call("GET", "/stats")
    if not isinstance(st, dict):
        return json.dumps(st, ensure_ascii=False)[:1500]
    lines = []
    for k, v in st.items():
        if isinstance(v, (int, float, str, bool)) or v is None:
            lines.append(f"{k}: {_n(v) if isinstance(v, float) else v}")
    return "Estadísticas del bot:\n" + "\n".join(lines[:30])


def radar() -> str:
    rows = _call("GET", "/radar")
    out = ["Radar:"]
    for r in rows:
        extra = {k: v for k, v in r.items() if k not in ("symbol", "label", "status", "error")
                 and isinstance(v, (int, float, str)) and not isinstance(v, bool)}
        brief = ", ".join(f"{k} {_n(v, 4) if isinstance(v, float) else v}" for k, v in list(extra.items())[:4])
        out.append(f"  • {_sym(r.get('symbol'))}: {r.get('label') or r.get('status')}" + (f" ({brief})" if brief else ""))
    return "\n".join(out)


def eventos(limite: int = 10) -> str:
    ev = _call("GET", "/events", params={"limit": limite})
    out = ["Últimos eventos:"]
    for e in ev[:limite]:
        d = _ts(e.get("ts") or e.get("time") or e.get("created_at"))
        when = d.astimezone().strftime("%d/%m %H:%M") if d else ""
        out.append(f"  • {when} [{e.get('level', '')}] {e.get('msg') or e.get('message') or e}")
    return "\n".join(out)


def config() -> str:
    c = _call("GET", "/config")
    return "Configuración del bot:\n" + "\n".join(f"  {k}: {v}" for k, v in c.items())


# ─────────────────────────── Acciones con confirmación ───────────────────────────

_DESCRIPTIONS = {
    "parar": "ACTIVAR EL KILL SWITCH: el bot cerrará TODAS las posiciones abiertas a mercado y dejará de operar",
    "reanudar": "DESACTIVAR EL KILL SWITCH: el bot volverá a operar con dinero real",
}


def preparar(accion: str) -> str:
    _pending.update(action=accion, ts=time.time())
    extra = ""
    if accion == "parar":
        try:
            n = len(_call("GET", "/status").get("open_positions") or [])
            extra = f" Ahora mismo hay {n} posición(es) abierta(s)."
        except BotError:
            pass
    return (f"PENDIENTE DE CONFIRMACIÓN: {_DESCRIPTIONS[accion]}.{extra} "
            f"Pregunta al usuario si lo confirma. Solo si el usuario responde explícitamente 'confirmo' "
            f"en los próximos {CONFIRM_WINDOW_S} segundos, llama a trading_bot con accion='confirmar'. "
            f"No lo confirmes tú por tu cuenta.")


def confirmar() -> str:
    acc, ts = _pending["action"], _pending["ts"]
    age = time.time() - ts
    if not acc:
        return "No hay ninguna acción pendiente de confirmar."
    if age > CONFIRM_WINDOW_S:
        _pending.update(action=None)
        return "La confirmación ha caducado. Vuelve a pedirlo si quieres hacerlo."
    if age < CONFIRM_MIN_DELAY_S:
        return "Espera a que el usuario diga 'confirmo' antes de confirmar."
    _pending.update(action=None)
    if acc == "parar":
        r = _call("POST", "/kill", timeout=60)
        msg = "Kill switch ACTIVADO. "
        msg += ("Todas las posiciones están cerradas." if r.get("open_left", 0) == 0
                else f"⚠️ Quedan {r.get('open_left')} posiciones abiertas. Revisa Binance YA.")
        if r.get("error"):
            msg += f" Error al cerrar: {r['error']}"
        return msg
    if acc == "reanudar":
        _call("POST", "/resume")
        return "Kill switch desactivado. El bot vuelve a operar."
    return "Acción desconocida."


def cancelar() -> str:
    had = _pending["action"]
    _pending.update(action=None)
    return "Acción cancelada." if had else "No había nada pendiente."


# ─────────────────────────── Análisis con agentes gratis ───────────────────────────

def analizar(pregunta: str = "") -> str:
    try:
        from actions import alberto_agents as aa
    except ImportError:
        import alberto_agents as aa
    datos = "\n\n".join([estado(), operaciones("todas", 40), estadisticas()])
    prompt = (f"Estos son los datos reales de mi bot de trading (Binance, dinero real):\n\n{datos}\n\n"
              f"{pregunta or 'Analiza el rendimiento: qué funciona, qué no, riesgos y 3 mejoras concretas.'}\n"
              "Sé concreto y con números. Es análisis, no consejo financiero.")
    r = aa.ask_agent(prompt, agent="analista")
    return f"[analista → {r.get('model')}]\n{r['text']}"


# ─────────────────────────── Integración con Alberto ───────────────────────────

TOOL_DECLARATION = {
    "name": "trading_bot",
    "description": (
        "Control and query " + OWNER + "'s LIVE Binance trading bot (alberto-bot.com, real money). "
        "Use for: bot status, balance, PnL, open positions, trades, stats, radar, events, config, "
        "analysis by the free analyst agent, and stopping/resuming the bot. "
        "Stopping ('parar') and resuming ('reanudar') ALWAYS need a second call with accion='confirmar' "
        "ONLY after the user explicitly says 'confirmo'. Never confirm on your own."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "accion": {
                "type": "STRING",
                "description": ("estado | operaciones | estadisticas | radar | eventos | config | analizar | "
                                "parar | reanudar | confirmar | cancelar"),
            },
            "periodo": {"type": "STRING", "description": "For operaciones: 'hoy' (default) or 'todas'."},
            "pregunta": {"type": "STRING", "description": "For analizar: what the user wants analysed."},
        },
        "required": ["accion"],
    },
}

_SLOW = ("analizar", "confirmar")


def _run(args: dict) -> str:
    a = (args.get("accion") or "estado").lower().strip()
    a = {"status": "estado", "stop": "parar", "kill": "parar", "resume": "reanudar", "trades": "operaciones",
         "stats": "estadisticas", "events": "eventos", "analyze": "analizar", "confirm": "confirmar",
         "cancel": "cancelar"}.get(a, a)
    try:
        if a == "estado":
            return estado()
        if a == "operaciones":
            return operaciones(args.get("periodo") or "hoy")
        if a == "estadisticas":
            return estadisticas()
        if a == "radar":
            return radar()
        if a == "eventos":
            return eventos()
        if a == "config":
            return config()
        if a == "analizar":
            return analizar(args.get("pregunta", ""))
        if a in ("parar", "reanudar"):
            return preparar(a)
        if a == "confirmar":
            return confirmar()
        if a == "cancelar":
            return cancelar()
        return f"Acción desconocida: {a}"
    except BotError as e:
        return f"Error con el bot: {e}"


def trading_action(parameters: dict, player=None, speak=None) -> str:
    """Llamada desde main.py. Lo lento (análisis, kill) va en segundo plano para no cortar la voz."""
    args = parameters or {}
    a = (args.get("accion") or "").lower()
    if a in _SLOW and not (a == "confirmar" and not _pending["action"]):
        if a == "confirmar":  # valida ya (caducado / demasiado pronto) antes de lanzar
            age = time.time() - _pending["ts"]
            if age > CONFIRM_WINDOW_S or age < CONFIRM_MIN_DELAY_S:
                return _run(args)

        def work():
            res = _run(args)
            if player is not None and hasattr(player, "write_log"):
                try:
                    player.write_log(res[:4000])
                except Exception:
                    pass
            print(f"[TradingBot] {res[:200]}")
            if speak:
                try:
                    short = res if len(res) < 500 else res[:450].rsplit(". ", 1)[0] + ". El detalle está en pantalla."
                    speak("[Resultado del bot de trading, léelo en voz alta; no llames a herramientas] " + short)
                except Exception:
                    pass

        threading.Thread(target=work, daemon=True).start()
        return ("Working on it in the background; the result will be spoken when ready. "
                "Tell the user in one short sentence, then stay silent.")

    res = _run(args)
    if player is not None and hasattr(player, "write_log"):
        try:
            player.write_log(res[:4000])
        except Exception:
            pass
    return res


if __name__ == "__main__":
    acc = sys.argv[1] if len(sys.argv) > 1 else "estado"
    if acc in ("parar", "reanudar", "confirmar"):
        print("Por seguridad, parar/reanudar solo desde Alberto o el panel web.")
    else:
        print(_run({"accion": acc, "periodo": sys.argv[2] if len(sys.argv) > 2 else "hoy"}))
