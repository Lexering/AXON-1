# AXON v1 · IA de administrador de Ouail

Terminal + Telegram + voz + panel web · cerebro gratis con fallback (Gemini → OpenRouter → Ollama) · se autorrepara solo.

## Instalación paso a paso (Windows)

1. **Descomprime** `AXON.zip` en `C:\Users\ouail\Documents\AXON` (separado de `Mark-XXXIX`).
2. **Doble clic en `INSTALAR_AXON.bat`**. Crea el venv, instala todo y genera el token del panel y la clave de los backups. Al terminar se abre el `.env`.
   - Si `pyaudio` falla, AXON funciona igual sin voz.
3. **Clave de Gemini (gratis):** entra en https://aistudio.google.com/apikey → *Create API key* → pégala en `GEMINI_API_KEY=`.
4. **Clave de OpenRouter (gratis, es el respaldo):** https://openrouter.ai/keys → *Create key* → pégala en `OPENROUTER_API_KEY=`.
5. **Ollama (respaldo offline, opcional):** instala Ollama desde https://ollama.com y en PowerShell: `ollama pull qwen2.5-coder:7b`.
6. **Bot de Telegram nuevo (no uses el de Alberto):**
   1. En Telegram habla con **@BotFather** → `/newbot` → llámalo p. ej. `AXON` → copia el token a `TELEGRAM_BOT_TOKEN=`.
   2. Guarda el `.env`, arranca AXON (paso 7), escribe `/id` a tu bot y te responderá con tu chat id.
   3. Pon ese número en `TELEGRAM_ADMIN_ID=` y reinicia AXON. A partir de ahí solo te obedece a ti; a cualquier otro lo manda a paseo (y queda registrado).
7. **Primer arranque:** doble clic en `AXON_terminal.bat`. Prueba:
   - `cómo va el PC` → info del sistema
   - `revisa la seguridad del PC` → Defender, firewall, programas de inicio
   - `qué conexiones raras hay abiertas`
8. **Panel web:** abre http://127.0.0.1:7777 y mete el token del paso 2 (está en `.env`, `AXON_WEB_TOKEN`).
9. **Voz:** di *«AXON, ¿cómo va el PC?»*. Si solo dices «AXON», te responde «Dime.» y se queda esperando la orden.
10. **Modo 24/7:** doble clic en `ARRANQUE_AUTOMATICO.bat` (como administrador). AXON arrancará sin ventana al iniciar sesión, vigilado por el guardián. Para lanzarlo ya sin reiniciar: `AXON_segundo_plano.bat`.

## Autoactualización desde GitHub

Solo se hace una vez:

1. Instala **Git** desde https://git-scm.com (opciones por defecto; incluye el *Git Credential Manager*).
2. En GitHub crea un repo **privado** vacío: https://github.com/new → nombre `axon-1` → *Private* → sin README → *Create repository*.
3. En la carpeta de AXON haz doble clic en **`SUBIR_A_GITHUB.bat`** y pulsa Enter (usa `https://github.com/Lexering/axon-1.git`). La primera vez se abre el navegador para iniciar sesión en GitHub.
4. Reinicia AXON. Desde ahora:
   - Mira GitHub **cada 10 minutos** (lo cambias con `AXON_UPDATE_MINUTES` en `.env`).
   - Si solo cambian plugins, los **recarga sin reiniciarse**. Si cambia el núcleo, **se reinicia solo**.
   - Si cambia `requirements.txt`, instala las librerías nuevas.
   - Te avisa por Telegram con la lista de cambios.

Qué pasa en los casos raros:
- **Se ha autorreparado y además hay versión nueva:** sube su arreglo a GitHub y luego baja lo tuyo.
- **Su arreglo choca con lo que tú has subido:** gana tu versión. Su arreglo se queda en una rama `reparacion-fecha` en GitHub por si quieres mirarlo.
- **Una actualización rompe el arranque:** el guardián vuelve al último commit que funcionó y no baja ese commit roto otra vez. Cuando subas uno nuevo, lo prueba.
- Para forzarlo sin esperar: *«AXON, actualízate»*. Para ver la versión: *«qué versión tienes»*. Si AXON se crea un plugin y quieres guardarlo en GitHub: *«sube tus cambios»*.

> La vuelta atrás automática solo funciona en modo segundo plano (`AXON_segundo_plano.bat` o el arranque automático), porque la hace el guardián.

## Conectar tus Albertos al centro de control

1. Instala **Tailscale** (gratis) en tu PC y en el de cada Alberto (Sergio, Aroa…), con tu misma cuenta. Así se ven entre ellos sin abrir puertos en el router.
2. En el `.env` de AXON cambia a `AXON_WEB_HOST=0.0.0.0` y reinicia.
3. Copia `para_alberto/alberto_heartbeat.py` en la carpeta de cada Alberto (al lado de `main.py`) y rellena arriba: `AXON_URL` (la IP de Tailscale de tu PC, la que empieza por `100.`), `AXON_TOKEN`, `NOMBRE` y `DUENO`.
4. En el `main.py` de ese Alberto añade al principio: `import alberto_heartbeat; alberto_heartbeat.start()`.
5. En un minuto aparece en el panel. Desde AXON: *«estado de los albertos»* o *«manda actualizar a todos»* (lo hacen con `git pull` + reinicio en su siguiente latido).

## Cómo funciona la autorreparación

- Si una herramienta peta, AXON le pasa el código y el error a su cerebro, recibe el archivo arreglado, comprueba que compila, guarda una copia del original en `.axon_backups/`, lo reescribe y lo vuelve a intentar. **No te pregunta**: te avisa por Telegram.
- Si el arreglo también falla, restaura la copia buena él solo.
- Si se cae el programa entero, el guardián lee el error, repara el archivo culpable y lo rearranca. Si se cae 3 veces seguidas, vuelve a la versión anterior.
- Historial de reparaciones: `logs/repairs.log` y el panel web.

## Seguridad

- Los comandos destructivos (borrar en recursivo, formatear, apagar, `reg delete`…) **no se ejecutan** hasta que se lo confirmas.
- El escáner de puertos solo funciona en tu red local o en servidores tuyos (con `propio=true`, p. ej. tu VPS de IONOS).
- Panel y latidos protegidos con token. Telegram, solo para tu chat id.
- Nunca subas el `.env` a GitHub (ya está en `.gitignore`).

## Herramientas incluidas (23)

| Área | Herramientas |
|---|---|
| Sistema | powershell, info_sistema, matar_proceso, abrir, leer/escribir_archivo, listar_carpeta |
| Seguridad | escanear_puertos, conexiones_activas, chequeo_seguridad, contrasena_filtrada, hash_archivo |
| Código | ejecutar_python, git, **crear_plugin** (AXON se programa herramientas nuevas a sí mismo), actualizar_axon |
| Albertos | estado_albertos, orden_alberto |
| Backups | backup_cifrado, restaurar_backup, generar_clave_backup |
| Memoria | recordar, olvidar |

## Siguiente fase (funciones exclusivas de admin)

Piloto automático de Virel Shop · modo estudio de Derecho · actas de reuniones · casa inteligente · enlace con Replica HQ · subir AXON a un repo privado `Lexering/axon-1` para que se actualice solo.
