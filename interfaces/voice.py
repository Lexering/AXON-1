"""Voz: di 'AXON ...' y responde hablando con la voz de Alberto (Gemini «Charon»).
Reconocimiento gratis (Google vía SpeechRecognition). Si faltan librerías, se desactiva sin romper nada."""
import re
from core import agent, config, tts
from core.log import log

# Cómo suele transcribir Google la palabra «AXON» (añade más en AXON_WAKE_WORDS del .env)
_DEFAULT = "axon,axón,acción,action,jackson,yackson,akson,aksón,exon,exxon,áxon,a son,ax on"
WAKE = sorted({w.strip().lower() for w in (config.get("AXON_WAKE_WORDS", _DEFAULT) + "," + config.WAKE_WORD).split(",")
               if w.strip()}, key=len, reverse=True)
WAKE_RE = re.compile(r"\b(" + "|".join(re.escape(w) for w in WAKE) + r")\b")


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
    while True:
        try:
            with mic as src:
                audio = rec.listen(src, phrase_time_limit=12)
            text = rec.recognize_google(audio, language=config.VOICE_LANG).lower()
        except Exception:
            continue
        m = WAKE_RE.search(text)
        if not m:
            continue
        log(f"[voz] activado con «{text}»")
        orden = text[m.end():].strip(" ,.")
        if not orden:
            tts.say("Dime.")
            try:
                with mic as src:
                    audio = rec.listen(src, phrase_time_limit=12)
                orden = rec.recognize_google(audio, language=config.VOICE_LANG)
            except Exception:
                continue
        tts.say(agent.chat(orden, "voice"))
