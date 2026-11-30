"""Panel web de AXON (sin dependencias): chat + centro de control de Albertos + estado.
Protegido con AXON_WEB_TOKEN. También recibe los latidos de los Albertos en /api/heartbeat."""
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from core import agent, config, tools
from core.log import log

START = time.time()
PAGE = (config.ROOT / "web" / "panel.html")


def _eventos(n=6):
    """Últimos avisos importantes del log (para el fondo de pantalla)."""
    f = config.LOGS / "axon.log"
    if not f.exists():
        return []
    claves = ("[AVISO]", "[updater]", "[repair]", "[telegram]", "[guardian]", "arrancando")
    lineas = [l for l in f.read_text(encoding="utf-8", errors="replace").splitlines()[-400:]
              if l.startswith("[") and any(k in l for k in claves)]
    return [l[:140] for l in lineas[-n:]]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _auth(self):
        tok = self.headers.get("X-Axon-Token", "")
        return bool(config.WEB_TOKEN) and tok == config.WEB_TOKEN

    def _json(self, code, data):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def _cors(self):
        # permite que el fondo de pantalla (Lively) lea los datos; todo sigue protegido por token
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "X-Axon-Token, Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def _body(self):
        n = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            body = PAGE.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path == "/favicon.ico":
            body = (config.ROOT / "web" / "axon.ico").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "image/x-icon")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/hud"):  # fondo de pantalla servido por AXON (para Lively en modo URL)
            body = (config.ROOT / "fondo" / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if not self._auth():
            return self._json(401, {"error": "token"})
        if self.path == "/api/status":
            from plugins.albertos import estado
            import psutil
            return self._json(200, {
                "uptime_h": round((time.time() - START) / 3600, 2), "providers": config.PROVIDERS,
                "tools": sorted(tools.REGISTRY), "cpu": psutil.cpu_percent(),
                "ram": psutil.virtual_memory().percent, "albertos": estado(),
                "disco": psutil.disk_usage(str(config.ROOT.anchor)).percent,
                "eventos": _eventos()})
        if self.path.startswith("/api/events"):
            from core import events
            from urllib.parse import urlparse, parse_qs
            n = int(parse_qs(urlparse(self.path).query).get("since", ["0"])[0] or 0)
            evs, ultimo = events.desde(n)
            return self._json(200, {"estado": events.estado, "eventos": evs, "n": ultimo})
        if self.path == "/api/repairs":
            f = config.LOGS / "repairs.log"
            return self._json(200, {"log": f.read_text(encoding="utf-8")[-5000:] if f.exists() else ""})
        self._json(404, {})

    def do_POST(self):
        if not self._auth():
            return self._json(401, {"error": "token"})
        data = self._body()
        if self.path == "/api/chat":
            steps = []
            resp = agent.chat(data.get("text", ""), "web", on_step=steps.append)
            return self._json(200, {"reply": resp, "steps": steps})
        if self.path == "/api/voz":
            from core import events, live
            acc = data.get("accion", "")
            if acc == "silenciar":
                live.silenciar(True)
            elif acc == "activar":
                live.silenciar(False)
            elif acc == "cortar":
                live.cortar()
            elif acc == "texto" and data.get("texto", "").strip():
                t = data["texto"].strip()
                if live.activo:
                    live.enviar_texto(t)
                else:          # sin voz en directo: cerebro de texto + voz normal
                    import threading

                    def _resp():
                        events.push("user", t)
                        events.set_estado("pensando")
                        r = agent.chat(t, "fondo")
                        events.push("axon", r)
                        events.set_estado("hablando")
                        try:
                            from core import tts
                            tts.say(r)
                        finally:
                            events.set_estado("apagada")
                    threading.Thread(target=_resp, daemon=True).start()
            return self._json(200, {"ok": True, "estado": events.estado})
        if self.path == "/api/heartbeat":
            from plugins.albertos import registrar_latido
            return self._json(200, {"ordenes": registrar_latido(data)})
        if self.path == "/api/orden":
            from plugins.albertos import orden_alberto
            return self._json(200, {"ok": orden_alberto(data["nombre"], data["orden"])})
        self._json(404, {})


def run():
    if not config.WEB_TOKEN:
        log("[web] sin AXON_WEB_TOKEN: panel desactivado por seguridad")
        return
    srv = ThreadingHTTPServer((config.WEB_HOST, config.WEB_PORT), Handler)
    log(f"[web] panel en http://{config.WEB_HOST}:{config.WEB_PORT}")
    srv.serve_forever()
