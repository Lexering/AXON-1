"""
Alberto - se actualiza solo desde GitHub (como ZAR). Ya no hace falta mandar .cmd a nadie.

Cuándo:   3 minutos después de arrancar y luego cada 6 horas; o cuando se lo pides
          («Alberto, actualízate», «qué versión tienes», /actualizar por Telegram, menú del icono).
Cómo:     si version.txt en GitHub es mayor que el local, descarga el código, hace copia de seguridad
          de lo que va a cambiar (backups/auto_vN_...), copia lo nuevo SIN tocar config/, memory/, logs/,
          venv/, voces ni claves, respeta tools/update_keep.txt (lo personal de cada PC), instala paquetes
          nuevos si cambió requirements.txt y se reinicia (código 75 -> el guardián arranca la versión nueva).
Seguro:   si la versión nueva se cae al arrancar, el guardián restaura la copia y marca esa versión como
          mala para no volver a instalarla (config/update_state.json).
Tu PC:    si la carpeta es un repo git (tu PC de desarrollo) NUNCA pisa tus cambios: solo hace
          `git pull --ff-only` cuando no tienes nada sin subir.

config/update.json  ->  {"repo": "Lexering/alberto", "branch": "main", "token": "github_pat_...", "auto": true}
El repo es PRIVADO: el token es un fine-grained token de GitHub de SOLO LECTURA ("Contents: Read-only")
y solo para el repo Lexering/alberto.
"""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CFG = BASE_DIR / "config" / "update.json"
STATE = BASE_DIR / "config" / "update_state.json"
VERSION = BASE_DIR / "version.txt"
KEEP_LIST = BASE_DIR / "tools" / "update_keep.txt"
BACKUPS = BASE_DIR / "backups"

# Nunca se tocan (datos y claves de cada PC)
KEEP_DIRS = {"config", "memory", "logs", "venv", ".venv", ".git", ".github", "backups", "updates",
             "models", "voices", "node_modules", "__pycache__", "dist"}
KEEP_SUBDIRS = {("agent", "task_queue")}
KEEP_FILES = {"API", "API.txt", "my_voice.pkl", "voices.json", "long_term.json", "alberto_learning.json",
              "shop.json", "orders.json", "products.json", "hud_apps.json"}
ALLOW_IN_MEMORY = {".py"}       # memory/*.py sí es código
RESTART_CODE = 75
_state = {"checking": False, "last": "", "remote": None}
_restart_cb = None
_log = print


# ---------- config / estado ----------
def _cfg() -> dict:
    c = {"repo": "Lexering/alberto", "branch": "main", "token": "", "auto": True}
    try:
        c.update(json.loads(CFG.read_text(encoding="utf-8-sig")))
    except Exception:
        pass
    return c


def _read_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _write_state(d: dict):
    try:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(d, indent=2), encoding="utf-8")
    except Exception:
        pass


def local_version() -> int:
    try:
        return int(VERSION.read_text().strip() or 0)
    except Exception:
        return 0


def _keep_list() -> set[str]:
    try:
        return {l.strip().replace("\\", "/") for l in KEEP_LIST.read_text(encoding="utf-8").splitlines()
                if l.strip() and not l.strip().startswith("#")}
    except Exception:
        return set()


def _is_dev_checkout() -> bool:
    return (BASE_DIR / ".git").exists()


# ---------- GitHub ----------
def _get(url: str, token: str, accept: str = "application/vnd.github.raw", timeout: int = 20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Alberto-updater", "Accept": accept,
                                               "X-GitHub-Api-Version": "2022-11-28"})
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def remote_version(c: dict | None = None) -> int | None:
    c = c or _cfg()
    urls = [f"https://api.github.com/repos/{c['repo']}/contents/version.txt?ref={c['branch']}"]
    if not c.get("token"):
        urls.insert(0, f"https://raw.githubusercontent.com/{c['repo']}/{c['branch']}/version.txt")
    for u in urls:
        try:
            return int(_get(u, c.get("token", "")).decode().strip())
        except Exception as e:
            msg = str(e)
            if "404" in msg or "401" in msg:
                msg += " (el repo es privado: revisa el token de config/update.json)"
            _state["last"] = f"no pude mirar GitHub: {msg}"
    return None


# ---------- copia ----------
def _skip(rel: Path) -> bool:
    parts = rel.parts
    if not parts:
        return True
    if "__pycache__" in parts or rel.name in KEEP_FILES:
        return True
    if parts[0] == "memory":
        return rel.suffix not in ALLOW_IN_MEMORY or len(parts) > 2
    if parts[0] in KEEP_DIRS:
        return True
    return len(parts) >= 2 and (parts[0], parts[1]) in KEEP_SUBDIRS


def _copy_tree(src: Path, dst: Path, backup: Path) -> tuple[int, list[str]]:
    keep = _keep_list()
    changed, added = 0, []
    for p in src.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(src)
        if _skip(rel):
            continue
        t = dst / rel
        rel_s = rel.as_posix()
        if t.exists():
            if rel_s in keep:                       # personalizado en este PC
                continue
            if t.read_bytes() == p.read_bytes():
                continue
            b = backup / rel
            b.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(t, b)
        else:
            added.append(rel_s)
        t.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, t)
        changed += 1
    return changed, added


def restore_backup(state: dict | None = None) -> bool:
    """Vuelve a la versión anterior (lo usa el guardián si la nueva no arranca)."""
    st = state or _read_state()
    bk = Path(st.get("backup", ""))
    if not st.get("backup"):
        return False
    try:
        if bk.exists():
            for f in bk.rglob("*"):
                if f.is_file():
                    t = BASE_DIR / f.relative_to(bk)
                    t.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(f, t)
        for rel in st.get("added", []):
            try:
                (BASE_DIR / rel).unlink()
            except Exception:
                pass
        VERSION.write_text(f"{st.get('from', 0)}\n")
        bad = set(st.get("bad_versions", [])) | {st.get("to")}
        _write_state({"bad_versions": sorted(v for v in bad if v)})
        return True
    except Exception:
        return False


def _python() -> str:
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").exists():
        exe = exe.parent / "python.exe"
    return str(exe)


def _pip_install():
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    req = BASE_DIR / "requirements.txt"
    r = subprocess.run([_python(), "-m", "pip", "install", "-q", "--disable-pip-version-check", "-r", str(req)],
                       capture_output=True, timeout=1800, creationflags=flags)
    if r.returncode != 0:                           # uno a uno para que un paquete roto no frene el resto
        for line in req.read_text(encoding="utf-8", errors="ignore").splitlines():
            pkg = line.strip()
            if pkg and not pkg.startswith("#"):
                subprocess.run([_python(), "-m", "pip", "install", "-q", "--disable-pip-version-check", pkg],
                               capture_output=True, timeout=600, creationflags=flags)


def run_post_update():
    """Instala en segundo plano lo que necesiten las herramientas nuevas (tools/post_update.py)."""
    script = BASE_DIR / "tools" / "post_update.py"
    if script.exists():
        try:
            subprocess.Popen([_python(), str(script)], cwd=str(BASE_DIR),
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception:
            pass


def _cleanup_backups(keep: int = 5):
    try:
        olds = sorted((d for d in BACKUPS.iterdir() if d.is_dir() and d.name.startswith("auto_")),
                      key=lambda d: d.name, reverse=True)
        for d in olds[keep:]:
            shutil.rmtree(d, ignore_errors=True)
    except Exception:
        pass


# ---------- PC de desarrollo (carpeta con .git) ----------
def _git(*args, timeout=120) -> subprocess.CompletedProcess:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(["git", "-C", str(BASE_DIR), *args], capture_output=True, text=True,
                          timeout=timeout, creationflags=flags)


def _update_dev(mine: int, theirs: int) -> str:
    if shutil.which("git") is None:
        return "Esta carpeta es tu copia de desarrollo pero no encuentro git; no toco nada."
    for f in ("wallpaper/index.html", "wallpaper/chat.html", "wallpaper/settings.html"):
        _git("checkout", "--", f)               # el token del HUD se vuelve a poner solo al arrancar
    dirty = _git("status", "--porcelain", "--untracked-files=no").stdout.strip()
    if dirty:
        return (f"En GitHub está la versión {theirs} (tú tienes la {mine}), pero tienes cambios sin subir; "
                "no piso tu trabajo. Súbelos con upload_to_github.bat o haz git pull tú.")
    old_req = (BASE_DIR / "requirements.txt").read_bytes() if (BASE_DIR / "requirements.txt").exists() else b""
    r = _git("pull", "--ff-only", timeout=300)
    if r.returncode != 0:
        return f"No he podido hacer git pull: {(r.stderr or r.stdout).strip()[:200]}"
    new_req = (BASE_DIR / "requirements.txt").read_bytes() if (BASE_DIR / "requirements.txt").exists() else b""
    if new_req != old_req:
        _pip_install()
    return "ok"


# ---------- actualizar ----------
def update(force: bool = False) -> str:
    """Descarga e instala la versión más nueva. Devuelve un informe corto (en español)."""
    if _state["checking"]:
        return "Ya me estoy actualizando."
    _state["checking"] = True
    try:
        c = _cfg()
        mine, theirs = local_version(), remote_version(c)
        _state["remote"] = theirs
        if theirs is None:
            return ("No puedo conectar con GitHub para actualizarme"
                    + (": el repo es privado y falta el token en config/update.json." if not c.get("token") else "."))
        if theirs <= mine and not force:
            return f"Ya tengo la última versión ({mine})."
        if theirs in _read_state().get("bad_versions", []) and not force:
            return f"La versión {theirs} falló al arrancar en este PC; la salto hasta que subas otra."

        if _is_dev_checkout():
            r = _update_dev(mine, theirs)
            if r != "ok":
                _state["last"] = r
                return r
            n, stamp_info = "git pull", {}
        else:
            url = f"https://api.github.com/repos/{c['repo']}/zipball/{c['branch']}"
            data = _get(url, c.get("token", ""), accept="application/vnd.github+json", timeout=300)
            old_req = (BASE_DIR / "requirements.txt").read_bytes() if (BASE_DIR / "requirements.txt").exists() else b""
            tmp = Path(os.environ.get("TEMP", "/tmp")) / f"alberto_update_{int(time.time())}"
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                z.extractall(tmp)
            root = next(p for p in tmp.iterdir() if p.is_dir())
            if not (root / "main.py").exists() or not (root / "actions").exists():
                shutil.rmtree(tmp, ignore_errors=True)
                return "La descarga no parece Alberto; no toco nada."
            backup = BACKUPS / f"auto_v{theirs}_{time.strftime('%Y%m%d_%H%M%S')}"
            try:
                changed, added = _copy_tree(root, BASE_DIR, backup)
            except Exception as e:                    # a medias: dejarlo como estaba
                restore_backup({"backup": str(backup), "added": [], "from": mine, "to": None})
                shutil.rmtree(tmp, ignore_errors=True)
                return f"La actualización falló y he dejado todo como estaba: {e}"
            VERSION.write_text(f"{theirs}\n")
            new_req = (BASE_DIR / "requirements.txt").read_bytes() if (BASE_DIR / "requirements.txt").exists() else b""
            if new_req != old_req:
                _pip_install()
            shutil.rmtree(tmp, ignore_errors=True)
            _cleanup_backups()
            n = f"{changed} archivos"
            stamp_info = {"backup": str(backup), "added": added}

        st = _read_state()
        _write_state({**stamp_info, "from": mine, "to": theirs, "time": time.time(),
                      "bad_versions": st.get("bad_versions", [])})
        _state["last"] = f"actualizado a la versión {theirs} ({n})"
        _log(f"Actualización: versión {mine} -> {theirs} ({n})")
        if _restart_cb:
            threading.Thread(target=_restart_cb, args=(theirs,), daemon=True).start()
        return f"Actualizado a la versión {theirs}. Me reinicio en unos segundos."
    except Exception as e:
        _state["last"] = f"error: {e}"
        return f"No he podido actualizarme: {e}"
    finally:
        _state["checking"] = False


def mark_started_ok():
    """La versión nueva ha arrancado bien: ya no hace falta poder volver atrás, e instalo lo que necesite."""
    st = _read_state()
    if st.get("backup") or st.get("to"):
        _write_state({"bad_versions": st.get("bad_versions", []), "ok": st.get("to"),
                      "post_update_done": local_version()})
        run_post_update()
    elif st.get("post_update_done") != local_version():      # primera vez con esta versión (p. ej. .cmd o git pull a mano)
        st["post_update_done"] = local_version()
        _write_state(st)
        run_post_update()


def status() -> dict:
    return {"version": local_version(), "remote": _state["remote"], "last": _state["last"],
            "checking": _state["checking"], "dev": _is_dev_checkout()}


def start(restart_cb=None, log=None, first_delay: int = 180, every_h: float = 6):
    """Comprobación en segundo plano: a los 3 minutos de arrancar y luego cada 6 horas."""
    global _restart_cb, _log
    _restart_cb = restart_cb
    if log:
        _log = log

    def ok_later():                                   # si sigue vivo 2 min, la versión es buena
        time.sleep(120)
        mark_started_ok()

    def loop():
        time.sleep(first_delay)
        while True:
            if _cfg().get("auto", True):
                try:
                    r = update()
                    print(f"[ALBERTO] Comprobando actualizaciones: {r}")
                except Exception as e:
                    print(f"[ALBERTO] Actualizador: {e}")
            time.sleep(every_h * 3600)

    threading.Thread(target=ok_later, daemon=True, name="alberto-update-ok").start()
    threading.Thread(target=loop, daemon=True, name="alberto-updater").start()


def update_tool(parameters: dict | None = None) -> str:
    act = ((parameters or {}).get("action") or "update").lower()
    if act in ("check", "version", "status"):
        mine, theirs = local_version(), remote_version()
        if theirs is None:
            return f"Tengo la versión {mine}; no he podido mirar GitHub. {_state['last']}"
        return (f"Tengo la versión {mine}; en GitHub está la {theirs}."
                + (" Hay actualización." if theirs > mine else " Estoy al día."))
    if act in ("auto_on", "auto_off"):
        c = _cfg()
        c["auto"] = act == "auto_on"
        CFG.parent.mkdir(parents=True, exist_ok=True)
        CFG.write_text(json.dumps(c, indent=2), encoding="utf-8")
        return "Actualizaciones automáticas " + ("activadas." if c["auto"] else "desactivadas.")
    return update(force=act == "force")
