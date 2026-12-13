"""Campaign Intelligence Agent.

Interprets the client brief and natural-language request into structured constraints.
Uses Gemini when available; falls back to deterministic parsing.
"""

import re, json
from core.metrics import parse_min_confirmed, parse_booking_constraint
from gemini_client import client as gemini
from utils.cache import cache_key, get as cache_get, set as cache_set

def load_brief(campaign_id):
    from pathlib import Path
    p = Path(__file__).resolve().parent.parent.parent / "dataset" / "campaign_briefs" / f"{campaign_id}.md"
    # campaign_id like campaign_02 -> file? briefs named by brand, not campaign id. Search.
    briefs_dir = Path(__file__).resolve().parent.parent.parent / "dataset" / "campaign_briefs"
    # try direct
    if p.exists():
        return p.read_text(encoding="utf-8")
    # search by campaign id inside files
    for f in briefs_dir.glob("*.md"):
        txt = f.read_text(encoding="utf-8")
        if campaign_id in txt:
            return txt
    return ""

def parse_constraints(question, campaign_id, as_of):
    brief = load_brief(campaign_id)
    booking = parse_booking_constraint(question)
    min_confirmed = parse_min_confirmed(question)
    # test price extraction
    prices = re.findall(r"\$(\d+(?:\.\d+)?)", question or "")
    test_prices = [float(x) for x in prices]
    # deadline parse for test result: look for date-like
    # use decision_deadline from row passed separately; here just return
    result = {
        "brief": brief,
        "booking_constraints": booking,
        "min_confirmed_outcomes": min_confirmed,
        "test_prices": test_prices,
        "gemini_used": False,
    }
    # Optional Gemini interpretation
    prompt = f"""You are a campaign intelligence agent. Extract structured constraints from this marketing request.
Return JSON only with keys: booking_constraints (object), min_confirmed_outcomes (int or null), test_cost_components (list of numbers), primary_metric (string), secondary_metric (string), notes (string).
Question: {question}
Brief: {brief[:1500]}
"""
    obj, used = gemini.generate_json(prompt, fallback=None)
    if used and isinstance(obj, dict):
        if isinstance(obj.get("booking_constraints"), dict):
            for k, v in obj["booking_constraints"].items():
                if k in booking:
                    booking[k] = bool(v) or booking[k]
        if obj.get("min_confirmed_outcomes") is not None:
            try:
                min_confirmed = int(obj["min_confirmed_outcomes"])
            except Exception:
                pass
        result["booking_constraints"] = booking
        result["min_confirmed_outcomes"] = min_confirmed
        result["gemini_notes"] = obj.get("notes")
        result["gemini_used"] = True
    return result
