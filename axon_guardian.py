"""Guardián de AXON: lo mantiene vivo.
- Código 42 = AXON se ha actualizado y pide reinicio -> lo relanza sin más.
- Si se cae justo después de una actualización -> vuelve al último commit que funcionaba.
- Si se cae por otra cosa -> intenta autorrepararlo (sin preguntar) y lo relanza."""
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from core import self_repair, updater  # noqa: E402
from core.log import log, notify      # noqa: E402


def archivo_culpable(stderr: str):
    """Último archivo del traceback que pertenece a AXON."""
    for f in reversed(re.findall(r'File "([^"]+)"', stderr)):
        p = Path(f).resolve()
        if ROOT in p.parents and "venv" not in p.parts and p.name != "axon_guardian.py":
            return p
    return None


def rollback_si_actualizacion(err="", duracion=0):
    """Vuelve al último commit bueno SOLO si AXON acaba de bajar una actualización de GitHub
    y ha petado con un error real al arrancar (no si lo has cerrado tú o has tocado archivos a mano)."""
    marca = updater.config.DATA / "pulled_from"
    if not updater.is_repo() or not updater.GOOD.exists() or not marca.exists():
        return False
    if "Traceback" not in err or duracion > 120:
        return False
    marca.unlink(missing_ok=True)
    bueno = updater.GOOD.read_text(encoding="utf-8").strip()
    actual = updater.head()
    if not bueno or bueno == actual:
        return False
    updater.git("reset", "--hard", bueno)
    notify(f"⏪ La actualización {actual[:7]} me rompía el arranque. He vuelto a {bueno[:7]}. "
           f"Arréglalo en GitHub y me actualizaré otra vez.")
    # que el actualizador no vuelva a bajar el commit roto hasta que haya uno nuevo
    (updater.config.DATA / "skip_commit").write_text(actual, encoding="utf-8")
    return True


def main():
    env = dict(os.environ, AXON_GUARDED="1")
    fallos = 0
    while True:
        inicio = time.time()
        p = subprocess.run([sys.executable, str(ROOT / "main.py"), "--headless"], env=env,
                           stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
        if p.returncode == updater.RESTART_CODE:
            log("[guardian] reinicio por actualización")
            fallos = 0
            continue
        if p.returncode == 0:
            break
        if "Traceback" not in (p.stderr or ""):
            # lo han cerrado desde fuera (Administrador de tareas) o se apagó sin error: solo relanzar
            log(f"[guardian] AXON se cerró sin error (código {p.returncode}), lo relanzo")
            time.sleep(3)
            continue
        err = p.stderr[-6000:]
        log(f"[guardian] AXON se cayó (código {p.returncode}):\n{err}")
        fallos = fallos + 1 if time.time() - inicio < 120 else 1
        if rollback_si_actualizacion(err, time.time() - inicio):
            time.sleep(3)
            continue
        culpable = archivo_culpable(err)
        if culpable and fallos <= 3:
            if fallos == 3:
                self_repair.restore_last(culpable)
                notify(f"⚠️ AXON se caía en bucle: restaurado {culpable.name} a la versión anterior.")
            else:
                self_repair.repair_file(culpable, err)
        if fallos > 4:
            notify("💀 AXON no consigue arrancar. Te toca mirar logs/axon.log")
            time.sleep(600)
            fallos = 0
        time.sleep(3)


if __name__ == "__main__":
    main()
