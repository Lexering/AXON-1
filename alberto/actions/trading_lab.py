"""
trading_lab.py — Laboratorio de trading de A.L.B.E.R.T.O: 15 bots automáticos (cripto y bolsa).

Cómo funciona
  · Los 15 bots corren EN TU PC (las estrategias se calculan en local, sin APIs de pago).
  · Los precios son gratis: cripto de Binance (datos públicos, sin clave) y bolsa de Yahoo Finance.
  · Por defecto operan en SIMULACIÓN con precios reales: les das un dinero ficticio y en unos días ves
    en el ranking cuál gana de verdad, sin arriesgar nada.  «Alberto, pon 1000 euros a cada bot».
  · Prueba rápida: «Alberto, haz un backtest de los bots» los prueba con los últimos meses de precios.
  · Dinero REAL (opcional, bot a bot): para comprar y vender de verdad hace falta la clave de TU exchange
    (Binance para cripto, Alpaca para acciones de EE. UU.). Son gratis, pero sin ellas nadie puede mover tu
    dinero: es lo único que no puede ser "sin API". Cada bot real tiene su tope de dinero, stop de pérdidas
    diario y botón de parar todo.  Nada de esto es asesoramiento financiero: puedes perder dinero.

Estado y operaciones en config/trading_lab.json.  Telegram: /bots, /bots backtest, /bots informe.
"""
from __future__ import annotations

import hashlib
import hmac
import threading
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

import requests

from actions import suite_util as U

STATE_FILE = "trading_lab.json"
TICK_MIN = 5                       # cada cuántos minutos revisan los bots el mercado
FEE = {"crypto": 0.001, "stock": 0.0005}
DEFAULT_CAPITAL = 1000.0

# id, nombre, mercado, símbolo, intervalo, estrategia
BOTS = [
    (1, "Halcón BTC", "crypto", "BTCUSDT", "1h", "sma_cross"),
    (2, "Lince ETH", "crypto", "ETHUSDT", "1h", "ema_cross"),
    (3, "Muelle SOL", "crypto", "SOLUSDT", "1h", "rsi_bounce"),
    (4, "Péndulo BNB", "crypto", "BNBUSDT", "1h", "bollinger_revert"),
    (5, "Tortuga BTC", "crypto", "BTCUSDT", "4h", "donchian"),
    (6, "Brújula ETH", "crypto", "ETHUSDT", "4h", "macd"),
    (7, "Cohete XRP", "crypto", "XRPUSDT", "1h", "momentum"),
    (8, "Rebajas ADA", "crypto", "ADAUSDT", "1h", "dip_buyer"),
    (9, "Ola DOGE", "crypto", "DOGEUSDT", "1h", "supertrend"),
    (10, "Manzana AAPL", "stock", "AAPL", "1h", "sma_cross"),
    (11, "Chip NVDA", "stock", "NVDA", "1h", "rsi_bounce"),
    (12, "Índice S&P 500", "stock", "SPY", "1d", "trend_rsi"),
    (13, "Rayo TSLA", "stock", "TSLA", "1h", "donchian"),
    (14, "Nasdaq QQQ", "stock", "QQQ", "1h", "macd"),
    (15, "Ventanas MSFT", "stock", "MSFT", "1h", "stochastic"),
]

_lock = threading.RLock()
_log = print
_started = False


# ═══════════════════════ datos de mercado (gratis) ═══════════════════════
def crypto_candles(symbol: str, interval: str = "1h", limit: int = 500):
    import pandas as pd
    for host in ("https://api.binance.com", "https://data-api.binance.vision"):
        try:
            r = requests.get(f"{host}/api/v3/klines", params={"symbol": symbol, "interval": interval,
                                                               "limit": min(limit, 1000)}, timeout=15)
            r.raise_for_status()
            rows = r.json()
            break
        except Exception as e:
            last = e
    else:
        raise RuntimeError(f"Binance no responde: {last}")
    df = pd.DataFrame(rows, columns=["t", "open", "high", "low", "close", "volume", "ct", "q", "n", "tb", "tq", "i"])
    df = df[["t", "open", "high", "low", "close", "volume", "ct"]].astype(float)
    df.index = pd.to_datetime(df["t"], unit="ms", utc=True)
    now_ms = time.time() * 1000
    if len(df) and df["ct"].iloc[-1] > now_ms:     # la última vela aún no ha cerrado
        df = df.iloc[:-1]
    return df[["open", "high", "low", "close", "volume"]]


def stock_candles(symbol: str, interval: str = "1h", limit: int = 500):
    import yfinance as yf
    period = {"1h": "180d", "1d": "3y", "4h": "180d", "15m": "30d"}.get(interval, "180d")
    df = yf.download(symbol, period=period, interval="1h" if interval == "4h" else interval,
                     progress=False, auto_adjust=True, threads=False)
    if df is None or df.empty:
        raise RuntimeError(f"Yahoo Finance no da datos de {symbol}")
    if hasattr(df.columns, "nlevels") and df.columns.nlevels > 1:
        df.columns = df.columns.get_level_values(0)
    df = df.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].dropna()
    if interval == "4h":
        df = df.resample("4h").agg({"open": "first", "high": "max", "low": "min", "close": "last",
                                    "volume": "sum"}).dropna()
    if len(df) > 2 and interval != "1d":
        df = df.iloc[:-1]                           # la última vela puede estar a medias
    return df.tail(limit)


def candles(market: str, symbol: str, interval: str, limit: int = 500):
    return crypto_candles(symbol, interval, limit) if market == "crypto" else stock_candles(symbol, interval, limit)


def last_price(market: str, symbol: str) -> float:
    if market == "crypto":
        r = requests.get("https://api.binance.com/api/v3/ticker/price", params={"symbol": symbol}, timeout=10)
        return float(r.json()["price"])
    import yfinance as yf
    return float(yf.Ticker(symbol).fast_info["last_price"])


# ═══════════════════════ estado ═══════════════════════
def _default_bot(b) -> dict:
    bid, name, market, sym, iv, strat = b
    return {"id": bid, "name": name, "market": market, "symbol": sym, "interval": iv, "strategy": strat,
            "enabled": True, "mode": "paper", "capital": DEFAULT_CAPITAL, "cash": DEFAULT_CAPITAL, "qty": 0.0,
            "entry": None, "trades": [], "equity": [], "live_cap": 0.0, "last_signal": None, "error": ""}


def state() -> dict:
    with _lock:
        st = U.load(STATE_FILE)
        if not st.get("bots"):
            st = {"bots": {}, "currency": "USD", "kill": False, "daily_loss_limit_pct": 5.0,
                  "created": datetime.now().isoformat(timespec="minutes")}
        for b in BOTS:
            st["bots"].setdefault(str(b[0]), _default_bot(b))
        return st


def _save(st: dict):
    with _lock:
        for b in st["bots"].values():          # que el archivo no crezca sin fin
            b["trades"] = b["trades"][-300:]
            b["equity"] = b["equity"][-2000:]
        U.save(STATE_FILE, st)


def _bot(st: dict, ref) -> dict | None:
    ref = str(ref or "").strip().lower()
    if ref in st["bots"]:
        return st["bots"][ref]
    for b in st["bots"].values():
        if ref and (ref in b["name"].lower() or ref == b["symbol"].lower()):
            return b
    return None


def equity_of(b: dict, price: float | None) -> float:
    return b["cash"] + (b["qty"] * price if price and b["qty"] else 0.0)


# ═══════════════════════ dinero real (opcional) ═══════════════════════
def _binance_keys():
    return U.api_key("binance_api_key"), U.api_key("binance_api_secret")


def _binance_signed(method: str, path: str, params: dict) -> dict:
    key, secret = _binance_keys()
    if not (key and secret):
        raise RuntimeError("Faltan binance_api_key y binance_api_secret (/config binance_key … y /config binance_secret …)")
    params = {**params, "timestamp": int(time.time() * 1000), "recvWindow": 10000}
    q = urllib.parse.urlencode(params)
    sig = hmac.new(secret.encode(), q.encode(), hashlib.sha256).hexdigest()
    r = requests.request(method, f"https://api.binance.com{path}?{q}&signature={sig}",
                         headers={"X-MBX-APIKEY": key}, timeout=20)
    data = r.json()
    if r.status_code >= 400:
        raise RuntimeError(f"Binance: {data.get('msg', data)}")
    return data


def _binance_step(symbol: str) -> float:
    info = requests.get("https://api.binance.com/api/v3/exchangeInfo", params={"symbol": symbol}, timeout=15).json()
    for f in info["symbols"][0]["filters"]:
        if f["filterType"] == "LOT_SIZE":
            return float(f["stepSize"])
    return 0.000001


def _floor_step(q: float, step: float) -> float:
    import math
    return math.floor(q / step) * step if step else q


def _alpaca(method: str, path: str, body: dict | None = None) -> dict:
    kid, sec = U.api_key("alpaca_key_id"), U.api_key("alpaca_secret")
    if not (kid and sec):
        raise RuntimeError("Faltan alpaca_key_id y alpaca_secret (/config alpaca_key … y /config alpaca_secret …)")
    base = U.load("trading_lab_live.json").get("alpaca_url", "https://api.alpaca.markets")
    r = requests.request(method, base + path, json=body, timeout=20,
                         headers={"APCA-API-KEY-ID": kid, "APCA-API-SECRET-KEY": sec})
    data = r.json() if r.text else {}
    if r.status_code >= 400:
        raise RuntimeError(f"Alpaca: {data.get('message', data)}")
    return data


def _live_buy(b: dict, amount: float, price: float) -> tuple[float, float]:
    """Compra real por 'amount' (USDT/USD). Devuelve (cantidad, precio medio)."""
    if b["market"] == "crypto":
        o = _binance_signed("POST", "/api/v3/order", {"symbol": b["symbol"], "side": "BUY", "type": "MARKET",
                                                      "quoteOrderQty": f"{amount:.2f}"})
        qty = float(o.get("executedQty", 0))
        spent = float(o.get("cummulativeQuoteQty", amount))
        return qty, (spent / qty if qty else price)
    o = _alpaca("POST", "/v2/orders", {"symbol": b["symbol"], "notional": round(amount, 2), "side": "buy",
                                         "type": "market", "time_in_force": "day"})
    return amount / price, price


def _live_sell(b: dict, price: float) -> float:
    if b["market"] == "crypto":
        qty = _floor_step(b["qty"], _binance_step(b["symbol"]))
        if qty <= 0:
            return price
        o = _binance_signed("POST", "/api/v3/order", {"symbol": b["symbol"], "side": "SELL", "type": "MARKET",
                                                      "quantity": f"{qty:.8f}".rstrip("0").rstrip(".")})
        q = float(o.get("executedQty", qty))
        return float(o.get("cummulativeQuoteQty", q * price)) / q if q else price
    _alpaca("DELETE", f"/v2/positions/{b['symbol']}")
    return price


# ═══════════════════════ motor ═══════════════════════
def _act(b: dict, target: int, price: float, st: dict, why: str = "señal"):
    """Lleva el bot a la posición objetivo (1 comprado / 0 fuera)."""
    holding = b["qty"] > 0
    fee = FEE[b["market"]]
    ts = datetime.now().isoformat(timespec="minutes")
    live = b["mode"] == "live" and not st.get("kill")
    if target == 1 and not holding and b["cash"] > 1:
        amount = b["cash"]
        if live:
            amount = min(amount, b["live_cap"])
            qty, px = _live_buy(b, amount, price)
        else:
            px = price * (1 + fee / 2)
            qty = amount * (1 - fee) / px
        b["qty"], b["cash"], b["entry"] = qty, b["cash"] - amount, px
        b["trades"].append({"t": ts, "side": "BUY", "price": round(px, 6), "qty": qty, "why": why, "live": live})
        if live:
            U.notify(f"Bot {b['name']} (REAL) ha comprado {b['symbol']} a {px:.4g}", important=True)
    elif target == 0 and holding:
        if live:
            px = _live_sell(b, price)
            got = b["qty"] * px
        else:
            px = price * (1 - fee / 2)
            got = b["qty"] * px * (1 - fee)
        pnl = (px / b["entry"] - 1) * 100 if b["entry"] else 0
        b["cash"] += got
        b["trades"].append({"t": ts, "side": "SELL", "price": round(px, 6), "qty": b["qty"], "why": why,
                            "pnl_pct": round(pnl, 2), "live": live})
        b["qty"], b["entry"] = 0.0, None
        if live:
            U.notify(f"Bot {b['name']} (REAL) ha vendido {b['symbol']} ({pnl:+.1f} %)", important=True)


def tick():
    """Una ronda: cada bot mira sus velas cerradas y compra/vende si cambia su señal."""
    from actions.trading_strategies import signal
    st = state()
    cache: dict = {}
    for b in st["bots"].values():
        if not b.get("enabled"):
            continue
        try:
            k = (b["market"], b["symbol"], b["interval"])
            if k not in cache:
                cache[k] = candles(*k)
            df = cache[k]
            sig = int(signal(b["strategy"], df).iloc[-1])
            price = float(df["close"].iloc[-1])
            try:
                price = last_price(b["market"], b["symbol"])
            except Exception:
                pass
            # stop de seguridad: -10 % desde la compra
            if b["qty"] > 0 and b["entry"] and price <= b["entry"] * 0.90:
                _act(b, 0, price, st, why="stop -10 %")
                b["last_signal"] = 0
            elif sig != b.get("last_signal"):      # solo actúa cuando cambia la señal (tras un stop espera otra entrada)
                _act(b, sig, price, st)
                b["last_signal"] = sig
            eq = equity_of(b, price)
            if not b["equity"] or time.time() - b["equity"][-1][0] > 3600:
                b["equity"].append([int(time.time()), round(eq, 2)])
            b["last_price"], b["error"] = price, ""
        except Exception as e:
            b["error"] = str(e)[:200]
    _check_daily_loss(st)
    _save(st)
    return st


def _check_daily_loss(st: dict):
    """Si los bots REALES pierden más del límite diario, se paran todos."""
    live = [b for b in st["bots"].values() if b["mode"] == "live"]
    if not live or st.get("kill"):
        return
    start = sum(b.get("live_day_start", b["capital"]) for b in live)
    now = sum(equity_of(b, b.get("last_price")) for b in live)
    if start and (now / start - 1) * 100 <= -abs(st.get("daily_loss_limit_pct", 5)):
        st["kill"] = True
        for b in live:
            try:
                _act(b, 0, b.get("last_price") or 0, {**st, "kill": False}, why="límite de pérdida diaria")
            except Exception:
                pass
            b["mode"] = "paper"
        U.notify("He parado todos los bots REALES: han llegado al límite de pérdida diaria.", important=True)


def start(jarvis=None, log=print):
    global _started, _log
    if _started:
        return
    _started, _log = True, log
    if not U.load("trading_lab_live.json").get("autostart", True):
        return

    def loop():
        time.sleep(90)
        day = None
        while True:
            try:
                today = datetime.now().date().isoformat()
                if today != day:                 # punto de partida del día para el límite de pérdidas
                    st = state()
                    for b in st["bots"].values():
                        b["live_day_start"] = equity_of(b, b.get("last_price"))
                    _save(st)
                    day = today
                tick()
            except Exception as e:
                print(f"[ALBERTO] Trading lab: {e}")
            time.sleep(TICK_MIN * 60)

    threading.Thread(target=loop, daemon=True, name="trading-lab").start()


# ═══════════════════════ informes ═══════════════════════
def ranking_rows(st: dict | None = None) -> list[dict]:
    st = st or state()
    rows = []
    for b in st["bots"].values():
        eq = equity_of(b, b.get("last_price"))
        closed = [t for t in b["trades"] if t["side"] == "SELL"]
        wins = sum(1 for t in closed if t.get("pnl_pct", 0) > 0)
        rows.append({"id": b["id"], "name": b["name"], "symbol": b["symbol"], "mode": b["mode"],
                     "strategy": b["strategy"], "enabled": b["enabled"], "equity": round(eq, 2),
                     "return_pct": round((eq / b["capital"] - 1) * 100, 2) if b["capital"] else 0,
                     "trades": len(closed), "win_rate": round(100 * wins / len(closed)) if closed else None,
                     "holding": b["qty"] > 0, "error": b.get("error", "")})
    return sorted(rows, key=lambda r: r["return_pct"], reverse=True)


def ranking_text() -> str:
    st = state()
    rows = ranking_rows(st)
    lines = [f"📊 Ranking de los 15 bots ({'⛔ PARADOS' if st.get('kill') else 'en marcha'})"]
    for i, r in enumerate(rows, 1):
        tag = "💰REAL" if r["mode"] == "live" else "sim"
        hold = " 🟢" if r["holding"] else ""
        wr = f", aciertos {r['win_rate']}%" if r["win_rate"] is not None else ""
        off = " (apagado)" if not r["enabled"] else ""
        err = " ⚠️" if r["error"] else ""
        lines.append(f"{i}. #{r['id']} {r['name']} [{tag}] {r['return_pct']:+.2f}% · {r['equity']:.2f} · "
                     f"{r['trades']} ops{wr}{hold}{off}{err}")
    return "\n".join(lines)


def backtest_all() -> list[dict]:
    from actions.trading_strategies import backtest, STRATEGIES
    out, cache = [], {}
    for b in state()["bots"].values():
        try:
            k = (b["market"], b["symbol"], b["interval"])
            if k not in cache:
                cache[k] = candles(*k, limit=1000)
            r = backtest(b["strategy"], cache[k], FEE[b["market"]])
            out.append({"id": b["id"], "name": b["name"], "symbol": b["symbol"],
                        "strategy": STRATEGIES[b["strategy"]][1], **r})
        except Exception as e:
            out.append({"id": b["id"], "name": b["name"], "symbol": b["symbol"], "error": str(e)[:120]})
    return sorted(out, key=lambda r: r.get("return_pct", -1e9), reverse=True)


def report_pdf() -> Path:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    st = state()
    rows = ranking_rows(st)
    img = U.out_dir("Trading") / f"bots_{U.stamp()}.png"
    fig, ax = plt.subplots(figsize=(9, 4.5))
    for b in st["bots"].values():
        if len(b["equity"]) > 1:
            xs = [datetime.fromtimestamp(t) for t, _ in b["equity"]]
            ys = [(v / b["capital"] - 1) * 100 for _, v in b["equity"]]
            ax.plot(xs, ys, label=f"#{b['id']} {b['name']}", linewidth=1.2)
    ax.axhline(0, color="#888", linewidth=0.8)
    ax.set_ylabel("Rentabilidad %")
    ax.set_title("Evolución de los bots")
    if ax.get_legend_handles_labels()[0]:
        ax.legend(fontsize=6, ncol=3)
    fig.tight_layout()
    fig.savefig(img, dpi=140)
    plt.close(fig)
    bt = backtest_all()
    doc = {"title": "Laboratorio de trading — informe",
           "subtitle": f"{datetime.now():%d/%m/%Y %H:%M} · modo {'REAL en algunos bots' if any(r['mode']=='live' for r in rows) else 'simulación'}",
           "sections": [
               {"heading": "Ranking en directo", "paragraphs": [],
                "bullets": [f"#{r['id']} {r['name']} ({r['symbol']}, {r['mode']}): {r['return_pct']:+.2f} % · "
                            f"{r['trades']} operaciones" + (f" · aciertos {r['win_rate']} %" if r['win_rate'] is not None else "")
                            for r in rows], "image": str(img)},
               {"heading": "Backtest con los últimos meses", "paragraphs": [
                   "Cómo le habría ido a cada bot con los precios reales recientes (incluye comisiones). "
                   "Compáralo con «comprar y mantener»: un bot solo vale la pena si gana a eso con menos caída."],
                "bullets": [f"#{r['id']} {r['name']} – {r.get('strategy','')}: {r['return_pct']:+.2f} % "
                            f"(comprar y mantener {r['buy_hold_pct']:+.2f} %, caída máx. {r['max_drawdown_pct']} %, "
                            f"{r['trades']} ops)" if "return_pct" in r else f"#{r['id']} {r['name']}: sin datos ({r['error']})"
                            for r in bt]},
               {"heading": "Aviso", "paragraphs": [
                   "Resultados pasados no garantizan resultados futuros. Esto no es asesoramiento financiero. "
                   "Antes de poner dinero real en un bot, déjalo semanas en simulación y empieza con poco."]}]}
    return U.pdf(doc, "Trading", "Informe bots de trading")


# ═══════════════════════ herramienta para Alberto ═══════════════════════
def tool(args: dict, jarvis=None) -> str:
    act = (args.get("action") or "ranking").lower().strip()
    st = state()
    if act in ("ranking", "status", "estado"):
        return ranking_text()
    if act == "backtest":
        rows = backtest_all()
        lines = ["🧪 Backtest (precios reales recientes, con comisiones):"]
        for r in rows:
            if "return_pct" in r:
                lines.append(f"#{r['id']} {r['name']} ({r['symbol']}, {r['strategy']}): {r['return_pct']:+.2f}% "
                             f"vs mantener {r['buy_hold_pct']:+.2f}% · caída máx {r['max_drawdown_pct']}%")
            else:
                lines.append(f"#{r['id']} {r['name']}: sin datos ({r['error']})")
        return "\n".join(lines)
    if act in ("report", "informe"):
        p = report_pdf()
        U.open_path(p)
        U.telegram_file(p, "Informe de los bots de trading")
        return f"Informe listo y abierto: {p.name}"
    if act in ("set_capital", "capital", "dinero"):
        amount = float(args.get("amount") or 0)
        if amount <= 0:
            return "Dime cuánto dinero (simulado) le doy a cada bot."
        targets = [_bot(st, args["bot"])] if args.get("bot") else list(st["bots"].values())
        if args.get("total") and not args.get("bot"):
            amount = amount / len(targets)
        n = 0
        for b in targets:
            if b and b["mode"] == "paper":
                b.update({"capital": amount, "cash": amount, "qty": 0.0, "entry": None, "trades": [],
                          "equity": [], "last_signal": None})
                n += 1
        if args.get("currency"):
            st["currency"] = str(args["currency"]).upper()
        _save(st)
        threading.Thread(target=tick, daemon=True).start()
        return f"Hecho: {n} bots empiezan de cero con {amount:.2f} {st['currency']} simulados cada uno. Ya están mirando el mercado."
    if act in ("enable", "disable"):
        b = _bot(st, args.get("bot"))
        if not b:
            return "¿Qué bot? Dime su número (1-15) o su nombre."
        b["enabled"] = act == "enable"
        _save(st)
        return f"Bot #{b['id']} {b['name']} {'encendido' if b['enabled'] else 'apagado'}."
    if act in ("detail", "detalle"):
        b = _bot(st, args.get("bot"))
        if not b:
            return "¿Qué bot? Dime su número (1-15) o su nombre."
        from actions.trading_strategies import STRATEGIES
        last = b["trades"][-5:]
        return (f"#{b['id']} {b['name']}: {b['symbol']} ({b['market']}, velas {b['interval']}), estrategia "
                f"{STRATEGIES[b['strategy']][1]}, modo {b['mode']}. Capital {b['capital']:.2f}, ahora "
                f"{equity_of(b, b.get('last_price')):.2f}. {'Comprado' if b['qty'] > 0 else 'Fuera del mercado'}."
                + (f" Últimas operaciones: " + "; ".join(f"{t['t']} {t['side']} {t['price']}" for t in last) if last else "")
                + (f" Error: {b['error']}" if b.get("error") else ""))
    if act == "tick":
        tick()
        return ranking_text()
    if act in ("kill", "stop_all", "parar"):
        st["kill"] = True
        for b in st["bots"].values():
            if b["mode"] == "live" and b["qty"] > 0:
                try:
                    _act(b, 0, b.get("last_price") or last_price(b["market"], b["symbol"]),
                         {**st, "kill": False}, why="parada manual")
                except Exception as e:
                    b["error"] = f"no pude vender: {e}"
            b["mode"] = "paper"
        _save(st)
        return "⛔ Parado: los bots reales han vendido y vuelven a simulación. Los simulados siguen."
    if act == "resume":
        st["kill"] = False
        _save(st)
        return "Bots reanudados."
    if act == "go_live":
        b = _bot(st, args.get("bot"))
        amount = float(args.get("amount") or 0)
        if not b or amount <= 0:
            return "Para pasar un bot a dinero real dime qué bot y cuánto dinero como máximo."
        if not args.get("confirm"):
            return (f"⚠️ Vas a poner el bot #{b['id']} {b['name']} con DINERO REAL (máximo {amount} "
                    f"{'USDT' if b['market']=='crypto' else 'USD'}) en {'Binance' if b['market']=='crypto' else 'Alpaca'}. "
                    "Puede perder dinero. Si lo confirmas, vuelve a pedirlo con confirmación.")
        try:   # comprobar que las claves funcionan antes de nada
            _binance_signed("GET", "/api/v3/account", {}) if b["market"] == "crypto" else _alpaca("GET", "/v2/account")
        except Exception as e:
            return f"No puedo operar en real: {e}"
        if b["qty"] > 0:
            return "Ese bot tiene ahora una posición simulada; espera a que venda o reinícialo con set_capital."
        b.update({"mode": "live", "live_cap": amount, "capital": amount, "cash": amount, "entry": None,
                  "trades": [], "equity": [], "last_signal": None, "live_day_start": amount})
        st["kill"] = False
        _save(st)
        return f"💰 Bot #{b['id']} {b['name']} en REAL con un máximo de {amount}. Stop -10 % por operación y límite diario {st['daily_loss_limit_pct']} %."
    if act == "live_off":
        b = _bot(st, args.get("bot"))
        if not b:
            return "¿Qué bot quito del modo real?"
        if b["qty"] > 0 and b["mode"] == "live":
            _act(b, 0, b.get("last_price") or last_price(b["market"], b["symbol"]), st, why="vuelta a simulación")
        b["mode"] = "paper"
        _save(st)
        return f"Bot #{b['id']} {b['name']} vuelve a simulación."
    if act == "set_keys":
        return ("Por seguridad las claves se ponen desde Telegram (el mensaje se borra solo): "
                "/config binance_key …, /config binance_secret … (cripto) o /config alpaca_key …, "
                "/config alpaca_secret … (acciones). En Binance crea la clave SIN permiso de retirada.")
    if act == "reset":
        if not args.get("confirm"):
            return "Esto borra el historial de todos los bots simulados. Pídelo otra vez con confirmación."
        for b in st["bots"].values():
            if b["mode"] == "paper":
                b.update(_default_bot(next(x for x in BOTS if x[0] == b["id"])))
        _save(st)
        return "Bots simulados reiniciados."
    if act in ("list", "lista"):
        from actions.trading_strategies import STRATEGIES
        return "\n".join(f"#{b['id']} {b['name']}: {b['symbol']} ({b['interval']}) – {STRATEGIES[b['strategy']][1]}"
                         for b in st["bots"].values())
    return "Acciones: ranking, backtest, informe, set_capital, detalle, enable, disable, go_live, live_off, kill, resume, lista."
