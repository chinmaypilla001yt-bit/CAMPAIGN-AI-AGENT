"""Creative Intelligence Agent.

Inspects ad copy, CTAs, and available media. Uses Gemini multimodal when possible.
"""

import os
from pathlib import Path
from core.evidence import media_hash
from utils.cache import cache_key, get as cache_get, set as cache_set
from gemini_client import client as gemini
from core import database as db

ROOT = Path(__file__).resolve().parent.parent.parent

def media_abs_path(media_path):
    if not media_path:
        return None
    p = Path(media_path)
    if p.is_absolute() and p.exists():
        return p
    # try relative to dataset
    cand = ROOT / "dataset" / media_path
    if cand.exists():
        return cand
    cand2 = ROOT / media_path
    if cand2.exists():
        return cand2
    return None

def analyze_video_segments(delivery_ids, as_of):
    segs = []
    for did in delivery_ids:
        for s in db.video_segments_for_delivery(did, as_of):
            segs.append(s)
    return segs

def analyze(case, candidates, all_deliveries, as_of):
    recs = []
    gemini_used_any = False
    for c in candidates:
        if not c.get("eligible"):
            continue
        ad = c.get("ad") or db.get_ad(c["ad_id"])
        if not ad:
            continue
        ad_id = c["ad_id"]
        sid = c["scope_id"]
        media_path = ad.get("media_path", "")
        abs_path = media_abs_path(media_path)
        mhash = media_hash(str(abs_path)) if abs_path else None
        ck = cache_key("creative", ad_id, mhash or "nomedia", gemini.model or "none")

        cached = cache_get(ck)
        if cached is not None:
            recs.append(cached)
            if cached.get("gemini_used"):
                gemini_used_any = True
            continue

        # video segments for this ad's deliveries
        ad_deliv_ids = [d["delivery_id"] for d in c.get("deliveries", [])]
        segs = analyze_video_segments(ad_deliv_ids, as_of)
        seg_ref = None
        if segs:
            # pick segment with highest cta_clicks or completion
            best_seg = max(segs, key=lambda s: (s.get("cta_clicks") or 0, s.get("playbacks_at_end") or 0))
            seg_ref = f"{best_seg['segment_start_ms']//1000:02d}:{best_seg['segment_start_ms']%1000//10:02d}-{best_seg['segment_end_ms']//1000:02d}:{best_seg['segment_end_ms']%1000//10:02d}".replace("-", "–")

        # Gemini multimodal attempt for images
        gemini_rec = None
        used = False
        if gemini.enabled and abs_path and abs_path.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
            try:
                from google.genai import types
                data = abs_path.read_bytes()
                prompt = f"""Analyze this ad creative for campaign {case['campaign_id']}.
Ad copy: {ad.get('ad_copy','')}
CTA: {ad.get('cta','')}
Return JSON with keys: element (string), proposed_change (string), reference (string or null), confidence (string), kind (observation|hypothesis|validated)."""
                obj, used = gemini.generate_json(prompt, media=[types.Part.from_bytes(data=data, mime_type="image/" + abs_path.suffix.strip(".").replace("jpg","jpeg"))], media_hash=mhash, fallback=None)
                if used and isinstance(obj, dict):
                    gemini_rec = {
                        "ad_variant_id": ad_id,
                        "element": obj.get("element", "creative"),
                        "proposed_change": obj.get("proposed_change", "Retain and test."),
                        "reference": obj.get("reference", None),
                        "reason": obj.get("reason"),
                        "source_id": obj.get("source_id"),
                        "confidence": obj.get("confidence"),
                        "kind": obj.get("kind"),
                        "gemini_used": True,
                    }
                    gemini_used_any = True
            except Exception:
                gemini_rec = None
                used = False

        if gemini_rec:
            rec = gemini_rec
        else:
            # fallback rule-based
            cta = ad.get("cta") or ""
            copy = ad.get("ad_copy") or ""
            if segs:
                proposed = f"Keep the variant; test an edit that moves the product demo earlier (segment {seg_ref})."
                element = "video opening"
                reference = seg_ref
            else:
                proposed = f"Keep the variant with CTA '{cta}'; test a clearer headline."
                element = "headline"
                reference = None
            rec = {
                "ad_variant_id": ad_id,
                "element": element,
                "proposed_change": proposed,
                "reference": reference,
                "reason": proposed,
                "source_id": (segs[0]["segment_report_id"] if segs else None),
                "confidence": "medium",
                "kind": "hypothesis",
                "gemini_used": False,
            }
        rec.setdefault("gemini_used", rec.get("gemini_used", False))
        cache_set(ck, rec)
        recs.append(rec)

    # ensure at least one rec? If no eligible, add a null-ad idea
    if not recs:
        recs.append({
            "ad_variant_id": None,
            "element": "creative",
            "proposed_change": "No eligible funded variant; recommend new creative test.",
            "reference": None,
            "reason": "No eligible funded variant.",
            "source_id": None,
            "gemini_used": False,
        })
    return recs, gemini_used_any
