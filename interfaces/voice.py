"""Voz: di 'AXON ...' y responde hablando. Reconocimiento gratis (Google vía SpeechRecognition)
y voz offline de Windows (pyttsx3). Si faltan librerías, se desactiva sin romper nada."""
import re
from core import agent, config
from core.log import log


def run():
    try:
        import speech_recognition as sr
        import pyttsx3
    except ImportError as e:
        log(f"[voz] desactivada, falta librería: {e}")
        return
    tts = pyttsx3.init()
    for v in tts.getProperty("voices"):
        if "spanish" in v.name.lower() or "es" in "".join(v.languages if isinstance(v.languages, list) else []).lower():
            tts.setProperty("voice", v.id)
            break
    tts.setProperty("rate", 185)

    def say(t):
        t = re.sub(r"[`*#_>]", "", t)
        tts.say(t)
        tts.runAndWait()

    rec = sr.Recognizer()
    rec.dynamic_energy_threshold = True
    try:
        mic = sr.Microphone()
    except Exception as e:
        log(f"[voz] sin micrófono: {e}")
        return
    with mic as src:
        rec.adjust_for_ambient_noise(src, duration=1)
    log("[voz] escuchando palabra de activación")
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
            say("Dime.")
            try:
                with mic as src:
                    audio = rec.listen(src, phrase_time_limit=12)
                orden = rec.recognize_google(audio, language=config.VOICE_LANG)
            except Exception:
                continue
        say(agent.chat(orden, "voice"))
