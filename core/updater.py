"""Autoactualización desde GitHub (repo privado Lexering/axon-1).
- Cada AXON_UPDATE_MINUTES mira si hay commits nuevos en GitHub.
- Si las autorreparaciones han cambiado archivos, primero las guarda en un commit y las sube
  (así GitHub también recibe los arreglos).
- Solo cambian plugins -> los recarga en caliente. Cambia el núcleo -> se reinicia solo.
- Recuerda el último commit que arrancó bien: si una actualización rompe AXON,
  el guardián vuelve a ese commit."""
import datetime
import os
import subprocess
import sys
import threading
import time
from core import config
from core.log import log, notify

GOOD = config.DATA / "last_good_commit"
RESTART_CODE = 42  # el guardián lo entiende como "reiníciame, no es un fallo"


def git(*args, timeout=120):
    p = subprocess.run(["git", *args], cwd=config.ROOT, capture_output=True, text=True,
                       timeout=timeout, encoding="utf-8", errors="replace")
    return p.returncode, (p.stdout + p.stderr).strip()


def is_repo():
    return (config.ROOT / ".git").exists()


def head():
    return git("rev-parse", "HEAD")[1]


def _branch():
    return git("rev-parse", "--abbrev-ref", "HEAD")[1] or "main"


def _commit_local_repairs():
    code, out = git("status", "--porcelain", "--untracked-files=no")
    if code != 0 or not out:
        return False
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    git("add", "-u")
    git("-c", "user.name=AXON", "-c", "user.email=axon@local",
        "commit", "-m", f"AXON: cambios locales {stamp}")
    return True


def check_now(restart_if_needed=True) -> str:
    if not is_repo():
        return "AXON no está conectado a GitHub todavía (ejecuta SUBIR_A_GITHUB.bat)."
    branch = _branch()
    code, out = git("fetch", "origin", branch)
    if code != 0:
        return f"No he podido mirar GitHub: {out[-300:]}"
    had_repairs = _commit_local_repairs()
    local, remote = head(), git("rev-parse", f"origin/{branch}")[1]
    behind = git("rev-list", "--count", f"HEAD..origin/{branch}")[1]
    skip = config.DATA / "skip_commit"
    if skip.exists() and skip.read_text(encoding="utf-8").strip() == remote:
        behind = "0"  # ese commit ya rompió el arranque: esperar a uno nuevo
    if behind in ("", "0"):
        if had_repairs:
            git("push", "origin", branch)
        return "Ya estoy en la última versión."
    old = local
    code, out = git("pull", "--rebase", "origin", branch)
    if code != 0:
        # conflicto entre una autorreparación y la versión de GitHub: gana GitHub,
        # el arreglo local se guarda en una rama aparte para que lo mires
        git("rebase", "--abort")
        rama = "reparacion-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        git("branch", rama)
        git("reset", "--hard", f"origin/{branch}")
        git("push", "origin", rama)
        notify(f"⚠️ Mi autorreparación chocaba con tu versión de GitHub. Me quedo con la tuya; "
               f"mi arreglo está en la rama {rama}.")
    elif had_repairs:
        git("push", "origin", branch)
    new = head()
    (config.DATA / "pulled_from").write_text(old, encoding="utf-8")  # para el rollback del guardián
    changed = git("diff", "--name-only", old, new)[1].splitlines()
    log_msg = git("log", "--oneline", f"{old}..{new}")[1]
    log(f"[updater] {old[:7]} -> {new[:7]}\n{log_msg}")
    solo_plugins = all(f.startswith("plugins/") or f.endswith((".md", ".html", ".bat", ".example"))
                       for f in changed)
    if any(f == "requirements.txt" for f in changed):
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r",
                        str(config.ROOT / "requirements.txt")], timeout=600)
    if solo_plugins:
        from core.tools import load_plugins
        load_plugins()
        notify(f"⬆️ Actualizado ({new[:7]}), plugins recargados sin reiniciar:\n{log_msg[:800]}")
        return f"Actualizado a {new[:7]} (plugins recargados)."
    notify(f"⬆️ Actualizado ({new[:7]}), me reinicio:\n{log_msg[:800]}")
    if restart_if_needed:
        threading.Timer(2, restart).start()
    return f"Actualizado a {new[:7]}. Me reinicio en 2 segundos."


def restart():
    if os.environ.get("AXON_GUARDED"):
        os._exit(RESTART_CODE)           # el guardián me vuelve a lanzar
    os.execv(sys.executable, [sys.executable] + sys.argv)  # modo terminal


def mark_good_later(seconds=120):
    """Si AXON lleva X segundos vivo, este commit se da por bueno."""
    def _mark():
        if is_repo():
            GOOD.write_text(head(), encoding="utf-8")
            (config.DATA / "pulled_from").unlink(missing_ok=True)
    threading.Timer(seconds, _mark).start()


def run():
    if not is_repo():
        log("[updater] no es un repo git, autoactualización desactivada")
        return
    mark_good_later()
    minutos = max(1, int(config.get("AXON_UPDATE_MINUTES", "10")))
    time.sleep(30)
    while True:
        try:
            r = check_now()
            if "Ya estoy" not in r:
                log(f"[updater] {r}")
        except Exception as e:
            log(f"[updater] error: {e!r}")
        time.sleep(minutos * 60)
