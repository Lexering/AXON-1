"""
ethical_hacking.py — Laboratorio de hacking ético de A.L.B.E.R.T.O (herramientas gratis).

REGLA: los escaneos activos (puertos, red) solo contra TU red local o contra dominios/IPs que tú
autorices como tuyos o con permiso por escrito («Alberto, autoriza mitienda.com»). Escanear sistemas
ajenos sin permiso es ilegal. Lo pasivo (DNS, whois, certificados, cabeceras, CVE) es información pública.

Pasivo:   dns, whois, subdomains (crt.sh), headers (cabeceras de seguridad de una web), ssl (certificado),
          cve (vulnerabilidades conocidas de un producto/versión o un CVE concreto)
Activo:   network (dispositivos en tu wifi), scan_ports (Nmap si está instalado; si no, escáner propio)
Tu PC:    wifi_audit (redes guardadas y su seguridad), password (fuerza de una contraseña / generar una),
          hash (identificar o calcular hashes)
Gestión:  authorize / scope (lista de objetivos autorizados)
"""
from __future__ import annotations

import concurrent.futures as cf
import hashlib
import ipaddress
import math
import re
import secrets
import shutil
import socket
import ssl
import string
import subprocess
from datetime import datetime
from urllib.parse import urlparse

import requests

from actions import suite_util as U

CFG = "hacking_scope.json"
TOP_PORTS = [21, 22, 23, 25, 53, 80, 110, 111, 135, 139, 143, 443, 445, 465, 587, 993, 995, 1433, 1521, 1723,
             1883, 2049, 2375, 3000, 3306, 3389, 4444, 5000, 5432, 5900, 6379, 8000, 8008, 8080, 8081, 8443,
             8888, 9000, 9090, 9200, 11211, 27017]
SEC_HEADERS = {"strict-transport-security": "HSTS (obliga HTTPS)", "content-security-policy": "CSP (frena XSS)",
               "x-frame-options": "anti-clickjacking", "x-content-type-options": "nosniff",
               "referrer-policy": "política de referer", "permissions-policy": "permisos del navegador"}


def _host(t: str) -> str:
    t = (t or "").strip()
    if "://" in t:
        return urlparse(t).hostname or ""
    return t.split("/")[0].split(":")[0]


def _scope() -> list[str]:
    return U.load(CFG, {"targets": []}).get("targets", [])


def allowed(target: str) -> bool:
    h = _host(target).lower()
    try:
        ip = ipaddress.ip_address(socket.gethostbyname(h))
        if ip.is_private or ip.is_loopback:
            return True
    except Exception:
        pass
    return any(h == s or h.endswith("." + s) for s in _scope())


def _guard(target: str):
    if not allowed(target):
        raise PermissionError(f"{target} no está en tu lista de objetivos autorizados. Solo escaneo tu red local "
                              "o lo que autorices como tuyo («autoriza ejemplo.com»).")


# ───────────── pasivo ─────────────
def dns(domain: str) -> str:
    out = []
    for t in ("A", "AAAA", "MX", "NS", "TXT", "CNAME"):
        try:
            r = requests.get("https://cloudflare-dns.com/dns-query", params={"name": domain, "type": t},
                             headers={"accept": "application/dns-json"}, timeout=10).json()
            vals = [a["data"] for a in r.get("Answer", [])]
            if vals:
                out.append(f"{t}: {', '.join(vals[:6])}")
        except Exception:
            pass
    txt = " ".join(out)
    notes = []
    if "v=spf1" not in txt:
        notes.append("sin SPF (facilita suplantar correos)")
    try:
        d = requests.get("https://cloudflare-dns.com/dns-query", params={"name": "_dmarc." + domain, "type": "TXT"},
                         headers={"accept": "application/dns-json"}, timeout=10).json()
        if not d.get("Answer"):
            notes.append("sin DMARC")
    except Exception:
        pass
    return "\n".join(out) + (f"\nAvisos: {', '.join(notes)}" if notes else "") if out else "No hay registros DNS."


def whois(domain: str) -> str:
    r = requests.get(f"https://rdap.org/domain/{domain}", timeout=15)
    if r.status_code != 200:
        return "No encuentro datos públicos de ese dominio."
    d = r.json()
    ev = {e.get("eventAction"): e.get("eventDate", "")[:10] for e in d.get("events", [])}
    reg = next((e for e in d.get("entities", []) if "registrar" in e.get("roles", [])), {})
    name = next((v[3] for v in (reg.get("vcardArray") or [None, []])[1] if v[0] == "fn"), "?")
    return (f"{domain}: registrador {name}; creado {ev.get('registration', '?')}, caduca {ev.get('expiration', '?')}, "
            f"estado {', '.join(d.get('status', []))}; DNS {', '.join(n.get('ldhName', '') for n in d.get('nameservers', []))}.")


def subdomains(domain: str) -> str:
    r = requests.get("https://crt.sh/", params={"q": f"%.{domain}", "output": "json"}, timeout=40)
    names = sorted({n.strip().lower() for row in r.json() for n in row.get("name_value", "").split("\n")
                    if n.strip().endswith(domain) and "*" not in n})
    return f"{len(names)} subdominios en certificados públicos: " + ", ".join(names[:60]) if names else "No encuentro subdominios."


def headers(url: str) -> str:
    u = url if url.startswith("http") else "https://" + url
    r = requests.get(u, timeout=15, allow_redirects=True)
    h = {k.lower(): v for k, v in r.headers.items()}
    have = [v for k, v in SEC_HEADERS.items() if k in h]
    miss = [f"{k} ({v})" for k, v in SEC_HEADERS.items() if k not in h]
    leak = [f"{k}: {h[k]}" for k in ("server", "x-powered-by", "x-aspnet-version") if k in h]
    score = round(100 * len(have) / len(SEC_HEADERS))
    return (f"{r.url} → {r.status_code}. Nota de cabeceras: {score}/100. Tiene: {', '.join(have) or 'ninguna'}. "
            f"Faltan: {', '.join(miss) or 'nada'}." + (f" Revela versión: {'; '.join(leak)}." if leak else "")
            + ("" if r.url.startswith("https") else " ⚠️ No usa HTTPS."))


def ssl_check(domain: str) -> str:
    host = _host(domain)
    ctx = ssl.create_default_context()
    with socket.create_connection((host, 443), timeout=10) as s:
        with ctx.wrap_socket(s, server_hostname=host) as ss:
            cert, proto = ss.getpeercert(), ss.version()
    exp = datetime.strptime(cert["notAfter"], "%b %d %H:%M:%S %Y %Z")
    days = (exp - datetime.utcnow()).days
    issuer = dict(x[0] for x in cert["issuer"]).get("organizationName", "?")
    return (f"Certificado de {host}: emitido por {issuer}, caduca el {exp:%d/%m/%Y} ({days} días), protocolo {proto}."
            + (" ⚠️ Caduca pronto." if days < 21 else ""))


def cve(query: str) -> str:
    q = query.strip()
    if re.match(r"(?i)^cve-\d{4}-\d+$", q):
        d = requests.get(f"https://cve.circl.lu/api/cve/{q.upper()}", timeout=20).json() or {}
        desc = (d.get("containers", {}).get("cna", {}).get("descriptions") or [{}])[0].get("value") or d.get("summary", "")
        return f"{q.upper()}: {desc[:700] or 'sin descripción'}"
    r = requests.get("https://services.nvd.nist.gov/rest/json/cves/2.0", params={"keywordSearch": q,
                                                                                  "resultsPerPage": 8}, timeout=30)
    items = r.json().get("vulnerabilities", [])
    if not items:
        return "No encuentro vulnerabilidades conocidas con eso."
    out = []
    for it in items:
        c = it["cve"]
        m = c.get("metrics", {})
        sev = next((v[0]["cvssData"].get("baseSeverity", "") for k, v in m.items() if v and "cvssData" in v[0]), "")
        out.append(f"· {c['id']} [{sev}] {c['descriptions'][0]['value'][:160]}")
    return "Vulnerabilidades conocidas:\n" + "\n".join(out)


# ───────────── activo (con permiso) ─────────────
def network() -> str:
    r = subprocess.run(["arp", "-a"], capture_output=True, text=True, creationflags=U.no_window(), timeout=20)
    rows = re.findall(r"(\d+\.\d+\.\d+\.\d+)\s+([0-9a-fA-F:-]{17})\s+(\w+)", r.stdout)
    devs = [(ip, mac) for ip, mac, kind in rows if not ip.endswith(".255") and not ip.startswith(("224.", "239."))
            and mac.lower() not in ("ff-ff-ff-ff-ff-ff", "ff:ff:ff:ff:ff:ff")]
    names = []
    for ip, mac in devs[:40]:
        try:
            n = socket.gethostbyaddr(ip)[0]
        except Exception:
            n = "?"
        names.append(f"· {ip}  {mac}  {n}")
    known = U.load("known_devices.json", {})
    return f"{len(devs)} dispositivos en tu red:\n" + "\n".join(names) + (
        "\n(Si alguno no lo reconoces, cambia la contraseña del wifi.)" if not known else "")


def scan_ports(target: str) -> str:
    _guard(target)
    host = _host(target)
    nmap = shutil.which("nmap") or next((p for p in (r"C:\Program Files (x86)\Nmap\nmap.exe",
                                                     r"C:\Program Files\Nmap\nmap.exe") if __import__("os").path.exists(p)), None)
    if nmap:
        r = subprocess.run([nmap, "-T4", "-F", "-sV", "--open", host], capture_output=True, text=True,
                           creationflags=U.no_window(), timeout=600)
        lines = [l for l in r.stdout.splitlines() if re.match(r"^\d+/(tcp|udp)", l)]
        return f"Nmap en {host}:\n" + ("\n".join(lines) or "ningún puerto abierto en los 100 más comunes.")
    ip = socket.gethostbyname(host)

    def probe(p):
        with socket.socket() as s:
            s.settimeout(0.8)
            return p if s.connect_ex((ip, p)) == 0 else None
    with cf.ThreadPoolExecutor(64) as ex:
        opened = sorted(p for p in ex.map(probe, TOP_PORTS) if p)
    risky = {21: "FTP", 23: "Telnet", 445: "SMB", 3389: "Escritorio remoto", 5900: "VNC", 2375: "Docker sin TLS",
             6379: "Redis", 27017: "MongoDB", 9200: "Elasticsearch", 11211: "Memcached"}
    warn = [f"{p} ({risky[p]})" for p in opened if p in risky]
    return (f"Puertos abiertos en {host}: {', '.join(map(str, opened)) or 'ninguno de los comunes'}."
            + (f" ⚠️ Revisa: {', '.join(warn)} — no deberían estar expuestos a internet." if warn else ""))


# ───────────── tu PC ─────────────
def wifi_audit() -> str:
    r = subprocess.run(["netsh", "wlan", "show", "profiles"], capture_output=True, text=True,
                       creationflags=U.no_window(), timeout=20, encoding="utf-8", errors="ignore")
    names = re.findall(r":\s(.+)$", r.stdout, re.M)
    out = []
    for n in names[:25]:
        d = subprocess.run(["netsh", "wlan", "show", "profile", f"name={n.strip()}"], capture_output=True, text=True,
                           creationflags=U.no_window(), timeout=10, encoding="utf-8", errors="ignore").stdout
        auth = re.search(r"(Autenticación|Authentication)\s*:\s*(.+)", d)
        a = auth.group(2).strip() if auth else "?"
        flag = " ⚠️ insegura" if re.search(r"(?i)open|abierta|wep", a) else ""
        out.append(f"· {n.strip()}: {a}{flag}")
    return "Redes wifi guardadas:\n" + "\n".join(out) if out else "No hay redes wifi guardadas (o no es Windows)."


def password(args: dict) -> str:
    pw = args.get("text") or ""
    if not pw or args.get("generate"):
        n = int(args.get("length") or 20)
        alphabet = string.ascii_letters + string.digits + "!@#$%^&*-_=+?"
        return "Contraseña nueva: " + "".join(secrets.choice(alphabet) for _ in range(n))
    pool = sum(k for k, cond in ((26, re.search(r"[a-z]", pw)), (26, re.search(r"[A-Z]", pw)),
                                  (10, re.search(r"\d", pw)), (33, re.search(r"[^\w]", pw))) if cond)
    bits = len(pw) * math.log2(pool or 1)
    level = "muy débil" if bits < 35 else "débil" if bits < 60 else "aceptable" if bits < 80 else "fuerte"
    leaked = ""
    try:
        h = hashlib.sha1(pw.encode()).hexdigest().upper()
        r = requests.get(f"https://api.pwnedpasswords.com/range/{h[:5]}", timeout=10)
        cnt = next((int(l.split(":")[1]) for l in r.text.splitlines() if l.startswith(h[5:])), 0)
        leaked = f" ⚠️ Aparece {cnt} veces en filtraciones: no la uses." if cnt else " No aparece en filtraciones conocidas."
    except Exception:
        pass
    return f"Fuerza: {level} (~{bits:.0f} bits).{leaked}"


def hash_tool(args: dict) -> str:
    t = (args.get("text") or "").strip()
    if args.get("identify") or re.fullmatch(r"[0-9a-fA-F]{32,128}|\$2[aby]\$.+|\$argon2.+", t):
        kinds = {32: "MD5 (o NTLM)", 40: "SHA-1", 56: "SHA-224", 64: "SHA-256", 96: "SHA-384", 128: "SHA-512"}
        if t.startswith("$2"):
            return "Parece bcrypt (seguro para contraseñas)."
        if t.startswith("$argon2"):
            return "Parece Argon2 (muy seguro para contraseñas)."
        return f"Parece {kinds.get(len(t), 'desconocido')}."
    return " · ".join(f"{n}: {getattr(hashlib, n)(t.encode()).hexdigest()}" for n in ("md5", "sha1", "sha256"))


def tool(args: dict, jarvis=None) -> str:
    a = (args.get("action") or "scope").lower()
    t = args.get("target") or ""
    try:
        if a == "authorize":
            h = _host(t).lower()
            if not h:
                return "Dime qué dominio o IP es tuyo (o tienes permiso por escrito para probar)."
            data = U.load(CFG, {"targets": []})
            if h not in data["targets"]:
                data["targets"].append(h)
                data.setdefault("log", []).append({"target": h, "date": datetime.now().isoformat(timespec="minutes"),
                                                   "note": "el dueño confirma que es suyo o tiene permiso"})
                U.save(CFG, data)
            return f"{h} añadido a tus objetivos autorizados. Recuerda: solo lo que es tuyo o con permiso escrito."
        if a == "scope":
            s = _scope()
            return "Objetivos autorizados: " + (", ".join(s) if s else "ninguno (tu red local siempre está permitida).")
        if a == "unauthorize":
            data = U.load(CFG, {"targets": []})
            data["targets"] = [x for x in data["targets"] if x != _host(t).lower()]
            U.save(CFG, data)
            return f"{t} quitado de la lista."
        fn = {"dns": lambda: dns(_host(t)), "whois": lambda: whois(_host(t)), "subdomains": lambda: subdomains(_host(t)),
              "headers": lambda: headers(t), "ssl": lambda: ssl_check(t), "cve": lambda: cve(args.get("query") or t),
              "network": network, "scan_network": network, "scan_ports": lambda: scan_ports(t),
              "wifi_audit": wifi_audit, "password": lambda: password(args), "hash": lambda: hash_tool(args)}.get(a)
        if not fn:
            return ("Acciones: dns, whois, subdomains, headers, ssl, cve, network, scan_ports, wifi_audit, password, "
                    "hash, authorize, scope, unauthorize.")
        if a in ("dns", "whois", "subdomains", "headers", "ssl", "scan_ports") and not t:
            return "Dime el dominio, web o IP."
        return fn()
    except PermissionError as e:
        return str(e)
