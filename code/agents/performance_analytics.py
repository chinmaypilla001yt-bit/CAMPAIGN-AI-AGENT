"""Performance Analytics Agent.

Retrieves delivery/outcome/secondary/ad-limit data and computes candidate metrics.
All arithmetic in Python/SQL.
"""

from core import database as db
from core.metrics import (
    scope_max_spend, check_secondary, aggregate_secondary, status_for_outcome,
    evidence_state_for_outcome, contribution_value,
)

def gather(row, as_of):
    case_id = row["case_id"]
    scopes = db.get_scopes(case_id)
    eligible_scopes = [s for s in scopes if s.get("eligible") == 1]
    scope_deliveries = {}
    all_deliveries = []
    for s in eligible_scopes:
        ds = db.get_deliveries(s["scope_id"])
        # as_of filtering on delivery_date? delivery_report has no reported_on; keep all deliveries (they are historical facts)
        scope_deliveries[s["scope_id"]] = ds
        all_deliveries.extend(ds)
    return eligible_scopes, scope_deliveries, all_deliveries


def build_candidates(row, ci, as_of):
    case_id = row["case_id"]
    campaign_id = row["campaign_id"]
    budget = float(row["budget_usd"])
    objective = row["objective"]
    success_event = row["success_event"]
    outcome_value = float(row["outcome_value_usd"]) if row["outcome_value_usd"] else None
    incentive = float(row["incentive_cost_usd"]) if row["incentive_cost_usd"] else 0.0
    sec_metric = row["secondary_metric"]
    sec_op = row["secondary_operator"]
    sec_limit = float(row["secondary_limit_pct"])
    min_confirmed = ci.get("min_confirmed_outcomes")
    booking = ci.get("booking_constraints", {})

    eligible_scopes, scope_deliveries, all_deliveries = gather(row, as_of)

    candidates = []
    delivery_ids = [d["delivery_id"] for d in all_deliveries]
    for s in eligible_scopes:
        sid = s["scope_id"]
        ds = scope_deliveries[sid]
        ad_ids = []
        for d in ds:
            ad = db.get_ad(d["ad_id"])
            if ad and ad.get("ad_source") == "campaign":
                if d["ad_id"] not in ad_ids:
                    ad_ids.append(d["ad_id"])
        for ad_id in ad_ids:
            ads_delivs = [d for d in ds if d["ad_id"] == ad_id]
            total_spend = sum(float(d["spend_usd"]) for d in ads_delivs)
            out_reports = [db.latest_outcome(d["delivery_id"], success_event, as_of) for d in ads_delivs]
            confirmed_outcomes = 0
            pending_outcome = False
            for r in out_reports:
                st = status_for_outcome(r)
                if st == "pending":
                    pending_outcome = True
                elif st == "confirmed":
                    confirmed_outcomes += int(r["count"])
                # unavailable contributes nothing
            sec_reports = [db.latest_secondary(d["delivery_id"], sec_metric, as_of) for d in ads_delivs]
            sec_status, sec_value, sec_pending = aggregate_secondary(sec_reports)
            al = db.latest_ad_limit(sid, ad_id, as_of)
            if al is not None and al.get("max_spend_usd") is not None:
                cap = float(al["max_spend_usd"])
            else:
                cap = scope_max_spend(s)
            if al is not None and al.get("remaining_capacity") is not None:
                rc = al["remaining_capacity"]
                if rc == 0:
                    cap = 0.0
            meets = None
            if sec_value is not None:
                meets = check_secondary(sec_op, sec_value, sec_limit)
            eligible = True
            if cap <= 0:
                eligible = False
            if sec_status == "confirmed" and meets is False:
                eligible = False
            if min_confirmed is not None and confirmed_outcomes < min_confirmed:
                eligible = False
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
                # signed contribution per qualifying unit may be in question; use outcome_value if provided else 1
                val_per = outcome_value if outcome_value is not None else 1.0
                # net contribution: outcomes * val_per - incentives - media cost
                net = contribution_value(confirmed_outcomes, val_per, incentive, total_spend)
                primary_value = net
                efficiency = (net / total_spend) if total_spend > 0 else 0.0

            if confirmed_outcomes > 0:
                primary_status = "confirmed"
            elif pending_outcome:
                primary_status = "pending"
            else:
                primary_status = "unavailable"

            # evidence state for primary
            primary_evidence_state = "confirmed_positive" if confirmed_outcomes > 0 else ("pending" if pending_outcome else "unavailable")
            if confirmed_outcomes == 0 and not pending_outcome:
                primary_evidence_state = "confirmed_zero" if any(r is not None and r.get("count") == 0 for r in out_reports) else "unavailable"

            candidates.append({
                "ad_id": ad_id,
                "scope_id": sid,
                "cap": cap,
                "total_spend": total_spend,
                "confirmed_outcomes": confirmed_outcomes,
                "pending_outcome": pending_outcome,
                "primary_value": primary_value,
                "primary_status": primary_status,
                "primary_evidence_state": primary_evidence_state,
                "sec_status": sec_status,
                "sec_value": sec_value,
                "sec_pending": sec_pending,
                "meets": meets,
                "eligible": eligible,
                "efficiency": efficiency,
                "deliveries": ads_delivs,
                "out_reports": out_reports,
                "sec_reports": sec_reports,
                "ad": db.get_ad(ad_id),
                "booking_constraints": booking,
            })

    # rank keys
    if objective == "cost_per_outcome":
        def rk(c):
            pv = c["primary_value"] if c["primary_value"] is not None else float("inf")
            return (0 if c["eligible"] else 1, pv, -c["confirmed_outcomes"])
    else:
        def rk(c):
            return (0 if c["eligible"] else 1, -c["efficiency"])
    for c in candidates:
        c["rank_key"] = rk(c)

    return eligible_scopes, scope_deliveries, all_deliveries, candidates
