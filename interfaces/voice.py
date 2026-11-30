"""Voz: di 'AXON ...' y responde hablando con la voz de Alberto (Gemini «Charon»).
Reconocimiento gratis (Google vía SpeechRecognition). Si faltan librerías, se desactiva sin romper nada."""
import re
from core import agent, config, tts
from core.log import log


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
        if config.WAKE_WORD not in text and "acción" not in text and "axón" not in text:
            continue
        orden = re.split(rf"{config.WAKE_WORD}|axón|acción", text, maxsplit=1)[-1].strip(" ,.")
        if not orden:
            tts.say("Dime.")
            try:
                with mic as src:
                    audio = rec.listen(src, phrase_time_limit=12)
                orden = rec.recognize_google(audio, language=config.VOICE_LANG)
            except Exception:
                continue
        tts.say(agent.chat(orden, "voice"))
