"""
doc_analyst.py — Resumen + análisis de documentos (PDF, Word, Excel, CSV, PowerPoint, TXT, imágenes escaneadas).

  analyze   resumen, puntos clave, análisis (fortalezas, riesgos, incoherencias, cifras), recomendaciones
            y preguntas abiertas -> te lo dice y te deja un PDF
  ask       pregunta concreta sobre el documento («¿qué dice de la fecha de entrega?»)
  compare   compara dos documentos (versiones de un contrato, dos ofertas…)
Busca el archivo por nombre, ruta, «el último descargado» o el que le hayas pasado con «Enviar a → Alberto».
"""
from __future__ import annotations

from pathlib import Path

from actions import suite_util as U

INLINE = 18 * 1024 * 1024

ANALYZE = """Analiza a fondo este documento en español para el usuario. {focus}
Devuelve SOLO JSON:
{{"title": "Análisis: <título del documento>", "spoken": "resumen hablado de 3-4 frases",
  "sections": [
   {{"heading": "Resumen", "paragraphs": ["..."], "bullets": []}},
   {{"heading": "Puntos clave", "paragraphs": [], "bullets": ["..."]}},
   {{"heading": "Cifras, fechas y obligaciones", "paragraphs": [], "bullets": ["..."]}},
   {{"heading": "Análisis: fortalezas", "paragraphs": [], "bullets": ["..."]}},
   {{"heading": "Análisis: riesgos, debilidades e incoherencias", "paragraphs": [], "bullets": ["..."]}},
   {{"heading": "Recomendaciones", "paragraphs": [], "bullets": ["..."]}},
   {{"heading": "Preguntas abiertas", "paragraphs": [], "bullets": ["..."]}}]}}
Omite secciones vacías. Sé concreto y cita la parte del documento cuando sea útil."""


def _find(ref: str | None, jarvis=None) -> Path | None:
    if ref:
        p = Path(ref).expanduser()
        if p.exists():
            return p
    cur = getattr(getattr(jarvis, "ui", None), "current_file", None) if jarvis else None
    if not ref and cur and Path(cur).exists():
        return Path(cur)
    from actions.documents import find_document
    return find_document(ref or "")


def _part(path: Path):
    """Convierte el archivo en algo que Gemini pueda leer."""
    from google.genai import types
    ext = path.suffix.lower()
    if ext in (".pdf", ".png", ".jpg", ".jpeg", ".webp"):
        mime = {"pdf": "application/pdf", "png": "image/png", "webp": "image/webp"}.get(ext[1:], "image/jpeg")
        data = path.read_bytes()
        if len(data) <= INLINE:
            return types.Part.from_bytes(data=data, mime_type=mime)
        from actions.documents import _gemini
        c = _gemini()
        f = c.files.upload(file=str(path))
        import time
        for _ in range(60):
            if str(getattr(f, "state", "ACTIVE")).endswith("ACTIVE"):
                break
            time.sleep(2)
            f = c.files.get(name=f.name)
        return f
    if ext in (".xlsx", ".xls", ".csv"):
        import pandas as pd
        if ext == ".csv":
            sheets = {"datos": pd.read_csv(path)}
        else:
            sheets = pd.read_excel(path, sheet_name=None)
        txt = []
        for name, df in sheets.items():
            txt.append(f"[Hoja {name}] {df.shape[0]} filas × {df.shape[1]} columnas\n"
                       f"{df.head(200).to_csv(index=False)}\nEstadísticas:\n{df.describe(include='all').to_string()[:4000]}")
        return f"DOCUMENTO «{path.name}»:\n" + "\n\n".join(txt)[:800_000]
    from actions.documents import read_text
    text = read_text(path)
    if not text.strip():
        raise RuntimeError("No puedo leer texto de ese documento.")
    return f"DOCUMENTO «{path.name}»:\n{text[:900_000]}"


def analyze(path: Path, focus: str = "") -> tuple[dict, Path]:
    data = U.ai_json([_part(path), ANALYZE.format(focus=f"Céntrate sobre todo en: {focus}." if focus else "")])
    data["subtitle"] = f"Documento original: {path.name}"
    pdf = U.pdf(data, "Analisis", f"Analisis {path.stem}")
    return data, pdf


def tool(args: dict, jarvis=None) -> str:
    a = (args.get("action") or "analyze").lower()
    p = _find(args.get("file"), jarvis)
    if not p:
        return "No encuentro el documento. Dime el nombre, la ruta o pásamelo con «Enviar a → Alberto»."
    if a == "ask":
        q = args.get("question") or "¿De qué trata?"
        return U.ai([_part(p), f"Responde en español, breve y citando el documento: {q}"])
    if a == "compare":
        p2 = _find(args.get("file2"), None)
        if not p2:
            return "¿Con qué otro documento lo comparo?"
        data = U.ai_json([_part(p), _part(p2),
                          'Compara estos dos documentos en español. Devuelve SOLO JSON: {"title": "Comparativa", '
                          '"spoken": "2-3 frases", "sections": [{"heading": "Diferencias importantes", "paragraphs": [], '
                          '"bullets": []}, {"heading": "Qué tiene solo el primero", "paragraphs": [], "bullets": []}, '
                          '{"heading": "Qué tiene solo el segundo", "paragraphs": [], "bullets": []}, '
                          '{"heading": "Cuál conviene y por qué", "paragraphs": [], "bullets": []}]}'])
        pdf = U.pdf(data, "Analisis", f"Comparativa {p.stem} vs {p2.stem}")
        U.open_path(pdf)
        return f"{data.get('spoken', '')} Comparativa en {pdf.name}."
    data, pdf = analyze(p, args.get("focus", ""))
    U.open_path(pdf)
    if args.get("telegram"):
        U.telegram_file(pdf, data.get("title", ""))
    return f"{data.get('spoken', '')} Te he dejado el análisis completo en {pdf.name}."
