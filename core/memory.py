"""Memoria de AXON: historial de conversación y datos que le pides recordar (SQLite)."""
import sqlite3
import threading
import time
from core.config import DATA

_db = sqlite3.connect(DATA / "axon.db", check_same_thread=False)
_lock = threading.Lock()
with _lock:
    _db.executescript("""
    CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY, channel TEXT, role TEXT, content TEXT, ts REAL);
    CREATE TABLE IF NOT EXISTS facts(key TEXT PRIMARY KEY, value TEXT, ts REAL);
    """)
    _db.commit()


def add(channel, role, content):
    with _lock:
        _db.execute("INSERT INTO history(channel, role, content, ts) VALUES(?,?,?,?)",
                    (channel, role, content, time.time()))
        _db.commit()


def recent(channel, n=20):
    with _lock:
        rows = _db.execute("SELECT role, content FROM history WHERE channel=? ORDER BY id DESC LIMIT ?",
                           (channel, n)).fetchall()
    return [{"role": r, "content": c} for r, c in reversed(rows)]


def clear(channel):
    with _lock:
        _db.execute("DELETE FROM history WHERE channel=?", (channel,))
        _db.commit()


def remember(key, value):
    with _lock:
        _db.execute("INSERT OR REPLACE INTO facts VALUES(?,?,?)", (key, value, time.time()))
        _db.commit()


def forget(key):
    with _lock:
        _db.execute("DELETE FROM facts WHERE key=?", (key,))
        _db.commit()


def facts():
    with _lock:
        return dict(_db.execute("SELECT key, value FROM facts").fetchall())
