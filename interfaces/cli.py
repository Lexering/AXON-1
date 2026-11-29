"""Terminal estilo hacker."""
from core import agent, config

G, C, D, R = "\033[92m", "\033[96m", "\033[90m", "\033[0m"
BANNER = rf"""{G}
     _   __  __ ___  _   _
    /_\  \ \/ // _ \| \ | |
   / _ \  >  <| (_) |  \| |
  /_/ \_\/_/\_\\___/|_|\__|   {D}admin de {config.OWNER} · 'salir' para cerrar{R}
"""


def run():
    import os
    if os.name == "nt":
        os.system("")  # activa colores ANSI en la consola de Windows
    print(BANNER)
    while True:
        try:
            txt = input(f"{C}{config.OWNER.lower()}@axon ❯ {R}")
        except (EOFError, KeyboardInterrupt):
            break
        if txt.strip().lower() in ("salir", "exit", "quit"):
            break
        if not txt.strip():
            continue
        resp = agent.chat(txt, "cli", on_step=lambda s: print(f"{D}{s}{R}"))
        print(f"{G}AXON ❯{R} {resp}\n")
