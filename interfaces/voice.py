"""Voz: di 'AXON ...' y responde hablando con la voz de Alberto (Gemini «Charon»).
Reconocimiento gratis (Google vía SpeechRecognition). Si faltan librerías, se desactiva sin romper nada."""
import os
import re
import time
from core import agent, config, tts
from core.log import log

# Cómo suele transcribir Google la palabra «AXON» (añade más en AXON_WAKE_WORDS del .env)
_DEFAULT = "axon,axón,acción,action,jackson,yackson,akson,aksón,exon,exxon,áxon,a son,ax on"
WAKE = sorted({w.strip().lower() for w in (config.get("AXON_WAKE_WORDS", _DEFAULT) + "," + config.WAKE_WORD).split(",")
               if w.strip()}, key=len, reverse=True)
WAKE_RE = re.compile(r"\b(" + "|".join(re.escape(w) for w in WAKE) + r")\b")


def _pitido(f=880, ms=120):
    """Pitido corto para que sepas que te ha oído."""
    if os.name == "nt":
        try:
            import winsound
            winsound.Beep(f, ms)
        except Exception:
            pass


def run():
    try:
        import speech_recognition as sr
    except ImportError as e:
        log(f"[voz] desactivada, falta librería: {e}")
        return
    rec = sr.Recognizer()
    rec.dynamic_energy_threshold = True
    try:
        mic = sr.Microphone()
    except Exception as e:
        log(f"[voz] sin micrófono: {e}")
        return
    with mic as src:
        rec.adjust_for_ambient_noise(src, duration=1)
    log(f"[voz] escuchando palabra de activación (voz: {tts.VOICE})")
    fallos_google = 0
    while True:
        try:
            with mic as src:
                audio = rec.listen(src, timeout=30, phrase_time_limit=12)
            text = rec.recognize_google(audio, language=config.VOICE_LANG).lower()
            fallos_google = 0
        except sr.WaitTimeoutError:
            continue
        except sr.UnknownValueError:
            continue           # ruido o algo que no se entiende
        except Exception as e:
            fallos_google += 1
            if fallos_google in (1, 10):
                log(f"[voz] el reconocimiento de Google falla: {e!r}")
            time.sleep(min(fallos_google, 10))
            continue
        m = WAKE_RE.search(text)
        if not m:
            continue
        log(f"[voz] activado con «{text}»")
        _pitido()
        orden = text[m.end():].strip(" ,.")
        if not orden:
            tts.say("Dime.")
            try:
                with mic as src:
                    audio = rec.listen(src, phrase_time_limit=12)
                orden = rec.recognize_google(audio, language=config.VOICE_LANG)
            except Exception:
                continue
        t0 = time.time()
        _pitido(1200, 60)
        resp = agent.chat(orden, "voice")
        log(f"[voz] orden «{orden}» -> respuesta en {time.time() - t0:.1f}s: {resp[:80]}")
        tts.say(resp)
