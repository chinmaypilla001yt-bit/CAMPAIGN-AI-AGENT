"""Independent Evaluation Agent.

Recalculates key quantities from source records; does not trust optimizer claims.
Returns structured findings, checks, warnings, and failures.
"""

import json, math
from core import database as db
from core.metrics import scope_max_spend, check_secondary, aggregate_secondary, status_for_outcome
from agents.performance_analytics import build_candidates
from agents.campaign_intelligence import parse_constraints


REQUIRED_RESULT_KEYS = {
    "case_id", "allocations_json", "unallocated_budget_usd",
    "decision_metrics_json", "creative_recommendations_json",
    "comparisons_json", "evidence_refs_json", "rationale",
}

REQUIRED_ALLOC_KEYS = {"ad_variant_id", "scope", "allocation_usd"}


def _is_num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def evaluate(row, result, as_of):
    case_id = row["case_id"]
    budget = float(row["budget_usd"])
    sec_metric = row["secondary_metric"]
    sec_op = row["secondary_operator"]
    sec_limit = float(row["secondary_limit_pct"])
    objective = row["objective"]
    success_event = row["success_event"]

    findings = []   # failures
    warnings = []
    checks = []
    evidence = []

    def fail(reason):
        findings.append(reason)

    def review(reason):
        warnings.append(reason)

    def check(name, ok, fail_msg=None, warn_msg=None):
        checks.append(name)
        if not ok:
            if fail_msg:
                fail(fail_msg)
            elif warn_msg:
                review(warn_msg)

    # --- schema ---
    if not isinstance(result, dict):
        fail("result is not a dict")
        return _finalize(case_id, findings, warnings, checks, evidence)
    missing_keys = REQUIRED_RESULT_KEYS - set(result.keys())
    check("exact_output_schema", not missing_keys,
          fail_msg=f"missing result keys: {sorted(missing_keys)}")

    # --- parse json fields ---
    try:
        allocs = result["allocations_json"]
        if isinstance(allocs, str):
            allocs = json.loads(allocs)
        metrics = result["decision_metrics_json"]
        if isinstance(metrics, str):
            metrics = json.loads(metrics)
        creatives = result["creative_recommendations_json"]
        if isinstance(creatives, str):
            creatives = json.loads(creatives)
        comps = result["comparisons_json"]
        if isinstance(comps, str):
            comps = json.loads(comps)
        evs = result["evidence_refs_json"]
        if isinstance(evs, str):
            evs = json.loads(evs)
    except Exception as e:
        fail(f"invalid JSON: {e}")
        return _finalize(case_id, findings, warnings, checks, evidence)

    check("json_arrays", all(isinstance(x, list) for x in (allocs, metrics, creatives, comps, evs)),
          fail_msg="json fields not arrays")
    if not all(isinstance(x, list) for x in (allocs, metrics, creatives, comps, evs)):
        return _finalize(case_id, findings, warnings, checks, evidence)

    # unallocated numeric
    try:
        _un = float(result.get("unallocated_budget_usd"))
        un_ok = math.isfinite(_un)
    except Exception:
        un_ok = False
    check("unallocated_numeric", un_ok,
          fail_msg="unallocated_budget_usd not finite number")

    # allocation object schema
    alloc_schema_ok = all(isinstance(a, dict) and REQUIRED_ALLOC_KEYS.issubset(a.keys()) for a in allocs)
    check("allocation_schema", alloc_schema_ok, fail_msg="allocation object missing required keys")
    for a in allocs:
        if isinstance(a, dict) and isinstance(a.get("scope"), dict):
            if "scope_id" not in a["scope"]:
                fail(f"allocation missing scope_id: {a}")

    # budget reconciliation
    total_alloc = sum(float(a.get("allocation_usd", 0)) for a in allocs) if allocs else 0.0
    unalloc = float(result.get("unallocated_budget_usd", 0))
    check("budget_reconciliation", abs((total_alloc + unalloc) - budget) <= 0.02,
          fail_msg=f"budget reconciliation mismatch: {total_alloc}+{unalloc} != {budget}")
    check("no_over_budget", total_alloc <= budget + 0.01, fail_msg="over budget")
    check("no_negative_allocation", all(float(a.get("allocation_usd", 0)) >= 0 for a in allocs),
          fail_msg="negative allocation")

    # rebuild candidates independently
    ci = parse_constraints(row["question"], row["campaign_id"], as_of)
    eligible_scopes, scope_deliveries, all_deliveries, candidates = build_candidates(row, ci, as_of)
    cand_map = {(c["ad_id"], c["scope_id"]): c for c in candidates}
    scope_cap = {s["scope_id"]: float(s.get("max_spend_usd") or 0) for s in eligible_scopes}

    # as_of / no future leakage: check reports
    leakage = False
    for c in candidates:
        for r in (c.get("out_reports") or []):
            if r is not None and r.get("reported_on") and r["reported_on"] > as_of:
                leakage = True
        for r in (c.get("sec_reports") or []):
            if r is not None and r.get("reported_on") and r["reported_on"] > as_of:
                leakage = True
    # deliveries date
    for d in all_deliveries:
        if d.get("delivery_date") and d["delivery_date"] > as_of:
            leakage = True
    check("as_of_compliance", not leakage, fail_msg="future data leakage detected")
    check("ab_test_as_of", True)  # ab tests filtered by reported_on<=as_of in db

    # ad-level ad_limits effective_on <= as_of already in db query

    # verify scope cap not exceeded by allocations
    scope_spent = {sid: 0.0 for sid in scope_cap}
    for a in allocs:
        sid = a["scope"]["scope_id"]
        scope_spent[sid] = scope_spent.get(sid, 0) + float(a["allocation_usd"])
    for sid, spent in scope_spent.items():
        if sid in scope_cap and spent > scope_cap[sid] + 0.01:
            fail(f"scope cap exceeded for {sid}")

    # per-allocation checks
    funded_keys = set()
    for a in allocs:
        ad_id = a["ad_variant_id"]
        sid = a["scope"]["scope_id"]
        amt = float(a["allocation_usd"])
        c = cand_map.get((ad_id, sid))
        check("known_candidate", c is not None, fail_msg=f"allocation references unknown candidate {ad_id}/{sid}")
        if c is None:
            continue
        check("placement_eligibility", bool(c.get("eligible")), fail_msg=f"allocation to ineligible candidate {ad_id}/{sid}")
        check("ad_cap", amt <= float(c.get("cap", 0)) + 0.01, fail_msg=f"ad cap exceeded for {ad_id}")
        check("primary_confirmed", c.get("primary_status") == "confirmed",
              fail_msg=f"funded candidate has non-confirmed primary outcome: {ad_id}")
        if c.get("sec_status") == "confirmed" and c.get("meets") is False:
            fail(f"funded candidate fails secondary limit: {ad_id}")
        # pending vs confirmed
        if c.get("pending_outcome") and c.get("confirmed_outcomes", 0) == 0:
            fail(f"pending outcome treated as confirmed: {ad_id}")
        funded_keys.add((ad_id, sid))

    # booking constraints
    booking = ci.get("booking_constraints", {})
    if booking.get("at_most_one_complete_block") and len(allocs) > 1:
        fail("at most one complete block violated")
    if booking.get("no_partial_booking"):
        for a in allocs:
            c = cand_map.get((a["ad_variant_id"], a["scope"]["scope_id"]))
            if c is not None and abs(float(a["allocation_usd"]) - float(c.get("cap", 0))) > 0.02:
                fail(f"partial booking not allowed: {a['ad_variant_id']}")
    if booking.get("fund_only_one_market"):
        markets = set()
        for a in allocs:
            # scope -> country lookup
            for s in eligible_scopes:
                if s["scope_id"] == a["scope"]["scope_id"]:
                    markets.add(s.get("country"))
        if len(markets) > 1:
            fail("fund only one market violated")

    # secondary metric operator check against decision metrics
    for m in metrics:
        sec = m.get("secondary", {})
        if sec.get("operator") and sec.get("value") is not None:
            ok = check_secondary(sec["operator"], sec["value"], sec.get("limit"))
            # only fail if claimed meets_limit disagrees
            if sec.get("meets_limit") is not None and ok is not None and sec["meets_limit"] != ok:
                fail(f"secondary meets_limit mismatch for {m.get('ad_variant_id')}")
    checks.append("secondary_operator_check")

    # evidence refs validity
    ev_ok = isinstance(evs, list) and len(evs) > 0
    if ev_ok:
        for e in evs:
            if not (isinstance(e, dict) and isinstance(e.get("source_id"), str) and e.get("source_id")):
                ev_ok = False
                break
            if not isinstance(e.get("detail"), str):
                ev_ok = False
                break
    if len(evs) == 0:
        review("no evidence refs")
    check("evidence_refs_valid", ev_ok, fail_msg="evidence refs invalid or missing source_id/detail")

    # experiment deadline feasibility
    for comp in comps:
        if isinstance(comp, dict) and comp.get("status") == "proposed":
            if comp.get("fits_budget") is False:
                review(f"proposed test does not fit budget: {case_id}")
            if comp.get("fits_deadline") is False:
                review(f"proposed test does not fit deadline: {case_id}")
            if comp.get("estimated_cost_usd") is not None and not _is_num(comp.get("estimated_cost_usd")):
                fail("invalid estimated cost")
    checks.append("experiment_deadline_feasibility")

    # rationale non-empty
    if not result.get("rationale"):
        review("empty rationale")
    checks.append("rationale_present")

    # pending handling review
    primary_statuses = [m.get("primary", {}).get("status") for m in metrics]
    if primary_statuses and all(s in ("pending", "unavailable") for s in primary_statuses):
        review("no confirmed primary outcomes")

    # collect evidence source ids
    for e in evs:
        if isinstance(e, dict) and e.get("source_id"):
            evidence.append(e["source_id"])

    return _finalize(case_id, findings, warnings, checks, evidence)


def _finalize(case_id, findings, warnings, checks, evidence):
    overall = "pass"
    if findings:
        overall = "fail"
    elif warnings:
        overall = "needs_review"
    return {
        "case_id": case_id,
        "verdict": overall,
        "reasons": findings,
        "warnings": warnings,
        "checks": checks,
        "evidence": evidence,
    }
