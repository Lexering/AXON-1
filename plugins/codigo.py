"""Programación: ejecutar scripts, git y crear plugins nuevos para el propio AXON."""
import subprocess
import sys
from pathlib import Path
from core.tools import tool, load_plugins
from core.config import ROOT


@tool("Ejecuta un script de Python y devuelve su salida.")
def ejecutar_python(ruta: str, argumentos: str = "", timeout: int = 120):
    p = subprocess.run([sys.executable, ruta, *argumentos.split()], capture_output=True, text=True,
                       timeout=timeout, encoding="utf-8", errors="replace")
    return f"(código {p.returncode})\n{p.stdout[-3000:]}\n{p.stderr[-2000:]}"


@tool("Ejecuta un comando git en una carpeta (status, pull, log -5, diff...).")
def git(carpeta: str, comando: str):
    p = subprocess.run(["git", *comando.split()], cwd=carpeta, capture_output=True, text=True, timeout=120)
    return (p.stdout + p.stderr).strip()[-4000:] or "(sin salida)"


@tool("Crea una herramienta NUEVA para AXON: escribe plugins/<nombre>.py (código Python con "
      "'from core.tools import tool' y funciones decoradas con @tool(\"descripción\")) y la carga al momento.")
def crear_plugin(nombre: str, codigo: str):
    nombre = "".join(c for c in nombre if c.isalnum() or c == "_").lower()
    compile(codigo, nombre, "exec")
    path = ROOT / "plugins" / f"{nombre}.py"
    path.write_text(codigo, encoding="utf-8")
    errs = load_plugins()
    if str(path) in errs:
        path.unlink()
        return f"El plugin no carga: {errs[str(path)]}"
    return f"Plugin {nombre} creado y cargado."


@tool("Mira ahora mismo si hay versión nueva de AXON en GitHub y se actualiza (sin esperar al chequeo automático).")
def actualizar_axon():
    from core import updater
    return updater.check_now()


@tool("Versión actual de AXON: commit, fecha y últimos cambios.")
def version_axon():
    from core import updater
    if not updater.is_repo():
        return "Sin conectar a GitHub."
    return updater.git("log", "-5", "--pretty=%h %ad %s", "--date=short")[1]


@tool("Sube a GitHub los cambios que AXON tenga en local (p.ej. plugins creados por él) con un mensaje.")
def subir_cambios_axon(mensaje: str):
    from core import updater
    updater.git("add", "-A")
    updater.git("-c", "user.name=AXON", "-c", "user.email=axon@local", "commit", "-m", mensaje)
    return updater.git("push")[1] or "Subido."
