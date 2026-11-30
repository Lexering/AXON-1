"""
toolbox.py — Caja de herramientas de A.L.B.E.R.T.O (todo gratis).

  ocr             sacar el texto de una foto, captura, PDF escaneado o de la pantalla
  transcribe      pasar a texto un audio o vídeo (notas de voz, reuniones, clases) + resumen
  tts             convertir un texto en audio MP3 con voz natural
  qr              crear un código QR (web, wifi, texto, contacto)
  web_summary     resumir una página web
  youtube         resumir un vídeo de YouTube (por sus subtítulos)
  translate_doc   traducir un documento entero a otro idioma (Word)
  units           convertir unidades (km/millas, kg/lb, °C/°F, l/gal, m²/ft²…)
  calc            calculadora exacta (porcentajes, potencias, raíces…)
  time_in         qué hora es en otra ciudad/país
  write           escribir textos: email, post, anuncio, CV, carta… con el tono que quieras
"""
from __future__ import annotations

import ast
import math
import operator
import re
import subprocess
from datetime import datetime
from pathlib import Path

import requests

from actions import suite_util as U


def _file(ref: str | None, jarvis=None) -> Path:
    from actions.media_editor import _find
    return _find(ref, jarvis)


# ───────────── OCR ─────────────
def ocr(ref: str | None, jarvis=None) -> str:
    from google.genai import types
    if (ref or "").lower() in ("pantalla", "screen", "la pantalla"):
        from actions.project_scout import capture
        data, mime = capture(1)[0], "image/jpeg"
    else:
        p = _file(ref, jarvis)
        if p.suffix.lower() == ".pdf":
            data, mime = p.read_bytes(), "application/pdf"
        else:
            data, mime = p.read_bytes(), "image/png" if p.suffix.lower() == ".png" else "image/jpeg"
    return U.ai([types.Part.from_bytes(data=data, mime_type=mime),
                 "Transcribe EXACTAMENTE todo el texto que aparece, respetando párrafos y tablas (en Markdown). "
                 "No añadas comentarios."])


# ───────────── transcribir ─────────────
def _to_mp3(p: Path) -> Path:
    if p.suffix.lower() in (".mp3", ".m4a", ".wav", ".ogg", ".flac", ".webm") and p.stat().st_size < 24e6:
        return p
    from actions.media_editor import ffmpeg
    out = U.out_dir("Transcripciones") / (p.stem + "_audio.mp3")
    subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-i", str(p), "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k", str(out)],
                   capture_output=True, creationflags=U.no_window(), timeout=1800, check=True)
    return out


def transcribe(ref: str | None, jarvis=None, summary: bool = True) -> str:
    src = _file(ref, jarvis)
    audio = _to_mp3(src)
    text = ""
    key = U.api_key("groq_api_key")
    if key and audio.stat().st_size < 24e6:              # Whisper gratis en Groq (muy rápido)
        try:
            with open(audio, "rb") as f:
                r = requests.post("https://api.groq.com/openai/v1/audio/transcriptions", timeout=600,
                                  headers={"Authorization": f"Bearer {key}"},
                                  files={"file": (audio.name, f)}, data={"model": "whisper-large-v3-turbo"})
            if r.ok:
                text = r.json().get("text", "")
        except Exception:
            text = ""
    if not text:                                          # Gemini también entiende audio
        from google.genai import types
        mime = {".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4", ".ogg": "audio/ogg",
                ".flac": "audio/flac", ".webm": "audio/webm"}.get(audio.suffix.lower(), "audio/mpeg")
        text = U.ai([types.Part.from_bytes(data=audio.read_bytes(), mime_type=mime),
                     "Transcribe este audio palabra por palabra, en su idioma original. Si hablan varias personas, "
                     "sepáralas (Persona 1, Persona 2…)."])
    out = U.out_dir("Transcripciones") / f"{src.stem}.txt"
    out.write_text(text, encoding="utf-8")
    msg = f"Transcripción guardada en {out.name} ({len(text.split())} palabras)."
    if summary and text:
        msg += " Resumen: " + U.ai("Resume en español en 4-6 frases y lista tareas o decisiones si las hay:\n\n" + text[:200_000])
    return msg


# ───────────── QR ─────────────
def qr(text: str, kind: str = "", ssid: str = "", password: str = "") -> Path:
    import qrcode
    if kind == "wifi" or ssid:
        text = f"WIFI:T:WPA;S:{ssid or text};P:{password};;"
    img = qrcode.make(text)
    out = U.out_dir("QR") / f"qr_{U.stamp()}.png"
    img.save(out)
    return out


# ───────────── web y YouTube ─────────────
def _page_text(url: str) -> str:
    r = requests.get(url if url.startswith("http") else "https://" + url, timeout=25,
                     headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Alberto"})
    html = re.sub(r"(?is)<(script|style|noscript|svg|nav|footer|header)[^>]*>.*?</\1>", " ", r.text)
    title = re.search(r"(?is)<title>(.*?)</title>", r.text)
    txt = re.sub(r"<[^>]+>", " ", html)
    txt = re.sub(r"&nbsp;|&#160;", " ", txt)
    return (title.group(1).strip() + "\n\n" if title else "") + re.sub(r"\s+", " ", txt)[:150_000]


def web_summary(url: str, question: str = "") -> str:
    txt = _page_text(url)
    ask = f"Responde a esto usando la página: {question}" if question else \
        "Resume en español: de qué trata, ideas clave (viñetas), datos importantes y si es fiable."
    return U.ai(f"PÁGINA {url}:\n{txt}\n\n{ask}")


def youtube(url: str, question: str = "") -> str:
    m = re.search(r"(?:v=|youtu\.be/|shorts/|embed/)([\w-]{11})", url)
    vid = m.group(1) if m else url.strip()
    from youtube_transcript_api import YouTubeTranscriptApi
    langs = ["es", "en", "fr", "pt", "it", "de"]
    try:
        api = YouTubeTranscriptApi()
        parts = api.fetch(vid, languages=langs)
        text = " ".join(getattr(p, "text", "") or p.get("text", "") for p in parts)
    except (AttributeError, TypeError):
        parts = YouTubeTranscriptApi.get_transcript(vid, languages=langs)
        text = " ".join(p["text"] for p in parts)
    ask = f"Responde usando el vídeo: {question}" if question else \
        "Resume en español: tema, puntos clave en viñetas, conclusiones y si merece la pena verlo entero."
    return U.ai(f"TRANSCRIPCIÓN DEL VÍDEO:\n{text[:200_000]}\n\n{ask}")


# ───────────── traducir documento ─────────────
def translate_doc(ref: str | None, lang: str, jarvis=None) -> Path:
    from actions.documents import read_text
    p = _file(ref, jarvis)
    if p.suffix.lower() == ".pdf":
        from actions.ai_router import _pdf_text
        text = _pdf_text(p.read_bytes())
    else:
        text = read_text(p)
    chunks, cur = [], ""
    for para in text.split("\n"):
        if len(cur) + len(para) > 8000:
            chunks.append(cur)
            cur = ""
        cur += para + "\n"
    chunks.append(cur)
    out_paras = []
    for c in chunks:
        if c.strip():
            out_paras += U.ai(f"Traduce al {lang} este texto, manteniendo el formato y sin comentarios:\n\n{c}").split("\n")
    doc = {"title": f"{p.stem} ({lang})", "sections": [{"heading": "", "paragraphs": [x for x in out_paras if x.strip()], "bullets": []}]}
    from actions.documents import save_document
    return save_document(doc, "docx", name=f"{p.stem}_{lang}", folder=U.out_dir("Traducciones"))


# ───────────── unidades y cálculo ─────────────
UNITS = {  # a unidad base
    "m": 1, "km": 1000, "cm": .01, "mm": .001, "mi": 1609.344, "milla": 1609.344, "millas": 1609.344, "yd": .9144,
    "ft": .3048, "pie": .3048, "pies": .3048, "in": .0254, "pulgada": .0254, "pulgadas": .0254,
    "kg": 1, "g": .001, "mg": 1e-6, "lb": .45359237, "libra": .45359237, "libras": .45359237, "oz": .0283495, "st": 6.35029,
    "l": 1, "ml": .001, "gal": 3.785411784, "galon": 3.785411784, "pint": .568261, "pinta": .568261, "cup": .2365882,
    "m2": 1, "km2": 1e6, "ha": 1e4, "ft2": .09290304, "acre": 4046.856,
    "kmh": 1, "km/h": 1, "mph": 1.609344, "ms": 3.6, "m/s": 3.6, "nudo": 1.852, "kn": 1.852,
    "kb": 1e3, "mb": 1e6, "gb": 1e9, "tb": 1e12, "j": 1, "kj": 1000, "cal": 4.184, "kcal": 4184, "kwh": 3.6e6,
}
GROUPS = [{"m", "km", "cm", "mm", "mi", "milla", "millas", "yd", "ft", "pie", "pies", "in", "pulgada", "pulgadas"},
          {"kg", "g", "mg", "lb", "libra", "libras", "oz", "st"}, {"l", "ml", "gal", "galon", "pint", "pinta", "cup"},
          {"m2", "km2", "ha", "ft2", "acre"}, {"kmh", "km/h", "mph", "ms", "m/s", "nudo", "kn"}, {"kb", "mb", "gb", "tb"},
          {"j", "kj", "cal", "kcal", "kwh"}]


def units(value: float, frm: str, to: str) -> str:
    f, t = frm.lower().strip().replace("º", "°"), to.lower().strip().replace("º", "°")
    temps = {"c": "c", "°c": "c", "celsius": "c", "f": "f", "°f": "f", "fahrenheit": "f", "k": "k", "kelvin": "k"}
    if f in temps and t in temps:
        c = {"c": value, "f": (value - 32) * 5 / 9, "k": value - 273.15}[temps[f]]
        r = {"c": c, "f": c * 9 / 5 + 32, "k": c + 273.15}[temps[t]]
        return f"{value:g} {frm} = {r:.2f} {to}"
    if f in UNITS and t in UNITS and any(f in g and t in g for g in GROUPS):
        return f"{value:g} {frm} = {value * UNITS[f] / UNITS[t]:,.4g} {to}"
    return "No conozco esa conversión."


_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.Mod: operator.mod, ast.FloorDiv: operator.floordiv, ast.USub: operator.neg, ast.UAdd: operator.pos}
_FUN = {k: getattr(math, k) for k in ("sqrt", "sin", "cos", "tan", "log", "log10", "exp", "floor", "ceil", "factorial")}
_FUN.update({"abs": abs, "round": round, "pi": math.pi, "e": math.e})


def calc(expr: str) -> str:
    e = re.sub(r"(?<=[\d)])\s*[x×]\s*(?=[\d(])", "*", expr.lower()).replace("^", "**").replace(",", ".").replace("÷", "/")
    e = re.sub(r"(\d+(?:\.\d+)?)\s*%\s*de\s*(\d+(?:\.\d+)?)", r"(\1/100*\2)", e)
    e = re.sub(r"(\d+(?:\.\d+)?)%", r"(\1/100)", e)

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            if isinstance(n.op, ast.Pow) and abs(ev(n.right)) > 1000:
                raise ValueError("exponente demasiado grande")
            return _OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.operand))
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FUN:
            return _FUN[n.func.id](*[ev(a) for a in n.args])
        if isinstance(n, ast.Name) and n.id in ("pi", "e"):
            return _FUN[n.id]
        raise ValueError("expresión no válida")
    r = ev(ast.parse(e, mode="eval"))
    return f"{expr} = {r:,.10g}"


def time_in(place: str) -> str:
    from zoneinfo import ZoneInfo, available_timezones
    known = {"madrid": "Europe/Madrid", "españa": "Europe/Madrid", "londres": "Europe/London", "escocia": "Europe/London",
             "aberdeen": "Europe/London", "dubai": "Asia/Dubai", "nueva york": "America/New_York", "new york": "America/New_York",
             "los angeles": "America/Los_Angeles", "mexico": "America/Mexico_City", "buenos aires": "America/Argentina/Buenos_Aires",
             "tokio": "Asia/Tokyo", "pekin": "Asia/Shanghai", "china": "Asia/Shanghai", "marruecos": "Africa/Casablanca",
             "casablanca": "Africa/Casablanca", "paris": "Europe/Paris", "berlin": "Europe/Berlin", "lisboa": "Europe/Lisbon",
             "sidney": "Australia/Sydney", "moscu": "Europe/Moscow", "india": "Asia/Kolkata", "bogota": "America/Bogota"}
    p = place.lower().strip()
    tz = known.get(p) or next((z for z in available_timezones() if z.lower().endswith("/" + p.replace(" ", "_"))), None)
    if not tz:
        return f"No sé la zona horaria de {place}."
    now = datetime.now(ZoneInfo(tz))
    return f"En {place} son las {now:%H:%M} del {now:%d/%m} ({tz})."


def write(kind: str, about: str, tone: str = "", lang: str = "español") -> str:
    return U.ai(f"Escribe un/a {kind or 'texto'} en {lang} sobre: {about}. Tono: {tone or 'natural y profesional'}. "
                "Listo para copiar y usar, sin explicaciones antes ni después.")


def tool(args: dict, jarvis=None) -> str:
    a = (args.get("action") or "").lower()
    if a == "ocr":
        t = ocr(args.get("file"), jarvis)
        out = U.out_dir("Transcripciones") / f"ocr_{U.stamp()}.txt"
        out.write_text(t, encoding="utf-8")
        try:
            import pyperclip
            pyperclip.copy(t)
        except Exception:
            pass
        return f"Texto extraído (copiado al portapapeles y en {out.name}):\n{t[:1500]}"
    if a == "transcribe":
        return transcribe(args.get("file"), jarvis, args.get("summary", True) not in (False, "false", "no"))
    if a == "tts":
        from actions import media_ai
        return media_ai.tool({"action": "voice", "text": args.get("text", ""), "lang": args.get("lang") or "es"})
    if a == "qr":
        p = qr(args.get("text", ""), args.get("kind", ""), args.get("ssid", ""), args.get("password", ""))
        U.open_path(p)
        return f"QR creado: {p.name}."
    if a == "web_summary":
        return web_summary(args.get("url", ""), args.get("question", ""))
    if a == "youtube":
        return youtube(args.get("url", ""), args.get("question", ""))
    if a == "translate_doc":
        p = translate_doc(args.get("file"), args.get("lang") or "inglés", jarvis)
        U.open_path(p)
        return f"Traducido: {p.name}."
    if a == "units":
        return units(float(args.get("value") or 1), args.get("from", ""), args.get("to", ""))
    if a == "calc":
        return calc(args.get("text", ""))
    if a == "time_in":
        return time_in(args.get("text", ""))
    if a == "write":
        txt = write(args.get("kind", ""), args.get("text", ""), args.get("tone", ""), args.get("lang") or "español")
        try:
            import pyperclip
            pyperclip.copy(txt)
        except Exception:
            pass
        return txt + "\n\n(Copiado al portapapeles.)"
    return "Acciones: ocr, transcribe, tts, qr, web_summary, youtube, translate_doc, units, calc, time_in, write."
