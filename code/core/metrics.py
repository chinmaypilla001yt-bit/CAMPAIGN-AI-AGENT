"""Metric calculations and financial formulas. All arithmetic is deterministic."""

import re

def scope_max_spend(scope):
    v = scope.get("max_spend_usd")
    return float(v) if v is not None else 0.0

def check_secondary(op, value, limit):
    if value is None:
        return None
    if op == "<=":
        return bool(value <= limit)
    if op == ">=":
        return bool(value >= limit)
    return None

def aggregate_secondary(reports):
    nums = 0
    dens = 0
    pending = False
    confirmed = True
    for r in reports:
        if r is None:
            confirmed = False
            continue
        if r.get("numerator") is None or r.get("denominator") is None:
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
        # pending: settles_on may be set
        return "pending"
    return "confirmed"

def evidence_state_for_outcome(report, as_of):
    """Return one of confirmed_positive, confirmed_zero, pending, unavailable, insufficient_sample, stale."""
    if report is None:
        return "unavailable"
    if report.get("count") is None:
        if report.get("settles_on"):
            return "pending"
        return "unavailable"
    if int(report["count"]) > 0:
        return "confirmed_positive"
    # count == 0
    if report.get("settles_on"):
        # settled zero only if settles_on <= as_of? report reported_on<=as_of already
        return "confirmed_zero"
    return "confirmed_zero"

def projected_outcomes(spend, unit_price):
    if unit_price is None or unit_price <= 0:
        return None
    return int(spend // unit_price)

def contribution_value(confirmed_outcomes, outcome_value, incentive_cost, media_spend, extra_costs=0.0):
    val_per = outcome_value if outcome_value is not None else 0.0
    return confirmed_outcomes * val_per - confirmed_outcomes * (incentive_cost or 0.0) - (media_spend or 0.0) - (extra_costs or 0.0)

def parse_min_confirmed(question):
    m = re.search(r"at least (\d+) confirmed outcomes", question or "")
    return int(m.group(1)) if m else None

def parse_booking_constraint(question):
    """Return dict of booking constraints parsed from natural language."""
    q = (question or "").lower()
    c = {
        "at_most_one_complete_block": False,
        "no_partial_booking": False,
        "fund_only_one_market": False,
        "complete_block_only": False,
    }
    if "at most one" in q:
        c["at_most_one_complete_block"] = True
    if "do not partially" in q or "no partial" in q or "complete block" in q or "full-budget" in q or "full block" in q or "indivisible" in q:
        c["no_partial_booking"] = True
    if "fund only one market" in q or "one market" in q:
        c["fund_only_one_market"] = True
    if "complete booking" in q or "complete block" in q:
        c["complete_block_only"] = True
    return c
