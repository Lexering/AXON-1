"""Bot de Telegram propio de AXON. Solo responde a TELEGRAM_ADMIN_ID."""
import time
import requests
from core import agent, config
from core.log import log, add_listener

API = f"https://api.telegram.org/bot{config.TELEGRAM_TOKEN}"


def send(chat_id, text):
    for i in range(0, len(text), 4000):
        try:
            requests.post(f"{API}/sendMessage", json={"chat_id": chat_id, "text": text[i:i + 4000]}, timeout=20)
        except requests.RequestException as e:
            log(f"[telegram] envío falló: {e}")


def run():
    if not config.TELEGRAM_TOKEN:
        log("[telegram] sin TELEGRAM_BOT_TOKEN, desactivado")
        return
    # comprobar el token y avisar en pantalla
    try:
        me = requests.get(f"{API}/getMe", timeout=20).json()
    except Exception as e:
        print(f"[Telegram] ❌ Sin conexión con Telegram: {e}")
        log(f"[telegram] sin conexión: {e}")
        return
    if not me.get("ok"):
        print(f"[Telegram] ❌ Token inválido: {me.get('description')}. Revisa TELEGRAM_BOT_TOKEN en .env")
        log(f"[telegram] token inválido: {me}")
        return
    # si el bot tenía un webhook de otro programa, getUpdates no recibe nada: quitarlo
    requests.get(f"{API}/deleteWebhook", timeout=20)
    aviso = "" if config.TELEGRAM_ADMIN_ID else " (falta TELEGRAM_ADMIN_ID: escríbele /id)"
    print(f"[Telegram] ✅ Conectado como @{me['result']['username']}{aviso}")
    log(f"[telegram] escuchando como @{me['result']['username']}")
    if config.TELEGRAM_ADMIN_ID:
        add_listener(lambda m: send(config.TELEGRAM_ADMIN_ID, m))
    offset = 0
    while True:
        try:
            r = requests.get(f"{API}/getUpdates", params={"timeout": 50, "offset": offset}, timeout=60).json()
        except Exception as e:
            log(f"[telegram] {e}")
            time.sleep(5)
            continue
        if not r.get("ok"):
            log(f"[telegram] error de Telegram: {r.get('error_code')} {r.get('description')}")
            if r.get("error_code") == 409:
                print("[Telegram] ⚠️ Otro programa está usando este mismo bot (¿Alberto?). Ciérralo o usa un bot nuevo.")
            time.sleep(10)
            continue
        for u in r.get("result", []):
            offset = u["update_id"] + 1
            msg = u.get("message") or {}
            chat_id = str(msg.get("chat", {}).get("id", ""))
            text = msg.get("text")
            if not text:
                continue
            if text.strip() == "/id":
                send(chat_id, f"Tu chat id es {chat_id}")
                continue
            if chat_id != config.TELEGRAM_ADMIN_ID:
                log(f"[telegram] intento de acceso de {chat_id}: {text[:80]}")
                send(chat_id, "No eres mi dueño. Largo. 🖕")
                continue
            requests.post(f"{API}/sendChatAction", json={"chat_id": chat_id, "action": "typing"}, timeout=10)
            send(chat_id, agent.chat(text, "telegram"))
