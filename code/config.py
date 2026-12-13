"""Configuration for CampaignIQ.

All settings come from environment variables. No secrets are hard-coded.
"""

import os
from pathlib import Path
try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
DATASET = ROOT / "dataset"
OUT_CSV = ROOT / "output.csv"

# Gemini configuration
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "").strip()
GEMINI_TIMEOUT_SECONDS = int(os.getenv("GEMINI_TIMEOUT_SECONDS", "60"))
GEMINI_MAX_RETRIES = int(os.getenv("GEMINI_MAX_RETRIES", "3"))
GEMINI_BUDGET_USD = float(os.getenv("GEMINI_BUDGET_USD", "5.0"))
GEMINI_CONCURRENCY = int(os.getenv("GEMINI_CONCURRENCY", "2"))

# Pricing basis (USD per 1M tokens) - configurable
GEMINI_INPUT_PRICE_PER_1M = float(os.getenv("GEMINI_INPUT_PRICE_PER_1M", "0.10"))
GEMINI_OUTPUT_PRICE_PER_1M = float(os.getenv("GEMINI_OUTPUT_PRICE_PER_1M", "0.40"))

# Default model chosen only if verified at runtime; empty means auto-select.
DEFAULT_MODEL_CANDIDATES = [
    "gemini-3.1-flash-lite",
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
]

def gemini_enabled():
    return bool(GEMINI_API_KEY)

def dataset_path(name):
    return str(DATASET / name)
