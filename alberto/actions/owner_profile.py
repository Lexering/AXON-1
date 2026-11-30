"""Who owns this Alberto. Name comes from config/owner.json -> {"name": "..."}.
Each PC has its own (the updater asks for it once), so shared code never hardcodes a person."""
import json
from pathlib import Path

_OWNER_FILE = Path(__file__).resolve().parent.parent / "config" / "owner.json"
_DEFAULT = "Ouail"


def get_owner_name() -> str:
    try:
        name = json.loads(_OWNER_FILE.read_text(encoding="utf-8-sig")).get("name", "").strip()
        return name or _DEFAULT
    except Exception:
        return _DEFAULT


OWNER = get_owner_name()


def _owner_cfg() -> dict:
    try:
        return json.loads(_OWNER_FILE.read_text(encoding="utf-8-sig"))
    except Exception:
        return {}


# Idioma por defecto de este PC ("es" o "en") y quién creó Alberto (siempre Ouail salvo que se diga otra cosa)
LANGUAGE = (_owner_cfg().get("language") or "es").strip().lower()[:2]
CREATOR = (_owner_cfg().get("creator") or "Ouail").strip()
