"""Central orchestrator."""

import json
from pathlib import Path
from agents import campaign_intelligence as ci_agent
from agents import performance_analytics as pa_agent
from agents import creative_intelligence as cr_agent
from agents import competitive_intelligence as comp_agent
from agents import experiment_analyst as exp_agent
from agents import budget_optimizer as bo_agent
from agents import evaluator as ev_agent
from core import database as db
from core.metrics import scope_max_spend
from gemini_client import client as gemini
import config

TRACE_PATH = Path(__file__).resolve().parent / "traces" / "execution_trace.jsonl"


def _write_trace(entry):
    try:
        TRACE_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(TRACE_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, separators=(",", ":")) + "\n")
    except Exception:
        pass


def process_case(row):
    case_id = row["case_id"]
    as_of = row["as_of"]
    budget = float(row["budget_usd"])
    objective = row["objective"]
    success_event = row["success_event"]
    sec_metric = row["secondary_metric"]
    sec_op = row["secondary_operator"]
    sec_limit = float(row["secondary_limit_pct"])

    steps = []
    errors = []

    # 1. campaign intelligence
    steps.append("campaign_intelligence")
    ci = ci_agent.parse_constraints(row["question"], row["campaign_id"], as_of)
    booking = ci.get("booking_constraints", {})

    # 2. performance analytics
    steps.append("performance_analytics")
    eligible_scopes, scope_deliveries, all_deliveries, candidates = pa_agent.build_candidates(row, ci, as_of)

    # 3. competitive intelligence
    steps.append("competitive_intelligence")
    try:
        competitive_comparisons = comp_agent.peer_insights(row, all_deliveries, as_of)
    except Exception as e:
        competitive_comparisons = []
        errors.append(f"competitive_intelligence: {e}")

    # 4. creative recommendations
    steps.append("creative_intelligence")
    creative_recs, creative_gemini_used = cr_agent.analyze(row, candidates, all_deliveries, as_of)

    # 5. budget optimization
    steps.append("budget_optimization")
    allocs, budget_left = bo_agent.optimize(candidates, budget, eligible_scopes, booking)

    # 6. experiment analysis
    steps.append("experiment_analysis")
    experiment_comparisons = exp_agent.build_comparisons(row, all_deliveries, as_of, budget_left)
    comparisons = list(competitive_comparisons) + list(experiment_comparisons)

    # 7. decision metrics
    decision_metrics = []
    for c in candidates:
        primary_obj = {
            "name": objective,
            "value": (round(c["primary_value"], 2) if c["primary_value"] is not None else None),
            "unit": "USD" if objective in ("cost_per_outcome", "net_value") else "count",
            "status": c["primary_status"],
        }
        if objective == "max_confirmed_outcomes":
            primary_obj["unit"] = "count"
        sec_obj = {
            "name": sec_metric,
            "value": (round(c["sec_value"], 2) if c["sec_value"] is not None else None),
            "unit": "percent",
            "status": c["sec_status"],
            "operator": sec_op,
            "limit": sec_limit,
            "meets_limit": c["meets"],
        }
        entry = {
            "ad_variant_id": c["ad_id"],
            "scope": {"scope_id": c["scope_id"]},
            "spend_usd": round(c["total_spend"], 2),
            "qualifying_outcomes": c["confirmed_outcomes"],
            "primary": primary_obj,
            "secondary": sec_obj,
        }
        decision_metrics.append(entry)

    # 8. evidence refs
    evidence_refs = []
    for s in eligible_scopes:
        evidence_refs.append({"source_id": s["scope_id"], "detail": "Eligible placement scope."})
    for d in all_deliveries[:8]:
        evidence_refs.append({"source_id": d["delivery_id"], "detail": "Delivery performance record."})
    delivery_ids = [d["delivery_id"] for d in all_deliveries]
    ab_rows = db.ab_tests_for_deliveries(delivery_ids, as_of)
    for cid in sorted(set(r["comparison_id"] for r in ab_rows)):
        evidence_refs.append({"source_id": cid, "detail": "Completed A/B comparison."})
    for d in all_deliveries[:3]:
        segs = db.video_segments_for_delivery(d["delivery_id"], as_of)
        for s in segs[:2]:
            evidence_refs.append({"source_id": s["segment_report_id"], "detail": "Video segment engagement."})
    # competitive evidence refs
    for cc in competitive_comparisons:
        for did in cc.get("delivery_ids", [])[:4]:
            evidence_refs.append({"source_id": did, "detail": "Peer competitive delivery record."})

    # 9. rationale
    funded_total = round(budget - budget_left, 2)
    rationale = (f"Allocated ${funded_total} of ${budget} across eligible placements ranked by {objective}. "
                 f"Unallocated ${budget_left} remains where evidence or caps did not support spend. "
                 f"Secondary limit {sec_metric} {sec_op} {sec_limit} respected for funded placements.")

    # simplify creative recs
    clean_creatives = []
    for r in creative_recs:
        clean_creatives.append({
            "ad_variant_id": r.get("ad_variant_id"),
            "element": r.get("element"),
            "proposed_change": r.get("proposed_change"),
            "reference": r.get("reference"),
            "reason": r.get("reason"),
            "source_id": r.get("source_id"),
        })

    clean_allocs = []
    for a in allocs:
        clean_allocs.append({
            "ad_variant_id": a["ad_variant_id"],
            "scope": a["scope"],
            "allocation_usd": a["allocation_usd"],
        })

    result = {
        "case_id": case_id,
        "allocations_json": clean_allocs,
        "unallocated_budget_usd": budget_left,
        "decision_metrics_json": decision_metrics,
        "creative_recommendations_json": clean_creatives,
        "comparisons_json": comparisons,
        "evidence_refs_json": evidence_refs,
        "rationale": rationale,
    }

    # 10. independent evaluation
    steps.append("independent_evaluation")
    eval_result = None
    try:
        eval_result = ev_agent.evaluate(row, result, as_of)
    except Exception as e:
        eval_result = {"case_id": case_id, "verdict": "fail", "reasons": [str(e)]}
        errors.append(f"evaluator: {e}")

    # controlled handling: if evaluator fails, halt rather than emit invalid output
    if isinstance(eval_result, dict) and eval_result.get("verdict") == "fail":
        raise RuntimeError(f"Evaluator failed for {case_id}: {eval_result.get('reasons')}")

    # trace
    _write_trace({
        "case_id": case_id,
        "steps": steps,
        "agents_invoked": steps,
        "gemini_used": bool(ci.get("gemini_used") or creative_gemini_used),
        "allocations": result["allocations_json"],
        "unallocated": result["unallocated_budget_usd"],
        "evidence_count": len(evidence_refs),
        "evaluator_verdict": (eval_result or {}).get("verdict"),
        "evaluator_reasons": (eval_result or {}).get("reasons", []),
        "errors": errors,
    })

    return result
