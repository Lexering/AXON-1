"""
ai_router.py — El "cerebro de repuesto" de A.L.B.E.R.T.O: muchos proveedores de IA GRATIS, uno detrás de otro.

Si Gemini falla, se queda sin cupo o tarda demasiado, Alberto pasa solo al siguiente proveedor, así casi nunca
se queda sin responder. Todos tienen nivel gratuito; solo hace falta poner la clave de los que quieras
(por Telegram, el mensaje se borra solo):

  Proveedor        Clave en /config        Dónde se saca (gratis)
  Gemini           gemini                  aistudio.google.com/apikey            (ya la tienes)
  Groq             groq                    console.groq.com/keys                 (rapidísimo)
  Cerebras         cerebras                cloud.cerebras.ai                     (rapidísimo)
  OpenRouter       openrouter              openrouter.ai/keys                    (modelos :free)
  Mistral          mistral                 console.mistral.ai  (plan Experiment)
  GitHub Models    github_models           github.com/settings/tokens  (token con permiso models)
  SambaNova        sambanova               cloud.sambanova.ai
  Cohere           cohere                  dashboard.cohere.com/api-keys  (clave de prueba)
  Hugging Face     huggingface             huggingface.co/settings/tokens  (la misma de las imágenes)
  Ollama (local)   —                       ollama.com  (en tu PC, sin internet ni límites)
  Pollinations     —                       sin clave (último recurso)

Los nombres de los modelos se leen en directo de cada proveedor (si uno cambia de modelo, no se rompe).
Orden y ajustes: config/ai_router.json  {"order": [...], "disabled": [...]}
"""
from __future__ import annotations

import base64
import json
import re
import threading
import time

import requests

from actions import suite_util as U

TIMEOUT = 60
PROVIDERS = {
    # nombre: (url base OpenAI-compatible, clave(s) en api_keys.json, patrones de modelo preferidos, visión)
    "groq": ("https://api.groq.com/openai/v1", ("groq_api_key",),
             [r"llama-3\.3-70b", r"gpt-oss-120b", r"qwen.*32b", r"llama.*70b", r"llama"], [r"llama-4-scout", r"llama-4", r"vision"]),
    "cerebras": ("https://api.cerebras.ai/v1", ("cerebras_api_key",),
                 [r"gpt-oss-120b", r"llama-3\.3-70b", r"qwen-3.*235b", r"llama"], []),
    "openrouter": ("https://openrouter.ai/api/v1", ("openrouter_api_key",),
                   [r"deepseek.*:free", r"qwen3.*:free", r"llama-3\.3-70b.*:free", r"gemini.*:free", r":free"],
                   [r"(gemini|llama-4|qwen.*vl|mistral-small).*:free"]),
    "mistral": ("https://api.mistral.ai/v1", ("mistral_api_key",),
                [r"^mistral-medium-latest$", r"^mistral-small-latest$", r"^mistral-large-latest$", r"mistral"], [r"pixtral", r"mistral-small-latest"]),
    "github": ("https://models.github.ai/inference", ("github_models_token",),
               [r"openai/gpt-4\.1$", r"openai/gpt-4o$", r"openai/gpt-4\.1-mini", r"gpt"], [r"openai/gpt-4\.1$", r"openai/gpt-4o"]),
    "sambanova": ("https://api.sambanova.ai/v1", ("sambanova_api_key",),
                  [r"DeepSeek-V3", r"Llama-3\.3-70B", r"Llama"], [r"Llama-4", r"Vision"]),
    "cohere": ("https://api.cohere.ai/compatibility/v1", ("cohere_api_key",),
               [r"command-a", r"command-r-plus", r"command"], [r"aya-vision"]),
    "huggingface": ("https://router.huggingface.co/v1", ("huggingface_token", "hf_token"),
                    [r"Llama-3\.3-70B-Instruct", r"Qwen2\.5-72B", r"DeepSeek-V3", r"Llama"], [r"Qwen2\.5-VL", r"Llama-4"]),
    "ollama": ("http://localhost:11434/v1", (), [r"qwen3", r"llama3", r"gemma3", r"mistral", r"."], [r"llava", r"gemma3", r"vision"]),
    "pollinations": ("https://text.pollinations.ai/openai", (), [r"openai"], [r"openai"]),
}
DEFAULT_ORDER = ["gemini", "groq", "cerebras", "openrouter", "mistral", "github", "sambanova", "cohere",
                 "huggingface", "ollama", "pollinations"]
_models_cache: dict = {}
_cooldown: dict = {}
_lock = threading.Lock()
_last_used = {"provider": "", "model": ""}


def _cfg() -> dict:
    return U.load("ai_router.json")


def key_for(name: str) -> str:
    if name == "gemini":
        return U.api_key("gemini_api_key")
    return U.api_key(*PROVIDERS[name][1]) if PROVIDERS[name][1] else ""


def available() -> list[str]:
    c = _cfg()
    order = c.get("order") or DEFAULT_ORDER
    out = []
    for n in order:
        if n in c.get("disabled", []):
            continue
        if n == "gemini":
            if key_for("gemini"):
                out.append(n)
        elif n == "ollama":
            out.append(n)               # se comprueba al usarlo
        elif n == "pollinations" or key_for(n):
            out.append(n)
    return out


# ───────────── modelos ─────────────
def _list_models(name: str) -> list[str]:
    if name in _models_cache and time.time() - _models_cache[name][0] < 6 * 3600:
        return _models_cache[name][1]
    base, _, _, _ = PROVIDERS[name]
    ids: list[str] = []
    try:
        if name == "ollama":
            r = requests.get("http://localhost:11434/api/tags", timeout=2)
            ids = [m["name"] for m in r.json().get("models", [])]
        elif name == "pollinations":
            ids = ["openai"]
        elif name == "github":
            r = requests.get("https://models.github.ai/catalog/models", timeout=15,
                             headers={"Authorization": f"Bearer {key_for(name)}"})
            ids = [m["id"] for m in r.json()]
        else:
            r = requests.get(base + "/models", timeout=15, headers={"Authorization": f"Bearer {key_for(name)}"})
            data = r.json()
            items = data.get("data", data) if isinstance(data, dict) else data
            ids = [m.get("id") or m.get("name") for m in items if isinstance(m, dict)]
            if name == "openrouter":       # solo los gratis
                ids = [i for i in ids if i and i.endswith(":free")]
    except Exception:
        ids = []
    ids = [i for i in ids if i and not re.search(r"(?i)embed|whisper|tts|guard|rerank|moderation|image|audio", i)]
    _models_cache[name] = (time.time(), ids)
    return ids


def pick_model(name: str, vision: bool = False) -> str | None:
    ids = _list_models(name)
    if not ids:
        return None
    pats = PROVIDERS[name][3] if vision else PROVIDERS[name][2]
    if vision and not pats:
        return None
    pinned = _cfg().get("models", {}).get(name)
    if pinned and not vision:
        return pinned
    for p in pats:
        for i in ids:
            if re.search(p, i, re.I):
                return i
    return None if vision else ids[0]


# ───────────── contenido ─────────────
def _to_messages(contents, system: str = "") -> tuple[list, bool]:
    """Convierte lo que se le pasaría a Gemini (texto, imágenes, PDF) en mensajes estilo OpenAI."""
    items = contents if isinstance(contents, list) else [contents]
    parts, has_image = [], False
    for it in items:
        if isinstance(it, str):
            parts.append({"type": "text", "text": it})
            continue
        inline = getattr(it, "inline_data", None)
        if inline is not None and getattr(inline, "data", None):
            mime = inline.mime_type or ""
            if mime.startswith("image/"):
                b64 = base64.b64encode(inline.data).decode()
                parts.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
                has_image = True
            elif mime == "application/pdf":
                parts.append({"type": "text", "text": "DOCUMENTO PDF:\n" + _pdf_text(inline.data)})
            elif mime.startswith("text/"):
                parts.append({"type": "text", "text": inline.data.decode("utf-8", "ignore")})
            continue
        text = getattr(it, "text", None)
        if isinstance(text, str):
            parts.append({"type": "text", "text": text})
        else:
            parts.append({"type": "text", "text": "[archivo que solo puede leer Gemini]"})
    if not has_image:
        msg = {"role": "user", "content": "\n\n".join(p["text"] for p in parts)}
    else:
        msg = {"role": "user", "content": parts}
    msgs = ([{"role": "system", "content": system}] if system else []) + [msg]
    return msgs, has_image


def _pdf_text(data: bytes, limit: int = 300_000) -> str:
    try:
        import fitz
        doc = fitz.open(stream=data, filetype="pdf")
        return "\n".join(p.get_text() for p in doc)[:limit]
    except Exception:
        return "(no he podido leer el PDF)"


# ───────────── llamadas ─────────────
def _gemini(contents, json_mode: bool, model: str | None = None) -> str:
    from google.genai import types
    from actions.documents import _gemini as client
    cfg = types.GenerateContentConfig(response_mime_type="application/json") if json_mode else None
    last = None
    for m in ([model] if model else ["gemini-2.5-flash", "gemini-flash-latest", "gemini-2.5-flash-lite"]):
        try:
            r = client().models.generate_content(model=m, contents=contents, config=cfg)
            if r.text:
                _last_used.update(provider="gemini", model=m)
                return r.text.strip()
        except Exception as e:
            last = e
    raise RuntimeError(f"gemini: {last}")


def _openai_compat(name: str, contents, json_mode: bool, system: str = "") -> str:
    msgs, has_image = _to_messages(contents, system)
    model = pick_model(name, vision=has_image)
    if not model:
        raise RuntimeError(f"{name}: sin modelo {'de visión ' if has_image else ''}disponible")
    if json_mode:
        msgs[-1]["content"] = (msgs[-1]["content"] + "\n\nResponde SOLO con JSON válido, sin texto alrededor."
                               if isinstance(msgs[-1]["content"], str) else
                               msgs[-1]["content"] + [{"type": "text", "text": "Responde SOLO con JSON válido."}])
    body = {"model": model, "messages": msgs, "temperature": 0.4}
    if json_mode and name in ("groq", "mistral", "openrouter", "cerebras", "github"):
        body["response_format"] = {"type": "json_object"}
    headers = {"Content-Type": "application/json"}
    if key_for(name):
        headers["Authorization"] = f"Bearer {key_for(name)}"
    if name == "openrouter":
        headers.update({"HTTP-Referer": "https://alberto-bot.com", "X-Title": "Alberto"})
    url = PROVIDERS[name][0] + ("/chat/completions" if name != "pollinations" else "")
    r = requests.post(url, json=body, headers=headers, timeout=TIMEOUT if name != "ollama" else 300)
    if r.status_code == 400 and "response_format" in body:     # algunos modelos no aceptan json_object
        body.pop("response_format")
        r = requests.post(url, json=body, headers=headers, timeout=TIMEOUT)
    if r.status_code == 429:
        wait = float(r.headers.get("retry-after", 60) or 60)
        _cooldown[name] = time.time() + min(wait, 900)
        raise RuntimeError(f"{name}: sin cupo ahora (429)")
    if r.status_code >= 400:
        if r.status_code in (401, 403):
            _cooldown[name] = time.time() + 3600
        raise RuntimeError(f"{name}: HTTP {r.status_code} {r.text[:150]}")
    data = r.json()
    txt = (data.get("choices") or [{}])[0].get("message", {}).get("content") or ""
    txt = re.sub(r"(?s)<think>.*?</think>", "", txt).strip()       # modelos que "piensan en voz alta"
    if not txt:
        raise RuntimeError(f"{name}: respuesta vacía")
    _last_used.update(provider=name, model=model)
    return txt


def generate(contents, json_mode: bool = False, system: str = "", skip: tuple = ()) -> str:
    """Texto (y visión) con el primer proveedor gratuito que responda."""
    errors = []
    for name in available():
        if name in skip or _cooldown.get(name, 0) > time.time():
            continue
        try:
            if name == "gemini":
                return _gemini(contents if not system else [system] + (contents if isinstance(contents, list) else [contents]),
                               json_mode)
            txt = _openai_compat(name, contents, json_mode, system)
            if json_mode:
                _check_json(txt)
            return txt
        except Exception as e:
            msg = str(e)
            errors.append(msg[:120])
            if name == "gemini" and re.search(r"429|RESOURCE_EXHAUSTED|quota", msg):
                _cooldown["gemini"] = time.time() + 120
    raise RuntimeError("Ningún proveedor de IA ha respondido: " + " | ".join(errors[-4:]))


def _check_json(txt: str):
    t = txt.strip()
    if t.startswith("```"):
        t = re.sub(r"^```\w*\n?|```$", "", t).strip()
    m = re.search(r"[\[{].*[\]}]", t, re.S)
    json.loads(m.group(0) if m else t)


def last_used() -> str:
    return f"{_last_used['provider']} ({_last_used['model']})" if _last_used["provider"] else "ninguno todavía"


def status() -> str:
    lines = []
    for n in DEFAULT_ORDER:
        if n == "gemini":
            ok = bool(key_for(n))
        elif n == "ollama":
            ok = bool(_list_models("ollama"))
        elif n == "pollinations":
            ok = True
        else:
            ok = bool(key_for(n))
        cd = _cooldown.get(n, 0) - time.time()
        lines.append(f"{'✅' if ok else '➖'} {n}" + (f" (descansando {int(cd)} s)" if ok and cd > 0 else "")
                     + ("" if ok else " — sin clave"))
    return "Proveedores de IA (en orden):\n" + "\n".join(lines) + f"\nÚltimo usado: {last_used()}"


def test_all() -> str:
    out = []
    for n in available():
        t0 = time.time()
        try:
            r = generate("Di solo: ok", skip=tuple(x for x in available() if x != n))
            out.append(f"✅ {n}: {time.time() - t0:.1f} s ({last_used()})")
        except Exception as e:
            out.append(f"❌ {n}: {str(e)[:90]}")
    return "\n".join(out)
