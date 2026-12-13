import sys, os, csv
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from agents.campaign_intelligence import parse_constraints
from agents.performance_analytics import build_candidates

ROWS = {r["case_id"]: r for r in csv.DictReader(open("../dataset/marketing_requests.csv", encoding="utf-8"))}

def _cands(cid):
    r = ROWS[cid]
    ci = parse_constraints(r["question"], r["campaign_id"], r["as_of"])
    es, sd, ad, cands = build_candidates(r, ci, r["as_of"])
    return r, ci, cands

def test_booking_cases_single_allocation():
    for cid in ["case_54", "case_247", "case_307", "case_308"]:
        r, ci, cands = _cands(cid)
        booking = ci["booking_constraints"]
        assert booking.get("at_most_one_complete_block") is True
        # at most one eligible candidate should be funded by optimizer? check eligible count can be >1 but no partial
        # ensure no candidate with pending primary is eligible
        for c in cands:
            if c.get("primary_status") != "confirmed":
                assert c.get("eligible") is False

def test_pending_cases_not_funded():
    for cid in ["case_83", "case_232", "case_260", "case_406", "case_525"]:
        r, ci, cands = _cands(cid)
        for c in cands:
            if c.get("pending_outcome") and c.get("confirmed_outcomes", 0) == 0:
                assert c.get("eligible") is False, (cid, c["ad_id"])

def test_secondary_operator_ge():
    from core.metrics import check_secondary
    assert check_secondary(">=", 90, 88) is True
    assert check_secondary(">=", 80, 88) is False

def test_as_of_outcome_pending():
    # pending report has settles_on after as_of? ensure status pending
    from core import database as db
    r = ROWS["case_83"]
    scopes = [s for s in db.get_scopes("case_83") if s.get("eligible") == 1]
    ds = db.get_deliveries(scopes[0]["scope_id"])
    orpt = db.latest_outcome(ds[0]["delivery_id"], r["success_event"], r["as_of"])
    assert orpt is not None
    assert orpt.get("count") is None