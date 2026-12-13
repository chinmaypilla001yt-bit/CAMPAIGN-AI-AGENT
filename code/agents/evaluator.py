"""Independent Evaluation Agent.

Recalculates key quantities from source records; does not trust optimizer claims.
"""

import json
from core import database as db
from core.metrics import scope_max_spend, check_secondary, aggregate_secondary, status_for_outcome
from agents.performance_analytics import build_candidates, gather

def evaluate(row, result, as_of):
    case_id = row["case_id"]
    budget = float(row["budget_usd"])
    sec_metric = row["secondary_metric"]
    sec_op = row["secondary_operator"]
    sec_limit = float(row["secondary_limit_pct"])
    objective = row["objective"]
    success_event = row["success_event"]

    findings = []
    overall = "pass"

    def fail(reason):
        nonlocal overall
        if overall != "fail":
            overall = "fail"
        findings.append(reason)

    def review(reason):
        nonlocal overall
        if overall == "pass":
            overall = "needs_review"
        findings.append(reason)

    # parse json fields
    try:
        allocs = json.loads(result["allocations_json"]) if isinstance(result["allocations_json"], str) else result["allocations_json"]
        metrics = json.loads(result["decision_metrics_json"]) if isinstance(result["decision_metrics_json"], str) else result["decision_metrics_json"]
        creatives = json.loads(result["creative_recommendations_json"]) if isinstance(result["creative_recommendations_json"], str) else result["creative_recommendations_json"]
        comps = json.loads(result["comparisons_json"]) if isinstance(result["comparisons_json"], str) else result["comparisons_json"]
        evs = json.loads(result["evidence_refs_json"]) if isinstance(result["evidence_refs_json"], str) else result["evidence_refs_json"]
    except Exception as e:
        fail(f"invalid JSON: {e}")
        return {"case_id": case_id, "verdict": overall, "reasons": findings}

    if not isinstance(allocs, list) or not isinstance(metrics, list) or not isinstance(creatives, list) or not isinstance(comps, list) or not isinstance(evs, list):
        fail("json fields not arrays")
        return {"case_id": case_id, "verdict": overall, "reasons": findings}

    # budget reconciliation
    total_alloc = sum(float(a.get("allocation_usd", 0)) for a in allocs)
    unalloc = float(result["unallocated_budget_usd"])
    if abs((total_alloc + unalloc) - budget) > 0.02:
        fail(f"budget reconciliation mismatch: {total_alloc}+{unalloc} != {budget}")
    if total_alloc > budget + 0.01:
        fail("over budget")
    if any(float(a.get("allocation_usd", 0)) < 0 for a in allocs):
        fail("negative allocation")

    # rebuild candidates independently
    from agents.campaign_intelligence import parse_constraints
    ci = parse_constraints(row["question"], row["campaign_id"], as_of)
    eligible_scopes, scope_deliveries, all_deliveries, candidates = build_candidates(row, ci, as_of)

    cand_map = {(c["ad_id"], c["scope_id"]): c for c in candidates}
    scope_cap = {s["scope_id"]: float(s.get("max_spend_usd") or 0) for s in eligible_scopes}
    scope_spent = {sid: 0.0 for sid in scope_cap}
    funded = set()
    for a in allocs:
        ad_id = a["ad_variant_id"]
        sid = a["scope"]["scope_id"]
        amt = float(a["allocation_usd"])
        # eligibility
        c = cand_map.get((ad_id, sid))
        if c is None:
            fail(f"allocation references unknown candidate {ad_id}/{sid}")
            continue
        if not c.get("eligible"):
            fail(f"allocation to ineligible candidate {ad_id}/{sid}")
        # scope cap
        scope_spent[sid] = scope_spent.get(sid, 0) + amt
        if scope_spent[sid] > scope_cap.get(sid, 0) + 0.01:
            fail(f"scope cap exceeded for {sid}")
        # ad cap
        if amt > c.get("cap", 0) + 0.01:
            fail(f"ad cap exceeded for {ad_id}")
        funded.add((ad_id, sid))

    # booking constraints check: at most one complete block
    booking = ci.get("booking_constraints", {})
    if booking.get("at_most_one_complete_block") and len(allocs) > 1:
        fail("at most one complete block violated")

    # secondary compliance for funded candidates
    for a in allocs:
        c = cand_map.get((a["ad_variant_id"], a["scope"]["scope_id"]))
        if c is None:
            continue
        if c.get("sec_status") == "confirmed" and c.get("meets") is False:
            fail(f"funded candidate fails secondary limit: {a['ad_variant_id']}")

    # as_of leakage: check metrics statuses? hard to verify fully; check evidence refs exist
    if len(evs) == 0:
        review("no evidence refs")

    # rationale non-empty
    if not result.get("rationale"):
        review("empty rationale")

    # pending evidence handling: if all primary pending, review
    primary_statuses = [m.get("primary", {}).get("status") for m in metrics]
    if primary_statuses and all(s in ("pending", "unavailable") for s in primary_statuses):
        review("no confirmed primary outcomes")

    return {"case_id": case_id, "verdict": overall, "reasons": findings}
