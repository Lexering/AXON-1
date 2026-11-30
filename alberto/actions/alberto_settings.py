"""
alberto_settings.py — Ajustes de Alberto por voz.
  fluidity   rapido | normal | estable  (rápido = te contesta antes; estable = mejor con mala conexión o ruido)
  restart    reiniciar Alberto (el guardián lo vuelve a abrir al momento)
  status     versión, perfil de voz y herramientas nuevas
"""
from __future__ import annotations

import os
import threading
import time

from actions import suite_util as U


def _restart_soon():
    time.sleep(4)
    os._exit(75)


def tool(args: dict, jarvis=None) -> str:
    a = (args.get("action") or "status").lower()
    if a == "fluidity":
        prof = (args.get("profile") or "rapido").lower().replace("á", "a")
        if prof not in ("rapido", "normal", "estable"):
            return "Perfiles: rapido, normal o estable."
        U.save("voice.json", {**U.load("voice.json"), "profile": prof})
        threading.Thread(target=_restart_soon, daemon=True).start()
        return f"Perfil de voz «{prof}». Me reinicio en unos segundos para aplicarlo."
    if a in ("ai_status", "ai"):
        from actions import ai_router
        return ai_router.status()
    if a == "ai_test":
        from actions import ai_router
        return ai_router.test_all()
    if a == "restart":
        threading.Thread(target=_restart_soon, daemon=True).start()
        return "Me reinicio en unos segundos."
    try:
        ver = (U.BASE_DIR / "version.txt").read_text().strip()
    except Exception:
        ver = "?"
    return (f"Versión {ver}. Perfil de voz: {U.load('voice.json').get('profile', 'rapido')}. Herramientas nuevas: "
            "código, revisor de pantalla, análisis de documentos, 15 bots de trading, mercado y finanzas, "
            "correos, iCloud, avisos urgentes, automatización, edición, hacking ético, gestión de empresa, "
            "fotos y vídeos con IA y caja de herramientas (OCR, transcribir, QR, YouTube, traducir documentos…).")
