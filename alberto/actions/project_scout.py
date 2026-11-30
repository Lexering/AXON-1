"""
project_scout.py — Alberto revisa lo que tienes en pantalla (ChatGPT, Claude, Notion, GitHub, un PDF…),
te hace un PDF con todo lo que ve, y si se lo pides ejecuta el proyecto él solo y te da un análisis.

  review   «Alberto, revisa el proyecto que tengo en pantalla»  (pages=N para que baje y lea N pantallas)
           -> PDF con resumen, objetivo, estado, tecnologías, código encontrado, pasos y lo que falta
           -> guarda el código que ve en Documentos\\Alberto\\Proyectos\\<nombre>
  run      «Alberto, ejecuta ese proyecto»  -> completa lo que falte, lo ejecuta, arregla errores y te analiza
           el resultado (también en PDF)
  last     qué fue lo último que revisó
Solo mira la pantalla cuando se lo pides. Usa tu clave de Gemini.
"""
from __future__ import annotations

import io
import json
import time
from pathlib import Path

from actions import suite_util as U

LAST = "project_scout_last.json"

EXTRACT = """Estas imágenes son capturas seguidas de la pantalla del usuario (puede ser una conversación de ChatGPT,
Claude u otra IA, un repositorio, un documento o una web) donde hay un PROYECTO. Léelo todo con cuidado.
{focus}
Devuelve SOLO JSON:
{{"name": "nombre_corto_del_proyecto", "source": "dónde está (ChatGPT, GitHub, Notion…)",
  "summary": "qué es el proyecto en 3-5 frases", "goal": "objetivo final",
  "status": "en qué punto está (qué está hecho y qué no)", "tech": ["tecnologías"],
  "key_points": ["ideas, decisiones y datos importantes que aparecen"],
  "files": [{{"path": "ruta/archivo.ext", "content": "código COMPLETO tal como aparece en pantalla"}}],
  "steps": ["pasos para terminarlo y ponerlo en marcha"], "missing": ["lo que falta o no se ve"],
  "risks": ["problemas o riesgos que detectes"], "run": "comando para ejecutarlo si se puede deducir",
  "runnable": true}}
Copia el código EXACTO que se vea (no lo inventes). Si no hay código, "files" vacío."""


def capture(pages: int = 1, scroll: int = -10) -> list[bytes]:
    """Captura la pantalla; si pages>1 baja la rueda entre capturas para leer todo."""
    import mss
    from PIL import Image
    shots, prev = [], None
    with mss.mss() as sct:
        mon = sct.monitors[1]
        for i in range(max(1, min(int(pages), 15))):
            raw = sct.grab(mon)
            img = Image.frombytes("RGB", raw.size, raw.rgb)
            img.thumbnail((1920, 1920))
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=82)
            data = buf.getvalue()
            if data != prev:
                shots.append(data)
            prev = data
            if i < pages - 1:
                try:
                    import pyautogui
                    pyautogui.moveTo(mon["left"] + mon["width"] // 2, mon["top"] + mon["height"] // 2)
                    pyautogui.scroll(scroll * 60)
                except Exception:
                    break
                time.sleep(0.9)
    return shots


def review(pages: int = 1, focus: str = "") -> dict:
    from google.genai import types
    shots = capture(pages)
    parts = [types.Part.from_bytes(data=s, mime_type="image/jpeg") for s in shots]
    data = U.ai_json(parts + [EXTRACT.format(focus=f"El usuario dice: «{focus}»" if focus else "")])
    from actions.code_studio import projects_dir, write_files, _slug, _save_meta
    d = projects_dir() / _slug(data.get("name") or "proyecto_pantalla")
    if d.exists():
        d = d.with_name(d.name + "_" + U.stamp())
    d.mkdir(parents=True)
    n = write_files(d, data.get("files"))
    _save_meta(d, {"name": data.get("name"), "summary": data.get("summary"), "description": data.get("goal") or data.get("summary"),
                   "run": data.get("run"), "language": "", "from_screen": True, "files": n})
    shots_dir = d / "_capturas"
    shots_dir.mkdir()
    imgs = []
    for i, s in enumerate(shots, 1):
        p = shots_dir / f"pantalla_{i}.jpg"
        p.write_bytes(s)
        imgs.append(str(p))
    secs = [
        {"heading": "Resumen", "paragraphs": [data.get("summary", ""), f"Objetivo: {data.get('goal', '')}"], "bullets": []},
        {"heading": "Estado actual", "paragraphs": [data.get("status", "")], "bullets": []},
        {"heading": "Tecnologías", "paragraphs": [], "bullets": data.get("tech") or []},
        {"heading": "Puntos clave", "paragraphs": [], "bullets": data.get("key_points") or []},
        {"heading": "Código encontrado", "paragraphs": [f"{n} archivos guardados en {d}"],
         "bullets": [f"{f.get('path')} ({len(f.get('content') or '')} caracteres)" for f in data.get("files") or []]},
        {"heading": "Pasos para terminarlo", "paragraphs": [], "bullets": data.get("steps") or []},
        {"heading": "Lo que falta", "paragraphs": [], "bullets": data.get("missing") or []},
        {"heading": "Riesgos", "paragraphs": [], "bullets": data.get("risks") or []},
    ]
    for i, img in enumerate(imgs[:4], 1):
        secs.append({"heading": f"Captura {i}", "paragraphs": [], "bullets": [], "image": img})
    pdf = U.pdf({"title": f"Proyecto: {data.get('name', 'sin nombre')}",
                 "subtitle": f"Revisado de la pantalla ({data.get('source', '?')}) · {time.strftime('%d/%m/%Y %H:%M')}",
                 "sections": secs}, "Proyectos", f"Revision {d.name}")
    U.save(LAST, {"dir": str(d), "pdf": str(pdf), "name": data.get("name"), "time": time.time(),
                  "runnable": data.get("runnable", True), "goal": data.get("goal")})
    return {"dir": d, "pdf": pdf, "data": data, "files": n}


def run_last(extra: str = "") -> str:
    last = U.load(LAST)
    if not last.get("dir") or not Path(last["dir"]).exists():
        return "Primero tengo que revisar un proyecto en pantalla («Alberto, revisa el proyecto que tengo en pantalla»)."
    from actions import code_studio as C
    d = Path(last["dir"])
    meta = C._meta(d)
    # si falta código, lo completa a partir de lo que vio
    if meta.get("files", 0) == 0 or extra:
        patch = U.ai_json(
            f"Completa este proyecto para que se pueda ejecutar. Objetivo: {last.get('goal')}\n{extra}\n\n"
            f"ARCHIVOS ACTUALES:\n{C.read_files(d) or '(ninguno)'}\n\n{C.SPEC}")
        C.write_files(d, patch.get("files"))
        if patch.get("requirements"):
            (d / "requirements.txt").write_text("\n".join(patch["requirements"]) + "\n", encoding="utf-8")
        meta.update({k: patch.get(k) for k in ("run", "language", "is_server") if patch.get(k) is not None})
        C._save_meta(d, meta)
    res, hist = C.fix(d, goal=last.get("goal", ""))
    analysis = U.ai_json(
        f"Analiza la ejecución de este proyecto para el usuario. Objetivo: {last.get('goal')}\n"
        f"Intentos de arreglo: {hist}\nResultado final ({'OK' if res['ok'] else 'FALLO'}):\n{res['output'][-3000:]}\n\n"
        f"Código:\n{C.read_files(d, 60_000)}\n\n"
        'Devuelve SOLO JSON: {"spoken": "2-3 frases para decir en voz alta", "title": "Análisis de ejecución: <proyecto>",'
        ' "sections": [{"heading": "Resultado", "paragraphs": ["..."], "bullets": []},'
        ' {"heading": "Qué funciona", "paragraphs": [], "bullets": []},'
        ' {"heading": "Problemas", "paragraphs": [], "bullets": []},'
        ' {"heading": "Siguientes pasos", "paragraphs": [], "bullets": []}]}')
    pdf = U.pdf(analysis, "Proyectos", f"Analisis ejecucion {d.name}")
    U.open_path(pdf)
    U.telegram_file(pdf, f"Análisis de ejecución: {d.name}")
    return f"{analysis.get('spoken', '')} {' '.join(hist)} Informe: {pdf.name}"


def tool(args: dict, jarvis=None) -> str:
    a = (args.get("action") or "review").lower()
    if a == "review":
        try:
            if jarvis is not None and getattr(jarvis, "ui", None):
                jarvis.ui.write_log("SYS: Revisando la pantalla…")
        except Exception:
            pass
        r = review(int(args.get("pages") or 1), args.get("focus", ""))
        U.open_path(r["pdf"])
        U.telegram_file(r["pdf"], f"Proyecto revisado: {r['data'].get('name')}")
        d = r["data"]
        return (f"He revisado «{d.get('name')}»: {d.get('summary', '')} Estado: {d.get('status', '')} "
                f"He guardado {r['files']} archivos de código y el PDF {r['pdf'].name}. "
                "Si quieres, dime «ejecútalo» y me pongo con él.")
    if a == "run":
        return run_last(args.get("instructions", ""))
    if a == "last":
        last = U.load(LAST)
        return f"Lo último que revisé fue «{last.get('name')}» ({last.get('pdf')})." if last else "Aún no he revisado nada."
    return "Acciones: review, run, last."
