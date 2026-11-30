"""
mail_hub.py — Todos tus correos en Alberto: Gmail, iCloud, Outlook/Hotmail, Yahoo o cualquier IMAP.

  accounts   cuentas conectadas          unread    correos sin leer de todas las cuentas
  summary    resumen con IA de lo nuevo  search    buscar («¿me ha escrito el proveedor?»)
  read       leer uno entero             send      enviar (siempre te lo enseña y pide confirmación)
  reply      responder (con confirmación)
Añadir una cuenta (con contraseña de aplicación, nunca la normal):
  · por Telegram:  /correo tu@icloud.com xxxx-xxxx-xxxx-xxxx   (el mensaje se borra solo)
  · o en la carpeta de Alberto:  venv\\Scripts\\python actions\\mail_hub.py
  Gmail: myaccount.google.com/apppasswords · iCloud: account.apple.com → Contraseñas de apps
  Outlook/Hotmail: Microsoft puede bloquear este acceso; si falla, reenvía ese correo a Gmail o iCloud.
La cuenta de Gmail que ya tenía Alberto (gmail_box) se incluye sola. Las contraseñas van cifradas en la caja fuerte.
"""
from __future__ import annotations

import sys as _sys
from pathlib import Path as _P
if __name__ == "__main__":
    _sys.path.insert(0, str(_P(__file__).resolve().parent.parent))

import email
import imaplib
import smtplib
import ssl
import time
from email.header import decode_header, make_header
from email.mime.text import MIMEText
from email.utils import parseaddr, formataddr

from actions import suite_util as U

CFG = "mail_accounts.json"
PRESETS = {
    "gmail.com": ("imap.gmail.com", "smtp.gmail.com", 465),
    "googlemail.com": ("imap.gmail.com", "smtp.gmail.com", 465),
    "icloud.com": ("imap.mail.me.com", "smtp.mail.me.com", 587),
    "me.com": ("imap.mail.me.com", "smtp.mail.me.com", 587),
    "mac.com": ("imap.mail.me.com", "smtp.mail.me.com", 587),
    "outlook.com": ("outlook.office365.com", "smtp.office365.com", 587),
    "hotmail.com": ("outlook.office365.com", "smtp.office365.com", 587),
    "live.com": ("outlook.office365.com", "smtp.office365.com", 587),
    "yahoo.com": ("imap.mail.yahoo.com", "smtp.mail.yahoo.com", 465),
    "yahoo.es": ("imap.mail.yahoo.com", "smtp.mail.yahoo.com", 465),
}
_pending: dict = {}           # envío esperando confirmación


# ───────────── cuentas ─────────────
def _secret_set(name: str, value: str):
    try:
        from actions import vault
        if vault.available():
            vault.set_secret(name, value)
            return f"vault:{name}"
    except Exception:
        pass
    return value


def _secret_get(v: str) -> str:
    if v and v.startswith("vault:"):
        from actions import vault
        return vault.get(v[6:], "") or ""
    return v or ""


def accounts() -> list[dict]:
    accs = list(U.load(CFG, {"accounts": []}).get("accounts", []))
    try:                                            # la cuenta de Gmail que ya tenía Alberto
        from actions import gmail_box
        a, p = gmail_box._creds()
        if a and p and not any(x["address"].lower() == a.lower() for x in accs):
            accs.append({"name": "gmail", "address": a, "password": p, "imap": "imap.gmail.com",
                         "smtp": "smtp.gmail.com", "port": 465, "builtin": True})
    except Exception:
        pass
    return accs


def add_account(address: str, password: str, name: str = "", imap: str = "", smtp: str = "", port: int = 0) -> str:
    address = address.strip()
    dom = address.split("@")[-1].lower()
    pi, ps, pp = PRESETS.get(dom, (imap or f"imap.{dom}", smtp or f"smtp.{dom}", port or 465))
    acc = {"name": name or dom.split(".")[0], "address": address, "imap": imap or pi, "smtp": smtp or ps,
           "port": int(port or pp)}
    acc["password"] = password.replace(" ", "")
    try:                                              # probar antes de guardar
        _imap(acc).logout()
    except Exception as e:
        return f"No he podido entrar en {address}: {e}. Usa una contraseña de aplicación."
    acc["password"] = _secret_set(f"mail_{address}", acc["password"])
    data = U.load(CFG, {"accounts": []})
    data["accounts"] = [a for a in data.get("accounts", []) if a["address"].lower() != address.lower()] + [acc]
    U.save(CFG, data)
    return f"✅ Cuenta {address} conectada."


def _acc(ref: str | None) -> dict:
    accs = accounts()
    if not accs:
        raise RuntimeError("No hay ninguna cuenta de correo conectada. Por Telegram: /correo tu@correo.com contraseña-de-app")
    if ref:
        r = ref.lower()
        for a in accs:
            if r in a["address"].lower() or r == a.get("name", "").lower():
                return a
    return accs[0]


def _imap(acc: dict) -> imaplib.IMAP4_SSL:
    m = imaplib.IMAP4_SSL(acc["imap"], 993, ssl_context=ssl.create_default_context(), timeout=30)
    m.login(acc["address"], _secret_get(acc["password"]))
    return m


# ───────────── leer ─────────────
def _dec(v) -> str:
    try:
        return str(make_header(decode_header(v or "")))
    except Exception:
        return v or ""


def _body(msg, limit: int = 4000) -> str:
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain" and "attachment" not in str(part.get("Content-Disposition")):
                return (part.get_payload(decode=True) or b"").decode(part.get_content_charset() or "utf-8", "ignore")[:limit]
        for part in msg.walk():
            if part.get_content_type() == "text/html":
                import re
                html = (part.get_payload(decode=True) or b"").decode(part.get_content_charset() or "utf-8", "ignore")
                return re.sub(r"<[^>]+>", " ", html)[:limit]
        return ""
    return (msg.get_payload(decode=True) or b"").decode(msg.get_content_charset() or "utf-8", "ignore")[:limit]


def _fetch(acc: dict, criteria: str, limit: int, body: bool = False) -> list[dict]:
    m = _imap(acc)
    try:
        m.select("INBOX", readonly=True)
        typ, data = m.uid("search", None, criteria)
        uids = (data[0] or b"").split()[-limit:][::-1]
        out = []
        for uid in uids:
            typ, md = m.uid("fetch", uid, "(BODY.PEEK[])" if body else "(BODY.PEEK[HEADER] BODY.PEEK[TEXT]<0.600>)")
            raw = b"".join(x[1] for x in md if isinstance(x, tuple))
            msg = email.message_from_bytes(raw)
            out.append({"account": acc["address"], "uid": uid.decode(), "from": _dec(msg.get("From")),
                        "subject": _dec(msg.get("Subject")), "date": msg.get("Date", ""),
                        "message_id": msg.get("Message-ID", ""),
                        "snippet": " ".join(_body(msg, 4000 if body else 300).split())})
        return out
    finally:
        try:
            m.logout()
        except Exception:
            pass


def unread(limit: int = 10) -> list[dict]:
    out = []
    for a in accounts():
        try:
            out += _fetch(a, "UNSEEN", limit)
        except Exception as e:
            out.append({"account": a["address"], "error": str(e)})
    return out


def search(query: str, account: str = "", limit: int = 10) -> list[dict]:
    q = query.replace('"', "")
    crit = f'(OR OR FROM "{q}" SUBJECT "{q}" BODY "{q}")'
    accs = [_acc(account)] if account else accounts()
    out = []
    for a in accs:
        try:
            out += _fetch(a, crit, limit)
        except Exception as e:
            out.append({"account": a["address"], "error": str(e)})
    return out


def _fmt(mails: list[dict]) -> str:
    lines = []
    for i, m in enumerate(mails, 1):
        if m.get("error"):
            lines.append(f"⚠️ {m['account']}: {m['error']}")
        else:
            lines.append(f"{i}. [{m['account'].split('@')[0]}] {parseaddr(m['from'])[0] or m['from']}: "
                         f"{m['subject']} — {m['snippet'][:120]}")
    return "\n".join(lines)


# ───────────── enviar ─────────────
def _send(acc: dict, to: str, subject: str, body: str, in_reply_to: str = ""):
    msg = MIMEText(body, "plain", "utf-8")
    msg["From"] = formataddr((U.load("owner.json").get("name", ""), acc["address"]))
    msg["To"], msg["Subject"] = to, subject
    if in_reply_to:
        msg["In-Reply-To"] = msg["References"] = in_reply_to
    pw = _secret_get(acc["password"])
    if int(acc.get("port", 465)) == 465:
        with smtplib.SMTP_SSL(acc["smtp"], 465, context=ssl.create_default_context(), timeout=30) as s:
            s.login(acc["address"], pw)
            s.send_message(msg)
    else:
        with smtplib.SMTP(acc["smtp"], int(acc["port"]), timeout=30) as s:
            s.starttls(context=ssl.create_default_context())
            s.login(acc["address"], pw)
            s.send_message(msg)


def tool(args: dict, jarvis=None) -> str:
    a = (args.get("action") or "unread").lower()
    if a == "accounts":
        accs = accounts()
        return ("Cuentas conectadas: " + ", ".join(x["address"] for x in accs)) if accs else \
            "No hay cuentas. Por Telegram: /correo tu@correo.com contraseña-de-aplicación"
    if a == "add_account":
        if not (args.get("address") and args.get("password")):
            return "Por seguridad, añade las cuentas por Telegram: /correo tu@correo.com contraseña-de-aplicación"
        return add_account(args["address"], args["password"], args.get("name", ""))
    if a != "add_account" and not accounts():
        return "No hay ninguna cuenta de correo conectada. Añádela por Telegram: /correo tu@correo.com contraseña-de-aplicación"
    if a == "unread":
        ms = unread(int(args.get("limit") or 8))
        return _fmt(ms) if ms else "No tienes correos sin leer."
    if a == "summary":
        ms = [m for m in unread(15) if not m.get("error")]
        if not ms:
            return "No tienes correos nuevos."
        return U.ai("Resume en español, para decirlo en voz alta (máx. 6 frases), estos correos nuevos. "
                    "Destaca lo urgente y lo que requiere respuesta:\n" + _fmt(ms))
    if a == "search":
        ms = search(args.get("query", ""), args.get("account", ""))
        return _fmt(ms) if ms else "No encuentro correos con eso."
    if a == "read":
        acc = _acc(args.get("account"))
        q = args.get("query", "")
        ms = _fetch(acc, f'(OR SUBJECT "{q}" FROM "{q}")' if q else "ALL", 1, body=True)
        if not ms:
            return "No encuentro ese correo."
        m = ms[0]
        return f"De {m['from']} · {m['subject']} · {m['date']}\n\n{m['snippet'][:3000]}"
    if a in ("send", "reply"):
        if args.get("confirm") and _pending.get("ready"):
            p = _pending.copy()
            _pending.clear()
            try:
                _send(p["acc"], p["to"], p["subject"], p["body"], p.get("irt", ""))
                return f"✅ Enviado a {p['to']} desde {p['acc']['address']}."
            except Exception as e:
                return f"No se ha podido enviar: {e}"
        acc = _acc(args.get("account"))
        to, subject, body, irt = args.get("to", ""), args.get("subject", ""), args.get("body", ""), ""
        if a == "reply":
            ms = search(args.get("query", ""), acc["address"], 1)
            ms = [m for m in ms if not m.get("error")]
            if not ms:
                return "No encuentro el correo al que quieres responder."
            to = parseaddr(ms[0]["from"])[1]
            subject = ms[0]["subject"] if ms[0]["subject"].lower().startswith("re:") else "Re: " + ms[0]["subject"]
            irt = ms[0]["message_id"]
        if not (to and body):
            return "Dime a quién y qué quieres que diga."
        _pending.update({"ready": True, "acc": acc, "to": to, "subject": subject or "(sin asunto)", "body": body,
                         "irt": irt, "time": time.time()})
        return (f"Borrador desde {acc['address']} para {to}. Asunto: {subject}. Texto: {body[:500]}. "
                "¿Lo envío? (dime que sí para confirmar)")
    return "Acciones: accounts, unread, summary, search, read, send, reply."


def setup():
    print("\n=== Añadir una cuenta de correo a Alberto ===\n")
    addr = input("Correo: ").strip()
    pw = input("Contraseña de aplicación: ").strip()
    print(add_account(addr, pw))


if __name__ == "__main__":
    setup()
