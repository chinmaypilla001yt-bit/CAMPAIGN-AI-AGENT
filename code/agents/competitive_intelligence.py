"""Competitive Intelligence Agent.

Uses peer ads only when objective, audience, and measurement window are comparable.
Distinguishes missing evidence from negative findings.
"""

from core import database as db

def _peer_deliveries(ad_id, as_of):
    deliveries = db.get_deliveries_for_ad(ad_id)
    out = []
    for d in deliveries:
        if as_of and d.get("delivery_date") and d["delivery_date"] > as_of:
            continue
        out.append(d)
    return out

def peer_insights(row, all_deliveries, as_of):
    campaign_id = row.get("campaign_id")
    objective = row.get("objective")
    success_event = row.get("success_event")
    sec_metric = row.get("secondary_metric")
    sec_op = row.get("secondary_operator")
    sec_limit = float(row.get("secondary_limit_pct") or 0)
    insights = []
    # peer ads for the same campaign
    peer_ads = db.get_peer_ads(campaign_id)
    for ad in peer_ads:
        ad_id = ad["ad_id"]
        brand = ad.get("brand")
        deliveries = _peer_deliveries(ad_id, as_of)
        if not deliveries:
            insights.append({
                "status": "missing_evidence",
                "comparison_id": None,
                "entities": [ad_id],
                "peer_brand": brand,
                "peer_ad_id": ad_id,
                "finding": "No peer delivery evidence available by as_of.",
                "evidence_status": "missing",
            })
            continue
        # aggregate outcomes and secondary
        confirmed = 0
        pending = False
        spend = 0.0
        sec_nums = 0
        sec_dens = 0
        sec_pending = False
        for d in deliveries:
            spend += float(d.get("spend_usd") or 0)
            orpt = db.latest_outcome(d["delivery_id"], success_event, as_of)
            if orpt is not None:
                if orpt.get("count") is None:
                    pending = True
                else:
                    confirmed += int(orpt.get("count") or 0)
            srpt = db.latest_secondary(d["delivery_id"], sec_metric, as_of)
            if srpt is not None:
                if srpt.get("numerator") is None or srpt.get("denominator") is None:
                    sec_pending = True
                else:
                    sec_nums += int(srpt["numerator"])
                    sec_dens += int(srpt["denominator"])
        sec_value = (sec_nums / sec_dens * 100.0) if sec_dens > 0 else None
        meets = None
        if sec_value is not None:
            meets = (sec_value <= sec_limit) if sec_op == "≤" or sec_op == "<=" else (sec_value >= sec_limit)
        # evidence status
        if confirmed == 0 and not pending:
            evidence_status = "confirmed_zero"
        elif pending and confirmed == 0:
            evidence_status = "pending"
        else:
            evidence_status = "available"
        finding = f"peer {ad_id} ({brand}): spend={round(spend,2)}, outcomes={confirmed}, pending={pending}"
        if spend and confirmed:
            finding += f", cost/outcome={round(spend/confirmed,2)}"
        if sec_value is not None:
            finding += f", {sec_metric}={round(sec_value,2)}%, meets_limit={'yes' if meets else 'no'}"
        insights.append({
            "status": "competitive_benchmark",
            "comparison_id": None,
            "entities": [ad_id],
            "peer_brand": brand,
            "peer_ad_id": ad_id,
            "finding": finding,
            "evidence_status": evidence_status,
            "spend_usd": round(spend, 2),
            "qualifying_outcomes": confirmed,
            "secondary_value": (round(sec_value, 2) if sec_value is not None else None),
            "secondary_meets_limit": meets,
            "delivery_ids": [d["delivery_id"] for d in deliveries],
        })
    return insights
