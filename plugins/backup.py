"""Copias de seguridad cifradas (AES vía Fernet). Pon AXON_BACKUP_DEST en una carpeta de
OneDrive / Google Drive para que se suban solas a la nube ya cifradas."""
import datetime
import io
import zipfile
from pathlib import Path
from core.tools import tool
from core import config

EXCLUIR = {"venv", ".venv", "__pycache__", "node_modules", ".git"}


@tool("Hace una copia cifrada de una carpeta (p.ej. Alberto, AXON o tus proyectos) en el destino configurado.")
def backup_cifrado(carpeta: str):
    from cryptography.fernet import Fernet
    if not config.BACKUP_KEY:
        return "Falta AXON_BACKUP_KEY en .env (genera una con generar_clave_backup)."
    src = Path(carpeta).expanduser()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in src.rglob("*"):
            if f.is_file() and not (EXCLUIR & set(f.relative_to(src).parts)):
                z.write(f, f.relative_to(src))
    dest = Path(config.BACKUP_DEST)
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / f"{src.name}_{datetime.datetime.now():%Y%m%d-%H%M}.axonbak"
    out.write_bytes(Fernet(config.BACKUP_KEY.encode()).encrypt(buf.getvalue()))
    return f"Backup cifrado: {out} ({out.stat().st_size // 1024} KB)"


@tool("Restaura un backup .axonbak en una carpeta.")
def restaurar_backup(archivo: str, destino: str):
    from cryptography.fernet import Fernet
    data = Fernet(config.BACKUP_KEY.encode()).decrypt(Path(archivo).read_bytes())
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        z.extractall(destino)
    return f"Restaurado en {destino}"


@tool("Genera una clave nueva para los backups cifrados (guárdala en .env y en un sitio seguro).")
def generar_clave_backup():
    from cryptography.fernet import Fernet
    return Fernet.generate_key().decode()
