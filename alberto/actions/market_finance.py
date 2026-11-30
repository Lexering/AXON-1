"""
market_finance.py — Mercado y finanzas para A.L.B.E.R.T.O (todo gratis, sin claves).

Mercado
  quote       precio y variación: cripto (BTC, ETH…), acciones (AAPL, TSLA, SAN.MC…), índices, divisas, oro
  analyze     análisis técnico: tendencia, RSI, MACD, medias, soportes/resistencias, volatilidad + gráfico
  compare     compara varios activos en un periodo
  overview    resumen del mercado: índices, cripto top, mayores subidas/bajadas, miedo y codicia
  report      informe PDF de un activo (técnico + noticias con fuentes)
Finanzas
  convert     cambio de divisas (tipos del BCE, gratis)
  compound    interés compuesto con aportaciones
  loan        cuota de un préstamo/hipoteca y total de intereses
  goal        cuánto ahorrar al mes para llegar a una meta
  position    tamaño de posición según riesgo (para trading)
  expense / budget   apuntar gastos e ingresos y ver el resumen del mes
  portfolio   tu cartera: añadir/quitar posiciones y valorarla a precio de mercado
Fuentes: Binance (datos públicos), Yahoo Finance (yfinance), frankfurter.app (BCE), alternative.me (miedo y codicia).
Nada de esto es asesoramiento financiero.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import requests

from actions import suite_util as U

CRYPTO = {"btc", "eth", "sol", "bnb", "xrp", "ada", "doge", "dot", "avax", "link", "ltc", "trx", "matic",
          "pol", "shib", "pepe", "ton", "sui", "near", "atom", "uni", "arb", "op", "bitcoin", "ethereum"}
ALIASES = {"bitcoin": "BTC", "ethereum": "ETH", "oro": "GC=F", "gold": "GC=F", "plata": "SI=F", "petroleo": "CL=F",
           "petróleo": "CL=F", "sp500": "^GSPC", "s&p500": "^GSPC", "s&p 500": "^GSPC", "nasdaq": "^IXIC",
           "dow": "^DJI", "ibex": "^IBEX", "ibex35": "^IBEX", "ftse": "^FTSE", "dax": "^GDAXI",
           "euro dolar": "EURUSD=X", "eurusd": "EURUSD=X", "libra dolar": "GBPUSD=X", "gbpusd": "GBPUSD=X",
           "eurgbp": "EURGBP=X", "apple": "AAPL", "tesla": "TSLA", "nvidia": "NVDA", "microsoft": "MSFT",
           "amazon": "AMZN", "google": "GOOGL", "meta": "META", "santander": "SAN.MC", "inditex": "ITX.MC"}
DISCLAIMER = "No es asesoramiento financiero."


# ───────────── datos ─────────────
def _resolve(sym: str) -> tuple[str, str]:
    s = (sym or "").strip()
    low = s.lower()
    if low in ALIASES:
        s = ALIASES[low]
        low = s.lower()
    base = low.replace("usdt", "").replace("/", "").replace("-usd", "")
    if base in CRYPTO or low.endswith("usdt"):
        return "crypto", (base.upper() if base.upper() not in ("BITCOIN", "ETHEREUM") else "BTC") + "USDT"
    return "stock", s.upper()


def history(sym: str, interval: str = "1d", bars: int = 300):
    market, s = _resolve(sym)
    from actions.trading_lab import crypto_candles, stock_candles
    if market == "crypto":
        return market, s, crypto_candles(s, interval, bars)
    return market, s, stock_candles(s, interval, bars)


def quote(sym: str) -> dict:
    market, s = _resolve(sym)
    if market == "crypto":
        d = requests.get("https://api.binance.com/api/v3/ticker/24hr", params={"symbol": s}, timeout=10).json()
        if "lastPrice" not in d:
            raise RuntimeError(f"No encuentro {s} en Binance")
        return {"symbol": s, "price": float(d["lastPrice"]), "change_pct": float(d["priceChangePercent"]),
                "high": float(d["highPrice"]), "low": float(d["lowPrice"]), "currency": "USDT", "market": market}
    import yfinance as yf
    t = yf.Ticker(s)
    fi = t.fast_info
    price, prev = float(fi["last_price"]), float(fi.get("previous_close") or fi["last_price"])
    return {"symbol": s, "price": price, "change_pct": (price / prev - 1) * 100 if prev else 0.0,
            "high": float(fi.get("day_high") or price), "low": float(fi.get("day_low") or price),
            "currency": fi.get("currency") or "", "market": market}


# ───────────── análisis técnico ─────────────
def technical(sym: str, interval: str = "1d") -> dict:
    from actions.trading_strategies import rsi, macd, sma, atr
    market, s, df = history(sym, interval, 400)
    c = df["close"]
    r, (m_line, m_sig) = rsi(c), macd(c)
    s50, s200 = sma(c, 50), sma(c, 200)
    last = float(c.iloc[-1])
    recent = df.tail(60)
    supports = sorted({round(float(x), 6) for x in recent["low"].nsmallest(3)})
    resist = sorted({round(float(x), 6) for x in recent["high"].nlargest(3)})
    vol = float(c.pct_change().tail(30).std() * (365 ** 0.5 if market == "crypto" else 252 ** 0.5) * 100)
    trend = ("alcista" if last > (s50.iloc[-1] or 0) > (s200.iloc[-1] or 0) else
             "bajista" if last < (s50.iloc[-1] or 1e18) < (s200.iloc[-1] or 1e18) else "lateral/mixta")
    rv = float(r.iloc[-1])
    signals = []
    if rv < 30:
        signals.append("RSI en sobreventa (<30)")
    elif rv > 70:
        signals.append("RSI en sobrecompra (>70)")
    if m_line.iloc[-1] > m_sig.iloc[-1] and m_line.iloc[-2] <= m_sig.iloc[-2]:
        signals.append("MACD acaba de cruzar al alza")
    elif m_line.iloc[-1] < m_sig.iloc[-1] and m_line.iloc[-2] >= m_sig.iloc[-2]:
        signals.append("MACD acaba de cruzar a la baja")
    if len(s200.dropna()) > 2 and s50.iloc[-1] > s200.iloc[-1] and s50.iloc[-2] <= s200.iloc[-2]:
        signals.append("cruce dorado (SMA50 sobre SMA200)")
    return {"symbol": s, "market": market, "interval": interval, "price": last,
            "change_30_pct": round((last / float(c.iloc[-31]) - 1) * 100, 2) if len(c) > 31 else None,
            "rsi": round(rv, 1), "macd_above_signal": bool(m_line.iloc[-1] > m_sig.iloc[-1]),
            "sma50": round(float(s50.iloc[-1]), 6) if s50.notna().iloc[-1] else None,
            "sma200": round(float(s200.iloc[-1]), 6) if s200.notna().iloc[-1] else None,
            "atr": round(float(atr(df).iloc[-1]), 6), "volatility_year_pct": round(vol, 1), "trend": trend,
            "supports": supports, "resistances": resist, "signals": signals, "_df": df}


def chart(sym: str, interval: str = "1d") -> Path:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from actions.trading_strategies import sma, rsi
    t = technical(sym, interval)
    df = t["_df"].tail(250)
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(9, 5.5), sharex=True, gridspec_kw={"height_ratios": [3, 1]})
    a1.plot(df.index, df["close"], color="#0e6e8c", linewidth=1.3, label="Precio")
    full = t["_df"]["close"]
    a1.plot(df.index, sma(full, 50).tail(len(df)), color="#e39b2d", linewidth=1, label="SMA 50")
    a1.plot(df.index, sma(full, 200).tail(len(df)), color="#8a4fbf", linewidth=1, label="SMA 200")
    a1.set_title(f"{t['symbol']} · {interval} · tendencia {t['trend']}")
    a1.legend(fontsize=7)
    a2.plot(df.index, rsi(full).tail(len(df)), color="#333", linewidth=1)
    a2.axhline(70, color="#c0392b", linewidth=0.7)
    a2.axhline(30, color="#27ae60", linewidth=0.7)
    a2.set_ylabel("RSI")
    fig.tight_layout()
    p = U.out_dir("Mercado") / f"{t['symbol']}_{U.stamp()}.png"
    fig.savefig(p, dpi=140)
    plt.close(fig)
    return p


def overview() -> str:
    lines = ["🌍 Resumen del mercado"]
    for name, sym in (("S&P 500", "^GSPC"), ("Nasdaq", "^IXIC"), ("IBEX 35", "^IBEX"), ("FTSE 100", "^FTSE"),
                      ("Oro", "GC=F"), ("EUR/USD", "EURUSD=X")):
        try:
            q = quote(sym)
            lines.append(f"· {name}: {q['price']:,.2f} ({q['change_pct']:+.2f} %)")
        except Exception:
            pass
    try:
        tick = requests.get("https://api.binance.com/api/v3/ticker/24hr", timeout=15).json()
        usdt = [t for t in tick if t["symbol"].endswith("USDT") and float(t["quoteVolume"]) > 20_000_000
                and not any(x in t["symbol"] for x in ("UPUSDT", "DOWNUSDT", "USDCUSDT", "FDUSD", "TUSD"))]
        for s in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
            t = next((x for x in usdt if x["symbol"] == s), None)
            if t:
                lines.append(f"· {s[:-4]}: {float(t['lastPrice']):,.2f} $ ({float(t['priceChangePercent']):+.2f} %)")
        top = sorted(usdt, key=lambda t: float(t["priceChangePercent"]), reverse=True)
        lines.append("· Cripto que más suben: " + ", ".join(f"{t['symbol'][:-4]} {float(t['priceChangePercent']):+.1f}%" for t in top[:3]))
        lines.append("· Cripto que más bajan: " + ", ".join(f"{t['symbol'][:-4]} {float(t['priceChangePercent']):+.1f}%" for t in top[-3:]))
    except Exception:
        pass
    try:
        fg = requests.get("https://api.alternative.me/fng/", timeout=10).json()["data"][0]
        lines.append(f"· Miedo y codicia (cripto): {fg['value']} – {fg['value_classification']}")
    except Exception:
        pass
    return "\n".join(lines) if len(lines) > 1 else "No he podido conectar con los mercados ahora mismo."


# ───────────── finanzas personales ─────────────
def convert(amount: float, frm: str, to: str) -> str:
    frm, to = frm.upper()[:3], to.upper()[:3]
    if frm == to:
        return f"{amount:,.2f} {frm}"
    d = requests.get("https://api.frankfurter.app/latest", params={"amount": amount, "from": frm, "to": to},
                     timeout=10).json()
    if "rates" not in d:
        raise RuntimeError(d.get("message", "divisa no soportada"))
    return f"{amount:,.2f} {frm} = {d['rates'][to]:,.2f} {to} (BCE, {d['date']})"


def compound(principal: float, rate_pct: float, years: float, monthly: float = 0.0) -> str:
    r, n = rate_pct / 100 / 12, int(round(years * 12))
    bal, contrib = principal, principal
    for _ in range(n):
        bal = bal * (1 + r) + monthly
        contrib += monthly
    return (f"En {years:g} años al {rate_pct:g} % anual: {bal:,.2f} (aportas {contrib:,.2f}, "
            f"intereses {bal - contrib:,.2f}).")


def loan(amount: float, rate_pct: float, years: float) -> str:
    r, n = rate_pct / 100 / 12, int(round(years * 12))
    pay = amount / n if r == 0 else amount * r / (1 - (1 + r) ** -n)
    return f"Cuota mensual: {pay:,.2f}. Pagarás {pay * n:,.2f} en total ({pay * n - amount:,.2f} de intereses)."


def goal(target: float, years: float, rate_pct: float = 0.0, have: float = 0.0) -> str:
    r, n = rate_pct / 100 / 12, int(round(years * 12))
    fv_have = have * (1 + r) ** n
    need = target - fv_have
    if need <= 0:
        return "Con lo que tienes ya llegas a la meta."
    m = need / n if r == 0 else need * r / ((1 + r) ** n - 1)
    return f"Para llegar a {target:,.2f} en {years:g} años necesitas ahorrar {m:,.2f} al mes."


def position(capital: float, risk_pct: float, entry: float, stop: float) -> str:
    risk = capital * risk_pct / 100
    per_unit = abs(entry - stop)
    if per_unit <= 0:
        return "El stop tiene que ser distinto del precio de entrada."
    units = risk / per_unit
    return (f"Arriesgando {risk_pct:g} % ({risk:,.2f}): compra {units:,.6g} unidades "
            f"({units * entry:,.2f} de posición). Si salta el stop pierdes {risk:,.2f}.")


def expense(args: dict) -> str:
    data = U.load("finance_ledger.json", {"items": []})
    amount = float(args.get("amount") or 0)
    if not amount:
        return "Dime la cantidad."
    kind = "ingreso" if str(args.get("kind", "")).lower().startswith(("ing", "inc")) else "gasto"
    item = {"date": datetime.now().strftime("%Y-%m-%d"), "amount": abs(amount), "kind": kind,
            "category": (args.get("category") or "otros").lower(), "note": args.get("note", "")}
    data["items"].append(item)
    U.save("finance_ledger.json", data)
    return f"Apuntado: {kind} de {abs(amount):,.2f} en {item['category']}."


def budget(args: dict) -> str:
    data = U.load("finance_ledger.json", {"items": []})
    month = args.get("month") or datetime.now().strftime("%Y-%m")
    items = [i for i in data["items"] if i["date"].startswith(month)]
    if not items:
        return f"No hay movimientos apuntados en {month}."
    inc = sum(i["amount"] for i in items if i["kind"] == "ingreso")
    exp = sum(i["amount"] for i in items if i["kind"] == "gasto")
    cats: dict = {}
    for i in items:
        if i["kind"] == "gasto":
            cats[i["category"]] = cats.get(i["category"], 0) + i["amount"]
    top = ", ".join(f"{k} {v:,.2f}" for k, v in sorted(cats.items(), key=lambda x: -x[1])[:5])
    limit = float(U.load("finance_ledger.json", {}).get("monthly_limit") or 0)
    warn = f" ⚠️ Te has pasado del límite de {limit:,.2f}." if limit and exp > limit else ""
    return f"{month}: ingresos {inc:,.2f}, gastos {exp:,.2f}, ahorro {inc - exp:,.2f}. Más gasto en: {top}.{warn}"


def portfolio(args: dict) -> str:
    data = U.load("portfolio.json", {"positions": []})
    op = (args.get("op") or "value").lower()
    if op in ("add", "buy"):
        sym, qty = args.get("symbol"), float(args.get("quantity") or 0)
        if not sym or not qty:
            return "Dime el activo y la cantidad."
        data["positions"].append({"symbol": sym, "qty": qty, "cost": float(args.get("price") or 0)})
        U.save("portfolio.json", data)
        return f"Añadido {qty:g} de {sym} a tu cartera."
    if op in ("remove", "sell"):
        sym = (args.get("symbol") or "").lower()
        data["positions"] = [p for p in data["positions"] if p["symbol"].lower() != sym]
        U.save("portfolio.json", data)
        return f"Quitado {sym.upper()} de tu cartera."
    if not data["positions"]:
        return "Tu cartera está vacía. Dime qué tienes, por ejemplo «añade 0.5 BTC comprados a 60000»."
    total, cost_t, lines = 0.0, 0.0, []
    for p in data["positions"]:
        try:
            q = quote(p["symbol"])
            val = q["price"] * p["qty"]
            total += val
            if p["cost"]:
                cost_t += p["cost"] * p["qty"]
            pnl = f" ({(q['price'] / p['cost'] - 1) * 100:+.1f} %)" if p["cost"] else ""
            lines.append(f"· {p['symbol']}: {p['qty']:g} × {q['price']:,.4g} = {val:,.2f}{pnl}")
        except Exception as e:
            lines.append(f"· {p['symbol']}: sin precio ({e})")
    tail = f" · ganancia {total - cost_t:+,.2f}" if cost_t else ""
    return "💼 Tu cartera\n" + "\n".join(lines) + f"\nTotal: {total:,.2f}{tail}"


def asset_report(sym: str) -> Path:
    t = technical(sym)
    img = chart(sym)
    try:
        news = U.ai(f"Busca en tu conocimiento y resume en español, en 5 viñetas cortas, los factores "
                    f"fundamentales y riesgos más relevantes de {t['symbol']} para un inversor. Sé prudente y "
                    "di que hay que verificar las noticias recientes.")
    except Exception:
        news = ""
    doc = {"title": f"Análisis de {t['symbol']}", "subtitle": f"{datetime.now():%d/%m/%Y %H:%M} · {DISCLAIMER}",
           "sections": [
               {"heading": "Situación técnica", "paragraphs": [
                   f"Precio {t['price']:,.6g}. Tendencia {t['trend']}. RSI {t['rsi']}. "
                   f"Volatilidad anualizada {t['volatility_year_pct']} %."],
                "bullets": [f"Soportes recientes: {', '.join(f'{x:,.6g}' for x in t['supports'])}",
                            f"Resistencias recientes: {', '.join(f'{x:,.6g}' for x in t['resistances'])}",
                            f"SMA50 {t['sma50']} · SMA200 {t['sma200']}",
                            *(t["signals"] or ["Sin señales técnicas destacadas ahora mismo"])],
                "image": str(img)},
               {"heading": "Contexto", "paragraphs": [news] if news else ["(sin contexto disponible)"]},
           ]}
    return U.pdf(doc, "Mercado", f"Analisis {t['symbol']}")


# ───────────── herramienta ─────────────
def tool(args: dict, jarvis=None) -> str:
    a = (args.get("action") or "quote").lower()
    f = lambda k, d=0.0: float(args.get(k) if args.get(k) not in (None, "") else d)
    sym = args.get("symbol") or ""
    if a == "quote":
        q = quote(sym)
        return f"{q['symbol']}: {q['price']:,.6g} {q['currency']} ({q['change_pct']:+.2f} % hoy; rango {q['low']:,.6g}–{q['high']:,.6g})."
    if a in ("analyze", "analysis", "technical"):
        t = technical(sym, args.get("interval") or "1d")
        img = chart(sym, args.get("interval") or "1d")
        U.open_path(img)
        sig = "; ".join(t["signals"]) or "sin señales destacadas"
        return (f"{t['symbol']} ({t['interval']}): precio {t['price']:,.6g}, tendencia {t['trend']}, RSI {t['rsi']}, "
                f"MACD {'por encima' if t['macd_above_signal'] else 'por debajo'} de su señal, "
                f"30 velas {t['change_30_pct']:+} %. Soportes {t['supports']}, resistencias {t['resistances']}. "
                f"Señales: {sig}. Volatilidad anual {t['volatility_year_pct']} %. Te abro el gráfico. {DISCLAIMER}")
    if a == "compare":
        syms = [s.strip() for s in (args.get("symbols") or sym).replace(";", ",").split(",") if s.strip()]
        out = []
        for s in syms[:8]:
            try:
                _, name, df = history(s, "1d", int(f("days", 90)) + 1)
                out.append((name, (df["close"].iloc[-1] / df["close"].iloc[0] - 1) * 100))
            except Exception as e:
                out.append((s, None))
        return "Comparativa: " + "; ".join(f"{n} {r:+.1f} %" if r is not None else f"{n} sin datos"
                                           for n, r in sorted(out, key=lambda x: -(x[1] or -1e9)))
    if a == "overview":
        return overview()
    if a == "report":
        p = asset_report(sym)
        U.open_path(p)
        U.telegram_file(p, f"Análisis de {sym}")
        return f"Informe de {sym} listo: {p.name}"
    if a == "convert":
        return convert(f("amount", 1), args.get("from") or "EUR", args.get("to") or "USD")
    if a == "compound":
        return compound(f("amount"), f("rate"), f("years", 1), f("monthly"))
    if a == "loan":
        return loan(f("amount"), f("rate"), f("years", 1))
    if a == "goal":
        return goal(f("amount"), f("years", 1), f("rate"), f("have"))
    if a == "position":
        return position(f("amount"), f("risk", 1), f("entry"), f("stop"))
    if a == "expense":
        return expense(args)
    if a == "budget":
        if args.get("limit"):
            d = U.load("finance_ledger.json", {"items": []})
            d["monthly_limit"] = f("limit")
            U.save("finance_ledger.json", d)
            return f"Límite de gasto mensual: {f('limit'):,.2f}."
        return budget(args)
    if a == "portfolio":
        return portfolio(args)
    return "Acciones: quote, analyze, compare, overview, report, convert, compound, loan, goal, position, expense, budget, portfolio."
