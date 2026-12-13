"""Experiment / A/B Testing Agent."""

import re, json
from datetime import date, timedelta
from core import database as db

def _parse_date(s):
    try:
        return date.fromisoformat(s)
    except Exception:
        return None

def build_comparisons(row, all_deliveries, as_of, budget_left):
    case_id = row["case_id"]
    campaign_id = row["campaign_id"]
    objective = row["objective"]
    success_event = row["success_event"]
    sec_metric = row["secondary_metric"]
    sec_op = row["secondary_operator"]
    sec_limit = float(row["secondary_limit_pct"])
    deadline = row["decision_deadline"]
    question = row["question"]
    delivery_ids = [d["delivery_id"] for d in all_deliveries]

    comparisons = []

    # completed ab tests
    ab_rows = db.ab_tests_for_deliveries(delivery_ids, as_of)
    comp_map = {}
    for r in ab_rows:
        comp_map.setdefault(r["comparison_id"], []).append(r)

    for cid, rows in comp_map.items():
        arms = sorted(set(r["arm_id"] for r in rows))
        varied_set = set()
        for r in rows:
            ce = r.get("changed_element", "")
            m = re.search(r"Arm B contains the change\.\s*(.*)", ce)
            if m:
                varied_set.add(m.group(1).strip().rstrip("."))
        varied = list(varied_set) if varied_set else [rows[0].get("changed_element", "")[:80]]
        hf_text = rows[0].get("held_fixed", "")
        held_fixed = [hf_text]
        finding_parts = []
        for r in rows:
            did = r["delivery_id"]
            orpt = db.latest_outcome(did, success_event, as_of)
            oc = orpt["count"] if orpt and orpt.get("count") is not None else None
            spend = None
            for d in all_deliveries:
                if d["delivery_id"] == did:
                    spend = d["spend_usd"]
            sec_rpt = db.latest_secondary(did, sec_metric, as_of)
            sec_val = None
            if sec_rpt and sec_rpt.get("numerator") is not None and sec_rpt.get("denominator"):
                sec_val = sec_rpt["numerator"] / sec_rpt["denominator"] * 100
            part = f"{r['arm_id']}: spend={spend}, outcomes={oc}"
            if oc and spend:
                part += f", cost/outcome={round(float(spend)/oc, 2)}"
            if sec_val is not None:
                part += f", {sec_metric}={round(sec_val, 2)}%"
            # secondary pass/fail
            if sec_val is not None:
                passed = (sec_val <= sec_limit) if sec_op == "<=" else (sec_val >= sec_limit)
                part += f", meets_limit={'yes' if passed else 'no'}"
            finding_parts.append(part)
        finding = " | ".join(finding_parts)
        comparisons.append({
            "status": "analyzed",
            "comparison_id": cid,
            "arms": arms,
            "varied": varied,
            "held_fixed": held_fixed,
            "finding": finding,
        })

    # proposed test
    qlow = (question or "").lower()
    test_intent = any(k in qlow for k in [
        "test next", "test a ", "test an ", "test the ", "propose", "compare",
        "comparison", "experiment", "a/b", "ab test", "what to test", "next edit",
    ])
    if test_intent:
        est = None
        arm_m = re.search(r"\$(\d+(?:\.\d+)?)\s*(?:of media)?\s*per arm", question or "", re.I)
        fee_m = re.search(r"\$(\d+(?:\.\d+)?)\s*(?:one-time|setup)\s*\$?\s*(?:fee)?", question or "", re.I)
        # fallback fee pattern
        if not fee_m:
            fee_m = re.search(r"one-time \$(\d+(?:\.\d+)?)", question or "", re.I)
        if arm_m:
            try:
                est = 2 * float(arm_m.group(1))
                fm = re.search(r"\$(\d+(?:\.\d+)?)\s*(?:setup|fee)", question or "", re.I)
                if fm:
                    est += float(fm.group(1))
            except Exception:
                est = None
        avail = budget_left
        fits_b = True if est is None else (est <= avail + 1e-9)

        # deadline feasibility
        days = re.findall(r"(\d+)\s*days?", question or "")
        delivery_days = int(days[0]) if len(days) >= 1 else None
        reporting_days = int(days[1]) if len(days) >= 2 else None
        as_of_date = _parse_date(as_of)
        dl_date = _parse_date(deadline)
        expected_completion = None
        fits_deadline = None
        if as_of_date and delivery_days is not None:
            rd = reporting_days if reporting_days is not None else delivery_days
            expected_completion = (as_of_date + timedelta(days=delivery_days + rd)).isoformat()
            if dl_date:
                fits_deadline = expected_completion <= deadline

        proposed = {
            "status": "proposed",
            "comparison_id": None,
            "arms": ["current", "variant"],
            "varied": ["creative element"],
            "held_fixed": ["audience", "placement", "offer", "CTA"],
            "decision_rule": "Switch if the variant lowers cost per qualifying outcome and meets the secondary limit after both arms settle.",
            "estimated_cost_usd": (round(est, 2) if est is not None else None),
            "available_for_test_usd": round(avail, 2),
            "fits_budget": bool(fits_b),
            "delivery_days": delivery_days,
            "reporting_days": reporting_days,
            "expected_completion_date": expected_completion,
        }
        if fits_deadline is not None:
            proposed["fits_deadline"] = bool(fits_deadline)
        comparisons.append(proposed)

    return comparisons
