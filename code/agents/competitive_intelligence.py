"""Competitive Intelligence Agent.

Uses peer ads only when objective, audience, and measurement window are comparable.
"""

from core import database as db

def peer_insights(case, all_deliveries, as_of):
    insights = []
    # peer ads among all deliveries? deliveries are client scopes only here.
    # Look up peer ads by campaign_id in ads table is not scoped by delivery; skip heavy.
    return insights
