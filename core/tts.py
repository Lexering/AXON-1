"""Voz de AXON: la misma que Alberto (Gemini TTS, voz «Charon»).
Si Gemini falla (sin clave, límite gratis agotado, sin internet) usa la voz de Windows (pyttsx3)."""
import base64
import io
import re
import threading
import time
import wave
import requests
from core import config
from core.log import log

VOICE = config.get("AXON_TTS_VOICE", "Charon")
MODELS = [m.strip() for m in config.get(
    "AXON_TTS_MODELS", "gemini-3.1-flash-tts-preview,gemini-2.5-flash-preview-tts").split(",") if m.strip()]
STYLE = config.get("AXON_TTS_STYLE", "Habla en español de España, tono seco y sarcástico, ritmo ágil:")

_lock = threading.Lock()
_cooldown = 0.0
_fallback = None


def _clean(text: str) -> str:
    text = re.sub(r"```.*?```", " ", text, flags=re.S)       # sin bloques de código
    text = re.sub(r"[`*#_>|\[\]]", "", text)
    return re.sub(r"\s+", " ", text).strip()[:1200]


def _gemini_wav(text: str) -> bytes:
    if not config.GEMINI_KEY:
        raise RuntimeError("sin GEMINI_API_KEY")
    body = {
        "contents": [{"parts": [{"text": f"{STYLE} {text}"}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": VOICE}}},
        },
    }
    last = ""
    for model in MODELS:
        url = (f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
               f"?key={config.GEMINI_KEY}")
        r = requests.post(url, json=body, timeout=60)
        if r.status_code != 200:
            last = f"{model} {r.status_code}: {r.text[:150]}"
            if r.status_code == 429:
                raise RuntimeError("429 " + last)
            continue
        part = r.json()["candidates"][0]["content"]["parts"][0]
        pcm = base64.b64decode(part["inlineData"]["data"])   # PCM 24 kHz, mono, 16 bits
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(24000)
            w.writeframes(pcm)
        return buf.getvalue()
    raise RuntimeError(last or "ningún modelo TTS disponible")


def _play_wav(data: bytes):
    import os
    if os.name == "nt":
        import winsound
        winsound.PlaySound(data, winsound.SND_MEMORY)
    else:  # Linux (Parrot): aplay
        import subprocess
        subprocess.run(["aplay", "-q", "-"], input=data)


def _windows_voice(text: str):
    global _fallback
    import pyttsx3
    if _fallback is None:
        _fallback = pyttsx3.init()
        for v in _fallback.getProperty("voices"):
            if "spanish" in v.name.lower() or "español" in v.name.lower():
                _fallback.setProperty("voice", v.id)
                break
        _fallback.setProperty("rate", 185)
    _fallback.say(text)
    _fallback.runAndWait()


def say(text: str):
    """Dice el texto en voz alta (bloquea hasta terminar)."""
    global _cooldown
    text = _clean(text)
    if not text:
        return
    with _lock:
        if time.time() > _cooldown:
            try:
                _play_wav(_gemini_wav(text))
                return
            except Exception as e:
                log(f"[voz] Gemini TTS falló, uso la voz de Windows: {e}")
                if "429" in str(e):
                    _cooldown = time.time() + 600   # límite gratis: 10 min con la voz de Windows
        try:
            _windows_voice(text)
        except Exception as e:
            log(f"[voz] tampoco hay voz de Windows: {e}")
