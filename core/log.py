import datetime
import threading
from core.config import LOGS

_lock = threading.Lock()
_listeners = []  # funciones que reciben avisos importantes (p.ej. Telegram)


def log(msg: str, file: str = "axon.log"):
    line = f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    with _lock:
        with open(LOGS / file, "a", encoding="utf-8") as f:
            f.write(line + "\n")


def notify(msg: str):
    """Aviso importante: se registra y se envía a los listeners (Telegram)."""
    log("[AVISO] " + msg)
    if not _listeners:  # p.ej. desde el guardián: enviar directo a Telegram
        from core import config
        if config.TELEGRAM_TOKEN and config.TELEGRAM_ADMIN_ID:
            try:
                import requests
                requests.post(f"https://api.telegram.org/bot{config.TELEGRAM_TOKEN}/sendMessage",
                              json={"chat_id": config.TELEGRAM_ADMIN_ID, "text": msg}, timeout=15)
            except Exception:
                pass
    for fn in list(_listeners):
        try:
            fn(msg)
        except Exception:
            pass


def add_listener(fn):
    _listeners.append(fn)
