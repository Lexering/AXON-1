"""Eventos en directo para el fondo de pantalla: estado de AXON y conversación."""
import collections
import threading
import time

_lock = threading.Lock()
_eventos = collections.deque(maxlen=200)
_n = 0
estado = {"voz": "apagada", "silenciado": False, "desde": time.time()}


def push(tipo: str, texto: str = ""):
    """tipo: user | axon | tool | sys"""
    global _n
    with _lock:
        _n += 1
        if tipo in ("user", "axon") and _eventos and _eventos[-1]["tipo"] == tipo \
                and time.time() - _eventos[-1]["t"] < 4:
            _eventos[-1]["texto"] += texto      # las transcripciones llegan a trozos
            _eventos[-1]["id"] = _n
            _eventos[-1]["t"] = time.time()
        else:
            _eventos.append({"id": _n, "tipo": tipo, "texto": texto, "t": time.time()})


def set_estado(voz: str):
    """escuchando | hablando | pensando | conectando | silenciado | apagada | error"""
    estado["voz"] = voz
    estado["desde"] = time.time()


def desde(n: int):
    with _lock:
        return [dict(e) for e in _eventos if e["id"] > n], _n
