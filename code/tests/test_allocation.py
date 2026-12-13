import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from core.optimization import allocate

def test_at_most_one():
    cands = [
        {"ad_id": "a1", "scope_id": "s1", "eligible": True, "efficiency": 1.0, "cap": 100.0, "primary_value": 5.0},
        {"ad_id": "a2", "scope_id": "s2", "eligible": True, "efficiency": 0.9, "cap": 100.0, "primary_value": 6.0},
    ]
    scopes = [{"scope_id": "s1", "max_spend_usd": 100}, {"scope_id": "s2", "max_spend_usd": 100}]
    allocs, left = allocate(cands, 200, scopes, {"at_most_one_complete_block": True, "no_partial_booking": True})
    assert len(allocs) == 1

def test_no_overspend():
    cands = [{"ad_id": "a1", "scope_id": "s1", "eligible": True, "efficiency": 1.0, "cap": 150.0, "primary_value": 5.0}]
    scopes = [{"scope_id": "s1", "max_spend_usd": 100}]
    allocs, left = allocate(cands, 200, scopes, {})
    assert sum(a["allocation_usd"] for a in allocs) <= 200
    assert left >= 0
