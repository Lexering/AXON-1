"""Registro de herramientas. Cada archivo de plugins/ registra funciones con @tool.
Los plugins se recargan en caliente (necesario para la autorreparación)."""
import importlib
import inspect
import sys
from core.config import ROOT
from core.log import log

REGISTRY = {}  # nombre -> {"fn", "desc", "params", "module"}


def tool(desc: str, dangerous: bool = False):
    def deco(fn):
        sig = inspect.signature(fn)
        params = {k: (v.annotation.__name__ if v.annotation is not inspect._empty else "str")
                  + ("" if v.default is inspect._empty else f"={v.default!r}")
                  for k, v in sig.parameters.items()}
        REGISTRY[fn.__name__] = {"fn": fn, "desc": desc, "params": params,
                                 "module": fn.__module__, "dangerous": dangerous}
        return fn
    return deco


def load_plugins():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    errors = {}
    for f in sorted((ROOT / "plugins").glob("*.py")):
        if f.name.startswith("_"):
            continue
        name = f"plugins.{f.stem}"
        try:
            if name in sys.modules:
                importlib.reload(sys.modules[name])
            else:
                importlib.import_module(name)
        except Exception as e:
            errors[str(f)] = e
            log(f"[tools] error cargando {f.name}: {e}")
    return errors


def reload_module(module_name: str):
    # quitar herramientas viejas de ese módulo y recargar
    for k in [k for k, v in REGISTRY.items() if v["module"] == module_name]:
        REGISTRY.pop(k)
    mod = sys.modules[module_name]
    # borrar el .pyc para que Python no cargue la versión vieja de caché
    try:
        import os
        from importlib.util import cache_from_source
        os.remove(cache_from_source(mod.__file__))
    except Exception:
        pass
    importlib.invalidate_caches()
    importlib.reload(mod)


def module_file(module_name: str):
    mod = sys.modules.get(module_name)
    return getattr(mod, "__file__", None)


def describe() -> str:
    lines = []
    for name, t in sorted(REGISTRY.items()):
        args = ", ".join(f"{k}: {v}" for k, v in t["params"].items())
        lines.append(f"- {name}({args}): {t['desc']}")
    return "\n".join(lines)
