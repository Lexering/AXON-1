"""Utilidades comunes del pack v18 (config, carpetas, Gemini, PDF, avisos)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG = BASE_DIR / "config"
_lock = threading.Lock()


# ---------- config/*.json ----------
def load(name: str, default=None):
    try:
        return json.loads((CONFIG / name).read_text(encoding="utf-8-sig"))
    except Exception:
        return {} if default is None else default


def save(name: str, data) -> None:
    with _lock:
        CONFIG.mkdir(parents=True, exist_ok=True)
        tmp = CONFIG / (name + ".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, CONFIG / name)


def api_key(*names: str) -> str:
    """Busca una clave en la caja fuerte y luego en config/api_keys.json."""
    for n in names:
        try:
            from actions import vault
            v = vault.get(n)
            if v:
                return v
        except Exception:
            pass
    cfg = load("api_keys.json")
    for n in names:
        if cfg.get(n):
            return str(cfg[n]).strip()
    return ""


def set_api_key(name: str, value: str) -> None:
    cfg = load("api_keys.json")
    cfg[name] = value
    save("api_keys.json", cfg)


# ---------- carpetas ----------
def out_dir(sub: str) -> Path:
    try:
        from actions.documents import output_dir
        base = output_dir()
    except Exception:
        base = Path.home() / "Documents" / "Alberto"
    p = base / sub
    p.mkdir(parents=True, exist_ok=True)
    return p


def stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def open_path(p: Path):
    try:
        if os.name == "nt":
            os.startfile(str(p))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(p)])
        else:
            subprocess.Popen(["xdg-open", str(p)])
    except Exception:
        pass


# ---------- IA (Gemini, la misma clave de siempre) ----------
def ai(contents, json_mode: bool = False) -> str:
    from actions.documents import generate
    return generate(contents, json_mode=json_mode)


def ai_json(contents) -> dict:
    from actions.documents import _parse_json
    return _parse_json(ai(contents, json_mode=True))


# ---------- PDF ----------
def pdf(doc: dict, folder: str, name: str) -> Path:
    """doc = {"title", "subtitle", "sections": [{"heading", "paragraphs", "bullets", "image"}]}"""
    from actions.documents import save_document
    return save_document(doc, "pdf", name=name, folder=out_dir(folder))


# ---------- avisos ----------
def notify(text: str, important: bool = False):
    try:
        from actions import notify as n
        n.alert(text, important=important, key=text[:80], cooldown_s=60)
    except Exception:
        print(f"[ALBERTO] {text}")


def telegram_file(path: Path, caption: str = "") -> bool:
    try:
        from actions import telegram_link
        fn = getattr(telegram_link, "send_file", None) or getattr(telegram_link, "send_document", None)
        return bool(fn and fn(path, caption))
    except Exception:
        return False


def no_window() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def python_exe() -> str:
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").exists():
        return str(exe.parent / "python.exe")
    return str(exe)
