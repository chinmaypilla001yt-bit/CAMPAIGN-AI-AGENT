"""Deterministic budget optimization. Never lets Gemini invent numbers."""

def allocate(candidates, budget, eligible_scopes, booking_constraints=None):
    booking_constraints = booking_constraints or {}
    at_most_one = booking_constraints.get("at_most_one_complete_block", False)
    no_partial = booking_constraints.get("no_partial_booking", False)

    # sort candidates
    # candidates: list of dicts with eligible, efficiency, cap, scope_id, ad_id
    elig = [c for c in candidates if c.get("eligible")]
    # default sort by efficiency desc, then cost asc
    if any(c.get("primary_value") is not None for c in elig):
        # cost_per_outcome objective: lower better
        pass

    # We sort by a provided rank key if present
    if elig and "rank_key" in elig[0]:
        elig_sorted = sorted(elig, key=lambda c: c["rank_key"])
    else:
        elig_sorted = sorted(elig, key=lambda c: (-c.get("efficiency", 0.0), c.get("primary_value") or 0))

    scope_cap = {s["scope_id"]: float(s.get("max_spend_usd") or 0) for s in eligible_scopes}
    scope_spent = {sid: 0.0 for sid in scope_cap}
    allocations = []
    budget_left = float(budget)
    funded_blocks = 0

    for c in elig_sorted:
        if at_most_one and funded_blocks >= 1:
            break
        sid = c["scope_id"]
        if sid not in scope_cap:
            continue
        remaining_scope = scope_cap[sid] - scope_spent[sid]
        eff_cap = min(c.get("cap", 0.0), remaining_scope)
        if eff_cap <= 0:
            continue
        # complete-block requirement: only fund if budget covers full cap
        if no_partial and budget_left + 1e-9 < eff_cap:
            continue
        if budget_left + 1e-9 < eff_cap:
            continue
        alloc = eff_cap
        allocations.append({
            "ad_variant_id": c["ad_id"],
            "scope": {"scope_id": sid},
            "allocation_usd": round(alloc, 2),
        })
        budget_left -= alloc
        scope_spent[sid] += alloc
        funded_blocks += 1
        c["allocated"] = alloc

    budget_left = round(budget_left, 2)
    return allocations, budget_left
