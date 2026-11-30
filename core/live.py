"""Voz en tiempo real de AXON, igual que Alberto: Gemini Live (entiende, piensa y habla con «Charon»
en una sola conexión). Siempre escuchando en segundo plano; se puede silenciar desde el fondo.
Usa todas las herramientas de AXON y de Alberto."""
import asyncio
import queue
import threading
import time
import traceback
from datetime import datetime
from core import config, events, tools
from core.log import log

LIVE_MODEL = config.get("AXON_LIVE_MODEL", "models/gemini-2.5-flash-native-audio-preview-12-2025")
VOICE = config.get("AXON_TTS_VOICE", "Charon")
IN_RATE, OUT_RATE, CHUNK = 16000, 24000, 1024
NO_EXPONER = {"alberto", "alberto_ayuda", "hablar"}   # en voz se usan las acciones de Alberto directamente

_textos = queue.Queue()     # textos escritos en el fondo que se le mandan a la sesión de voz
_ctrl = {"silenciado": config.get_bool("AXON_LIVE_SILENCIADO", False), "cortar": False}
events.estado["silenciado"] = _ctrl["silenciado"]
activo = False


# ---------- herramientas ----------
def _decl_axon(nombre, t):
    tipos = {"str": "STRING", "int": "INTEGER", "bool": "BOOLEAN", "float": "NUMBER"}
    props, req = {}, []
    for p, spec in t["params"].items():
        base = spec.split("=")[0]
        if base not in tipos:
            continue
        props[p] = {"type": tipos[base]}
        if "=" not in spec:
            req.append(p)
    d = {"name": nombre, "description": t["desc"][:1000]}
    if props:
        d["parameters"] = {"type": "OBJECT", "properties": props}
        if req:
            d["parameters"]["required"] = req
    return d


def _declaraciones():
    decls = {}
    try:
        from plugins import alberto as A
        decls.update({n: d for n, d in A.DECLS.items()})
    except Exception as e:
        log(f"[live] sin acciones de Alberto: {e!r}")
    for n, t in tools.REGISTRY.items():
        if n not in NO_EXPONER:
            decls[n] = _decl_axon(n, t)          # las de AXON mandan si se llaman igual
    return list(decls.values())


def _ejecutar(nombre, args):
    events.push("tool", f"⚙ {nombre}")
    if nombre in tools.REGISTRY:
        from core import agent
        return agent.run_tool(nombre, args)     # con autorreparación incluida
    from plugins import alberto as A
    return str(A._ejecutar(nombre, args))[:4000]


def _prompt():
    from core.personality import PERSONA
    from core import memory
    facts = "\n".join(f"- {k}: {v}" for k, v in memory.facts().items()) or "(nada aún)"
    base = PERSONA.split("HERRAMIENTAS")[0].format(owner=config.OWNER)
    try:
        from plugins.alberto import GUIA
    except Exception:
        GUIA = ""
    return (f"[FECHA Y HORA] {datetime.now():%A %d/%m/%Y %H:%M}\n\n{base}\n"
            "Estás hablando por VOZ: respuestas cortas, naturales, sin markdown ni listas. "
            "Usa las herramientas cuando haga falta y nunca inventes sus resultados. "
            "Si una herramienta responde [Tarea en segundo plano], dilo en una frase y sigue. "
            "Los mensajes [SISTEMA] Aviso son alertas reales: díselas en una frase. "
            "Los mensajes [Escrito] vienen del teclado del fondo de pantalla.\n"
            f"{GUIA}\nDatos que {config.OWNER} te pidió recordar:\n{facts}")


def decir_aviso(texto: str) -> bool:
    """Para avisos: se lo pasa a la sesión de voz para que lo diga con su voz. False si no hay sesión."""
    if not activo:
        return False
    _textos.put(f"[SISTEMA] Aviso para {config.OWNER}: {texto} Díselo en una frase.")
    return True


def enviar_texto(texto: str):
    events.push("user", texto)
    _textos.put(f"[Escrito] {texto}")


def silenciar(si: bool):
    _ctrl["silenciado"] = si
    events.estado["silenciado"] = si
    events.set_estado("silenciado" if si else "escuchando")


def cortar():
    _ctrl["cortar"] = True


# ---------- motor ----------
class Motor:
    def __init__(self):
        self.handle = None
        self.hablando_hasta = 0.0

    def _config(self, types):
        return types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            output_audio_transcription={},
            input_audio_transcription={},
            system_instruction=_prompt(),
            tools=[{"function_declarations": _declaraciones()}],
            session_resumption=types.SessionResumptionConfig(handle=self.handle),
            context_window_compression=types.ContextWindowCompressionConfig(sliding_window=types.SlidingWindow()),
            realtime_input_config=types.RealtimeInputConfig(
                automatic_activity_detection=types.AutomaticActivityDetection(
                    end_of_speech_sensitivity=types.EndSensitivity.END_SENSITIVITY_HIGH,
                    prefix_padding_ms=200, silence_duration_ms=550)),
            speech_config=types.SpeechConfig(voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=VOICE))),
        )

    async def sesion(self, client, types, sd):
        loop = asyncio.get_running_loop()
        async with client.aio.live.connect(model=LIVE_MODEL, config=self._config(types)) as s:
            global activo
            activo = True
            events.set_estado("silenciado" if _ctrl["silenciado"] else "escuchando")
            events.push("sys", "Voz conectada")
            log("[live] conectado")
            salida = asyncio.Queue()
            mic_q = asyncio.Queue(maxsize=200)

            def cb_mic(indata, frames, t, status):
                # medio dúplex: mientras AXON habla no le mandamos el micro (no se oye a sí mismo)
                if _ctrl["silenciado"] or time.time() < self.hablando_hasta:
                    return
                loop.call_soon_threadsafe(lambda d=bytes(indata): mic_q.full() or mic_q.put_nowait(d))

            async def enviar_mic():
                while True:
                    try:
                        d = await asyncio.wait_for(mic_q.get(), 10)
                    except asyncio.TimeoutError:
                        d = b"\x00\x00" * CHUNK          # silencio para que no se cierre la sesión
                    await s.send_realtime_input(audio=types.Blob(data=d, mime_type=f"audio/pcm;rate={IN_RATE}"))

            async def enviar_textos():
                while True:
                    try:
                        t = _textos.get_nowait()
                    except queue.Empty:
                        await asyncio.sleep(0.2)
                        continue
                    events.set_estado("pensando")
                    await s.send_client_content(turns=types.Content(role="user", parts=[types.Part(text=t)]),
                                                turn_complete=True)

            pendientes = set()

            async def herramientas(tc):
                resps = []
                for fc in tc.function_calls:
                    try:
                        res = await loop.run_in_executor(None, _ejecutar, fc.name, dict(fc.args or {}))
                    except Exception as e:
                        res = f"Error: {e}"
                    resps.append(types.FunctionResponse(id=fc.id, name=fc.name, response={"result": res}))
                await s.send_tool_response(function_responses=resps)

            async def recibir():
                while True:
                    async for r in s.receive():
                        if r.data:
                            events.set_estado("hablando")
                            await salida.put(r.data)
                        su = getattr(r, "session_resumption_update", None)
                        if su and su.resumable and su.new_handle:
                            self.handle = su.new_handle
                        sc = r.server_content
                        if sc:
                            if getattr(sc, "interrupted", False):
                                while not salida.empty():
                                    salida.get_nowait()
                            if sc.input_transcription and sc.input_transcription.text:
                                events.push("user", sc.input_transcription.text)
                            if sc.output_transcription and sc.output_transcription.text:
                                events.push("axon", sc.output_transcription.text)
                        if r.tool_call:
                            events.set_estado("pensando")
                            t = asyncio.create_task(herramientas(r.tool_call))   # sin bloquear el audio
                            pendientes.add(t)
                            t.add_done_callback(pendientes.discard)

            async def reproducir():
                with sd.RawOutputStream(samplerate=OUT_RATE, channels=1, dtype="int16", blocksize=CHUNK) as out:
                    while True:
                        try:
                            d = await asyncio.wait_for(salida.get(), 0.4)
                        except asyncio.TimeoutError:
                            if events.estado["voz"] == "hablando":
                                events.set_estado("silenciado" if _ctrl["silenciado"] else "escuchando")
                            continue
                        if _ctrl["cortar"]:
                            _ctrl["cortar"] = False
                            while not salida.empty():
                                salida.get_nowait()
                            continue
                        self.hablando_hasta = time.time() + len(d) / (OUT_RATE * 2) + 0.35
                        await loop.run_in_executor(None, out.write, d)

            with sd.RawInputStream(samplerate=IN_RATE, channels=1, dtype="int16", blocksize=CHUNK, callback=cb_mic):
                async with asyncio.TaskGroup() as tg:
                    for c in (enviar_mic(), enviar_textos(), recibir(), reproducir()):
                        tg.create_task(c)

    async def bucle(self):
        from google import genai
        from google.genai import types
        import sounddevice as sd
        client = genai.Client(api_key=config.GEMINI_KEY, http_options={"api_version": "v1beta"})
        espera = 2
        while True:
            global activo
            t0 = time.time()
            try:
                events.set_estado("conectando")
                await self.sesion(client, types, sd)
            except Exception as e:
                activo = False
                err = "".join(traceback.format_exception_only(type(e), e)).strip()
                if hasattr(e, "exceptions"):
                    err += " | " + " | ".join(repr(x)[:200] for x in e.exceptions)
                log(f"[live] sesión cerrada: {err[:600]}")
                events.set_estado("error")
                if self.handle and time.time() - t0 < 5:
                    self.handle = None                    # código de reanudación caducado
                espera = 2 if time.time() - t0 > 60 else min(espera * 2, 60)
            await asyncio.sleep(espera)


def run():
    if not config.GEMINI_KEY:
        log("[live] falta GEMINI_API_KEY")
        return
    try:
        import sounddevice  # noqa: F401
        from google import genai  # noqa: F401
    except ImportError as e:
        log(f"[live] falta librería ({e.name}): ejecuta INSTALAR_MODULOS_ALBERTO.bat")
        events.set_estado("error")
        return
    asyncio.run(Motor().bucle())
