"""Cerebro de AXON: enruta a modelos gratuitos con fallback automático.
Orden por defecto: Gemini (gratis) -> OpenRouter (:free) -> Ollama (local)."""
import time
import requests
from core import config
from core.log import log


class BrainError(Exception):
    pass


def _gemini(system, messages):
    if not config.GEMINI_KEY:
        raise BrainError("sin GEMINI_API_KEY")
    url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
           f"{config.GEMINI_MODEL}:generateContent?key={config.GEMINI_KEY}")
    contents = [{"role": "model" if m["role"] == "assistant" else "user",
                 "parts": [{"text": m["content"]}]} for m in messages]
    body = {"systemInstruction": {"parts": [{"text": system}]}, "contents": contents}
    r = requests.post(url, json=body, timeout=90)
    if r.status_code != 200:
        raise BrainError(f"Gemini {r.status_code}: {r.text[:200]}")
    data = r.json()
    try:
        return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
    except (KeyError, IndexError):
        raise BrainError(f"Gemini respuesta vacía: {str(data)[:200]}")


def _openrouter(system, messages):
    if not config.OPENROUTER_KEY:
        raise BrainError("sin OPENROUTER_API_KEY")
    r = requests.post(
        "https://openrouter.ai/api/v1/chat/completions",
        headers={"Authorization": f"Bearer {config.OPENROUTER_KEY}", "X-Title": "AXON"},
        json={"model": config.OPENROUTER_MODEL,
              "messages": [{"role": "system", "content": system}] + messages},
        timeout=120)
    if r.status_code != 200:
        raise BrainError(f"OpenRouter {r.status_code}: {r.text[:200]}")
    return r.json()["choices"][0]["message"]["content"]


def _ollama(system, messages):
    try:
        r = requests.post(f"{config.OLLAMA_URL}/api/chat",
                          json={"model": config.OLLAMA_MODEL, "stream": False,
                                "messages": [{"role": "system", "content": system}] + messages},
                          timeout=300)
    except requests.RequestException as e:
        raise BrainError(f"Ollama no responde: {e}")
    if r.status_code != 200:
        raise BrainError(f"Ollama {r.status_code}: {r.text[:200]}")
    return r.json()["message"]["content"]


PROVIDERS = {"gemini": _gemini, "openrouter": _openrouter, "ollama": _ollama}
_cooldown = {}  # proveedor -> timestamp hasta el que se salta (p.ej. tras 429)


def think(system: str, messages: list) -> str:
    """Devuelve el texto del primer proveedor que funcione."""
    errors = []
    for name in config.PROVIDERS:
        fn = PROVIDERS.get(name)
        if not fn or _cooldown.get(name, 0) > time.time():
            continue
        try:
            out = fn(system, messages)
            if out and out.strip():
                return out
            errors.append(f"{name}: vacío")
        except Exception as e:
            msg = str(e)
            errors.append(f"{name}: {msg}")
            if "429" in msg or "quota" in msg.lower():
                _cooldown[name] = time.time() + 60
            log(f"[brain] {name} falló -> {msg}")
    raise BrainError("Todos los cerebros fallaron: " + " | ".join(errors))
