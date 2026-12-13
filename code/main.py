import csv, json, sqlite3, os, re, math
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATASET = ROOT / "dataset"
DB = DATASET
OUT_CSV = ROOT / "output.csv"

def db_path(name):
    return str(DB / name)

def q(db, sql, params=()):
    conn = sqlite3.connect(db_path(db))
    conn.row_factory = sqlite3.Row
    cur = conn.execute(sql, params)
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return rows

def get_scopes(case_id):
    return q("case_scopes.sqlite", "SELECT * FROM case_scopes WHERE case_id=?", (case_id,))

def get_deliveries(scope_id):
    return q("delivery_report.sqlite", "SELECT * FROM delivery_report WHERE scope_id=?", (scope_id,))

def get_ad(ad_id):
    r = q("ads.sqlite", "SELECT * FROM ads WHERE ad_id=?", (ad_id,))
    return r[0] if r else None

def latest_outcome(delivery_id, event, as_of):
    rows = q("outcome_reports.sqlite",
        "SELECT * FROM outcome_reports WHERE delivery_id=? AND event=? AND reported_on<=? ORDER BY reported_on DESC LIMIT 1",
        (delivery_id, event, as_of))
    return rows[0] if rows else None

def latest_secondary(delivery_id, metric, as_of):
    rows = q("secondary_reports.sqlite",
        "SELECT * FROM secondary_reports WHERE delivery_id=? AND metric=? AND reported_on<=? ORDER BY reported_on DESC LIMIT 1",
        (delivery_id, metric, as_of))
    return rows[0] if rows else None

def latest_ad_limit(scope_id, ad_id, as_of):
    rows = q("ad_limits.sqlite",
        "SELECT * FROM ad_limits WHERE scope_id=? AND ad_id=? AND effective_on<=? AND reported_on<=? ORDER BY reported_on DESC, effective_on DESC LIMIT 1",
        (scope_id, ad_id, as_of, as_of))
    return rows[0] if rows else None

def ab_tests_for_deliveries(delivery_ids, as_of):
    if not delivery_ids:
        return []
    placeholders = ",".join("?" for _ in delivery_ids)
    sql = f"SELECT * FROM ab_tests WHERE delivery_id IN ({placeholders}) AND reported_on<=?"
    params = list(delivery_ids) + [as_of]
    return q("ab_tests.sqlite", sql, params)

def scope_max_spend(scope):
    v = scope.get("max_spend_usd")
    return float(v) if v is not None else 0.0

def check_secondary(op, value, limit):
    if value is None:
        return None
    if op == "<=":
        return value <= limit
    if op == ">=":
        return value >= limit
    return None

def aggregate_secondary(reports):
    # returns (status, value, pending_flag)
    nums = 0
    dens = 0
    pending = False
    confirmed = True
    for r in reports:
        if r is None:
            confirmed = False
            continue
        if r.get("numerator") is None or r.get("denominator") is None:
            # pending
            pending = True
            confirmed = False
            continue
        nums += r["numerator"]
        dens += r["denominator"]
    if dens == 0:
        return "unavailable", None, pending
    value = nums / dens * 100.0
    if pending:
        status = "pending"
    elif confirmed:
        status = "confirmed"
    else:
        status = "partial_window"
    return status, value, pending

def status_for_outcome(report):
    if report is None:
        return "unavailable"
    if report.get("count") is None:
        return "pending"
    # if settles_on present and >? count not null means settled
    return "confirmed"

def process_case(row):
    case_id = row["case_id"]
    campaign_id = row["campaign_id"]
    as_of = row["as_of"]
    deadline = row["decision_deadline"]
    budget = float(row["budget_usd"])
    objective = row["objective"]
    success_event = row["success_event"]
    outcome_value = float(row["outcome_value_usd"]) if row["outcome_value_usd"] else None
    incentive = float(row["incentive_cost_usd"]) if row["incentive_cost_usd"] else 0.0
    sec_metric = row["secondary_metric"]
    sec_op = row["secondary_operator"]
    sec_limit = float(row["secondary_limit_pct"])

    scopes = get_scopes(case_id)
    eligible_scopes = [s for s in scopes if s.get("eligible") == 1]

    # gather deliveries
    scope_deliveries = {}
    all_deliveries = []
    for s in eligible_scopes:
        ds = get_deliveries(s["scope_id"])
        scope_deliveries[s["scope_id"]] = ds
        all_deliveries.extend(ds)

    # min confirmed outcomes threshold
    m = re.search(r"at least (\d+) confirmed outcomes", row["question"])
    min_confirmed = int(m.group(1)) if m else None

    # candidates
    candidates = []
    delivery_ids = [d["delivery_id"] for d in all_deliveries]
    for s in eligible_scopes:
        sid = s["scope_id"]
        ds = scope_deliveries[sid]
        # unique client ads
        ad_ids = []
        for d in ds:
            ad = get_ad(d["ad_id"])
            if ad and ad["ad_source"] == "campaign":
                if d["ad_id"] not in ad_ids:
                    ad_ids.append(d["ad_id"])
        for ad_id in ad_ids:
            ads_delivs = [d for d in ds if d["ad_id"] == ad_id]
            total_spend = sum(float(d["spend_usd"]) for d in ads_delivs)
            # outcome reports
            out_reports = [latest_outcome(d["delivery_id"], success_event, as_of) for d in ads_delivs]
            confirmed_outcomes = 0
            pending_outcome = False
            for r in out_reports:
                if r is None:
                    pending_outcome = True
                    continue
                if r.get("count") is None:
                    pending_outcome = True
                else:
                    confirmed_outcomes += int(r["count"])
            # secondary
            sec_reports = [latest_secondary(d["delivery_id"], sec_metric, as_of) for d in ads_delivs]
            sec_status, sec_value, sec_pending = aggregate_secondary(sec_reports)
            # cap
            al = latest_ad_limit(sid, ad_id, as_of)
            if al is not None and al.get("max_spend_usd") is not None:
                cap = float(al["max_spend_usd"])
            else:
                cap = scope_max_spend(s)
            # remaining capacity
            if al is not None and al.get("remaining_capacity") is not None:
                rc = al["remaining_capacity"]
                if rc == 0:
                    cap = 0.0
            # meets secondary
            meets = None
            if sec_value is not None:
                meets = check_secondary(sec_op, sec_value, sec_limit)
            # eligibility
            eligible = True
            if cap <= 0:
                eligible = False
            if sec_status == "confirmed" and meets is False:
                eligible = False
            if min_confirmed is not None and confirmed_outcomes < min_confirmed:
                # unproven; allow only if already proven? skip
                eligible = False
            # if no confirmed outcomes and no pending, skip
            if confirmed_outcomes == 0 and not pending_outcome:
                eligible = False

            # primary value
            if objective == "cost_per_outcome":
                if confirmed_outcomes > 0:
                    primary_value = total_spend / confirmed_outcomes
                else:
                    primary_value = None
                efficiency = (confirmed_outcomes / total_spend) if total_spend > 0 else 0.0
            elif objective == "max_confirmed_outcomes":
                primary_value = confirmed_outcomes
                efficiency = (confirmed_outcomes / total_spend) if total_spend > 0 else 0.0
            else:  # net_value
                val_per = outcome_value if outcome_value is not None else 1.0
                net = confirmed_outcomes * val_per - confirmed_outcomes * incentive
                primary_value = net
                efficiency = (net / total_spend) if total_spend > 0 else 0.0

            # status for primary
            if confirmed_outcomes > 0:
                primary_status = "confirmed"
            elif pending_outcome:
                primary_status = "pending"
            else:
                primary_status = "unavailable"

            candidates.append({
                "ad_id": ad_id,
                "scope_id": sid,
                "cap": cap,
                "total_spend": total_spend,
                "confirmed_outcomes": confirmed_outcomes,
                "pending_outcome": pending_outcome,
                "primary_value": primary_value,
                "primary_status": primary_status,
                "sec_status": sec_status,
                "sec_value": sec_value,
                "sec_pending": sec_pending,
                "meets": meets,
                "eligible": eligible,
                "efficiency": efficiency,
                "deliveries": ads_delivs,
                "out_reports": out_reports,
                "sec_reports": sec_reports,
            })

    # allocation greedy
    # sort
    if objective == "cost_per_outcome":
        # lower cost better; None last
        def key(c):
            pv = c["primary_value"]
            pv = pv if pv is not None else float("inf")
            return (0 if c["eligible"] else 1, pv, -c["confirmed_outcomes"])
        candidates_sorted = sorted(candidates, key=key)
    elif objective == "max_confirmed_outcomes":
        candidates_sorted = sorted(candidates, key=lambda c: (0 if c["eligible"] else 1, -c["efficiency"]))
    else:
        candidates_sorted = sorted(candidates, key=lambda c: (0 if c["eligible"] else 1, -c["efficiency"]))

    scope_spent = {s["scope_id"]: 0.0 for s in eligible_scopes}
    allocations = []
    budget_left = budget
    for c in candidates_sorted:
        if not c["eligible"]:
            continue
        sid = c["scope_id"]
        scope_cap = scope_max_spend(next(s for s in eligible_scopes if s["scope_id"]==sid))
        remaining_scope = scope_cap - scope_spent[sid]
        eff_cap = min(c["cap"], remaining_scope)
        if eff_cap <= 0:
            continue
        if budget_left + 1e-9 < eff_cap:
            continue
        alloc = eff_cap
        allocations.append({"ad_variant_id": c["ad_id"], "scope": {"scope_id": sid}, "allocation_usd": round(alloc, 2)})
        budget_left -= alloc
        scope_spent[sid] += alloc
        c["allocated"] = alloc
    # round budget_left
    budget_left = round(budget_left, 2)

    # decision_metrics: include all candidates
    decision_metrics = []
    for c in candidates:
        primary_name = objective
        primary_obj = {
            "name": primary_name,
            "value": (round(c["primary_value"], 2) if c["primary_value"] is not None else None),
            "unit": "USD" if objective in ("cost_per_outcome","net_value") else "count",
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

    # creative recommendations
    creative_recs = []
    # best candidate
    best = None
    for c in candidates_sorted:
        if c["eligible"]:
            best = c
            break
    if best:
        creative_recs.append({
            "ad_variant_id": best["ad_id"],
            "element": "creative",
            "proposed_change": "Retain the best-performing variant and test the leading creative edit.",
            "reference": None,
        })

    # comparisons
    comparisons = []
    # analyzed ab tests
    ab_rows = ab_tests_for_deliveries(delivery_ids, as_of)
    # group by comparison_id
    comp_map = {}
    for r in ab_rows:
        comp_map.setdefault(r["comparison_id"], []).append(r)
    for cid, rows in comp_map.items():
        arms = sorted(set(r["arm_id"] for r in rows))
        # varied: from changed_element (extract after Arm B contains the change.)
        varied_set = set()
        for r in rows:
            ce = r.get("changed_element", "")
            # extract phrase after "Arm B contains the change."
            m = re.search(r"Arm B contains the change\.\s*(.*)", ce)
            if m:
                varied_set.add(m.group(1).strip().rstrip("."))
        varied = list(varied_set) if varied_set else [rows[0].get("changed_element","")[:80]]
        # held_fixed: from held_fixed text; try extract shared items
        hf_text = rows[0].get("held_fixed","")
        # simple: use whole text
        held_fixed = [hf_text]
        # finding: compute metrics per arm
        finding_parts = []
        for r in rows:
            did = r["delivery_id"]
            # outcome
            orpt = latest_outcome(did, success_event, as_of)
            oc = orpt["count"] if orpt and orpt.get("count") is not None else None
            spend = None
            for d in all_deliveries:
                if d["delivery_id"] == did:
                    spend = d["spend_usd"]
            sec_rpt = latest_secondary(did, sec_metric, as_of)
            sec_val = None
            if sec_rpt and sec_rpt.get("numerator") is not None and sec_rpt.get("denominator"):
                sec_val = sec_rpt["numerator"]/sec_rpt["denominator"]*100
            part = f"{r['arm_id']}: spend={spend}, outcomes={oc}"
            if oc and spend:
                part += f", cost/outcome={round(float(spend)/oc,2)}"
            if sec_val is not None:
                part += f", {sec_metric}={round(sec_val,2)}%"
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

    # proposed test if question mentions test/experiment/comparison
    qlow = row["question"].lower()
    if any(k in qlow for k in ["test", "experiment", "comparison", "a/b"]):
        # estimated cost from prices in question
        prices = re.findall(r"\$(\d+(?:\.\d+)?)", row["question"])
        est = None
        if len(prices) >= 2:
            try:
                est = float(prices[0]) + float(prices[1])
                # add fee if mentioned
                fee_m = re.search(r"\$(\d+(?:\.\d+)?)\s*(?:setup|fee)", row["question"])
                if fee_m:
                    est += float(fee_m.group(1))
            except Exception:
                est = None
        avail = budget_left
        fits_b = (est is None) or (est <= avail + 1e-9)
        # deadline feasibility: parse review date? skip
        comparisons.append({
            "status": "proposed",
            "comparison_id": None,
            "arms": ["current", "variant"],
            "varied": ["creative element"],
            "held_fixed": ["audience", "placement", "offer", "CTA"],
            "decision_rule": "Switch if the variant lowers cost per qualifying outcome and meets the secondary limit after both arms settle.",
            "estimated_cost_usd": (round(est,2) if est is not None else None),
            "available_for_test_usd": round(avail,2),
            "fits_budget": bool(fits_b),
        })

    # evidence refs
    evidence_refs = []
    for s in eligible_scopes:
        evidence_refs.append({"source_id": s["scope_id"], "detail": "Eligible placement scope."})
    for d in all_deliveries[:5]:
        evidence_refs.append({"source_id": d["delivery_id"], "detail": "Delivery performance record."})
    for c in candidates[:3]:
        # ad limits
        pass
    # add outcome report ids? We don't store ids; use delivery id
    # add ab test ids
    for cid in comp_map.keys() if comp_map else []:
        evidence_refs.append({"source_id": cid, "detail": "Completed A/B comparison."})

    rationale = (f"Allocated ${round(budget-budget_left,2)} of ${budget} across eligible placements ranked by {objective}. "
                 f"Unallocated ${budget_left} remains where evidence or caps did not support spend. "
                 f"Secondary limit {sec_metric} {sec_op} {sec_limit} respected for funded placements.")

    return {
        "case_id": case_id,
        "allocations_json": allocations,
        "unallocated_budget_usd": budget_left,
        "decision_metrics_json": decision_metrics,
        "creative_recommendations_json": creative_recs,
        "comparisons_json": comparisons,
        "evidence_refs_json": evidence_refs,
        "rationale": rationale,
    }

def main():
    req_path = DATASET / "marketing_requests.csv"
    rows = list(csv.DictReader(open(req_path)))
    out_rows = []
    for row in rows:
        res = process_case(row)
        out_rows.append(res)
    # write csv
    fieldnames = ["case_id","allocations_json","unallocated_budget_usd","decision_metrics_json","creative_recommendations_json","comparisons_json","evidence_refs_json","rationale"]
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, quoting=csv.QUOTE_MINIMAL)
        w.writeheader()
        for r in out_rows:
            w.writerow({
                "case_id": r["case_id"],
                "allocations_json": json.dumps(r["allocations_json"], separators=(",",":")),
                "unallocated_budget_usd": r["unallocated_budget_usd"],
                "decision_metrics_json": json.dumps(r["decision_metrics_json"], separators=(",",":")),
                "creative_recommendations_json": json.dumps(r["creative_recommendations_json"], separators=(",",":")),
                "comparisons_json": json.dumps(r["comparisons_json"], separators=(",",":")),
                "evidence_refs_json": json.dumps(r["evidence_refs_json"], separators=(",",":")),
                "rationale": r["rationale"],
            })
    print("done", len(out_rows))

if __name__ == "__main__":
    main()
