"""Database access helpers for CampaignIQ."""

import sqlite3
from pathlib import Path
from config import DATASET


def db_path(name):
    return str(DATASET / name)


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

def get_peer_ads(campaign_id):
    return q("ads.sqlite", "SELECT * FROM ads WHERE campaign_id=? AND ad_source='peer'", (campaign_id,))

def get_deliveries_for_ad(ad_id):
    return q("delivery_report.sqlite", "SELECT * FROM delivery_report WHERE ad_id=?", (ad_id,))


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


def video_segments_for_delivery(delivery_id, as_of):
    return q("video_segment_metrics.sqlite",
        "SELECT * FROM video_segment_metrics WHERE delivery_id=? AND reported_on<=? ORDER BY segment_start_ms",
        (delivery_id, as_of))
