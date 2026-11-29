"""Configuración de AXON: lee el archivo .env sin dependencias externas."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
LOGS = ROOT / "logs"
BACKUPS = ROOT / ".axon_backups"
for d in (DATA, LOGS, BACKUPS):
    d.mkdir(exist_ok=True)


def _load_env(path: Path):
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env(ROOT / ".env")


def get(key: str, default: str = "") -> str:
    return os.environ.get(key, default)


def get_bool(key: str, default: bool = False) -> bool:
    v = os.environ.get(key)
    if v is None:
        return default
    return v.lower() in ("1", "true", "si", "sí", "yes", "on")


OWNER = get("AXON_OWNER", "Ouail")

# Cerebro (orden de fallback)
PROVIDERS = [p.strip() for p in get("AXON_PROVIDERS", "gemini,openrouter,ollama").split(",") if p.strip()]
GEMINI_KEY = get("GEMINI_API_KEY")
GEMINI_MODEL = get("GEMINI_MODEL", "gemini-2.5-flash")
OPENROUTER_KEY = get("OPENROUTER_API_KEY")
OPENROUTER_MODEL = get("OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct:free")
OLLAMA_URL = get("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = get("OLLAMA_MODEL", "qwen2.5-coder:7b")

# Interfaces
ENABLE_CLI = get_bool("AXON_CLI", True)
ENABLE_TELEGRAM = get_bool("AXON_TELEGRAM", True)
ENABLE_WEB = get_bool("AXON_WEB", True)
ENABLE_VOICE = get_bool("AXON_VOICE", True)

TELEGRAM_TOKEN = get("TELEGRAM_BOT_TOKEN")
TELEGRAM_ADMIN_ID = get("TELEGRAM_ADMIN_ID")  # solo este chat puede hablar con AXON

WEB_HOST = get("AXON_WEB_HOST", "127.0.0.1")
WEB_PORT = int(get("AXON_WEB_PORT", "7777"))
WEB_TOKEN = get("AXON_WEB_TOKEN")  # contraseña del panel y de los heartbeats

WAKE_WORD = get("AXON_WAKE_WORD", "axon").lower()
VOICE_LANG = get("AXON_VOICE_LANG", "es-ES")

SELF_REPAIR = get_bool("AXON_SELF_REPAIR", True)
BACKUP_KEY = get("AXON_BACKUP_KEY")
BACKUP_DEST = get("AXON_BACKUP_DEST", str(ROOT / "backups_cifrados"))
