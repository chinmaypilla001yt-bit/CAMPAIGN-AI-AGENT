"""Budget Optimization Agent.

Deterministic allocation. Never lets Gemini invent numbers.
"""

from core.optimization import allocate

def optimize(candidates, budget, eligible_scopes, booking_constraints):
    return allocate(candidates, budget, eligible_scopes, booking_constraints)
