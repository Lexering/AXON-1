"""Cerebro de AXON: enruta a modelos gratuitos con fallback y reintentos.
Prueba varios modelos de cada proveedor (cada uno tiene su propio límite gratis):
  Gemini (varios modelos) -> OpenRouter (varios :free) -> Ollama (local, sin límites)
Si un modelo dice «espera» (429), se aparta el tiempo que pida y se usa el siguiente.
Si todos están en pausa, espera un poco y lo vuelve a intentar antes de rendirse."""
import re
import threading
import time
import requests
from core import config
from core.log import log


class BrainError(Exception):
    pass


def _list(key, default):
    return [m.strip() for m in config.get(key, default).split(",") if m.strip()]


GEMINI_MODELS = _list("GEMINI_MODELS", config.GEMINI_MODEL + ",gemini-2.5-flash-lite,gemini-2.0-flash")
OPENROUTER_MODELS = _list("OPENROUTER_MODELS", config.OPENROUTER_MODEL +
                          ",deepseek/deepseek-chat-v3-0324:free,qwen/qwen-2.5-72b-instruct:free,"
                          "google/gemma-3-27b-it:free,mistralai/mistral-small-3.1-24b-instruct:free")
OLLAMA_MODELS = _list("OLLAMA_MODELS", config.OLLAMA_MODEL)
MAX_WAIT = int(config.get("AXON_BRAIN_MAX_WAIT", "40"))   # segundos que espera si todos están en pausa

_pausa = {}      # (proveedor, modelo) -> hasta cuándo no usarlo
_muertos = set()  # modelos que no existen (404): no se vuelven a probar
_lock = threading.Lock()


class _Limite(Exception):
    def __init__(self, msg, espera=60):
        super().__init__(msg)
        self.espera = espera


def _espera_de(r):
    """Cuánto pide esperar el servidor (cabecera Retry-After o retryDelay de Gemini)."""
    ra = r.headers.get("Retry-After")
    if ra and ra.isdigit():
        return int(ra)
    m = re.search(r'"retryDelay":\s*"(\d+)', r.text)
    return int(m.group(1)) if m else 60


def _check(r, nombre):
    if r.status_code == 200:
        return
    if r.status_code == 429:
        raise _Limite(f"{nombre} 429 (límite gratis)", _espera_de(r))
    if r.status_code in (500, 502, 503, 504):
        raise _Limite(f"{nombre} {r.status_code} (servidor saturado)", 20)
    if r.status_code == 404:
        raise LookupError(f"{nombre} no existe")
    raise BrainError(f"{nombre} {r.status_code}: {r.text[:200]}")


def _gemini(model, system, messages):
    if not config.GEMINI_KEY:
        raise BrainError("sin GEMINI_API_KEY")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={config.GEMINI_KEY}"
    contents = [{"role": "model" if m["role"] == "assistant" else "user",
                 "parts": [{"text": m["content"]}]} for m in messages]
    r = requests.post(url, json={"systemInstruction": {"parts": [{"text": system}]}, "contents": contents},
                      timeout=90)
    _check(r, f"Gemini {model}")
    data = r.json()
    try:
        return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
    except (KeyError, IndexError):
        raise BrainError(f"Gemini {model} respuesta vacía ({data.get('promptFeedback', '')})")


def _openrouter(model, system, messages):
    if not config.OPENROUTER_KEY:
        raise BrainError("sin OPENROUTER_API_KEY")
    r = requests.post("https://openrouter.ai/api/v1/chat/completions",
                      headers={"Authorization": f"Bearer {config.OPENROUTER_KEY}", "X-Title": "AXON"},
                      json={"model": model, "messages": [{"role": "system", "content": system}] + messages},
                      timeout=120)
    _check(r, f"OpenRouter {model}")
    data = r.json()
    if "error" in data:
        raise _Limite(f"OpenRouter {model}: {data['error']}", 30)
    return data["choices"][0]["message"]["content"]


def _ollama(model, system, messages):
    try:
        r = requests.post(f"{config.OLLAMA_URL}/api/chat",
                          json={"model": model, "stream": False,
                                "messages": [{"role": "system", "content": system}] + messages},
                          timeout=300)
    except requests.RequestException:
        raise _Limite("Ollama no está encendido", 300)
    _check(r, f"Ollama {model}")
    return r.json()["message"]["content"]


FN = {"gemini": _gemini, "openrouter": _openrouter, "ollama": _ollama}
MODELS = {"gemini": GEMINI_MODELS, "openrouter": OPENROUTER_MODELS, "ollama": OLLAMA_MODELS}


def _candidatos():
    return [(p, m) for p in config.PROVIDERS if p in FN for m in MODELS[p] if (p, m) not in _muertos]


def _intento(system, messages, errores):
    for prov, model in _candidatos():
        if _pausa.get((prov, model), 0) > time.time():
            continue
        try:
            out = FN[prov](model, system, messages)
            if out and out.strip():
                return out
            errores.append(f"{prov}/{model}: vacío")
        except _Limite as e:
            _pausa[(prov, model)] = time.time() + min(e.espera, 900)
            errores.append(str(e))
        except LookupError as e:
            _muertos.add((prov, model))
            log(f"[brain] {e}: lo quito de la lista")
        except requests.RequestException as e:
            _pausa[(prov, model)] = time.time() + 15
            errores.append(f"{prov}/{model}: sin conexión ({e.__class__.__name__})")
        except Exception as e:
            errores.append(f"{prov}/{model}: {e}")
    return None


def think(system: str, messages: list) -> str:
    """Devuelve el texto del primer modelo que funcione."""
    errores = []
    out = _intento(system, messages, errores)
    if out:
        return out
    # todos en pausa: esperar al primero que se libere (máx. MAX_WAIT s) y reintentar
    proximos = [t for (k, t) in _pausa.items() if k in set(_candidatos())]
    if proximos:
        espera = max(0.0, min(proximos) - time.time())
        if espera <= MAX_WAIT:
            log(f"[brain] todos en pausa, espero {espera:.0f}s")
            time.sleep(espera + 1)
            out = _intento(system, messages, errores)
            if out:
                return out
    log("[brain] fallaron todos: " + " | ".join(errores[-6:]))
    raise BrainError("Todos los cerebros fallaron: " + " | ".join(errores[-4:]))


def estado() -> str:
    ahora = time.time()
    filas = []
    for p, m in [(p, m) for p in config.PROVIDERS if p in FN for m in MODELS[p]]:
        if (p, m) in _muertos:
            est = "❌ no existe"
        elif _pausa.get((p, m), 0) > ahora:
            est = f"⏸ pausa {int(_pausa[(p, m)] - ahora)}s"
        else:
            est = "✅ listo"
        filas.append(f"{est}  {p}/{m}")
    return "\n".join(filas)
