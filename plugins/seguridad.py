"""Ciberseguridad defensiva para TUS equipos y redes."""
import hashlib
import ipaddress
import socket
import subprocess
import os
from concurrent.futures import ThreadPoolExecutor
import requests
from core.tools import tool

PUERTOS_COMUNES = [21, 22, 23, 25, 53, 80, 110, 135, 139, 143, 443, 445, 993, 995, 1433, 1900,
                   3000, 3306, 3389, 5000, 5432, 5900, 6379, 7777, 8000, 8080, 8443, 8888, 11434, 27017]


def _privada(host):
    try:
        ip = ipaddress.ip_address(socket.gethostbyname(host))
        return ip.is_private or ip.is_loopback
    except Exception:
        return False


@tool("Escanea puertos abiertos de un equipo de TU red local o tuyo (lista separada por comas o 'comunes'). "
      "Para IPs públicas pide propio=true (solo servidores de Ouail, p.ej. el VPS).")
def escanear_puertos(host: str = "127.0.0.1", puertos: str = "comunes", propio: bool = False):
    if not _privada(host) and not propio:
        return "Solo escaneo redes locales o servidores tuyos. Si es tu VPS, repite con propio=true."
    lista = PUERTOS_COMUNES if puertos == "comunes" else [int(x) for x in puertos.split(",")]

    def check(p):
        with socket.socket() as s:
            s.settimeout(0.6)
            return p if s.connect_ex((host, p)) == 0 else None
    with ThreadPoolExecutor(64) as ex:
        abiertos = [p for p in ex.map(check, lista) if p]
    return f"{host}: abiertos {abiertos or 'ninguno'} de {len(lista)} comprobados."


@tool("Lista las conexiones de red activas del PC y qué programa las abre (detecta cosas raras).")
def conexiones_activas():
    import psutil
    filas = []
    for c in psutil.net_connections(kind="inet"):
        if c.status not in ("ESTABLISHED", "LISTEN"):
            continue
        try:
            nombre = psutil.Process(c.pid).name() if c.pid else "?"
        except Exception:
            nombre = "?"
        remoto = f"{c.raddr.ip}:{c.raddr.port}" if c.raddr else "-"
        filas.append(f"{c.status:11} {nombre:25} {c.laddr.ip}:{c.laddr.port} -> {remoto}")
    return "\n".join(sorted(filas)[:150]) or "Nada."


@tool("Comprueba si una contraseña ha aparecido en filtraciones (HaveIBeenPwned, k-anonimato: "
      "la contraseña nunca sale del PC).")
def contrasena_filtrada(contrasena: str):
    h = hashlib.sha1(contrasena.encode()).hexdigest().upper()
    r = requests.get(f"https://api.pwnedpasswords.com/range/{h[:5]}", timeout=15)
    for line in r.text.splitlines():
        suf, n = line.split(":")
        if suf == h[5:]:
            return f"⚠️ Filtrada {n} veces. Cámbiala ya."
    return "No aparece en filtraciones conocidas."


@tool("Calcula el hash SHA-256 de un archivo (para verificar integridad o buscarlo en VirusTotal).")
def hash_archivo(ruta: str):
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


@tool("Revisión rápida de seguridad de Windows: Defender, firewall, programas de inicio y actualizaciones.")
def chequeo_seguridad():
    if os.name != "nt":
        return "Solo disponible en Windows."
    cmds = {
        "Defender": "Get-MpComputerStatus | Select AntivirusEnabled,RealTimeProtectionEnabled,AntivirusSignatureAge | Format-List",
        "Firewall": "Get-NetFirewallProfile | Select Name,Enabled | Format-Table -AutoSize",
        "Inicio": "Get-CimInstance Win32_StartupCommand | Select Name,Command | Format-Table -AutoSize",
        "Últimos parches": "Get-HotFix | Sort InstalledOn -Desc | Select -First 3 HotFixID,InstalledOn | Format-Table",
    }
    out = []
    for k, c in cmds.items():
        p = subprocess.run(["powershell", "-NoProfile", "-Command", c], capture_output=True, text=True, timeout=60)
        out.append(f"== {k} ==\n{p.stdout.strip()}")
    return "\n".join(out)
