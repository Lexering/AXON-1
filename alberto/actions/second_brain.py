"""
second_brain.py — El "segundo cerebro" de A.L.B.E.R.T.O: pregúntale lo que sea sobre TUS cosas.

Lee e indexa (en este PC, en una base de datos local) tus documentos, apuntes, proyectos, correos recientes y lo
que has hablado con Alberto. Luego le preguntas:
   «¿qué me dijo el proveedor sobre el envío?»   «¿dónde guardé el contrato de alquiler?»
   «¿qué precio le puse a Juan en el presupuesto?»   «resúmeme todo lo que tengo sobre el proyecto X»
y te contesta citando de qué archivo o correo lo ha sacado (y te lo abre si quieres).

Privacidad: el índice vive solo en tu PC (config/brain/brain.db). Para redactar la respuesta, solo los trozos
relevantes se envían a la IA (o a Ollama si la tienes en local). Nunca indexa claves, contraseñas, carpetas de
sistema, venv, node_modules ni archivos de config.

  ask       preguntar            find        buscar archivos/correos      index     indexar ahora
  status    qué tiene indexado   add_folder / remove_folder   qué carpetas lee
Se actualiza solo: 10 minutos después de arrancar y luego cada 6 horas (solo lo que ha cambiado).
"""
from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path

from actions import suite_util as U

DIR = U.CONFIG / "brain"
DB = DIR / "brain.db"
CFG = "brain.json"
CHUNK = 1500
MAX_MB = 25
TEXT_EXT = {".txt", ".md", ".csv", ".json", ".html", ".htm", ".xml", ".py", ".js", ".ts", ".css", ".java", ".c", ".cpp",
            ".cs", ".php", ".sql", ".yml", ".yaml", ".ini", ".log", ".rtf", ".tex", ".srt"}
DOC_EXT = {".pdf", ".docx", ".pptx", ".xlsx", ".xls", ".odt", ".eml"}
SKIP_DIRS = {"node_modules", "venv", ".venv", "__pycache__", ".git", "AppData", "site-packages", "dist", "build",
             "$RECYCLE.BIN", "System Volume Information", ".cache", "config", "backups", "Library", ".Trash"}
SECRET_NAME = re.compile(r"(?i)(password|contrase|passwd|secret|token|api[_-]?key|credential|\.env$|\.kdbx$|\.pem$|id_rsa|wallet|seed)")
_lock = threading.RLock()
_state = {"indexing": False, "last": ""}
_started = False


def cfg() -> dict:
    c = U.load(CFG)
    if not c.get("folders"):
        home = Path.home()
        c["folders"] = [str(p) for p in (home / "Documents", home / "Desktop", home / "Downloads",
                                         home / "OneDrive" / "Documents", home / "OneDrive" / "Desktop") if p.exists()]
        c.setdefault("emails", True)
        c.setdefault("history", True)
        U.save(CFG, c)
    return c


def db() -> sqlite3.Connection:
    DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB, timeout=30, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")      # se puede preguntar mientras indexa
    return con


def _fts_ok(con) -> bool:
    try:
        con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS _t USING fts5(x)")
        con.execute("DROP TABLE _t")
        return True
    except sqlite3.OperationalError:
        return False


def init():
    with _lock, db() as con:
        con.execute("CREATE TABLE IF NOT EXISTS sources (path TEXT PRIMARY KEY, kind TEXT, title TEXT, mtime REAL, "
                    "size INTEGER, indexed TEXT, chunks INTEGER)")
        if _fts_ok(con):
            con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS chunks USING fts5(path UNINDEXED, title, body, n UNINDEXED, "
                        "tokenize='unicode61 remove_diacritics 2')")
        else:
            con.execute("CREATE TABLE IF NOT EXISTS chunks (path TEXT, title TEXT, body TEXT, n INTEGER)")


# ───────────── leer archivos ─────────────
def read_any(p: Path) -> str:
    ext = p.suffix.lower()
    try:
        if ext in TEXT_EXT:
            t = p.read_text(encoding="utf-8", errors="ignore")
            if ext in (".html", ".htm", ".xml"):
                t = re.sub(r"<[^>]+>", " ", t)
            return t
        if ext == ".pdf":
            try:
                import fitz
                with fitz.open(p) as d:
                    return "\n".join(pg.get_text() for pg in d)
            except ImportError:
                try:
                    from pypdf import PdfReader
                except ImportError:
                    from PyPDF2 import PdfReader
                return "\n".join(pg.extract_text() or "" for pg in PdfReader(str(p)).pages)
        if ext in (".docx", ".pptx"):
            from actions.documents import read_text
            return read_text(p)
        if ext in (".xlsx", ".xls"):
            import pandas as pd
            return "\n\n".join(f"[{n}]\n{df.head(300).to_csv(index=False)}" for n, df in pd.read_excel(p, sheet_name=None).items())
        if ext == ".odt":
            import zipfile
            with zipfile.ZipFile(p) as z:
                return re.sub(r"<[^>]+>", " ", z.read("content.xml").decode("utf-8", "ignore"))
        if ext == ".eml":
            import email
            from email import policy
            m = email.message_from_bytes(p.read_bytes(), policy=policy.default)
            body = m.get_body(preferencelist=("plain", "html"))
            return f"De: {m['from']}\nPara: {m['to']}\nAsunto: {m['subject']}\nFecha: {m['date']}\n\n{body.get_content() if body else ''}"
    except Exception:
        return ""
    return ""


def _chunks(text: str) -> list[str]:
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    out, cur = [], ""
    for para in text.split("\n"):
        if len(cur) + len(para) > CHUNK and cur:
            out.append(cur.strip())
            cur = cur[-200:]                    # un poco de solape para no cortar ideas
        cur += para + "\n"
    if cur.strip():
        out.append(cur.strip())
    return out[:400]


def _store(con, path: str, kind: str, title: str, text: str, mtime: float, size: int):
    con.execute("DELETE FROM chunks WHERE path=?", (path,))
    parts = _chunks(text)
    for i, c in enumerate(parts):
        con.execute("INSERT INTO chunks(path,title,body,n) VALUES(?,?,?,?)", (path, title, c, i))
    con.execute("INSERT OR REPLACE INTO sources(path,kind,title,mtime,size,indexed,chunks) VALUES(?,?,?,?,?,?,?)",
                (path, kind, title, mtime, size, datetime.now().isoformat(timespec="seconds"), len(parts)))


def _walk(folder: Path, max_depth: int = 7):
    base = len(folder.parts)
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".") and len(Path(root).parts) - base < max_depth]
        for f in files:
            yield Path(root) / f


def index(full: bool = False, log=print) -> str:
    if _state["indexing"]:
        return "Ya estoy indexando."
    _state["indexing"] = True
    t0, added, seen = time.time(), 0, set()
    try:
        init()
        c = cfg()
        with db() as con:
            known = {r["path"]: r["mtime"] for r in con.execute("SELECT path, mtime FROM sources")}
            # 1) archivos
            for folder in c["folders"]:
                fp = Path(folder)
                if not fp.exists():
                    continue
                for p in _walk(fp):
                    ext = p.suffix.lower()
                    if ext not in TEXT_EXT | DOC_EXT or SECRET_NAME.search(p.name):
                        continue
                    try:
                        st = p.stat()
                    except OSError:
                        continue
                    if st.st_size > MAX_MB * 1e6 or st.st_size == 0:
                        continue
                    key = str(p)
                    seen.add(key)
                    if not full and known.get(key) == st.st_mtime:
                        continue
                    text = read_any(p)
                    if text.strip():
                        _store(con, key, "archivo", p.name, text, st.st_mtime, st.st_size)
                        added += 1
                        if added % 50 == 0:
                            con.commit()
            # 2) conversaciones con Alberto
            if c.get("history"):
                hist = U.BASE_DIR / "memory" / "history"
                if hist.exists():
                    for p in hist.glob("*.json"):
                        key = str(p)
                        seen.add(key)
                        if known.get(key) != p.stat().st_mtime:
                            _store(con, key, "conversación", f"Conversación {p.stem}", p.read_text(encoding="utf-8", errors="ignore"),
                                   p.stat().st_mtime, p.stat().st_size)
                            added += 1
            # 3) correos recientes (de todas las cuentas de mail_hub)
            if c.get("emails"):
                try:
                    from actions import mail_hub
                    for acc in mail_hub.accounts():
                        for m in mail_hub._fetch(acc, "ALL", int(c.get("email_count", 200)), body=True):
                            key = f"mail:{acc['address']}:{m['uid']}"
                            seen.add(key)
                            if key in known:
                                continue
                            text = f"De: {m['from']}\nAsunto: {m['subject']}\nFecha: {m['date']}\n\n{m['snippet']}"
                            _store(con, key, "correo", f"{m['subject']} ({m['from']})", text, 0, len(text))
                            added += 1
                except Exception:
                    pass
            # 4) quitar lo que ya no existe
            gone = [p for p in known if p not in seen and not p.startswith("mail:")]
            for p in gone:
                con.execute("DELETE FROM chunks WHERE path=?", (p,))
                con.execute("DELETE FROM sources WHERE path=?", (p,))
        _state["last"] = datetime.now().strftime("%d/%m %H:%M")
        return f"Índice al día: {added} elementos nuevos o cambiados, {len(gone)} borrados ({time.time() - t0:.0f} s)."
    finally:
        _state["indexing"] = False


# ───────────── buscar y preguntar ─────────────
STOP = set("el la los las un una unos unas de del al a en y o que qué es por para con sin me mi mis tu tus su sus lo le les "
           "se como cómo cuando cuándo donde dónde quien quién cual cuál sobre este esta esto ese esa eso hay tengo tiene "
           "dijo dime the and of to in is what where".split())


def _terms(q: str) -> list[str]:
    words = re.findall(r"[\wáéíóúüñ]{2,}", q.lower())
    return [w for w in words if w not in STOP][:12]


def search(q: str, k: int = 8) -> list[dict]:
    init()
    terms = _terms(q)
    if not terms:
        return []
    with db() as con:
        fts = con.execute("SELECT sql FROM sqlite_master WHERE name='chunks'").fetchone()[0].upper().startswith("CREATE VIRTUAL")
        if fts:
            match = " OR ".join(f'"{t}"*' if len(t) > 3 else f'"{t}"' for t in terms)
            rows = con.execute("SELECT path, title, body, bm25(chunks, 0, 3.0, 1.0) AS score FROM chunks WHERE chunks MATCH ? "
                               "ORDER BY score LIMIT ?", (match, k * 3)).fetchall()
        else:
            cond = " OR ".join("body LIKE ?" for _ in terms)
            rows = con.execute(f"SELECT path, title, body, 0 AS score FROM chunks WHERE {cond} LIMIT ?",
                               (*[f"%{t}%" for t in terms], k * 3)).fetchall()
    out, per_file = [], {}
    for r in rows:                              # como mucho 2 trozos del mismo archivo
        if per_file.get(r["path"], 0) >= 2:
            continue
        per_file[r["path"]] = per_file.get(r["path"], 0) + 1
        hits = sum(1 for t in terms if t in r["body"].lower())
        out.append({"path": r["path"], "title": r["title"], "body": r["body"], "hits": hits})
    out.sort(key=lambda x: -x["hits"])
    return out[:k]


def ask(question: str) -> tuple[str, list[dict]]:
    hits = search(question, 8)
    if not hits:
        return ("No encuentro nada sobre eso en tus archivos ni correos. Si está en otra carpeta, dime cuál y la añado "
                "(«añade la carpeta …»)."), []
    ctx = "\n\n".join(f"[{i}] FUENTE: {h['title']} ({h['path']})\n{h['body'][:1400]}" for i, h in enumerate(hits, 1))
    ans = U.ai(f"Responde a la pregunta del usuario usando SOLO estos fragmentos de sus propios archivos y correos. "
               f"Cita las fuentes como [1], [2]… Si no está la respuesta, dilo. Responde en español, breve y concreto.\n\n"
               f"PREGUNTA: {question}\n\nFRAGMENTOS:\n{ctx}")
    return ans, hits


def status() -> str:
    init()
    with _lock, db() as con:
        rows = con.execute("SELECT kind, COUNT(*) n, SUM(chunks) c FROM sources GROUP BY kind").fetchall()
    plural = {"archivo": "archivos", "correo": "correos", "conversación": "conversaciones"}
    parts = ", ".join(f"{r['n']} {plural.get(r['kind'], r['kind'])}" for r in rows) or "nada todavía"
    return (f"Tengo indexado: {parts}. Carpetas: {', '.join(cfg()['folders'])}. "
            f"{'Indexando ahora mismo.' if _state['indexing'] else 'Última actualización: ' + (_state['last'] or 'pendiente') + '.'}")


def start(jarvis=None, log=print):
    global _started
    if _started:
        return
    _started = True

    def loop():
        time.sleep(600)
        while True:
            try:
                r = index(log=log)
                print(f"[ALBERTO] Segundo cerebro: {r}")
            except Exception as e:
                print(f"[ALBERTO] Segundo cerebro: {e}")
            time.sleep(6 * 3600)

    threading.Thread(target=loop, daemon=True, name="second-brain").start()


def tool(args: dict, jarvis=None) -> str:
    a = (args.get("action") or "ask").lower()
    if a == "ask":
        q = args.get("question") or args.get("query") or ""
        if not q:
            return "¿Qué quieres saber?"
        ans, hits = ask(q)
        if hits:
            ans += "\n\nFuentes: " + "; ".join(f"[{i}] {h['title']}" for i, h in enumerate(hits, 1))
            if args.get("open") and not hits[0]["path"].startswith("mail:"):
                U.open_path(Path(hits[0]["path"]))
        return ans
    if a == "find":
        hits = search(args.get("query") or args.get("question") or "", 10)
        return ("Lo encuentro en:\n" + "\n".join(f"· {h['title']} — {h['path'] if not h['path'].startswith('mail:') else 'correo'}"
                                                 for h in hits)) if hits else "No encuentro nada con eso."
    if a == "open":
        hits = [h for h in search(args.get("query") or "", 5) if not h["path"].startswith("mail:")]
        if not hits:
            return "No encuentro ese archivo."
        U.open_path(Path(hits[0]["path"]))
        return f"Abro {hits[0]['title']}."
    if a == "index":
        return index(full=bool(args.get("full")))
    if a == "status":
        return status()
    if a in ("add_folder", "remove_folder"):
        f = (args.get("folder") or "").strip()
        c = cfg()
        if a == "add_folder":
            if not Path(f).expanduser().exists():
                return f"No encuentro la carpeta {f}."
            c["folders"] = sorted(set(c["folders"]) | {str(Path(f).expanduser())})
        else:
            c["folders"] = [x for x in c["folders"] if x != f and Path(x).name.lower() != f.lower()]
        U.save(CFG, c)
        if a == "add_folder":
            threading.Thread(target=index, daemon=True).start()
        return f"Carpetas que leo: {', '.join(c['folders'])}."
    if a in ("emails_on", "emails_off"):
        c = cfg()
        c["emails"] = a == "emails_on"
        U.save(CFG, c)
        return "Correos en el segundo cerebro: " + ("sí." if c["emails"] else "no.")
    return "Acciones: ask, find, open, index, status, add_folder, remove_folder, emails_on, emails_off."
