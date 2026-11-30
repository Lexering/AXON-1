"""
code_studio.py — Alberto programa: crea proyectos completos, los ejecuta y arregla los errores solo.

  create   «Alberto, créame una app que…» -> escribe todos los archivos en Documentos\\Alberto\\Proyectos\\<nombre>
  run      ejecuta un proyecto (instala lo que necesite en su propio entorno) y te dice qué ha pasado
  fix      lo ejecuta y, si falla, lee el error, corrige el código y vuelve a probar (hasta 4 intentos)
  improve  añade una función o cambia algo de un proyecto existente
  review   revisa el código de una carpeta y te da un informe PDF (errores, seguridad, mejoras)
  open     abre el proyecto en VS Code (o en el explorador)
  list     tus proyectos
Usa tu clave de Gemini (gratis). Los proyectos se ejecutan en su carpeta, con su propio entorno de Python.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from actions import suite_util as U

MAX_FILES_CHARS = 180_000
RUN_TIMEOUT = 120


def projects_dir() -> Path:
    return U.out_dir("Proyectos")


def _slug(name: str) -> str:
    s = re.sub(r"[^\w\- ]", "", name or "proyecto", flags=re.UNICODE).strip().replace(" ", "_")
    return s[:50] or "proyecto"


def find_project(ref: str | None) -> Path | None:
    if ref:
        p = Path(ref).expanduser()
        if p.is_dir():
            return p
    root = projects_dir()
    dirs = sorted([d for d in root.iterdir() if d.is_dir()], key=lambda d: d.stat().st_mtime, reverse=True)
    if not ref:
        return dirs[0] if dirs else None
    low = ref.lower().replace(" ", "_")
    for d in dirs:
        if low in d.name.lower():
            return d
    return None


def _meta(d: Path) -> dict:
    try:
        return json.loads((d / ".alberto.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_meta(d: Path, meta: dict):
    (d / ".alberto.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")


def read_files(d: Path, limit: int = MAX_FILES_CHARS) -> str:
    out, total = [], 0
    skip = {".venv", "venv", "node_modules", "__pycache__", ".git", "dist", "build"}
    for p in sorted(d.rglob("*")):
        if not p.is_file() or any(x in p.parts for x in skip) or p.name == ".alberto.json":
            continue
        if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".zip", ".exe", ".dll", ".pyc",
                                ".db", ".sqlite", ".mp3", ".mp4", ".woff", ".woff2", ".ttf"}:
            continue
        try:
            txt = p.read_text(encoding="utf-8")
        except Exception:
            continue
        chunk = f"\n=== {p.relative_to(d).as_posix()} ===\n{txt}"
        if total + len(chunk) > limit:
            out.append(f"\n=== {p.relative_to(d).as_posix()} === (omitido por tamaño)")
            continue
        out.append(chunk)
        total += len(chunk)
    return "".join(out)


def write_files(d: Path, files: list[dict]) -> int:
    n = 0
    for f in files or []:
        rel = str(f.get("path") or "").replace("\\", "/").lstrip("/")
        if not rel or ".." in rel.split("/"):
            continue
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f.get("content") or "", encoding="utf-8")
        n += 1
    return n


SPEC = """Devuelve SOLO JSON con esta forma:
{"name": "nombre_corto_sin_espacios", "language": "python|node|html|otro",
 "summary": "qué hace, en una frase",
 "files": [{"path": "ruta/relativa.ext", "content": "contenido COMPLETO del archivo"}],
 "requirements": ["paquetes pip o npm necesarios"],
 "run": "comando para ejecutarlo desde la carpeta del proyecto (p. ej. python main.py)",
 "is_server": false,
 "how_to_use": "cómo se usa, en 2-3 frases"}
Reglas: código completo y funcional, sin «...» ni partes por rellenar; comentarios breves en español;
nada que borre archivos fuera de su carpeta ni que necesite claves de pago; si hace falta una clave,
léela de un archivo config.json y explica cómo ponerla. Si es Python, que funcione en Windows."""


def create(description: str, name: str = "") -> tuple[Path, dict]:
    spec = U.ai_json(f"Eres un programador experto. Crea este proyecto:\n«{description}»\n\n{SPEC}")
    d = projects_dir() / _slug(name or spec.get("name") or "proyecto")
    if d.exists():
        d = d.with_name(d.name + "_" + U.stamp())
    d.mkdir(parents=True)
    n = write_files(d, spec.get("files"))
    if spec.get("requirements") and spec.get("language", "python") == "python":
        (d / "requirements.txt").write_text("\n".join(spec["requirements"]) + "\n", encoding="utf-8")
    meta = {k: spec.get(k) for k in ("name", "language", "summary", "requirements", "run", "is_server", "how_to_use")}
    meta.update({"description": description, "created": time.strftime("%Y-%m-%d %H:%M"), "files": n})
    _save_meta(d, meta)
    return d, meta


# ───────────── ejecutar ─────────────
def _venv_python(d: Path) -> str:
    vp = d / ".venv" / ("Scripts" if os.name == "nt" else "bin") / ("python.exe" if os.name == "nt" else "python")
    if not vp.exists():
        subprocess.run([U.python_exe(), "-m", "venv", str(d / ".venv")], capture_output=True,
                       creationflags=U.no_window(), timeout=300)
    return str(vp) if vp.exists() else U.python_exe()


def prepare(d: Path, meta: dict) -> str:
    lang = (meta.get("language") or "").lower()
    if (d / "requirements.txt").exists():
        py = _venv_python(d)
        r = subprocess.run([py, "-m", "pip", "install", "-q", "-r", "requirements.txt"], cwd=d, capture_output=True,
                           text=True, creationflags=U.no_window(), timeout=1200)
        if r.returncode != 0:
            return "Error instalando paquetes:\n" + (r.stderr or r.stdout)[-1500:]
    if (lang == "node" or (d / "package.json").exists()) and shutil.which("npm"):
        r = subprocess.run("npm install", cwd=d, shell=True, capture_output=True, text=True,
                           creationflags=U.no_window(), timeout=1200)
        if r.returncode != 0:
            return "Error en npm install:\n" + (r.stderr or r.stdout)[-1500:]
    return ""


def _command(d: Path, meta: dict) -> str:
    cmd = meta.get("run") or ""
    if not cmd:
        for f in ("main.py", "app.py", "run.py", "index.js", "server.js", "index.html"):
            if (d / f).exists():
                cmd = {"py": "python", "js": "node", "html": "start"}[f.split(".")[-1]] + " " + f
                break
    if cmd.startswith(("python ", "python3 ", "py ")) and (d / "requirements.txt").exists():
        cmd = f'"{_venv_python(d)}" ' + cmd.split(" ", 1)[1]
    elif cmd.startswith(("python ", "python3 ", "py ")):
        cmd = f'"{U.python_exe()}" ' + cmd.split(" ", 1)[1]
    return cmd


def run(d: Path, timeout: int = RUN_TIMEOUT) -> dict:
    meta = _meta(d)
    err = prepare(d, meta)
    if err:
        return {"ok": False, "output": err, "cmd": "instalación"}
    cmd = _command(d, meta)
    if not cmd:
        return {"ok": False, "output": "No sé cómo ejecutar este proyecto (no hay main.py, app.py, index.js…).", "cmd": ""}
    if cmd.startswith("start ") or cmd.endswith(".html"):
        U.open_path(d / cmd.split()[-1])
        return {"ok": True, "output": "Abierto en el navegador.", "cmd": cmd}
    log = d / "alberto_run.log"
    if meta.get("is_server"):
        f = open(log, "w", encoding="utf-8")
        p = subprocess.Popen(cmd, cwd=d, shell=True, stdout=f, stderr=subprocess.STDOUT, creationflags=U.no_window())
        time.sleep(8)
        out = log.read_text(encoding="utf-8", errors="ignore")[-3000:]
        alive = p.poll() is None
        return {"ok": alive and "Traceback" not in out, "output": out or "(arrancado, sin salida todavía)",
                "cmd": cmd, "pid": p.pid if alive else None}
    try:
        r = subprocess.run(cmd, cwd=d, shell=True, capture_output=True, text=True, timeout=timeout,
                           creationflags=U.no_window(), encoding="utf-8", errors="ignore")
        out = (r.stdout or "") + ("\n" + r.stderr if r.stderr else "")
        log.write_text(out, encoding="utf-8")
        return {"ok": r.returncode == 0, "output": out[-4000:] or "(sin salida)", "cmd": cmd, "code": r.returncode}
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or b"").decode("utf-8", "ignore") if isinstance(e.stdout, bytes) else (e.stdout or "")
        return {"ok": True, "output": f"Sigue ejecutándose después de {timeout} s (puede ser normal si es una app "
                                      f"que se queda abierta).\n{out[-2000:]}", "cmd": cmd, "timeout": True}


def fix(d: Path, attempts: int = 4, goal: str = "") -> tuple[dict, list[str]]:
    history = []
    res = run(d)
    for i in range(attempts):
        if res["ok"]:
            break
        patch = U.ai_json(
            f"Este proyecto falla. Objetivo del proyecto: {_meta(d).get('description') or goal}\n\n"
            f"COMANDO: {res.get('cmd')}\nSALIDA/ERROR:\n{res['output'][-3500:]}\n\nARCHIVOS:\n{read_files(d)}\n\n"
            'Corrige el problema. Devuelve SOLO JSON: {"explanation": "qué fallaba y qué has cambiado", '
            '"files": [{"path": "...", "content": "archivo COMPLETO corregido"}], '
            '"requirements": ["lista completa de paquetes si cambia, si no vacío"], "run": "comando si cambia o vacío"}')
        write_files(d, patch.get("files"))
        meta = _meta(d)
        if patch.get("requirements"):
            (d / "requirements.txt").write_text("\n".join(patch["requirements"]) + "\n", encoding="utf-8")
        if patch.get("run"):
            meta["run"] = patch["run"]
            _save_meta(d, meta)
        history.append(f"Intento {i + 1}: {patch.get('explanation', 'cambios aplicados')}")
        res = run(d)
    return res, history


def improve(d: Path, request: str) -> str:
    patch = U.ai_json(
        f"Modifica este proyecto según la petición: «{request}»\n\nARCHIVOS:\n{read_files(d)}\n\n"
        'Devuelve SOLO JSON: {"explanation": "...", "files": [{"path": "...", "content": "archivo COMPLETO"}], '
        '"requirements": [], "run": ""}')
    n = write_files(d, patch.get("files"))
    if patch.get("requirements"):
        (d / "requirements.txt").write_text("\n".join(patch["requirements"]) + "\n", encoding="utf-8")
    return f"{n} archivos cambiados. {patch.get('explanation', '')}"


def review(d: Path) -> Path:
    data = U.ai_json(
        f"Revisa este código como un ingeniero sénior.\n\nARCHIVOS:\n{read_files(d)}\n\n"
        'Devuelve SOLO JSON: {"title": "Revisión de código: <proyecto>", "subtitle": "...", "sections": ['
        '{"heading": "Qué hace", "paragraphs": ["..."], "bullets": []},'
        '{"heading": "Errores y fallos probables", "paragraphs": [], "bullets": ["archivo: problema -> solución"]},'
        '{"heading": "Seguridad", "paragraphs": [], "bullets": ["..."]},'
        '{"heading": "Rendimiento y calidad", "paragraphs": [], "bullets": ["..."]},'
        '{"heading": "Siguientes pasos recomendados", "paragraphs": [], "bullets": ["..."]}]}')
    return U.pdf(data, "Proyectos", f"Revision {d.name}")


def open_project(d: Path):
    code = shutil.which("code")
    if code:
        subprocess.Popen([code, str(d)], creationflags=U.no_window())
    else:
        U.open_path(d)


def _say_result(res: dict) -> str:
    out = res["output"].strip()
    tail = out[-600:] if out else ""
    return ("Funciona ✅. " if res["ok"] else "Ha fallado ❌. ") + (f"Salida: {tail}" if tail else "")


def tool(args: dict, jarvis=None) -> str:
    a = (args.get("action") or "create").lower()
    if a == "create":
        desc = args.get("description") or args.get("request") or ""
        if not desc:
            return "Dime qué quieres que programe."
        d, meta = create(desc, args.get("name", ""))
        msg = f"Proyecto «{d.name}» creado con {meta['files']} archivos en {d}. {meta.get('summary') or ''}"
        if args.get("run", True) not in (False, "false", "no"):
            res, hist = fix(d)
            msg += (" " + " ".join(hist) if hist else "") + " " + _say_result(res)
        open_project(d)
        return msg + (f" Cómo se usa: {meta['how_to_use']}" if meta.get("how_to_use") else "")
    if a == "list":
        ds = sorted([x for x in projects_dir().iterdir() if x.is_dir()], key=lambda x: -x.stat().st_mtime)[:15]
        return "Tus proyectos: " + ", ".join(x.name for x in ds) if ds else "Aún no hay proyectos."
    d = find_project(args.get("project") or args.get("path"))
    if not d:
        return "No encuentro ese proyecto. Dime su nombre o la carpeta."
    if a == "run":
        return _say_result(run(d, int(args.get("timeout") or RUN_TIMEOUT)))
    if a == "fix":
        res, hist = fix(d, goal=args.get("description", ""))
        return " ".join(hist) + " " + _say_result(res) if hist else _say_result(res)
    if a == "improve":
        msg = improve(d, args.get("description") or args.get("request") or "")
        res, hist = fix(d)
        return msg + " " + " ".join(hist) + " " + _say_result(res)
    if a == "review":
        p = review(d)
        U.open_path(p)
        return f"Revisión lista: {p.name}"
    if a == "open":
        open_project(d)
        return f"Abro {d.name}."
    return "Acciones: create, run, fix, improve, review, open, list."
