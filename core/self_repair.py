"""Autorreparación automática de AXON (sin pedir permiso).
1. Una herramienta revienta -> se le pasa al cerebro el código + el traceback.
2. El cerebro devuelve el archivo corregido completo.
3. Se comprueba que compila, se hace copia de seguridad del original, se escribe y se recarga.
4. Si la versión nueva también falla, se restaura la copia y se avisa por Telegram."""
import datetime
import re
import shutil
from pathlib import Path
from core import brain, config
from core.log import log, notify

REPAIR_SYSTEM = """Eres el módulo de autorreparación de AXON. Te paso un archivo Python que ha fallado
y el error. Devuelve EL ARCHIVO COMPLETO corregido dentro de un único bloque ```python```.
No cambies nombres de funciones ni el decorador @tool. No añadas explicaciones fuera del bloque."""


def _extract_code(text: str):
    m = re.search(r"```(?:python|py)?\s*\n(.*?)```", text, re.S)
    return (m.group(1) if m else text).strip() + "\n"


def backup(path: Path) -> Path:
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = config.BACKUPS / f"{path.name}.{stamp}.bak"
    shutil.copy2(path, dest)
    return dest


def repair_file(path, error_text: str, context: str = "") -> bool:
    """Intenta arreglar un archivo del proyecto. Devuelve True si lo ha reescrito."""
    if not config.SELF_REPAIR:
        return False
    path = Path(path).resolve()
    if config.ROOT not in path.parents:
        log(f"[repair] {path} está fuera de AXON, no lo toco")
        return False
    original = path.read_text(encoding="utf-8")
    prompt = (f"ARCHIVO: {path.name}\n```python\n{original}\n```\n\nERROR:\n{error_text[-4000:]}\n"
              f"{context}")
    try:
        fixed = _extract_code(brain.think(REPAIR_SYSTEM, [{"role": "user", "content": prompt}]))
        compile(fixed, str(path), "exec")
    except Exception as e:
        log(f"[repair] no se pudo generar arreglo para {path.name}: {e}", "repairs.log")
        return False
    if fixed.strip() == original.strip():
        return False
    bak = backup(path)
    path.write_text(fixed, encoding="utf-8")
    log(f"[repair] {path.name} reescrito (copia: {bak.name})\nError: {error_text[-500:]}", "repairs.log")
    notify(f"🔧 Me he autorreparado: {path.name}. Copia del original en {bak.name}")
    return True


def restore_last(path) -> bool:
    path = Path(path)
    baks = sorted(config.BACKUPS.glob(f"{path.name}.*.bak"))
    if not baks:
        return False
    shutil.copy2(baks[-1], path)
    log(f"[repair] restaurado {path.name} desde {baks[-1].name}", "repairs.log")
    return True
