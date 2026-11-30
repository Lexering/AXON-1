"""
automation_kit.py — Automatizaciones de A.L.B.E.R.T.O (gratis, en local).

  routine_add    rutina programada: «todos los días a las 9 dame el resumen del correo», «cada lunes a las
                 8 haz el informe de los bots», «cada 30 minutos mira si mi web funciona»
                 -> a esa hora Alberto recibe la orden como si se la dijeras tú
  routine_list / routine_remove / routine_run
  organize       ordena una carpeta por tipos (Descargas por defecto): Imágenes, Documentos, Vídeos…
  rename         renombrado en lote (prefijo + número, o reemplazar texto)
  backup         copia de seguridad comprimida de una carpeta (con fecha)
  clean          busca archivos duplicados o muy grandes en una carpeta (no borra nada sin permiso)
  run_at         abrir un programa o script a una hora
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import threading
import time
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

from actions import suite_util as U

CFG = "automations.json"
_started = False
_jarvis = None
DAYS = {"lunes": 0, "martes": 1, "miercoles": 2, "miércoles": 2, "jueves": 3, "viernes": 4, "sabado": 5,
        "sábado": 5, "domingo": 6, "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4,
        "saturday": 5, "sunday": 6}
TYPES = {"Imágenes": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".bmp", ".svg"},
         "Documentos": {".pdf", ".doc", ".docx", ".txt", ".odt", ".rtf", ".md", ".pages"},
         "Hojas de cálculo": {".xls", ".xlsx", ".csv", ".ods", ".numbers"},
         "Presentaciones": {".ppt", ".pptx", ".odp", ".key"},
         "Vídeos": {".mp4", ".mov", ".avi", ".mkv", ".webm"}, "Música": {".mp3", ".wav", ".flac", ".m4a", ".ogg"},
         "Comprimidos": {".zip", ".rar", ".7z", ".tar", ".gz"}, "Programas": {".exe", ".msi", ".dmg", ".apk"},
         "Código": {".py", ".js", ".ts", ".html", ".css", ".json", ".java", ".cpp", ".c", ".cs", ".php", ".sql"}}


def _folder(ref: str | None, default: str = "Downloads") -> Path:
    if ref:
        p = Path(ref).expanduser()
        if p.exists():
            return p
        try:
            from actions.documents import known_folder
            kp = known_folder(ref)
            if kp.exists():
                return kp
        except Exception:
            pass
    try:
        from actions.documents import known_folder
        return known_folder(default)
    except Exception:
        return Path.home() / default


# ───────────── rutinas ─────────────
def parse_schedule(text: str) -> dict:
    """Entiende «a las 9», «cada día a las 21:30», «cada lunes a las 8», «cada 30 minutos», «cada 2 horas»."""
    t = text.lower()
    m = re.search(r"cada\s+(\d+)\s*(min|minuto|minutos|h|hora|horas)", t)
    if m:
        n = int(m.group(1))
        return {"every_min": n * (60 if m.group(2).startswith("h") else 1)}
    m = re.search(r"(\d{1,2})(?::|\.|h)?(\d{2})?\s*(am|pm|de la tarde|de la noche|de la mañana)?", t)
    if not m:
        raise ValueError("No entiendo la hora. Ej.: «cada día a las 9:30» o «cada 15 minutos».")
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    if m.group(3) in ("pm", "de la tarde", "de la noche") and h < 12:
        h += 12
    days = sorted({v for k, v in DAYS.items() if k in t})
    if "fin de semana" in t or "fines de semana" in t:
        days = [5, 6]
    if "laborable" in t or "entre semana" in t:
        days = [0, 1, 2, 3, 4]
    return {"time": f"{h:02d}:{mi:02d}", "days": days or list(range(7))}


def _due(r: dict, now: datetime) -> bool:
    last = r.get("last_run", 0)
    if r.get("every_min"):
        return time.time() - last >= r["every_min"] * 60
    if now.weekday() not in r.get("days", range(7)) or now.strftime("%H:%M") != r.get("time"):
        return False
    return time.time() - last > 120


def _fire(r: dict):
    cmd = r["command"]
    if r.get("program"):
        try:
            subprocess.Popen(cmd, shell=True, creationflags=U.no_window())
        except Exception as e:
            U.notify(f"Rutina «{r['name']}» no pudo abrir {cmd}: {e}")
        return
    if _jarvis is not None and hasattr(_jarvis, "_on_text_command"):
        _jarvis._on_text_command(f"[SISTEMA — rutina programada «{r['name']}». Hazlo ahora sin preguntar y "
                                 f"dime el resultado en una frase] {cmd}")
    else:
        U.notify(f"Rutina «{r['name']}»: {cmd}")


def start(jarvis=None, log=print):
    global _started, _jarvis
    _jarvis = jarvis or _jarvis
    if _started:
        return
    _started = True

    def loop():
        time.sleep(30)
        while True:
            try:
                data = U.load(CFG, {"routines": []})
                now, changed = datetime.now(), False
                for r in data.get("routines", []):
                    if r.get("enabled", True) and _due(r, now):
                        r["last_run"] = time.time()
                        changed = True
                        threading.Thread(target=_fire, args=(r,), daemon=True).start()
                if changed:
                    U.save(CFG, data)
            except Exception as e:
                print(f"[ALBERTO] Rutinas: {e}")
            time.sleep(20)

    threading.Thread(target=loop, daemon=True, name="routines").start()


# ───────────── archivos ─────────────
def organize(folder: Path) -> str:
    moved = 0
    for p in folder.iterdir():
        if not p.is_file() or p.name.startswith("."):
            continue
        dest = next((k for k, v in TYPES.items() if p.suffix.lower() in v), "Otros")
        d = folder / dest
        d.mkdir(exist_ok=True)
        target = d / p.name
        i = 1
        while target.exists():
            target = d / f"{p.stem} ({i}){p.suffix}"
            i += 1
        shutil.move(str(p), str(target))
        moved += 1
    return f"He ordenado {moved} archivos de {folder} en carpetas por tipo."


def rename(folder: Path, prefix: str = "", find: str = "", replace: str = "", ext: str = "") -> str:
    files = sorted([p for p in folder.iterdir() if p.is_file() and (not ext or p.suffix.lower() == "." + ext.lower().strip("."))])
    n = 0
    for i, p in enumerate(files, 1):
        new = p.name.replace(find, replace) if find else f"{prefix or 'archivo'}_{i:03d}{p.suffix}"
        if new != p.name and not (folder / new).exists():
            p.rename(folder / new)
            n += 1
    return f"{n} archivos renombrados en {folder}."


def backup(folder: Path) -> str:
    out = U.out_dir("Copias de seguridad") / f"{folder.name}_{U.stamp()}.zip"
    skip = {"node_modules", ".venv", "venv", "__pycache__", ".git"}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in folder.rglob("*"):
            if p.is_file() and not any(s in p.parts for s in skip):
                z.write(p, p.relative_to(folder))
    return f"Copia hecha: {out} ({out.stat().st_size / 1e6:.1f} MB)."


def clean(folder: Path) -> str:
    hashes, dups, big = {}, [], []
    for p in folder.rglob("*"):
        if not p.is_file():
            continue
        size = p.stat().st_size
        if size > 500e6:
            big.append(f"{p.name} ({size / 1e9:.1f} GB)")
        if size < 50e6:
            h = hashlib.md5(p.read_bytes()).hexdigest()
            if h in hashes:
                dups.append(f"{p.name} = {hashes[h].name}")
            else:
                hashes[h] = p
    return (f"Duplicados: {len(dups)}" + (f" (p. ej. {'; '.join(dups[:5])})" if dups else "") +
            f". Archivos muy grandes: {', '.join(big[:5]) or 'ninguno'}. No he borrado nada.")


def tool(args: dict, jarvis=None) -> str:
    global _jarvis
    _jarvis = jarvis or _jarvis
    a = (args.get("action") or "routine_list").lower()
    data = U.load(CFG, {"routines": []})
    if a == "routine_add":
        cmd = args.get("command") or ""
        when = args.get("when") or ""
        if not (cmd and when):
            return "Dime qué tengo que hacer y cuándo (p. ej. «cada día a las 9»)."
        try:
            sch = parse_schedule(when)
        except ValueError as e:
            return str(e)
        r = {"id": int(time.time()), "name": args.get("name") or cmd[:40], "command": cmd, "when": when,
             "program": bool(args.get("program")), "enabled": True, "last_run": time.time() if sch.get("every_min") else 0, **sch}
        data["routines"].append(r)
        U.save(CFG, data)
        return f"Rutina creada: «{r['name']}» — {when}."
    if a == "routine_list":
        rs = data.get("routines", [])
        return "\n".join(f"#{i} {r['name']} — {r['when']}{'' if r.get('enabled', True) else ' (pausada)'}"
                         for i, r in enumerate(rs, 1)) or "No tienes rutinas."
    if a in ("routine_remove", "routine_run", "routine_pause", "routine_resume"):
        ref = str(args.get("name") or "").lower()
        rs = data.get("routines", [])
        r = next((x for i, x in enumerate(rs, 1) if ref == str(i) or (ref and ref in x["name"].lower())), None)
        if not r:
            return "No encuentro esa rutina."
        if a == "routine_remove":
            rs.remove(r)
        elif a == "routine_run":
            threading.Thread(target=_fire, args=(r,), daemon=True).start()
        else:
            r["enabled"] = a == "routine_resume"
        U.save(CFG, data)
        return {"routine_remove": "Rutina borrada.", "routine_run": "Ejecutándola ahora.",
                "routine_pause": "Rutina pausada.", "routine_resume": "Rutina reanudada."}[a]
    if a == "run_at":
        return tool({"action": "routine_add", "command": args.get("command"), "when": args.get("when"),
                     "program": True, "name": args.get("name")}, jarvis)
    if a == "organize":
        return organize(_folder(args.get("folder")))
    if a == "rename":
        return rename(_folder(args.get("folder")), args.get("prefix", ""), args.get("find", ""),
                      args.get("replace", ""), args.get("ext", ""))
    if a == "backup":
        return backup(_folder(args.get("folder"), "Documents"))
    if a == "clean":
        return clean(_folder(args.get("folder")))
    return "Acciones: routine_add, routine_list, routine_remove, routine_run, routine_pause, routine_resume, run_at, organize, rename, backup, clean."
