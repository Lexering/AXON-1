"""
media_editor.py — Edición de imágenes, vídeo y audio en local (gratis: Pillow + ffmpeg).

Imágenes:  resize, crop, rotate, compress, convert, bw (blanco y negro), blur, sharpen, brightness,
           contrast, watermark (texto), collage
Vídeo:     trim (cortar), merge (unir), compress, extract_audio, gif, mute, speed, rotate_video,
           resize_video, subtitles (graba subtítulos .srt en el vídeo)
Audio:     trim_audio, convert_audio, normalize, merge_audio
Quitar fondo o editar con IA: eso lo hace la herramienta «image» (Hugging Face / Gemini).
Los resultados van a Documentos\\Alberto\\Edición y se abren al terminar.
ffmpeg se instala solo con la actualización (winget Gyan.FFmpeg).
"""
from __future__ import annotations

import glob
import os
import shutil
import subprocess
from pathlib import Path

from actions import suite_util as U

IMG = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff", ".heic"}


def ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    if os.name == "nt":                     # winget lo deja aquí aunque el PATH aún no se haya refrescado
        pats = [os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg*\**\bin\ffmpeg.exe"),
                r"C:\ffmpeg\bin\ffmpeg.exe"]
        for pat in pats:
            hits = glob.glob(pat, recursive=True)
            if hits:
                return hits[0]
    raise RuntimeError("Falta ffmpeg. Se instala solo en la próxima actualización (o: winget install Gyan.FFmpeg).")


def _find(ref: str | None, jarvis=None) -> Path:
    if ref:
        p = Path(ref).expanduser()
        if p.exists():
            return p
    cur = getattr(getattr(jarvis, "ui", None), "current_file", None) if jarvis else None
    if cur and Path(cur).exists() and not ref:
        return Path(cur)
    if ref:
        for base in (Path.home() / "Downloads", Path.home() / "Desktop", Path.home() / "Pictures",
                     Path.home() / "Videos", Path.home() / "Music", Path.home() / "Documents"):
            hits = [p for p in base.rglob(f"*{ref}*") if p.is_file()] if base.exists() else []
            if hits:
                return max(hits, key=lambda p: p.stat().st_mtime)
    dl = Path.home() / "Downloads"
    files = [p for p in dl.iterdir() if p.is_file()] if dl.exists() else []
    if not files:
        raise RuntimeError("No encuentro el archivo. Dime el nombre o pásamelo con «Enviar a → Alberto».")
    return max(files, key=lambda p: p.stat().st_mtime)


def _out(src: Path, tag: str, ext: str | None = None) -> Path:
    return U.out_dir("Edición") / f"{src.stem}_{tag}{ext or src.suffix}"


def _ff(args: list[str], out: Path) -> Path:
    r = subprocess.run([ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", *args, str(out)],
                       capture_output=True, text=True, creationflags=U.no_window(), timeout=3600)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg: {(r.stderr or '').strip()[-300:]}")
    return out


def _f(args, k, d):
    try:
        return float(args.get(k)) if args.get(k) not in (None, "") else d
    except Exception:
        return d


# ───────────── imágenes ─────────────
def image(a: str, src: Path, args: dict) -> Path:
    from PIL import Image, ImageEnhance, ImageFilter, ImageDraw, ImageFont, ImageOps
    im = ImageOps.exif_transpose(Image.open(src))
    if a == "resize":
        w = int(_f(args, "width", 0))
        h = int(_f(args, "height", 0))
        pct = _f(args, "percent", 0)
        if pct:
            w, h = int(im.width * pct / 100), int(im.height * pct / 100)
        elif w and not h:
            h = int(im.height * w / im.width)
        elif h and not w:
            w = int(im.width * h / im.height)
        im = im.resize((w or im.width, h or im.height), Image.LANCZOS)
    elif a == "crop":
        if args.get("ratio"):
            rw, rh = [float(x) for x in str(args["ratio"]).split(":")]
            tw = min(im.width, int(im.height * rw / rh))
            th = int(tw * rh / rw)
            l, t = (im.width - tw) // 2, (im.height - th) // 2
            im = im.crop((l, t, l + tw, t + th))
        else:
            im = im.crop((int(_f(args, "left", 0)), int(_f(args, "top", 0)),
                          int(_f(args, "right", im.width)), int(_f(args, "bottom", im.height))))
    elif a == "rotate":
        im = im.rotate(-_f(args, "degrees", 90), expand=True)
    elif a == "bw":
        im = ImageOps.grayscale(im)
    elif a == "blur":
        im = im.filter(ImageFilter.GaussianBlur(_f(args, "amount", 4)))
    elif a == "sharpen":
        im = im.filter(ImageFilter.UnsharpMask(radius=2, percent=int(_f(args, "amount", 150))))
    elif a == "brightness":
        im = ImageEnhance.Brightness(im).enhance(_f(args, "amount", 1.3))
    elif a == "contrast":
        im = ImageEnhance.Contrast(im).enhance(_f(args, "amount", 1.3))
    elif a == "watermark":
        im = im.convert("RGBA")
        layer = Image.new("RGBA", im.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        size = max(18, im.width // 25)
        try:
            font = ImageFont.truetype("arial.ttf", size)
        except Exception:
            font = ImageFont.load_default()
        text = args.get("text") or "© " + (U.load("owner.json").get("name") or "Alberto")
        bbox = d.textbbox((0, 0), text, font=font)
        d.text((im.width - bbox[2] - size, im.height - bbox[3] - size), text, font=font, fill=(255, 255, 255, 150))
        im = Image.alpha_composite(im, layer)
    ext = "." + str(args.get("format") or "").lower().strip(".") if args.get("format") else src.suffix
    if a == "compress":
        ext = ".jpg"
    if ext.lower() in (".jpg", ".jpeg") and im.mode in ("RGBA", "P", "LA"):
        im = im.convert("RGB")
    out = _out(src, a, ext)
    q = int(_f(args, "quality", 70 if a == "compress" else 92))
    im.save(out, quality=q, optimize=True) if ext.lower() in (".jpg", ".jpeg", ".webp") else im.save(out)
    return out


def collage(files: list[Path]) -> Path:
    from PIL import Image
    ims = [Image.open(f).convert("RGB") for f in files[:9]]
    cols = 3 if len(ims) > 4 else 2
    rows = (len(ims) + cols - 1) // cols
    cell = 600
    canvas = Image.new("RGB", (cols * cell, rows * cell), "white")
    for i, im in enumerate(ims):
        im.thumbnail((cell - 10, cell - 10))
        canvas.paste(im, ((i % cols) * cell + 5, (i // cols) * cell + 5))
    out = U.out_dir("Edición") / f"collage_{U.stamp()}.jpg"
    canvas.save(out, quality=90)
    return out


# ───────────── vídeo / audio ─────────────
def media(a: str, src: Path, args: dict) -> Path:
    s, e = args.get("start"), args.get("end")
    if a in ("trim", "trim_audio"):
        opt = (["-ss", str(s)] if s else []) + (["-to", str(e)] if e else [])
        return _ff([*opt, "-i", str(src), "-c", "copy"] if a == "trim" else [*opt, "-i", str(src)], _out(src, "corte"))
    if a == "compress":
        crf = str(int(_f(args, "crf", 28)))
        return _ff(["-i", str(src), "-c:v", "libx264", "-crf", crf, "-preset", "veryfast", "-c:a", "aac", "-b:a", "128k"],
                   _out(src, "comprimido", ".mp4"))
    if a == "extract_audio":
        return _ff(["-i", str(src), "-vn", "-q:a", "2"], _out(src, "audio", ".mp3"))
    if a == "gif":
        opt = (["-ss", str(s)] if s else []) + (["-t", str(args.get("duration", 5))])
        return _ff([*opt, "-i", str(src), "-vf", "fps=12,scale=480:-1:flags=lanczos"], _out(src, "gif", ".gif"))
    if a == "mute":
        return _ff(["-i", str(src), "-c", "copy", "-an"], _out(src, "sin_sonido"))
    if a == "speed":
        f = _f(args, "factor", 2.0)
        atempo = ",".join(["atempo=2.0"] * int(f // 2) + [f"atempo={f / (2 ** int(f // 2)):.3f}"]) if f > 2 else f"atempo={f}"
        return _ff(["-i", str(src), "-filter_complex", f"[0:v]setpts={1 / f}*PTS[v];[0:a]{atempo}[a]",
                    "-map", "[v]", "-map", "[a]"], _out(src, f"x{f:g}"))
    if a == "rotate_video":
        t = {90: "transpose=1", 180: "transpose=1,transpose=1", 270: "transpose=2"}.get(int(_f(args, "degrees", 90)), "transpose=1")
        return _ff(["-i", str(src), "-vf", t, "-c:a", "copy"], _out(src, "girado"))
    if a == "resize_video":
        h = int(_f(args, "height", 720))
        return _ff(["-i", str(src), "-vf", f"scale=-2:{h}", "-c:a", "copy"], _out(src, f"{h}p"))
    if a == "subtitles":
        srt = Path(args.get("srt") or src.with_suffix(".srt"))
        if not srt.exists():
            raise RuntimeError("No encuentro el archivo .srt de subtítulos.")
        path = str(srt).replace("\\", "/").replace(":", "\\:")
        return _ff(["-i", str(src), "-vf", f"subtitles='{path}'"], _out(src, "subtitulado", ".mp4"))
    if a == "convert_audio":
        return _ff(["-i", str(src)], _out(src, "conv", "." + str(args.get("format") or "mp3").strip(".")))
    if a == "normalize":
        return _ff(["-i", str(src), "-af", "loudnorm"], _out(src, "normalizado"))
    raise RuntimeError(f"No conozco la acción {a}.")


def merge(files: list[Path], audio: bool = False) -> Path:
    lst = U.out_dir("Edición") / f"_lista_{U.stamp()}.txt"
    lst.write_text("\n".join(f"file '{str(f).replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'" for f in files),
                   encoding="utf-8")
    out = U.out_dir("Edición") / f"unido_{U.stamp()}{files[0].suffix}"
    try:
        return _ff(["-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy"], out)
    except RuntimeError:                              # formatos distintos: recodificar
        return _ff(["-f", "concat", "-safe", "0", "-i", str(lst)], out.with_suffix(".mp3" if audio else ".mp4"))
    finally:
        lst.unlink(missing_ok=True)


def tool(args: dict, jarvis=None) -> str:
    a = (args.get("action") or "").lower()
    if a in ("collage", "merge", "merge_audio"):
        files = [_find(f.strip(), None) for f in str(args.get("files") or "").split(",") if f.strip()]
        if len(files) < 2:
            return "Dime al menos dos archivos, separados por comas."
        out = collage(files) if a == "collage" else merge(files, audio=a == "merge_audio")
    else:
        src = _find(args.get("file"), jarvis)
        is_img = src.suffix.lower() in IMG
        if is_img and a in ("resize", "crop", "rotate", "compress", "convert", "bw", "blur", "sharpen",
                            "brightness", "contrast", "watermark"):
            out = image(a, src, args)
        elif is_img:
            return f"Para imágenes puedo: resize, crop, rotate, compress, convert, bw, blur, sharpen, brightness, contrast, watermark, collage."
        else:
            out = media(a, src, args)
    U.open_path(out)
    return f"Listo: {out.name} (en Documentos\\Alberto\\Edición)."
