"""
media_ai.py — Fotos y vídeos con IA GRATIS para A.L.B.E.R.T.O.

FOTOS (prueba uno detrás de otro hasta que sale):
  1. Hugging Face  FLUX.1-schnell        (clave gratis: /config huggingface hf_…)
  2. Together AI   FLUX.1-schnell-Free   (clave gratis: /config together …)
  3. Cloudflare    Workers AI FLUX       (gratis 10.000 usos/día: /config cloudflare_id … y /config cloudflare_token …)
  4. Pollinations  (sin clave)
  5. Gemini        (solo si lo demás falla; Google puede cobrarlo)
VÍDEOS:
  modo "ia"      vídeo generado por IA de verdad (Hugging Face: LTX-Video / Wan). Gratis pero con cupo diario
                 pequeño y cola; a veces tarda o no hay hueco.
  modo "escenas" SIEMPRE funciona: la IA escribe un guion, crea las imágenes de cada escena, las anima
                 (zoom y movimiento), añade voz en off (voces de Microsoft gratis), subtítulos y música
                 suave, y lo monta en MP4. Ideal para reels, anuncios, presentaciones y explicaciones.
  modo "auto"    prueba "ia" y, si no hay hueco, hace "escenas".
Todo se guarda en Vídeos\\Alberto (o Imágenes\\Alberto) y se abre al terminar.
"""
from __future__ import annotations

import asyncio
import io
import json
import os
import random
import shutil
import subprocess
import tempfile
import time
import urllib.parse
from pathlib import Path

import requests

from actions import suite_util as U

SIZES = {"16:9": (1344, 768), "9:16": (768, 1344), "1:1": (1024, 1024), "4:3": (1152, 864), "3:4": (864, 1152)}
VOICES = {"es": "es-ES-AlvaroNeural", "es_f": "es-ES-ElviraNeural", "en": "en-GB-RyanNeural", "en_f": "en-GB-SoniaNeural"}


def _english(prompt: str) -> str:
    try:
        return U.ai("Translate to English for an image generator. Keep every detail, add nothing. Reply ONLY with the "
                    "translation:\n" + prompt).strip().strip('"') or prompt
    except Exception:
        return prompt


# ═════════════════════════ FOTOS ═════════════════════════
def _hf(prompt, w, h):
    tok = U.api_key("huggingface_token", "hf_token")
    if not tok:
        raise RuntimeError("sin clave")
    for model in ("black-forest-labs/FLUX.1-schnell", "stabilityai/stable-diffusion-xl-base-1.0"):
        r = requests.post(f"https://router.huggingface.co/hf-inference/models/{model}",
                          headers={"Authorization": f"Bearer {tok}", "Accept": "image/png"},
                          json={"inputs": prompt, "parameters": {"width": w, "height": h}}, timeout=150)
        if r.ok and r.headers.get("content-type", "").startswith("image"):
            return r.content
    raise RuntimeError(f"HTTP {r.status_code}")


def _together(prompt, w, h):
    k = U.api_key("together_api_key")
    if not k:
        raise RuntimeError("sin clave")
    r = requests.post("https://api.together.xyz/v1/images/generations", timeout=120,
                      headers={"Authorization": f"Bearer {k}"},
                      json={"model": "black-forest-labs/FLUX.1-schnell-Free", "prompt": prompt, "width": w - w % 16,
                            "height": h - h % 16, "steps": 4, "n": 1, "response_format": "b64_json"})
    r.raise_for_status()
    import base64
    return base64.b64decode(r.json()["data"][0]["b64_json"])


def _cloudflare(prompt, w, h):
    acc, tok = U.api_key("cloudflare_account_id"), U.api_key("cloudflare_api_token")
    if not (acc and tok):
        raise RuntimeError("sin clave")
    r = requests.post(f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/@cf/black-forest-labs/flux-1-schnell",
                      headers={"Authorization": f"Bearer {tok}"}, json={"prompt": prompt, "steps": 6}, timeout=120)
    r.raise_for_status()
    import base64
    return base64.b64decode(r.json()["result"]["image"])


def _pollinations(prompt, w, h):
    url = (f"https://image.pollinations.ai/prompt/{urllib.parse.quote(prompt[:900])}"
           f"?width={w}&height={h}&nologo=true&model=flux&seed={random.randint(1, 10**6)}")
    r = requests.get(url, timeout=180)
    if r.ok and r.headers.get("content-type", "").startswith("image"):
        return r.content
    raise RuntimeError(f"HTTP {r.status_code}")


def _gemini_img(prompt, w, h):
    from actions.image_studio import generate_image
    aspect = min(SIZES, key=lambda k: abs(SIZES[k][0] / SIZES[k][1] - w / h))
    img, _, _ = generate_image(prompt, aspect)
    return img


IMAGE_CHAIN = [("Hugging Face", _hf), ("Together", _together), ("Cloudflare", _cloudflare),
               ("Pollinations", _pollinations), ("Gemini", _gemini_img)]


def image_bytes(prompt: str, aspect: str = "1:1", translate: bool = True, free_only: bool = False) -> tuple[bytes, str]:
    w, h = SIZES.get(aspect, SIZES["1:1"])
    p = _english(prompt) if translate else prompt
    errs = []
    for name, fn in IMAGE_CHAIN:
        if free_only and name == "Gemini":
            continue
        try:
            data = fn(p if name != "Gemini" else prompt, w, h)
            if data and len(data) > 2000:
                return data, name
        except Exception as e:
            errs.append(f"{name}: {str(e)[:60]}")
    raise RuntimeError("No he podido crear la imagen (" + "; ".join(errs) + ")")


def make_image(prompt: str, aspect: str = "1:1", count: int = 1) -> list[Path]:
    from PIL import Image
    out = []
    folder = Path.home() / "Pictures" / "Alberto"
    folder.mkdir(parents=True, exist_ok=True)
    for i in range(max(1, min(count, 6))):
        data, src = image_bytes(prompt + ("" if i == 0 else f" (variation {i + 1})"), aspect, translate=True)
        p = folder / f"{U.stamp()}_{i + 1}.png"
        Image.open(io.BytesIO(data)).save(p)
        out.append(p)
    return out


# ═════════════════════════ VÍDEO IA (Hugging Face) ═════════════════════════
def video_ai(prompt: str, aspect: str = "16:9") -> Path:
    tok = U.api_key("huggingface_token", "hf_token")
    if not tok:
        raise RuntimeError("hace falta la clave gratis de Hugging Face (/config huggingface hf_…)")
    p = _english(prompt)
    errs = []
    # 1) Inference Providers (créditos gratis mensuales de Hugging Face)
    try:
        from huggingface_hub import InferenceClient
        cli = InferenceClient(token=tok, timeout=600)
        for model in U.load("media_ai.json").get("video_models") or ["Lightricks/LTX-Video", "Wan-AI/Wan2.1-T2V-1.3B"]:
            try:
                data = cli.text_to_video(p, model=model)
                if data:
                    return _save_video(data)
            except Exception as e:
                errs.append(f"{model}: {str(e)[:80]}")
    except ImportError:
        errs.append("huggingface_hub no instalado")
    # 2) Spaces públicos (cola y cupo diario gratis con tu cuenta)
    try:
        from gradio_client import Client
        for space in U.load("media_ai.json").get("video_spaces") or ["Lightricks/ltx-video-distilled"]:
            try:
                c = Client(space, hf_token=tok, verbose=False)
                res = c.predict(p, api_name=U.load("media_ai.json").get("space_api", "/text_to_video"))
                path = res[0] if isinstance(res, (list, tuple)) else res
                if isinstance(path, dict):
                    path = path.get("video") or path.get("path")
                if path and Path(str(path)).exists():
                    return _save_video(Path(str(path)).read_bytes())
            except Exception as e:
                errs.append(f"{space}: {str(e)[:80]}")
    except ImportError:
        errs.append("gradio_client no instalado")
    raise RuntimeError("Vídeo IA no disponible ahora (" + "; ".join(errs[-3:]) + ")")


def _video_dir() -> Path:
    d = Path.home() / "Videos" / "Alberto"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _save_video(data: bytes) -> Path:
    p = _video_dir() / f"video_ia_{U.stamp()}.mp4"
    p.write_bytes(data)
    return p


# ═════════════════════════ VÍDEO POR ESCENAS (siempre funciona) ═════════════════════════
def _script(prompt: str, scenes: int, seconds: int, lang: str) -> dict:
    return U.ai_json(
        f"Escribe el guion de un vídeo corto sobre: «{prompt}». Idioma de la narración: "
        f"{'español' if lang.startswith('es') else 'English'}. {scenes} escenas, unos {seconds} segundos en total.\n"
        'Devuelve SOLO JSON: {"title": "...", "scenes": [{"narration": "frase que dice la voz en off (máx 22 palabras)", '
        '"image_prompt": "descripción visual detallada en inglés, cinematográfica, sin texto escrito"}]}')


def _tts(text: str, voice: str, out: Path) -> bool:
    try:
        import edge_tts
    except ImportError:
        return False

    async def go():
        await edge_tts.Communicate(text, voice, rate="+5%").save(str(out))
    try:
        asyncio.run(go())
        return out.exists() and out.stat().st_size > 1000
    except RuntimeError:
        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(go())
        finally:
            loop.close()
        return out.exists()
    except Exception:
        return False


def _dur(ff: str, path: Path) -> float:
    probe = shutil.which("ffprobe") or str(Path(ff).with_name("ffprobe" + (".exe" if os.name == "nt" else "")))
    try:
        r = subprocess.run([probe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                           capture_output=True, text=True, creationflags=U.no_window(), timeout=30)
        return float(r.stdout.strip())
    except Exception:
        return 0.0


def _srt_time(t: float) -> str:
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{int((s % 1) * 1000):03d}"


def video_scenes(prompt: str, aspect: str = "16:9", scenes: int = 5, seconds: int = 30, voice: bool = True,
                 lang: str = "es", subtitles: bool = True, music: bool = True) -> Path:
    from actions.media_editor import ffmpeg
    ff = ffmpeg()
    w, h = {"16:9": (1280, 720), "9:16": (720, 1280), "1:1": (1080, 1080)}.get(aspect, (1280, 720))
    sc = _script(prompt, max(2, min(scenes, 10)), seconds, lang)
    tmp = Path(tempfile.mkdtemp(prefix="alberto_vid_"))
    clips, srt, t0 = [], [], 0.0
    per = max(3.0, seconds / max(1, len(sc["scenes"])))
    vname = VOICES.get(lang if lang in VOICES else "es")
    for i, s in enumerate(sc["scenes"], 1):
        data, _ = image_bytes(s["image_prompt"], aspect if aspect in SIZES else "16:9", translate=False)
        img = tmp / f"s{i}.png"
        img.write_bytes(data)
        aud = tmp / f"s{i}.mp3"
        has_voice = voice and _tts(s["narration"], vname, aud)
        d = max(per, _dur(ff, aud) + 0.6) if has_voice else per
        frames = int(d * 30)
        zoom = random.choice(["min(zoom+0.0009,1.25)", "if(eq(on,0),1.25,max(zoom-0.0009,1.0))"])
        x = random.choice(["iw/2-(iw/zoom/2)", "0", "iw-iw/zoom"])
        vf = (f"scale={w * 2}:{h * 2}:force_original_aspect_ratio=increase,crop={w * 2}:{h * 2},"
              f"zoompan=z='{zoom}':x='{x}':y='ih/2-(ih/zoom/2)':d={frames}:s={w}x{h}:fps=30,format=yuv420p")
        clip = tmp / f"c{i}.mp4"
        cmd = [ff, "-y", "-loglevel", "error", "-loop", "1", "-i", str(img)]
        cmd += (["-i", str(aud)] if has_voice else ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"])
        cmd += ["-vf", vf, "-t", f"{d:.2f}", "-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac", "-ar", "44100",
                "-ac", "2", str(clip)]
        subprocess.run(cmd, capture_output=True, creationflags=U.no_window(), timeout=600, check=True)
        clips.append(clip)
        srt.append(f"{i}\n{_srt_time(t0)} --> {_srt_time(t0 + d - 0.2)}\n{s['narration']}\n")
        t0 += d
    lst = tmp / "list.txt"
    lst.write_text("\n".join(f"file '{c.as_posix()}'" for c in clips), encoding="utf-8")
    joined = tmp / "joined.mp4"
    subprocess.run([ff, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(joined)],
                   capture_output=True, creationflags=U.no_window(), timeout=600, check=True)
    out = _video_dir() / f"{U.stamp()}_{''.join(c for c in sc.get('title', 'video') if c.isalnum() or c in ' _-')[:40].strip().replace(' ', '_')}.mp4"
    filters, inputs = [], ["-i", str(joined)]
    if music:       # música ambiental suave generada (sin derechos de autor)
        inputs += ["-f", "lavfi", "-t", f"{t0:.1f}", "-i",
                   "sine=frequency=220:sample_rate=44100,volume=0.025,aecho=0.8:0.7:60:0.4"]
        filters.append("[0:a][1:a]amix=inputs=2:duration=first:dropout_transition=2[a]")
    vf = []
    if subtitles:
        sp = tmp / "subs.srt"
        sp.write_text("\n".join(srt), encoding="utf-8")
        path = sp.as_posix().replace(":", "\\:")
        vf = ["-vf", f"subtitles='{path}':force_style='FontSize=18,Outline=2,MarginV=40'"]
    cmd = [ff, "-y", "-loglevel", "error", *inputs, *vf]
    if filters:
        cmd += ["-filter_complex", filters[0], "-map", "0:v", "-map", "[a]"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-c:a", "aac", str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True, creationflags=U.no_window(), timeout=900)
    if r.returncode != 0:                       # si los subtítulos o la música fallan, al menos el vídeo
        shutil.copy(joined, out)
    shutil.rmtree(tmp, ignore_errors=True)
    return out


# ═════════════════════════ herramienta ═════════════════════════
def tool(args: dict, jarvis=None) -> str:
    a = (args.get("action") or "image").lower()
    prompt = args.get("prompt") or ""
    aspect = args.get("aspect") or ("9:16" if any(k in prompt.lower() for k in ("reel", "tiktok", "story", "vertical", "short"))
                                    else "16:9" if a == "video" else "1:1")
    if not prompt and a in ("image", "video"):
        return "Dime qué quieres que cree."
    if a == "image":
        paths = make_image(prompt, aspect, int(args.get("count") or 1))
        U.open_path(paths[0])
        if args.get("telegram"):
            for p in paths:
                U.telegram_file(p, prompt[:200])
        return f"{len(paths)} imagen(es) creada(s) en Imágenes\\Alberto: {', '.join(p.name for p in paths)}."
    if a == "video":
        mode = (args.get("mode") or "auto").lower()
        note = ""
        out = None
        if mode in ("auto", "ia", "ai"):
            try:
                out = video_ai(prompt, aspect)
            except Exception as e:
                if mode in ("ia", "ai"):
                    return f"{e}. Si quieres, lo hago por escenas (eso siempre funciona)."
                note = " (El vídeo IA puro no tenía hueco ahora, así que lo he montado por escenas con imágenes IA, voz y subtítulos.)"
        if out is None:
            out = video_scenes(prompt, aspect, int(args.get("scenes") or 5), int(args.get("seconds") or 30),
                               voice=args.get("voice", True) not in (False, "false", "no"),
                               lang=args.get("lang") or "es", subtitles=args.get("subtitles", True) not in (False, "false", "no"),
                               music=args.get("music", True) not in (False, "false", "no"))
        U.open_path(out)
        if args.get("telegram"):
            U.telegram_file(out, prompt[:200])
        return f"Vídeo listo: {out.name} (en Vídeos\\Alberto).{note}"
    if a == "voice":
        text = args.get("prompt") or args.get("text") or ""
        out = _video_dir().parent / "Alberto" / f"voz_{U.stamp()}.mp3"
        if not _tts(text, VOICES.get(args.get("lang") or "es", VOICES["es"]), out):
            return "No he podido generar la voz (falta edge-tts; se instala con la actualización)."
        U.open_path(out)
        return f"Audio creado: {out.name}."
    return "Acciones: image, video, voice."
