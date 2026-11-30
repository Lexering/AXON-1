"""
icloud_hub.py — Tu iCloud desde Alberto (gratis, con la librería pyicloud).

  status        si está conectado            devices      tus dispositivos (batería, último sitio)
  locate        dónde está un dispositivo    play_sound   hacer sonar el iPhone/iPad/Mac
  lost_mode     modo perdido con mensaje     drive        ver carpetas/archivos de iCloud Drive
  download      bajar un archivo de Drive    upload       subir un archivo a Drive
  photos        bajar las últimas fotos      contacts     buscar un contacto
  calendar      eventos de los próximos días
  Correo de iCloud: va por mail_hub  (/correo tu@icloud.com contraseña-de-app).
Conectar (una vez; Apple pide código de verificación):
  · Telegram:  /icloud tu@appleid.com tu-contraseña   y luego   /icloud 123456  (el código que te llega)
  · o:  venv\\Scripts\\python actions\\icloud_hub.py
Requisito de Apple: en el iPhone, Ajustes → tu nombre → iCloud → «Acceder a los datos de iCloud en la web»
activado (no funciona con «Protección de datos avanzada»). La sesión dura unas semanas; luego pide código otra vez.
"""
from __future__ import annotations

import sys as _sys
from pathlib import Path as _P
if __name__ == "__main__":
    _sys.path.insert(0, str(_P(__file__).resolve().parent.parent))

from datetime import datetime, timedelta
from pathlib import Path

from actions import suite_util as U

CFG = "icloud.json"
SESSION_DIR = U.CONFIG / "icloud_session"
_api = None


def _creds() -> tuple[str, str]:
    c = U.load(CFG)
    pw = c.get("password", "")
    if pw.startswith("vault:"):
        try:
            from actions import vault
            pw = vault.get(pw[6:], "") or ""
        except Exception:
            pw = ""
    return c.get("apple_id", ""), pw


def _connect(apple_id: str = "", password: str = ""):
    global _api
    from pyicloud import PyiCloudService
    if not apple_id:
        apple_id, password = _creds()
    if not apple_id:
        raise RuntimeError("iCloud no está conectado. Por Telegram: /icloud tu@appleid.com tu-contraseña")
    SESSION_DIR.mkdir(parents=True, exist_ok=True)
    _api = PyiCloudService(apple_id, password, cookie_directory=str(SESSION_DIR))
    return _api


def api():
    global _api
    if _api is None:
        _connect()
    if getattr(_api, "requires_2fa", False) or getattr(_api, "requires_2sa", False):
        raise RuntimeError("Apple pide el código de verificación: mándamelo con /icloud 123456 o dímelo.")
    return _api


def login(apple_id: str, password: str) -> str:
    a = _connect(apple_id, password)
    stored = password
    try:
        from actions import vault
        if vault.available():
            vault.set_secret("icloud_password", password)
            stored = "vault:icloud_password"
    except Exception:
        pass
    U.save(CFG, {"apple_id": apple_id, "password": stored})
    if getattr(a, "requires_2fa", False):
        return "📲 Apple te ha mandado un código a tus dispositivos. Envíamelo: /icloud 123456"
    return "✅ iCloud conectado."


def code(c: str) -> str:
    a = _api or _connect()
    if not a.validate_2fa_code(str(c).strip()):
        return "Ese código no vale. Pide otro e inténtalo de nuevo."
    try:
        if not a.is_trusted_session:
            a.trust_session()
    except Exception:
        pass
    return "✅ iCloud conectado y verificado."


def _device(ref: str | None):
    devs = list(api().devices)
    if not devs:
        raise RuntimeError("No veo dispositivos en Buscar.")
    if ref:
        r = ref.lower()
        for d in devs:
            st = d.status()
            if r in str(st.get("name", "")).lower() or r in str(st.get("deviceDisplayName", "")).lower():
                return d
    return devs[0]


def _drive_node(path: str):
    node = api().drive
    for part in [p for p in (path or "").replace("\\", "/").split("/") if p]:
        node = node[part]
    return node


def tool(args: dict, jarvis=None) -> str:
    a = (args.get("action") or "status").lower()
    if a == "login":
        if not (args.get("apple_id") and args.get("password")):
            return "Por seguridad conecta iCloud por Telegram: /icloud tu@appleid.com tu-contraseña"
        return login(args["apple_id"], args["password"])
    if a == "code":
        return code(args.get("code", ""))
    if a == "status":
        try:
            api()
            return f"iCloud conectado ({_creds()[0]})."
        except ModuleNotFoundError:
            raise
        except Exception as e:
            return str(e)
    if a == "devices":
        out = []
        for d in api().devices:
            st = d.status()
            bat = st.get("batteryLevel")
            out.append(f"· {st.get('name')} ({st.get('deviceDisplayName')}): batería "
                       f"{round(bat * 100) if isinstance(bat, (int, float)) else '?'} %")
        return "Tus dispositivos:\n" + "\n".join(out)
    if a == "locate":
        d = _device(args.get("device"))
        loc = d.location() or {}
        if not loc:
            return "Ahora mismo no da su ubicación."
        lat, lon = loc.get("latitude"), loc.get("longitude")
        when = datetime.fromtimestamp(loc.get("timeStamp", 0) / 1000).strftime("%H:%M") if loc.get("timeStamp") else "?"
        return f"{d.status().get('name')} está aquí (a las {when}): https://maps.google.com/?q={lat},{lon}"
    if a == "play_sound":
        d = _device(args.get("device"))
        d.play_sound()
        return f"Haciendo sonar {d.status().get('name')}."
    if a == "lost_mode":
        d = _device(args.get("device"))
        d.lost_device(args.get("phone", ""), args.get("message") or "Este dispositivo se ha perdido. Llama a su dueño.")
        return f"Modo perdido activado en {d.status().get('name')}."
    if a == "drive":
        node = _drive_node(args.get("path", ""))
        items = node.dir() or []
        return f"iCloud Drive /{args.get('path', '')}: " + ", ".join(items[:60]) if items else "Esa carpeta está vacía."
    if a == "download":
        node = _drive_node(args.get("path", ""))
        dest = U.out_dir("iCloud") / node.name
        with node.open(stream=True) as resp:
            with open(dest, "wb") as f:
                for chunk in resp.iter_content(1 << 16):
                    f.write(chunk)
        U.open_path(dest.parent)
        return f"Descargado en {dest}."
    if a == "upload":
        src = Path(args.get("file", "")).expanduser()
        if not src.exists():
            return "No encuentro ese archivo en el PC."
        folder = _drive_node(args.get("path", ""))
        with open(src, "rb") as f:
            folder.upload(f)
        return f"Subido {src.name} a iCloud Drive/{args.get('path', '')}."
    if a == "photos":
        n = int(args.get("count") or 10)
        dest = U.out_dir("iCloud") / "Fotos"
        dest.mkdir(exist_ok=True)
        done = 0
        for ph in api().photos.all:
            if done >= n:
                break
            p = dest / ph.filename
            if not p.exists():
                r = ph.download()
                p.write_bytes(r if isinstance(r, (bytes, bytearray)) else getattr(r, "content", b"") or r.raw.read())
            done += 1
        U.open_path(dest)
        return f"He bajado tus {done} últimas fotos a {dest}."
    if a == "contacts":
        q = (args.get("query") or "").lower()
        cs = api().contacts.all
        cs = cs() if callable(cs) else cs
        hits = []
        for c in cs:
            name = f"{c.get('firstName', '')} {c.get('lastName', '')}".strip()
            if q in name.lower():
                phones = ", ".join(p.get("field", "") for p in c.get("phones", []))
                mails = ", ".join(e.get("field", "") for e in c.get("emails", []))
                hits.append(f"· {name}: {phones} {mails}".strip())
        return "\n".join(hits[:10]) or "No encuentro ese contacto."
    if a == "calendar":
        days = int(args.get("days") or 7)
        start, end = datetime.now(), datetime.now() + timedelta(days=days)
        cal = api().calendar
        evs = cal.events(start, end) if hasattr(cal, "events") else cal.get_events(start, end)
        lines = []
        for e in evs or []:
            sd = e.get("startDate")
            when = f"{sd[3]:02d}/{sd[2]:02d} {sd[4]:02d}:{sd[5]:02d}" if isinstance(sd, list) and len(sd) > 5 else ""
            lines.append(f"· {when} {e.get('title', '')}")
        return "Próximos eventos:\n" + "\n".join(lines) if lines else f"No tienes eventos en los próximos {days} días."
    return "Acciones: status, devices, locate, play_sound, lost_mode, drive, download, upload, photos, contacts, calendar."


def setup():
    print("\n=== Conectar iCloud ===\n")
    aid = input("Apple ID: ").strip()
    pw = input("Contraseña: ").strip()
    r = login(aid, pw)
    print(r)
    if "código" in r:
        print(code(input("Código de verificación: ").strip()))


if __name__ == "__main__":
    setup()
