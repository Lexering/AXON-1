"""
shopify_store.py — A.L.B.E.R.T.O gestiona tu tienda Shopify

  · Informe diario: ventas de hoy vs ayer, pedidos, ticket medio, clientes nuevos, productos
    más vendidos, stock bajo y pedidos sin enviar. Con novedades y qué mejorar.
  · Te lo pasa por Telegram cada mañana (y cuando se lo pidas).
  · "¿Cómo va la tienda?" → resumen hablado al momento.

Solo LEE datos de tu tienda (ventas, pedidos, productos, clientes). No cambia nada.

CONFIGURACIÓN (una vez):
  1. En tu panel de Shopify: Configuración → Aplicaciones y canales de ventas →
     Desarrollar aplicaciones → Crear una aplicación → "Alberto".
  2. En "Configuración de la API de Admin", da permisos de LECTURA a: pedidos (orders),
     productos (products), clientes (customers), inventario (inventory), informes (reports).
  3. Instálala y copia el "token de acceso de la API de Admin" (empieza por shpat_...).
  4. Guárdalo en Alberto:  venv\\Scripts\\python actions\\shopify_store.py
"""

from __future__ import annotations

import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

API_VERSION = "2024-10"


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def _creds() -> tuple[str, str]:
    from actions import vault
    shop = (vault.get("shopify_shop", "") or "").replace("https://", "").replace("http://", "").strip("/")
    if shop and not shop.endswith(".myshopify.com") and "." not in shop:
        shop += ".myshopify.com"
    return shop, vault.get("shopify_token", "")


def configured() -> bool:
    s, t = _creds()
    return bool(s and t)


# ═══════════════════════════ API ═══════════════════════════
def _api(path: str, params: dict | None = None) -> dict:
    import requests
    shop, token = _creds()
    if not shop or not token:
        raise RuntimeError("Shopify no está configurado (python actions\\shopify_store.py).")
    url = f"https://{shop}/admin/api/{API_VERSION}/{path}"
    r = requests.get(url, headers={"X-Shopify-Access-Token": token}, params=params or {}, timeout=30)
    if r.status_code == 401:
        raise RuntimeError("token no válido o sin permisos")
    if r.status_code == 404:
        raise RuntimeError("tienda no encontrada (revisa la dirección)")
    r.raise_for_status()
    return r.json()


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def orders_since(dt: datetime) -> list[dict]:
    data = _api("orders.json", {"status": "any", "created_at_min": _iso(dt), "limit": 250})
    return data.get("orders", [])


def count(path: str, params: dict | None = None) -> int:
    try:
        return int(_api(path, params).get("count", 0))
    except Exception:
        return 0


# ═══════════════════════════ ESTADÍSTICAS ═══════════════════════════
def _sum_sales(orders: list[dict]) -> tuple[float, int, str]:
    total, n = 0.0, 0
    cur = "EUR"
    for o in orders:
        if o.get("cancelled_at"):
            continue
        try:
            total += float(o.get("total_price", 0))
            cur = o.get("currency", cur)
            n += 1
        except Exception:
            pass
    return total, n, cur


def daily_stats() -> dict:
    now = datetime.now(timezone.utc)
    start_today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    start_yest = start_today - timedelta(days=1)
    recent = orders_since(start_yest)
    today = [o for o in recent if o.get("created_at", "") >= _iso(start_today)]
    yest = [o for o in recent if start_yest.isoformat() <= o.get("created_at", "") < _iso(start_today)]
    t_sales, t_n, cur = _sum_sales(today)
    y_sales, y_n, _ = _sum_sales(yest)
    # productos más vendidos hoy
    prod: dict[str, int] = {}
    for o in today:
        for li in o.get("line_items", []):
            prod[li.get("title", "?")] = prod.get(li.get("title", "?"), 0) + int(li.get("quantity", 0))
    top = sorted(prod.items(), key=lambda x: x[1], reverse=True)[:5]
    # pendientes de enviar
    unfulfilled = sum(1 for o in today + yest if (o.get("fulfillment_status") or "unfulfilled") != "fulfilled"
                      and not o.get("cancelled_at"))
    # stock bajo
    low = low_stock()
    return {"currency": cur, "today_sales": t_sales, "today_orders": t_n,
            "yest_sales": y_sales, "yest_orders": y_n,
            "aov": (t_sales / t_n) if t_n else 0.0,
            "top": top, "unfulfilled": unfulfilled, "low_stock": low,
            "total_products": count("products/count.json"),
            "total_customers": count("customers/count.json")}


def low_stock(threshold: int = 3, limit: int = 100) -> list[tuple[str, int]]:
    out = []
    try:
        data = _api("products.json", {"limit": limit, "fields": "title,variants"})
        for p in data.get("products", []):
            for v in p.get("variants", []):
                qty = v.get("inventory_quantity")
                if qty is not None and v.get("inventory_management") == "shopify" and qty <= threshold:
                    name = p["title"] + (f" / {v.get('title')}" if v.get("title") not in (None, "Default Title") else "")
                    out.append((name, int(qty)))
    except Exception:
        pass
    return sorted(out, key=lambda x: x[1])[:15]


def _trend(today: float, yest: float) -> str:
    if yest <= 0:
        return "sin referencia de ayer" if today else "sin ventas aún"
    diff = (today - yest) / yest * 100
    arrow = "↑" if diff >= 0 else "↓"
    return f"{arrow} {abs(diff):.0f}% vs ayer"


def spoken_summary() -> str:
    try:
        s = daily_stats()
    except Exception as e:
        return f"No pude leer la tienda: {e}"
    cur = s["currency"]
    txt = (f"Hoy llevas {s['today_sales']:.0f} {cur} en {s['today_orders']} pedidos "
           f"({_trend(s['today_sales'], s['yest_sales'])}). Ticket medio {s['aov']:.0f} {cur}.")
    if s["unfulfilled"]:
        txt += f" {s['unfulfilled']} pedidos sin enviar."
    if s["low_stock"]:
        txt += f" {len(s['low_stock'])} productos con poco stock."
    if s["top"]:
        txt += f" Lo más vendido: {s['top'][0][0]}."
    return txt


# ═══════════════════════════ INFORME ═══════════════════════════
REPORT_PROMPT = """Eres el analista de una tienda online (dropshipping). Con estos datos REALES de hoy,
escribe en español un parte diario para el dueño: claro, directo y accionable.
Incluye: cómo ha ido el día (ventas y comparación con ayer), novedades a destacar, avisos
(pedidos sin enviar, stock bajo) y 2-4 cosas CONCRETAS que debería mejorar o revisar.
No inventes datos que no estén aquí.

DATOS DE HOY:
{data}

Devuelve SOLO JSON: {{"title": "Parte diario de la tienda", "spoken": "2-3 frases con lo esencial",
 "sections": [
   {{"heading": "Cómo va el día", "paragraphs": ["..."], "bullets": ["..."]}},
   {{"heading": "Novedades y avisos", "paragraphs": [], "bullets": ["..."]}},
   {{"heading": "Qué mejorar", "paragraphs": [], "bullets": ["..."]}}
 ]}}"""


def _stats_text(s: dict) -> str:
    cur = s["currency"]
    lines = [f"Ventas hoy: {s['today_sales']:.2f} {cur} en {s['today_orders']} pedidos ({_trend(s['today_sales'], s['yest_sales'])}).",
             f"Ayer: {s['yest_sales']:.2f} {cur} en {s['yest_orders']} pedidos.",
             f"Ticket medio hoy: {s['aov']:.2f} {cur}.",
             f"Pedidos sin enviar: {s['unfulfilled']}.",
             f"Catálogo: {s['total_products']} productos, {s['total_customers']} clientes."]
    if s["top"]:
        lines.append("Más vendidos hoy: " + ", ".join(f"{n} ({q})" for n, q in s["top"]) + ".")
    if s["low_stock"]:
        lines.append("Stock bajo: " + ", ".join(f"{n} ({q})" for n, q in s["low_stock"]) + ".")
    return "\n".join(lines)


def report(fmt: str = "pdf", to_telegram: bool = True) -> tuple[Path | None, dict]:
    from actions import documents
    s = daily_stats()
    doc = documents._parse_json(documents.generate(
        REPORT_PROMPT.format(data=_stats_text(s)), json_mode=True))
    doc["subtitle"] = f"A.L.B.E.R.T.O · Tienda · {datetime.now():%d/%m/%Y %H:%M}"
    path = None
    try:
        path = documents.save_document(doc, fmt, name="Parte diario tienda")
    except Exception:
        pass
    if to_telegram:
        try:
            from actions import telegram_link
            body = doc.get("spoken", "")
            for sec in doc.get("sections", []):
                body += f"\n\n*{sec['heading']}*\n" + "\n".join(f"• {b}" for b in sec.get("bullets", []))
                if sec.get("paragraphs"):
                    body += "\n" + " ".join(sec["paragraphs"])
            telegram_link.send("🛒 Parte diario de la tienda\n" + body)
            if path:
                telegram_link.send_document(path, "Informe completo en PDF.")
        except Exception:
            pass
    return path, doc


# ═══════════════════════════ PARTE DIARIO AUTOMÁTICO ═══════════════════════════
class DailyReport:
    def __init__(self, hour=9, log=print):
        self.hour = hour
        self.log = log
        self._last_day = None

    def run_forever(self):
        time.sleep(60)
        while True:
            try:
                now = datetime.now()
                if now.hour >= self.hour and self._last_day != now.date():
                    self._last_day = now.date()
                    self.log("TIENDA: enviando parte diario")
                    report(to_telegram=True)
            except Exception as e:
                self.log(f"TIENDA: no pude hacer el parte ({e})")
                if any(w in str(e).lower() for w in ("token", "401", "no válido", "no valido", "permiso")):
                    self.log("TIENDA: token inválido; desactivo el parte diario hasta que lo reconfigures "
                             "(python -m actions.shopify_store).")
                    return
            time.sleep(600)


_daily: DailyReport | None = None


def start(hour=9, log=print):
    global _daily
    if _daily is None and configured():
        _daily = DailyReport(hour, log)
        threading.Thread(target=_daily.run_forever, daemon=True, name="shopify-daily").start()
        log("TIENDA: parte diario de Shopify activo")
    return _daily


# ═══════════════════════════ HERRAMIENTA ═══════════════════════════
def shopify_tool(parameters: dict, player=None, speak=None) -> str:
    p = parameters or {}
    action = (p.get("action") or "summary").lower()
    if not configured():
        return "La tienda no está configurada. Ejecuta: python actions\\shopify_store.py"
    try:
        if action in ("summary", "status", "como_va"):
            return spoken_summary()
        if action in ("report", "informe", "parte"):
            path, doc = report(p.get("format", "pdf"), to_telegram=bool(p.get("telegram", True)))
            extra = " Te lo he mandado por Telegram." if p.get("telegram", True) else ""
            if path:
                try:
                    from actions import documents
                    documents.open_file(path)
                except Exception:
                    pass
            return f"Parte de la tienda listo. {doc.get('spoken', '')}{extra}"
        if action in ("low_stock", "stock"):
            low = low_stock()
            if not low:
                return "No hay productos con stock bajo."
            return "Stock bajo: " + ", ".join(f"{n} ({q})" for n, q in low) + "."
    except Exception as e:
        return f"No pude consultar la tienda: {e}"
    return "Acciones: summary, report, low_stock."


# ═══════════════════════════ CONFIGURACIÓN ═══════════════════════════
def setup():
    from actions import vault
    print("\n=== Conectar Alberto con tu tienda Shopify (solo lectura) ===\n")
    print("En Shopify: Configuración → Aplicaciones → Desarrollar aplicaciones → crear 'Alberto',")
    print("dale permisos de LECTURA a pedidos, productos, clientes e inventario, instálala")
    print("y copia el token de la API de Admin (shpat_...).\n")
    shop = input("Dirección de tu tienda (ej. virel-shop.myshopify.com): ").strip()
    token = input("Token de acceso (shpat_...): ").strip()
    if not shop or not token:
        print("Faltan datos."); return
    if not vault.available():
        print("Falta cifrado: pip install cryptography."); return
    vault.set_secret("shopify_shop", shop)
    vault.set_secret("shopify_token", token)
    try:
        info = _api("shop.json").get("shop", {})
        print(f"\n¡Conectado a «{info.get('name', shop)}»! Reinicia Alberto.")
    except Exception as e:
        print(f"\nGuardado, pero no pude verificar: {e}\nRevisa la dirección, el token y los permisos.")


if __name__ == "__main__":
    import sys as _s, pathlib as _pl
    _root = str(_pl.Path(__file__).resolve().parent.parent)
    if _root not in _s.path:
        _s.path.insert(0, _root)
    setup()
