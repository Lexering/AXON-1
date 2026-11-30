"""Control del PC: comandos, procesos, info del sistema, archivos."""
import os
import platform
import re
import subprocess
from pathlib import Path
from core.tools import tool
from core import memory

# Comandos que AXON NO ejecuta sin que confirmes ("confirmado": true)
PELIGROSOS = re.compile(
    r"(format\s+[a-z]:|rm\s+-rf|Remove-Item.+-Recurse|del\s+/[sq]|rd\s+/s|rmdir\s+/s|diskpart|"
    r"bcdedit|cipher\s+/w|Clear-Disk|Stop-Computer|Restart-Computer|shutdown|reg\s+delete)", re.I)


@tool("Ejecuta un comando de PowerShell en el PC y devuelve la salida. Los destructivos "
      "(borrar recursivo, formatear, apagar...) exigen confirmado=true tras preguntar a Ouail.")
def powershell(comando: str, confirmado: bool = False, timeout: int = 120):
    if PELIGROSOS.search(comando) and not confirmado:
        return "BLOQUEADO: comando destructivo. Pregunta a Ouail y repite con confirmado=true."
    shell = ["powershell", "-NoProfile", "-Command", comando] if os.name == "nt" else ["bash", "-c", comando]
    p = subprocess.run(shell, capture_output=True, text=True, timeout=timeout,
                       encoding="utf-8", errors="replace")
    out = (p.stdout or "") + (("\n[stderr]\n" + p.stderr) if p.stderr else "")
    return f"(código {p.returncode})\n{out.strip() or '(sin salida)'}"


@tool("Información del sistema: CPU, RAM, disco, uptime y procesos que más consumen.")
def info_sistema():
    import psutil, time
    vm = psutil.virtual_memory()
    disk = psutil.disk_usage(os.path.abspath(os.sep))
    procs = sorted(psutil.process_iter(["name", "memory_percent"]),
                   key=lambda p: p.info["memory_percent"] or 0, reverse=True)[:8]
    top = ", ".join(f"{p.info['name']} {p.info['memory_percent']:.1f}%" for p in procs)
    up = (time.time() - psutil.boot_time()) / 3600
    return (f"{platform.system()} {platform.release()} | CPU {psutil.cpu_percent(1)}% | "
            f"RAM {vm.percent}% de {vm.total // 2**30} GB | Disco {disk.percent}% | "
            f"Encendido {up:.1f} h\nTop RAM: {top}")


@tool("Mata un proceso por nombre o PID.")
def matar_proceso(nombre_o_pid: str):
    import psutil
    n = 0
    for p in psutil.process_iter(["pid", "name"]):
        if str(p.info["pid"]) == nombre_o_pid or (p.info["name"] or "").lower() == nombre_o_pid.lower():
            p.kill(); n += 1
    return f"{n} proceso(s) eliminados."


@tool("Lee un archivo de texto (máx. 6000 caracteres).")
def leer_archivo(ruta: str):
    return Path(ruta).expanduser().read_text(encoding="utf-8", errors="replace")[:6000]


@tool("Escribe (o sobrescribe) un archivo de texto con el contenido dado.")
def escribir_archivo(ruta: str, contenido: str):
    p = Path(ruta).expanduser()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(contenido, encoding="utf-8")
    return f"Escrito {p} ({len(contenido)} caracteres)."


@tool("Lista el contenido de una carpeta.")
def listar_carpeta(ruta: str = "."):
    p = Path(ruta).expanduser()
    items = sorted(p.iterdir(), key=lambda x: (x.is_file(), x.name.lower()))[:200]
    return "\n".join(("📄 " if i.is_file() else "📁 ") + i.name for i in items) or "(vacía)"


@tool("Abre un programa, archivo o URL en el PC.")
def abrir(objetivo: str):
    if os.name == "nt":
        os.startfile(objetivo)  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["xdg-open", objetivo])
    return f"Abierto: {objetivo}"


@tool("Guarda un dato en la memoria permanente de AXON (clave -> valor).")
def recordar(clave: str, valor: str):
    memory.remember(clave, valor)
    return f"Guardado: {clave}"


@tool("Borra un dato de la memoria permanente de AXON.")
def olvidar(clave: str):
    memory.forget(clave)
    return f"Olvidado: {clave}"


@tool("Dice un texto en voz alta por los altavoces del PC con la voz de AXON (la de Alberto, «Charon»).")
def hablar(texto: str):
    from core import tts
    tts.say(texto)
    return "Dicho."


@tool("Estado de los cerebros (modelos de IA): cuáles están listos, en pausa por límite gratis o no existen.")
def estado_cerebros():
    from core import brain
    return brain.estado()
