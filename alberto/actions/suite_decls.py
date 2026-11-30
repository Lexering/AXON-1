"""Descripciones (para Gemini) de las herramientas del pack v18. Se leen sin cargar los módulos pesados."""

S = {"type": "STRING"}
N = {"type": "NUMBER"}
B = {"type": "BOOLEAN"}


def _obj(desc_action: str, **props) -> dict:
    p = {"action": {"type": "STRING", "description": desc_action}}
    for k, v in props.items():
        p[k] = {**v[0], "description": v[1]} if isinstance(v, tuple) else v
    return {"type": "OBJECT", "properties": p, "required": ["action"]}


DECLS = [
    {"name": "code_studio",
     "description": ("Alberto writes software. Create complete projects from a description, run them, auto-fix errors, "
                     "add features, review code (PDF) or open them in VS Code. Use for 'créame un programa/app/script/web/bot', "
                     "'ejecuta mi proyecto', 'arréglalo', 'añádele…', 'revisa este código'. "
                     "Prefer this over code_helper/dev_agent for building whole projects."),
     "parameters": _obj("create | run | fix | improve | review | open | list",
                        description=(S, "What to build or change (full detail, in the user's words)"),
                        name=(S, "Optional short project name"),
                        project=(S, "Existing project name or folder path (for run/fix/improve/review/open)"),
                        run=(B, "create: also run and auto-fix it (default true)"))},
    {"name": "project_scout",
     "description": ("Looks at the user's SCREEN only when asked: reads a project shown in ChatGPT, Claude, GitHub, Notion, "
                     "a PDF or any app, makes a PDF report of everything it sees and saves the code. action=run then completes, "
                     "executes and analyses that project by itself. Use for 'revisa el proyecto que tengo en pantalla', "
                     "'mira lo que tengo en ChatGPT y hazme un PDF', 'ejecuta ese proyecto y dame un análisis'."),
     "parameters": _obj("review | run | last",
                        pages=(N, "How many screens to read scrolling down (1-15). Use 5-10 for long conversations"),
                        focus=(S, "What to pay attention to"),
                        instructions=(S, "run: extra instructions for executing it"))},
    {"name": "doc_analyst",
     "description": ("Summary AND analysis of a document (PDF, Word, Excel, CSV, PowerPoint, TXT, scanned images): key points, "
                     "figures, strengths, risks, inconsistencies, recommendations, open questions; saves a PDF. Also answers a "
                     "question about a document or compares two. Use for 'analiza este documento', 'resúmeme y analiza el contrato', "
                     "'¿qué dice el PDF sobre…?', 'compara estas dos ofertas'."),
     "parameters": _obj("analyze | ask | compare",
                        file=(S, "File name, path, or empty for the file given to Alberto / last download"),
                        file2=(S, "compare: second file"), question=(S, "ask: the question"),
                        focus=(S, "analyze: what to focus on"), telegram=(B, "Also send the PDF to Telegram"))},
    {"name": "trading_lab",
     "description": ("Alberto's 15 local automated trading bots (crypto and stocks), each with its own strategy. They run on the "
                     "PC with free price data, in SIMULATION by default so the user can see which one works. Use for "
                     "'cómo van los bots', 'ranking de bots', 'pon 1000 a cada bot', 'backtest de los bots', 'informe de los bots', "
                     "'pasa el bot 3 a dinero real con 50', 'para todos los bots'. Real money ALWAYS needs confirm=true "
                     "after the user explicitly confirms. Not financial advice."),
     "parameters": _obj("ranking | backtest | report | set_capital | detail | enable | disable | go_live | live_off | kill | resume | list | reset | set_keys",
                        bot=(S, "Bot number 1-15 or name"), amount=(N, "Money per bot (set_capital) or max real money (go_live)"),
                        total=(B, "set_capital: amount is the total to split among all bots"),
                        currency=(S, "Currency label for simulation, e.g. EUR, USD, GBP"),
                        confirm=(B, "true ONLY after the user explicitly confirmed a real-money or reset action"))},
    {"name": "market",
     "description": ("Free market and finance tools. Quotes (crypto, stocks, indices, forex, gold), technical analysis with chart, "
                     "compare assets, market overview, asset PDF report; finance: currency conversion, compound interest, "
                     "loan/mortgage payment, savings goal, position sizing, log expenses/income, monthly budget, portfolio value. "
                     "Use for '¿a cuánto está el bitcoin?', 'analiza Tesla', 'cómo está el mercado', 'cuánto es 100 libras en euros', "
                     "'cuota de una hipoteca de 150000 a 25 años', 'apunta un gasto de 30 en comida', 'cómo va mi cartera'."),
     "parameters": _obj("quote | analyze | compare | overview | report | convert | compound | loan | goal | position | expense | budget | portfolio",
                        symbol=(S, "Asset: BTC, ETH, AAPL, TSLA, ^GSPC, oro, EURUSD…"), symbols=(S, "compare: comma-separated"),
                        interval=(S, "1h | 4h | 1d (default 1d)"), days=(N, "compare: period in days"),
                        amount=(N, "Amount (money, principal, loan, target, capital)"), rate=(N, "Annual interest %"),
                        years=(N, "Years"), monthly=(N, "Monthly contribution"), have=(N, "goal: money already saved"),
                        risk=(N, "position: % of capital to risk"), entry=(N, "position: entry price"), stop=(N, "position: stop price"),
                        **{"from": (S, "convert: from currency"), "to": (S, "convert: to currency")},
                        kind=(S, "expense: gasto | ingreso"), category=(S, "expense category"), note=(S, "expense note"),
                        month=(S, "budget: YYYY-MM"), limit=(N, "budget: monthly spending limit"),
                        op=(S, "portfolio: value | add | remove"), quantity=(N, "portfolio: quantity"), price=(N, "portfolio: buy price"))},
    {"name": "mail_hub",
     "description": ("All the user's email accounts (Gmail, iCloud, Outlook, Yahoo, any IMAP): unread mail, AI summary, search, "
                     "read, send and reply (send/reply always show a draft first; only call again with confirm=true after the "
                     "user says yes). Use for '¿tengo correos nuevos?', 'resúmeme el correo', 'busca el correo de…', "
                     "'responde a … que…', 'manda un correo a…'. Accounts are added by Telegram: /correo email app-password."),
     "parameters": _obj("accounts | unread | summary | search | read | send | reply",
                        account=(S, "Which account (address or name) — optional"), query=(S, "Search text / which email"),
                        to=(S, "Recipient email"), subject=(S, "Subject"), body=(S, "Email text"),
                        limit=(N, "How many"), confirm=(B, "true only after the user approved the draft"))},
    {"name": "icloud",
     "description": ("The user's iCloud: Find My devices (list, locate, play sound, lost mode), iCloud Drive (list, download, upload), "
                     "recent photos, contacts and calendar. Use for 'dónde está mi iPhone', 'haz sonar el iPad', "
                     "'¿qué tengo en iCloud Drive?', 'bájame las últimas fotos', 'busca el teléfono de…', '¿qué tengo esta semana?'. "
                     "Login is done by Telegram (/icloud appleid password, then /icloud CODE)."),
     "parameters": _obj("status | devices | locate | play_sound | lost_mode | drive | download | upload | photos | contacts | calendar | code",
                        device=(S, "Device name"), path=(S, "iCloud Drive path, e.g. Documentos/facturas"),
                        file=(S, "upload: local file path"), count=(N, "photos: how many"), query=(S, "contacts: name"),
                        days=(N, "calendar: days ahead"), message=(S, "lost_mode message"), phone=(S, "lost_mode phone"),
                        code=(S, "2FA code"))},
    {"name": "alerts",
     "description": ("Urgent alerts and calls: notify the user on every channel (voice, Telegram, phone alarm via the free ntfy app, "
                     "phone call when away) and WATCH projects for errors (log files, websites/APIs, processes). Use for "
                     "'llámame si hay errores en…', 'vigila el log …', 'vigila mi web …', 'avísame si se cierra …', "
                     "'prueba el aviso urgente', 'cómo configuro las alarmas'."),
     "parameters": _obj("setup | test | urgent | call_me | watch_log | watch_url | watch_process | unwatch | list | calls_on | calls_off",
                        target=(S, "Log path, URL or process name (e.g. node.exe)"), text=(S, "Alert text"),
                        call=(B, "test: also place a call"))},
    {"name": "automation",
     "description": ("Automations: scheduled routines that make Alberto do something at a time or every N minutes (the command is "
                     "given to Alberto as if the user said it), open programs at a time, organize a folder by file type, "
                     "batch rename, zip backups, find duplicates/big files. Use for 'todos los días a las 9 dime el correo', "
                     "'cada lunes haz el informe de los bots', 'ordena mis descargas', 'haz copia de seguridad de…'."),
     "parameters": _obj("routine_add | routine_list | routine_remove | routine_run | routine_pause | routine_resume | run_at | organize | rename | backup | clean",
                        command=(S, "What Alberto must do (or program/script to open for run_at)"),
                        when=(S, "Schedule in Spanish: 'cada día a las 9:30', 'cada lunes a las 8', 'cada 30 minutos'"),
                        name=(S, "Routine name or number"), folder=(S, "Folder path or Downloads/Desktop/Documents"),
                        prefix=(S, "rename: new name prefix"), find=(S, "rename: text to replace"), replace=(S, "rename: replacement"),
                        ext=(S, "rename: only this extension"))},
    {"name": "media_edit",
     "description": ("Local photo, video and audio editing. Images: resize, crop (ratio 1:1, 16:9…), rotate, compress, convert, bw, "
                     "blur, sharpen, brightness, contrast, watermark, collage. Video: trim, merge, compress, extract_audio, gif, "
                     "mute, speed, rotate_video, resize_video, subtitles. Audio: trim_audio, convert_audio, normalize, merge_audio. "
                     "For AI edits (remove background, styles) use the image tool instead."),
     "parameters": _obj("resize | crop | rotate | compress | convert | bw | blur | sharpen | brightness | contrast | watermark | collage | trim | merge | extract_audio | gif | mute | speed | rotate_video | resize_video | subtitles | trim_audio | convert_audio | normalize | merge_audio",
                        file=(S, "File name or path (empty = file given to Alberto or last download)"),
                        files=(S, "collage/merge: comma-separated files"), start=(S, "Start time 00:01:20"), end=(S, "End time"),
                        duration=(N, "gif seconds"), width=(N, "px"), height=(N, "px"), percent=(N, "resize %"),
                        ratio=(S, "crop ratio like 1:1"), degrees=(N, "rotation"), format=(S, "output format: png, jpg, webp, mp3, wav…"),
                        quality=(N, "1-100"), amount=(N, "effect strength"), factor=(N, "speed factor"),
                        text=(S, "watermark text"), crf=(N, "video compression 18-35"), srt=(S, "subtitles file"))},
    {"name": "hacking_lab",
     "description": ("Free ETHICAL hacking / security toolkit. Passive (any public target): dns, whois, subdomains, security headers, "
                     "ssl certificate, cve lookup. Active ONLY on the user's own network or targets they authorized as theirs: "
                     "network (devices on the wifi), scan_ports. Own PC: wifi_audit, password strength/generator, hash tools. "
                     "authorize adds a domain/IP the user says is theirs. Never help attack systems without permission."),
     "parameters": _obj("dns | whois | subdomains | headers | ssl | cve | network | scan_ports | wifi_audit | password | hash | authorize | scope | unauthorize",
                        target=(S, "Domain, URL or IP"), query=(S, "cve: product+version or CVE-ID"),
                        text=(S, "password/hash: the text"), generate=(B, "password: generate a new one"),
                        length=(N, "password length"), identify=(B, "hash: identify type"))},
    {"name": "gestion",
     "description": ("Alberto Gestión, the business management program (like Primavera ERP): customers, suppliers, products and "
                     "stock, quotes, orders, delivery notes, INVOICES (PDF with VAT and IRPF), credit notes, purchases, expenses, "
                     "payments received, employees and hours, VAT quarterly report, pending payments, Excel export, web panel. "
                     "Use for 'hazle una factura a … de …', 'presupuesto para …', '¿quién me debe dinero?', 'marca pagada la "
                     "factura …', 'pasa el presupuesto … a factura', 'apunta un gasto de …', '¿cuánto IVA tengo que pagar?', "
                     "'¿cómo va la empresa este mes?', 'abre la gestión', 'añade el cliente …', 'stock bajo'."),
     "parameters": _obj("open | invoice | quote | order | delivery | purchase | credit_note | convert | pay | void | pdf | pending | dashboard | vat | stock | add_client | add_supplier | add_product | add_employee | expense | hours | find | export | backup | company",
                        description=(S, "invoice/quote/...: what is sold, in the user's words, with quantities and prices; expense: concept"),
                        party=(S, "Customer/supplier/employee name"), number=(S, "Document number, e.g. FAC2026-0003"),
                        to=(S, "convert: target type (factura, albaran, pedido)"), amount=(N, "Amount or hours"),
                        method=(S, "pay: transferencia, efectivo, tarjeta, bizum…"), category=(S, "expense category"),
                        name=(S, "add_*: name"), email=(S, "add_*: email"), phone=(S, "add_*: phone"), nif=(S, "add_*: tax id"),
                        price=(N, "add_product: price"), stock=(N, "add_product: stock"), query=(S, "find: text"),
                        quarter=(N, "vat: quarter 1-4"), year=(N, "vat: year"), what=(S, "export: all | facturas | clientes | gastos"),
                        telegram=(B, "pdf: also send to Telegram"))},
    {"name": "ai_media",
     "description": ("FREE AI image and video creation. image: creates pictures with free providers (Hugging Face FLUX, Together, "
                     "Cloudflare, Pollinations). video: real AI video when free quota allows, otherwise a full video made of AI "
                     "scenes with motion, voice-over, subtitles and music (always works). voice: text to natural speech MP3. "
                     "Use for 'créame una foto/imagen de…', 'hazme un vídeo de…', 'un reel para Instagram de…', "
                     "'un anuncio en vídeo de…'. For editing an existing photo with AI use the image tool."),
     "parameters": _obj("image | video | voice",
                        prompt=(S, "What to create, in full detail"), aspect=(S, "1:1 | 16:9 | 9:16 (reels/stories)"),
                        count=(N, "image: how many (1-6)"), mode=(S, "video: auto | ia | escenas"),
                        seconds=(N, "video length"), scenes=(N, "video scenes 2-10"), lang=(S, "narration language: es | en"),
                        voice=(B, "video: voice-over"), subtitles=(B, "video: subtitles"), music=(B, "video: background music"),
                        text=(S, "voice: text to speak"), telegram=(B, "Also send to Telegram"))},
    {"name": "toolbox",
     "description": ("Everyday utilities: ocr (text from a photo, scan, PDF or 'pantalla'), transcribe (audio/video to text + "
                     "summary), tts (text to MP3), qr (QR code, also wifi), web_summary (summarize/ask a web page), youtube "
                     "(summarize/ask a YouTube video), translate_doc (translate a whole document), units, calc, time_in "
                     "(time in another city), write (emails, posts, ads, CV, letters ready to paste)."),
     "parameters": _obj("ocr | transcribe | tts | qr | web_summary | youtube | translate_doc | units | calc | time_in | write",
                        file=(S, "File name/path, or 'pantalla' for ocr"), url=(S, "Web or YouTube URL"),
                        question=(S, "Question about the web/video"), text=(S, "Text, expression, city, QR content or topic"),
                        lang=(S, "Target language"), value=(N, "units: value"), **{"from": (S, "units: from"), "to": (S, "units: to")},
                        kind=(S, "qr: wifi | text; write: email, post, anuncio, CV…"), tone=(S, "write: tone"),
                        ssid=(S, "qr wifi name"), password=(S, "qr wifi password"), summary=(B, "transcribe: also summarize"))},
    {"name": "second_brain",
     "description": ("The user's SECOND BRAIN: searches everything on this PC (documents, notes, PDFs, Word, Excel, projects), "
                     "recent emails and past conversations with Alberto, and answers citing the source. Use for any question about "
                     "the user's OWN stuff: '¿qué me dijo el proveedor sobre…?', '¿dónde guardé…?', '¿qué precio le puse a…?', "
                     "'¿qué tengo sobre el proyecto…?', 'busca el archivo de…', 'añade la carpeta … al cerebro'."),
     "parameters": _obj("ask | find | open | index | status | add_folder | remove_folder | emails_on | emails_off",
                        question=(S, "ask: the question in the user's words"), query=(S, "find/open: what to look for"),
                        folder=(S, "add_folder/remove_folder: folder path"), open=(B, "ask: also open the best file"),
                        full=(B, "index: rebuild everything"))},
    {"name": "web_agent",
     "description": ("Browser agent: does multi-step tasks on websites by itself in a visible browser (search flights or products, "
                     "compare prices, fill forms, read account pages, collect information). It ASKS before paying, buying, sending, "
                     "publishing or deleting, never types passwords/cards (the user does), and never moves money. When the agent "
                     "is waiting and the user says 'confirma', 'sigue' or 'cancela', call action=confirm / continue / cancel. "
                     "Use for 'busca vuelos…', 'compara precios de…', 'rellena el formulario de…', 'entra en … y mira …'."),
     "parameters": _obj("run | confirm | continue | cancel | status",
                        goal=(S, "run: the full task in the user's words"), url=(S, "Optional starting URL"),
                        hidden=(B, "run without showing the browser"))},
    {"name": "alberto_settings",
     "description": ("Alberto's own settings: fluidity profile (rapido = answers sooner, normal, estable = better with noise/bad "
                     "connection), restart, status of version/tools, ai_status / ai_test (which free AI providers are active). Use for "
                     "'modo rápido', 've más fluido', 'reinícate', 'qué herramientas nuevas tienes', '¿qué IAs tienes activas?'."),
     "parameters": _obj("fluidity | restart | status | ai_status | ai_test", profile=(S, "rapido | normal | estable"))},
]
