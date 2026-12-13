import json, hashlib, os
from pathlib import Path

CACHE_DIR = Path(__file__).resolve().parent.parent.parent / ".cache"
CACHE_DIR.mkdir(exist_ok=True)

def cache_key(*parts):
    h = hashlib.sha256("::".join(str(p) for p in parts).encode()).hexdigest()
    return h

def get(key):
    p = CACHE_DIR / (key + ".json")
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None

def set(key, value):
    p = CACHE_DIR / (key + ".json")
    try:
        p.write_text(json.dumps(value), encoding="utf-8")
    except Exception:
        pass
