"""
gestion.py — "Alberto Gestión": un programa de gestión de empresa tipo Primavera, en local y gratis.

Módulos: Empresa · Clientes · Proveedores · Artículos y stock · Presupuestos · Pedidos · Albaranes · Facturas
         (PDF con IVA y retención IRPF) · Abonos · Compras · Gastos · Cobros y pagos · Empleados y horas
         · Informes (ventas, beneficio, IVA trimestral, pendientes de cobro, stock bajo, top clientes/artículos)
         · Exportar a Excel · Copia de seguridad
Panel web:  http://127.0.0.1:5077  («Alberto, abre la gestión»). Desde el móvil/tablet en la misma wifi si activas
            "lan" en config/gestion.json.
Por voz:    «hazle una factura a Juan Pérez de 3 horas de consultoría a 50 euros», «presupuesto para…»,
            «¿quién me debe dinero?», «marca pagada la factura F2026-0003», «¿qué artículos tienen poco stock?»,
            «apunta un gasto de 40 en gasolina», «informe de IVA del trimestre», «exporta las facturas a Excel».
Datos en config/gestion/gestion.db (SQLite), solo en este PC; entra en las copias de export_secrets.bat.
"""
from __future__ import annotations

import json
import secrets
import shutil
import sqlite3
import threading
import webbrowser
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from actions import suite_util as U

DIR = U.CONFIG / "gestion"
DB = DIR / "gestion.db"
PAGE = U.BASE_DIR / "wallpaper" / "gestion.html"
PORT = 5077          # 5060 lo bloquean Chrome y Edge (puerto de telefonía SIP)
_lock = threading.RLock()
_server = None

DOC_TYPES = {"presupuesto": "PRE", "pedido": "PED", "albaran": "ALB", "factura": "FAC", "abono": "ABO", "compra": "COM"}
SALES = {"presupuesto", "pedido", "albaran", "factura", "abono"}

# Esquema de las fichas sencillas (el panel genera los formularios a partir de aquí)
ENTITIES = {
    "clients": [("name", "Nombre / Razón social", "text"), ("nif", "NIF/CIF/VAT", "text"), ("email", "Email", "text"),
                ("phone", "Teléfono", "text"), ("address", "Dirección", "text"), ("city", "Ciudad", "text"),
                ("country", "País", "text"), ("payment_days", "Días de pago", "number"), ("notes", "Notas", "textarea")],
    "suppliers": [("name", "Nombre / Razón social", "text"), ("nif", "NIF/CIF/VAT", "text"), ("email", "Email", "text"),
                  ("phone", "Teléfono", "text"), ("address", "Dirección", "text"), ("city", "Ciudad", "text"),
                  ("country", "País", "text"), ("notes", "Notas", "textarea")],
    "products": [("sku", "Código", "text"), ("name", "Nombre", "text"), ("category", "Categoría", "text"),
                 ("price", "Precio venta", "number"), ("cost", "Coste", "number"), ("vat", "IVA %", "number"),
                 ("stock", "Stock", "number"), ("min_stock", "Stock mínimo", "number"), ("unit", "Unidad", "text"),
                 ("is_service", "Es servicio (sin stock)", "check")],
    "expenses": [("date", "Fecha", "date"), ("category", "Categoría", "text"), ("description", "Descripción", "text"),
                 ("amount", "Importe (con IVA)", "number"), ("vat", "IVA %", "number"), ("supplier_id", "Proveedor", "ref:suppliers"),
                 ("paid", "Pagado", "check")],
    "employees": [("name", "Nombre", "text"), ("nif", "NIF / NI number", "text"), ("role", "Puesto", "text"),
                  ("email", "Email", "text"), ("phone", "Teléfono", "text"), ("salary", "Salario bruto mensual", "number"),
                  ("hourly", "Precio hora", "number"), ("start_date", "Alta", "date"), ("active", "Activo", "check")],
    "timesheets": [("employee_id", "Empleado", "ref:employees"), ("date", "Fecha", "date"), ("hours", "Horas", "number"),
                   ("notes", "Notas", "text")],
}
NUMERIC = {"payment_days", "price", "cost", "vat", "stock", "min_stock", "amount", "salary", "hourly", "hours",
           "is_service", "paid", "active", "supplier_id", "employee_id"}


# ═════════════════════════ base de datos ═════════════════════════
def db() -> sqlite3.Connection:
    DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB, check_same_thread=False, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con


def init():
    with _lock, db() as con:
        for ent, fields in ENTITIES.items():
            cols = ", ".join(f"{f} {'REAL' if f in NUMERIC else 'TEXT'}" for f, _, _ in fields)
            con.execute(f"CREATE TABLE IF NOT EXISTS {ent} (id INTEGER PRIMARY KEY AUTOINCREMENT, {cols}, created TEXT)")
        con.executescript("""
        CREATE TABLE IF NOT EXISTS documents (id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT, number TEXT, date TEXT,
            due_date TEXT, party_type TEXT, party_id INTEGER, party_name TEXT, status TEXT, notes TEXT,
            subtotal REAL, vat_total REAL, irpf_pct REAL, irpf_total REAL, total REAL, paid REAL DEFAULT 0,
            source_id INTEGER, stock_applied INTEGER DEFAULT 0, created TEXT);
        CREATE TABLE IF NOT EXISTS doc_lines (id INTEGER PRIMARY KEY AUTOINCREMENT, doc_id INTEGER REFERENCES documents(id) ON DELETE CASCADE,
            product_id INTEGER, description TEXT, qty REAL, price REAL, discount REAL, vat REAL);
        CREATE TABLE IF NOT EXISTS payments (id INTEGER PRIMARY KEY AUTOINCREMENT, doc_id INTEGER REFERENCES documents(id) ON DELETE CASCADE,
            date TEXT, amount REAL, method TEXT, notes TEXT);
        CREATE TABLE IF NOT EXISTS stock_moves (id INTEGER PRIMARY KEY AUTOINCREMENT, product_id INTEGER, date TEXT, qty REAL,
            reason TEXT, doc_id INTEGER);
        CREATE TABLE IF NOT EXISTS counters (series TEXT PRIMARY KEY, last INTEGER);
        """)


def company() -> dict:
    c = U.load("gestion.json")
    c.setdefault("company", {"name": U.load("owner.json").get("name", "Mi empresa"), "nif": "", "address": "",
                             "city": "", "country": "", "email": "", "phone": "", "iban": "",
                             "currency": "€", "vat": 21, "irpf": 0, "invoice_note": "Gracias por su confianza."})
    return c


def save_company(data: dict) -> dict:
    c = company()
    c["company"].update({k: v for k, v in data.items() if k in c["company"] or k in ("logo",)})
    U.save("gestion.json", c)
    return c["company"]


def rows(sql: str, args=()) -> list[dict]:
    with _lock, db() as con:
        return [dict(r) for r in con.execute(sql, args).fetchall()]


def one(sql: str, args=()) -> dict | None:
    r = rows(sql, args)
    return r[0] if r else None


def _clean(ent: str, data: dict) -> dict:
    out = {}
    for f, _, kind in ENTITIES[ent]:
        if f in data:
            v = data[f]
            if f in NUMERIC:
                try:
                    v = float(v) if v not in ("", None) else (0 if kind == "check" else None)
                except (TypeError, ValueError):
                    v = 1.0 if v in (True, "true", "on", "sí", "si") else 0.0
            out[f] = v
    return out


def save_entity(ent: str, data: dict) -> dict:
    if ent not in ENTITIES:
        raise ValueError("ficha desconocida")
    d = _clean(ent, data)
    with _lock, db() as con:
        if data.get("id"):
            sets = ", ".join(f"{k}=?" for k in d)
            con.execute(f"UPDATE {ent} SET {sets} WHERE id=?", (*d.values(), int(data["id"])))
            rid = int(data["id"])
        else:
            if ent == "expenses":
                d.setdefault("date", date.today().isoformat())
                d.setdefault("vat", company()["company"].get("vat", 21))
            if ent == "products":
                d.setdefault("vat", company()["company"].get("vat", 21))
            if ent == "employees":
                d.setdefault("active", 1)
            cols = ", ".join(list(d) + ["created"])
            q = ", ".join("?" * (len(d) + 1))
            cur = con.execute(f"INSERT INTO {ent} ({cols}) VALUES ({q})", (*d.values(), datetime.now().isoformat(timespec="seconds")))
            rid = cur.lastrowid
    return one(f"SELECT * FROM {ent} WHERE id=?", (rid,))


def delete_entity(ent: str, rid: int):
    if ent == "documents":
        doc = get_doc(rid)
        if doc and doc["stock_applied"]:
            _apply_stock(doc, reverse=True)
        with _lock, db() as con:
            con.execute("DELETE FROM documents WHERE id=?", (rid,))
        return
    if ent not in ENTITIES:
        raise ValueError("ficha desconocida")
    with _lock, db() as con:
        con.execute(f"DELETE FROM {ent} WHERE id=?", (rid,))


def list_entity(ent: str, q: str = "") -> list[dict]:
    if ent not in ENTITIES:
        raise ValueError("ficha desconocida")
    text = [f for f, _, k in ENTITIES[ent] if k in ("text", "textarea")]
    if q and text:
        cond = " OR ".join(f"{f} LIKE ?" for f in text)
        return rows(f"SELECT * FROM {ent} WHERE {cond} ORDER BY id DESC LIMIT 500", tuple(f"%{q}%" for _ in text))
    order = "date DESC, id DESC" if ent in ("expenses", "timesheets") else "name COLLATE NOCASE" if any(
        f == "name" for f, _, _ in ENTITIES[ent]) else "id DESC"
    return rows(f"SELECT * FROM {ent} ORDER BY {order} LIMIT 2000")


def find_party(kind: str, name: str, create: bool = True) -> dict | None:
    ent = "clients" if kind == "client" else "suppliers"
    r = one(f"SELECT * FROM {ent} WHERE name LIKE ? ORDER BY length(name) LIMIT 1", (f"%{name}%",))
    if r or not create or not name:
        return r
    return save_entity(ent, {"name": name})


# ═════════════════════════ documentos ═════════════════════════
def _next_number(dtype: str, d: str) -> str:
    year = (d or date.today().isoformat())[:4]
    series = f"{DOC_TYPES[dtype]}{year}"
    with _lock, db() as con:
        r = con.execute("SELECT last FROM counters WHERE series=?", (series,)).fetchone()
        n = (r["last"] if r else 0) + 1
        con.execute("INSERT INTO counters(series,last) VALUES(?,?) ON CONFLICT(series) DO UPDATE SET last=?", (series, n, n))
    return f"{series}-{n:04d}"


def _totals(lines: list[dict], irpf_pct: float) -> tuple[float, float, float, float]:
    sub = vat = 0.0
    for l in lines:
        base = float(l.get("qty") or 0) * float(l.get("price") or 0) * (1 - float(l.get("discount") or 0) / 100)
        sub += base
        vat += base * float(l.get("vat") or 0) / 100
    irpf = sub * float(irpf_pct or 0) / 100
    return round(sub, 2), round(vat, 2), round(irpf, 2), round(sub + vat - irpf, 2)


def get_doc(did: int) -> dict | None:
    d = one("SELECT * FROM documents WHERE id=?", (did,))
    if d:
        d["lines"] = rows("SELECT * FROM doc_lines WHERE doc_id=? ORDER BY id", (did,))
        d["payments"] = rows("SELECT * FROM payments WHERE doc_id=? ORDER BY date", (did,))
    return d


def find_doc(ref: str) -> dict | None:
    ref = (ref or "").strip().upper()
    d = one("SELECT id FROM documents WHERE upper(number)=? OR upper(number) LIKE ? ORDER BY id DESC LIMIT 1",
            (ref, f"%{ref}"))
    return get_doc(d["id"]) if d else None


def _apply_stock(doc: dict, reverse: bool = False):
    sign = -1 if doc["type"] in ("factura", "albaran") else 1 if doc["type"] in ("compra", "abono") else 0
    if not sign:
        return
    if reverse:
        sign = -sign
    with _lock, db() as con:
        for l in doc["lines"]:
            if not l.get("product_id"):
                continue
            p = con.execute("SELECT is_service FROM products WHERE id=?", (l["product_id"],)).fetchone()
            if not p or p["is_service"]:
                continue
            q = sign * float(l["qty"] or 0)
            con.execute("UPDATE products SET stock=COALESCE(stock,0)+? WHERE id=?", (q, l["product_id"]))
            con.execute("INSERT INTO stock_moves(product_id,date,qty,reason,doc_id) VALUES(?,?,?,?,?)",
                        (l["product_id"], date.today().isoformat(), q, f"{'anulación ' if reverse else ''}{doc['number']}", doc["id"]))
        con.execute("UPDATE documents SET stock_applied=? WHERE id=?", (0 if reverse else 1, doc["id"]))


def save_doc(data: dict) -> dict:
    dtype = data.get("type", "factura")
    if dtype not in DOC_TYPES:
        raise ValueError("tipo de documento desconocido")
    comp = company()["company"]
    lines = []
    for l in data.get("lines") or []:
        if not (l.get("description") or l.get("product_id")):
            continue
        if l.get("product_id") and not l.get("description"):
            p = one("SELECT * FROM products WHERE id=?", (int(l["product_id"]),)) or {}
            l["description"] = p.get("name", "")
            l.setdefault("price", p.get("price") if dtype != "compra" else p.get("cost"))
            l.setdefault("vat", p.get("vat"))
        lines.append({"product_id": int(l["product_id"]) if l.get("product_id") else None,
                      "description": l.get("description", ""), "qty": float(l.get("qty") or 1),
                      "price": float(l.get("price") or 0), "discount": float(l.get("discount") or 0),
                      "vat": float(l["vat"]) if l.get("vat") not in (None, "") else float(comp.get("vat", 21))})
    party_type = "supplier" if dtype == "compra" else "client"
    party = None
    if data.get("party_id"):
        party = one(f"SELECT * FROM {'suppliers' if party_type == 'supplier' else 'clients'} WHERE id=?", (int(data["party_id"]),))
    elif data.get("party_name"):
        party = find_party(party_type, data["party_name"])
    d = data.get("date") or date.today().isoformat()
    days = int((party or {}).get("payment_days") or 30)
    irpf = float(data.get("irpf_pct") if data.get("irpf_pct") not in (None, "") else (comp.get("irpf", 0) if dtype == "factura" else 0))
    sub, vat, irpf_t, total = _totals(lines, irpf)
    if dtype == "abono":
        sub, vat, irpf_t, total = -abs(sub), -abs(vat), -abs(irpf_t), -abs(total)
    status = data.get("status") or ("borrador" if dtype in ("presupuesto", "pedido") else "emitida")
    old = get_doc(int(data["id"])) if data.get("id") else None
    if old and old["stock_applied"]:
        _apply_stock(old, reverse=True)
    number = None if old else _next_number(dtype, d)
    with _lock, db() as con:
        vals = dict(type=dtype, date=d, due_date=data.get("due_date") or (date.fromisoformat(d) + timedelta(days=days)).isoformat(),
                    party_type=party_type, party_id=(party or {}).get("id"), party_name=(party or {}).get("name") or data.get("party_name", ""),
                    status=status, notes=data.get("notes", ""), subtotal=sub, vat_total=vat, irpf_pct=irpf,
                    irpf_total=irpf_t, total=total, source_id=data.get("source_id"))
        if old:
            con.execute(f"UPDATE documents SET {', '.join(f'{k}=?' for k in vals)} WHERE id=?", (*vals.values(), old["id"]))
            did = old["id"]
            con.execute("DELETE FROM doc_lines WHERE doc_id=?", (did,))
        else:
            vals["number"] = number
            vals["created"] = datetime.now().isoformat(timespec="seconds")
            cur = con.execute(f"INSERT INTO documents ({', '.join(vals)}) VALUES ({', '.join('?' * len(vals))})", tuple(vals.values()))
            did = cur.lastrowid
        for l in lines:
            con.execute("INSERT INTO doc_lines(doc_id,product_id,description,qty,price,discount,vat) VALUES(?,?,?,?,?,?,?)",
                        (did, l["product_id"], l["description"], l["qty"], l["price"], l["discount"], l["vat"]))
    doc = get_doc(did)
    if doc["type"] in ("factura", "albaran", "compra", "abono") and doc["status"] not in ("borrador", "anulada") \
            and not (doc["type"] == "factura" and doc.get("source_id") and (get_doc(doc["source_id"]) or {}).get("stock_applied")):
        _apply_stock(doc)
    return get_doc(did)


def convert_doc(did: int, to: str = "factura") -> dict:
    src = get_doc(did)
    if not src:
        raise ValueError("documento no encontrado")
    new = save_doc({"type": to, "party_id": src["party_id"], "party_name": src["party_name"], "notes": src["notes"],
                    "irpf_pct": src["irpf_pct"] if src["irpf_pct"] else None, "source_id": src["id"],
                    "lines": [{k: l[k] for k in ("product_id", "description", "qty", "price", "discount", "vat")} for l in src["lines"]]})
    with _lock, db() as con:
        con.execute("UPDATE documents SET status=? WHERE id=?", ("aceptado" if src["type"] == "presupuesto" else "facturado", did))
    return new


def pay_doc(did: int, amount: float | None = None, method: str = "transferencia", d: str | None = None) -> dict:
    doc = get_doc(did)
    if not doc:
        raise ValueError("documento no encontrado")
    pending = round(doc["total"] - (doc["paid"] or 0), 2)
    amt = float(amount) if amount not in (None, "", 0) else pending
    with _lock, db() as con:
        con.execute("INSERT INTO payments(doc_id,date,amount,method,notes) VALUES(?,?,?,?,?)",
                    (did, d or date.today().isoformat(), amt, method, ""))
        paid = round((doc["paid"] or 0) + amt, 2)
        con.execute("UPDATE documents SET paid=?, status=? WHERE id=?",
                    (paid, "pagada" if paid >= doc["total"] - 0.005 else "parcial", did))
    return get_doc(did)


def set_status(did: int, status: str) -> dict:
    doc = get_doc(did)
    if status == "anulada" and doc and doc["stock_applied"]:
        _apply_stock(doc, reverse=True)
    with _lock, db() as con:
        con.execute("UPDATE documents SET status=? WHERE id=?", (status, did))
    return get_doc(did)


def list_docs(dtype: str = "", q: str = "", status: str = "") -> list[dict]:
    cond, args = [], []
    if dtype:
        cond.append("type=?")
        args.append(dtype)
    if status:
        cond.append("status=?")
        args.append(status)
    if q:
        cond.append("(number LIKE ? OR party_name LIKE ? OR notes LIKE ?)")
        args += [f"%{q}%"] * 3
    where = ("WHERE " + " AND ".join(cond)) if cond else ""
    docs = rows(f"SELECT * FROM documents {where} ORDER BY date DESC, id DESC LIMIT 1000", tuple(args))
    today = date.today().isoformat()
    for d in docs:
        if d["type"] in ("factura", "compra") and d["status"] in ("emitida", "parcial") and (d["due_date"] or "9") < today:
            d["overdue"] = True
    return docs


# ═════════════════════════ PDF ═════════════════════════
def doc_pdf(did: int) -> Path:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape as e
    from actions.documents import _pdf_fonts
    d = get_doc(did)
    comp = company()["company"]
    cur = comp.get("currency", "€")
    party = one(f"SELECT * FROM {'suppliers' if d['party_type'] == 'supplier' else 'clients'} WHERE id=?", (d["party_id"],)) or {}
    font, bold = _pdf_fonts()
    st = lambda size=10, b=False, col="#1d2430", **k: ParagraphStyle("x", fontName=bold if b else font, fontSize=size,
                                                                      leading=size * 1.35, textColor=colors.HexColor(col), **k)
    title = {"presupuesto": "PRESUPUESTO", "pedido": "PEDIDO", "albaran": "ALBARÁN", "factura": "FACTURA",
             "abono": "FACTURA RECTIFICATIVA", "compra": "COMPRA"}[d["type"]]
    money = lambda v: f"{v:,.2f} {cur}".replace(",", "X").replace(".", ",").replace("X", ".")
    head = Table([[Paragraph(f"<b>{e(comp.get('name', ''))}</b><br/>{e(comp.get('nif', ''))}<br/>{e(comp.get('address', ''))}"
                             f"<br/>{e(comp.get('city', ''))} {e(comp.get('country', ''))}<br/>{e(comp.get('email', ''))} "
                             f"{e(comp.get('phone', ''))}", st(9.5)),
                   Paragraph(f"<b>{title}</b><br/>Nº {e(d['number'])}<br/>Fecha: {d['date']}"
                             + (f"<br/>Vencimiento: {d['due_date']}" if d["type"] in ("factura", "abono") else ""),
                             st(11, col="#0e6e8c", alignment=2))]], colWidths=[100 * mm, 66 * mm])
    cli = Paragraph(f"<b>{'Proveedor' if d['party_type'] == 'supplier' else 'Cliente'}:</b> {e(d['party_name'] or '')}<br/>"
                    f"{e(party.get('nif') or '')}<br/>{e(party.get('address') or '')} {e(party.get('city') or '')}", st(10))
    data = [["Concepto", "Cant.", "Precio", "Dto.", "IVA", "Importe"]]
    for l in d["lines"]:
        base = l["qty"] * l["price"] * (1 - (l["discount"] or 0) / 100)
        data.append([Paragraph(e(l["description"] or ""), st(9)), f"{l['qty']:g}", money(l["price"]),
                     f"{l['discount'] or 0:g}%", f"{l['vat']:g}%", money(base)])
    t = Table(data, colWidths=[72 * mm, 16 * mm, 26 * mm, 14 * mm, 14 * mm, 28 * mm], repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0e6e8c")),
                           ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("FONTNAME", (0, 0), (-1, 0), bold),
                           ("FONTNAME", (0, 1), (-1, -1), font), ("FONTSIZE", (0, 0), (-1, -1), 9),
                           ("ALIGN", (1, 0), (-1, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                           ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f6f8")]),
                           ("LINEBELOW", (0, -1), (-1, -1), 0.5, colors.HexColor("#9aa7b0"))]))
    tot = [["Base imponible", money(d["subtotal"])], ["IVA", money(d["vat_total"])]]
    if d["irpf_total"]:
        tot.append([f"Retención IRPF ({d['irpf_pct']:g}%)", "-" + money(abs(d["irpf_total"]))])
    tot.append(["TOTAL", money(d["total"])])
    tt = Table(tot, colWidths=[40 * mm, 34 * mm], hAlign="RIGHT")
    tt.setStyle(TableStyle([("FONTNAME", (0, 0), (-1, -1), font), ("FONTNAME", (0, -1), (-1, -1), bold),
                            ("FONTSIZE", (0, -1), (-1, -1), 12), ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                            ("LINEABOVE", (0, -1), (-1, -1), 1, colors.HexColor("#0e6e8c"))]))
    story = [head, Spacer(1, 10 * mm), cli, Spacer(1, 8 * mm), t, Spacer(1, 6 * mm), tt, Spacer(1, 10 * mm)]
    if d["notes"]:
        story.append(Paragraph(e(d["notes"]), st(9.5)))
    foot = []
    if comp.get("iban") and d["type"] in ("factura", "abono"):
        foot.append(f"Forma de pago: transferencia a {comp['iban']}")
    if comp.get("invoice_note"):
        foot.append(comp["invoice_note"])
    if foot:
        story += [Spacer(1, 6 * mm), Paragraph(e(" · ".join(foot)), st(9, col="#5b6572"))]
    out = U.out_dir("Gestión") / f"{d['number']}_{''.join(c for c in (d['party_name'] or '') if c.isalnum())[:30]}.pdf"
    SimpleDocTemplate(str(out), pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=18 * mm,
                      bottomMargin=18 * mm, title=f"{title} {d['number']}").build(story)
    return out


# ═════════════════════════ informes ═════════════════════════
def _sum(sql, args=()) -> float:
    r = one(sql, args)
    return round(float(list(r.values())[0] or 0), 2) if r else 0.0


def dashboard() -> dict:
    today = date.today()
    m, y = today.strftime("%Y-%m"), str(today.year)
    sales_m = _sum("SELECT SUM(subtotal) FROM documents WHERE type IN ('factura','abono') AND status!='anulada' AND date LIKE ?", (m + "%",))
    sales_y = _sum("SELECT SUM(subtotal) FROM documents WHERE type IN ('factura','abono') AND status!='anulada' AND date LIKE ?", (y + "%",))
    purch_m = _sum("SELECT SUM(subtotal) FROM documents WHERE type='compra' AND status!='anulada' AND date LIKE ?", (m + "%",))
    exp_m = _sum("SELECT SUM(amount/(1+COALESCE(vat,0)/100.0)) FROM expenses WHERE date LIKE ?", (m + "%",))
    pend = _sum("SELECT SUM(total-COALESCE(paid,0)) FROM documents WHERE type='factura' AND status IN ('emitida','parcial')")
    over = rows("SELECT number, party_name, total-COALESCE(paid,0) AS pending, due_date FROM documents WHERE type='factura' "
                "AND status IN ('emitida','parcial') AND due_date < ? ORDER BY due_date", (today.isoformat(),))
    low = rows("SELECT name, stock, min_stock FROM products WHERE COALESCE(is_service,0)=0 AND COALESCE(min_stock,0)>0 "
               "AND COALESCE(stock,0) <= min_stock ORDER BY name")
    top = rows("SELECT party_name AS name, ROUND(SUM(subtotal),2) AS total FROM documents WHERE type='factura' AND status!='anulada' "
               "AND date LIKE ? GROUP BY party_name ORDER BY total DESC LIMIT 5", (y + "%",))
    months = []
    for i in range(11, -1, -1):
        d = (today.replace(day=1) - timedelta(days=30 * i)).strftime("%Y-%m")
        months.append({"month": d,
                       "sales": _sum("SELECT SUM(subtotal) FROM documents WHERE type IN ('factura','abono') AND status!='anulada' AND date LIKE ?", (d + "%",)),
                       "costs": _sum("SELECT SUM(subtotal) FROM documents WHERE type='compra' AND status!='anulada' AND date LIKE ?", (d + "%",))
                       + _sum("SELECT SUM(amount/(1+COALESCE(vat,0)/100.0)) FROM expenses WHERE date LIKE ?", (d + "%",))})
    return {"sales_month": sales_m, "sales_year": sales_y, "costs_month": round(purch_m + exp_m, 2),
            "profit_month": round(sales_m - purch_m - exp_m, 2), "pending": pend, "overdue": over, "low_stock": low,
            "top_clients": top, "months": months, "currency": company()["company"].get("currency", "€")}


def vat_report(year: int | None = None, quarter: int | None = None) -> dict:
    t = date.today()
    year = int(year or t.year)
    quarter = int(quarter or (t.month - 1) // 3 + 1)
    m0 = (quarter - 1) * 3 + 1
    start, end = f"{year}-{m0:02d}-01", f"{year}-{m0 + 2:02d}-31"
    out_vat = _sum("SELECT SUM(vat_total) FROM documents WHERE type IN ('factura','abono') AND status!='anulada' AND date BETWEEN ? AND ?", (start, end))
    base_out = _sum("SELECT SUM(subtotal) FROM documents WHERE type IN ('factura','abono') AND status!='anulada' AND date BETWEEN ? AND ?", (start, end))
    in_vat = _sum("SELECT SUM(vat_total) FROM documents WHERE type='compra' AND status!='anulada' AND date BETWEEN ? AND ?", (start, end)) \
        + _sum("SELECT SUM(amount - amount/(1+COALESCE(vat,0)/100.0)) FROM expenses WHERE date BETWEEN ? AND ?", (start, end))
    irpf = _sum("SELECT SUM(irpf_total) FROM documents WHERE type IN ('factura','abono') AND status!='anulada' AND date BETWEEN ? AND ?", (start, end))
    return {"year": year, "quarter": quarter, "sales_base": base_out, "vat_charged": out_vat, "vat_paid": round(in_vat, 2),
            "vat_to_pay": round(out_vat - in_vat, 2), "irpf_withheld": irpf}


def export_xlsx(what: str = "all") -> Path:
    import pandas as pd
    out = U.out_dir("Gestión") / f"gestion_{what}_{U.stamp()}.xlsx"
    with pd.ExcelWriter(out) as xw:
        tables = {"facturas": "SELECT number,date,due_date,party_name,status,subtotal,vat_total,irpf_total,total,paid FROM documents WHERE type IN ('factura','abono')",
                  "presupuestos": "SELECT number,date,party_name,status,total FROM documents WHERE type='presupuesto'",
                  "compras": "SELECT number,date,party_name,status,subtotal,vat_total,total,paid FROM documents WHERE type='compra'",
                  "clientes": "SELECT * FROM clients", "proveedores": "SELECT * FROM suppliers", "articulos": "SELECT * FROM products",
                  "gastos": "SELECT * FROM expenses", "empleados": "SELECT * FROM employees", "horas": "SELECT * FROM timesheets",
                  "cobros": "SELECT p.date, d.number, d.party_name, p.amount, p.method FROM payments p JOIN documents d ON d.id=p.doc_id"}
        for name, sql in tables.items():
            if what != "all" and what not in name:
                continue
            pd.DataFrame(rows(sql)).to_excel(xw, sheet_name=name[:31], index=False)
    return out


def backup() -> Path:
    out = U.out_dir("Gestión") / f"copia_gestion_{U.stamp()}.db"
    with _lock, db() as con, sqlite3.connect(out) as dst:
        con.backup(dst)
    return out


# ═════════════════════════ servidor web ═════════════════════════
def _token() -> str:
    f = DIR / "token.txt"
    DIR.mkdir(parents=True, exist_ok=True)
    if f.exists() and f.read_text().strip():
        return f.read_text().strip()
    t = secrets.token_urlsafe(24)
    f.write_text(t)
    return t


def url() -> str:
    return f"http://127.0.0.1:{PORT}/?t={_token()}"


class _H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8", extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"))

    def _ok(self) -> bool:
        q = parse_qs(urlparse(self.path).query)
        tok = self.headers.get("X-Token") or (q.get("t") or [""])[0]
        return secrets.compare_digest(tok, _token())

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if not self._ok():
            return self._send(401, "Falta el enlace con clave. Pídele a Alberto «abre la gestión».".encode("utf-8"), "text/plain; charset=utf-8")
        try:
            p = [x for x in u.path.split("/") if x]
            if not p:
                html = PAGE.read_text(encoding="utf-8").replace("__TOKEN__", _token())
                return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
            if p[:2] == ["api", "schema"]:
                return self._json({"entities": {k: [{"name": f, "label": l, "kind": t} for f, l, t in v] for k, v in ENTITIES.items()},
                                   "company": company()["company"]})
            if p[:2] == ["api", "list"]:
                return self._json(list_entity(p[2], q.get("q", "")))
            if p[:2] == ["api", "docs"]:
                return self._json(list_docs(q.get("type", ""), q.get("q", ""), q.get("status", "")))
            if p[:2] == ["api", "doc"] and len(p) == 3:
                return self._json(get_doc(int(p[2])))
            if p[:2] == ["api", "pdf"]:
                f = doc_pdf(int(p[2]))
                return self._send(200, f.read_bytes(), "application/pdf", {"Content-Disposition": f'inline; filename="{f.name}"'})
            if p[:2] == ["api", "dashboard"]:
                return self._json(dashboard())
            if p[:2] == ["api", "vat"]:
                return self._json(vat_report(q.get("year"), q.get("quarter")))
            if p[:2] == ["api", "export"]:
                f = export_xlsx(q.get("what", "all"))
                return self._send(200, f.read_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                  {"Content-Disposition": f'attachment; filename="{f.name}"'})
            if p[:2] == ["api", "stock_moves"]:
                return self._json(rows("SELECT m.*, p.name FROM stock_moves m LEFT JOIN products p ON p.id=m.product_id ORDER BY m.id DESC LIMIT 300"))
            return self._json({"error": "no encontrado"}, 404)
        except Exception as e:
            return self._json({"error": str(e)}, 500)

    def do_POST(self):
        if not self._ok():
            return self._json({"error": "no autorizado"}, 401)
        p = [x for x in urlparse(self.path).path.split("/") if x]
        try:
            b = self._body()
            if p[:2] == ["api", "save"]:
                return self._json(save_entity(p[2], b))
            if p[:2] == ["api", "delete"]:
                delete_entity(p[2], int(p[3]))
                return self._json({"ok": True})
            if p[:2] == ["api", "doc"] and p[2:3] == ["save"]:
                return self._json(save_doc(b))
            if p[:2] == ["api", "doc"] and p[2:3] == ["convert"]:
                return self._json(convert_doc(int(b["id"]), b.get("to", "factura")))
            if p[:2] == ["api", "doc"] and p[2:3] == ["pay"]:
                return self._json(pay_doc(int(b["id"]), b.get("amount"), b.get("method", "transferencia")))
            if p[:2] == ["api", "doc"] and p[2:3] == ["status"]:
                return self._json(set_status(int(b["id"]), b["status"]))
            if p[:2] == ["api", "company"]:
                return self._json(save_company(b))
            if p[:2] == ["api", "backup"]:
                return self._json({"file": str(backup())})
            return self._json({"error": "no encontrado"}, 404)
        except Exception as e:
            return self._json({"error": str(e)}, 400)


def start(jarvis=None, log=print):
    global _server
    if _server:
        return
    init()
    host = "0.0.0.0" if company().get("lan") else "127.0.0.1"
    try:
        _server = ThreadingHTTPServer((host, PORT), _H)
    except OSError as e:
        log(f"Gestión: no pude abrir el puerto {PORT} ({e})")
        return
    threading.Thread(target=_server.serve_forever, daemon=True, name="gestion-web").start()


# ═════════════════════════ por voz ═════════════════════════
LINES_PROMPT = """Convierte esta petición en líneas de un documento comercial. Petición: «{text}»
Artículos existentes (usa su id si encaja): {products}
Devuelve SOLO JSON: {{"party": "nombre del cliente o proveedor", "lines": [{{"product_id": null, "description": "...",
"qty": 1, "price": 0, "discount": 0, "vat": null}}], "notes": "", "irpf_pct": null}}
Los precios que diga el usuario son SIN IVA salvo que diga «con IVA» (entonces calcula la base). vat null = el de la empresa."""


def _doc_from_text(dtype: str, text: str, party: str = "") -> dict:
    prods = rows("SELECT id, name, price, vat FROM products LIMIT 200")
    spec = U.ai_json(LINES_PROMPT.format(text=text, products=json.dumps(prods, ensure_ascii=False)[:6000]))
    return save_doc({"type": dtype, "party_name": party or spec.get("party") or "Cliente varios",
                     "lines": spec.get("lines") or [], "notes": spec.get("notes", ""),
                     "irpf_pct": spec.get("irpf_pct")})


def _money(v: float) -> str:
    return f"{v:,.2f} {company()['company'].get('currency', '€')}"


def tool(args: dict, jarvis=None) -> str:
    init()
    start()
    a = (args.get("action") or "open").lower()
    if a == "open":
        webbrowser.open(url())
        return "Abro Alberto Gestión en el navegador."
    if a in ("invoice", "quote", "order", "delivery", "purchase", "credit_note"):
        dtype = {"invoice": "factura", "quote": "presupuesto", "order": "pedido", "delivery": "albaran",
                 "purchase": "compra", "credit_note": "abono"}[a]
        d = _doc_from_text(dtype, args.get("description") or "", args.get("party") or "")
        pdf = doc_pdf(d["id"])
        if args.get("open", True):
            U.open_path(pdf)
        if args.get("email"):
            try:
                from actions import mail_hub
                party = one("SELECT email FROM clients WHERE id=?", (d["party_id"],)) or {}
                if party.get("email"):
                    mail_hub._send(mail_hub._acc(None), party["email"], f"{dtype.capitalize()} {d['number']}",
                                   f"Adjunto la {dtype} {d['number']} por importe de {_money(d['total'])}.")
            except Exception:
                pass
        return f"{dtype.capitalize()} {d['number']} para {d['party_name']}: {_money(d['total'])} ({len(d['lines'])} líneas). PDF: {pdf.name}"
    if a == "convert":
        d = find_doc(args.get("number", ""))
        if not d:
            return "No encuentro ese documento."
        n = convert_doc(d["id"], args.get("to") or "factura")
        return f"{d['number']} convertido en {n['type']} {n['number']} ({_money(n['total'])})."
    if a == "pay":
        d = find_doc(args.get("number", ""))
        if not d:
            return "No encuentro esa factura."
        d = pay_doc(d["id"], args.get("amount"), args.get("method") or "transferencia")
        return f"{d['number']}: cobrado {_money(d['paid'])} de {_money(d['total'])} → {d['status']}."
    if a == "void":
        d = find_doc(args.get("number", ""))
        if not d:
            return "No encuentro ese documento."
        set_status(d["id"], "anulada")
        return f"{d['number']} anulado."
    if a == "pdf":
        d = find_doc(args.get("number", ""))
        if not d:
            return "No encuentro ese documento."
        p = doc_pdf(d["id"])
        U.open_path(p)
        if args.get("telegram"):
            U.telegram_file(p, d["number"])
        return f"Abro {p.name}."
    if a == "pending":
        docs = [d for d in list_docs("factura") if d["status"] in ("emitida", "parcial")]
        if not docs:
            return "No te debe nadie nada. 👌"
        tot = sum(d["total"] - (d["paid"] or 0) for d in docs)
        lst = "; ".join(f"{d['number']} {d['party_name']} {_money(d['total'] - (d['paid'] or 0))}"
                        + (" (VENCIDA)" if d.get("overdue") else "") for d in docs[:12])
        return f"Pendiente de cobro: {_money(tot)}. {lst}"
    if a == "dashboard":
        k = dashboard()
        return (f"Este mes: ventas {_money(k['sales_month'])}, costes {_money(k['costs_month'])}, beneficio "
                f"{_money(k['profit_month'])}. Año: {_money(k['sales_year'])}. Pendiente de cobro {_money(k['pending'])}"
                f" ({len(k['overdue'])} vencidas). Stock bajo: {len(k['low_stock'])} artículos.")
    if a == "vat":
        v = vat_report(args.get("year"), args.get("quarter"))
        return (f"IVA {v['quarter']}T {v['year']}: repercutido {_money(v['vat_charged'])}, soportado {_money(v['vat_paid'])}, "
                f"a ingresar {_money(v['vat_to_pay'])}. Base de ventas {_money(v['sales_base'])}. IRPF retenido {_money(v['irpf_withheld'])}.")
    if a == "stock":
        low = dashboard()["low_stock"]
        return ("Stock bajo: " + ", ".join(f"{p['name']} ({p['stock']:g}/{p['min_stock']:g})" for p in low)) if low else "Todo el stock está bien."
    if a in ("add_client", "add_supplier", "add_product", "add_employee"):
        ent = {"add_client": "clients", "add_supplier": "suppliers", "add_product": "products", "add_employee": "employees"}[a]
        data = {k: v for k, v in args.items() if k != "action"}
        if "name" not in data and args.get("party"):
            data["name"] = args["party"]
        r = save_entity(ent, data)
        return f"Guardado: {r.get('name')}."
    if a == "expense":
        r = save_entity("expenses", {"amount": args.get("amount"), "category": args.get("category") or "general",
                                     "description": args.get("description", ""), "paid": 1})
        return f"Gasto apuntado: {_money(float(r['amount'] or 0))} en {r['category']}."
    if a == "hours":
        emp = one("SELECT * FROM employees WHERE name LIKE ?", (f"%{args.get('party', '')}%",))
        if not emp:
            return "No encuentro a ese empleado."
        save_entity("timesheets", {"employee_id": emp["id"], "date": args.get("date") or date.today().isoformat(),
                                   "hours": args.get("amount") or args.get("hours"), "notes": args.get("description", "")})
        return f"Apuntadas {args.get('amount') or args.get('hours')} h a {emp['name']}."
    if a == "find":
        q = args.get("query") or args.get("party") or ""
        docs = list_docs(q=q)[:8]
        cl = list_entity("clients", q)[:5]
        return ("Documentos: " + "; ".join(f"{d['number']} {d['party_name']} {_money(d['total'])} {d['status']}" for d in docs)
                if docs else "Sin documentos.") + (" Clientes: " + ", ".join(c["name"] for c in cl) if cl else "")
    if a == "export":
        f = export_xlsx(args.get("what") or "all")
        U.open_path(f)
        return f"Exportado a Excel: {f.name}."
    if a == "backup":
        return f"Copia de la gestión guardada: {backup().name}."
    if a == "company":
        data = {k: v for k, v in args.items() if k not in ("action",)}
        if data:
            save_company(data)
        c = company()["company"]
        return f"Empresa: {c.get('name')} · {c.get('nif')} · IVA {c.get('vat')} % · IRPF {c.get('irpf')} % · moneda {c.get('currency')}."
    return "Acciones: open, invoice, quote, order, delivery, purchase, credit_note, convert, pay, void, pdf, pending, dashboard, vat, stock, add_client, add_supplier, add_product, add_employee, expense, hours, find, export, backup, company."
