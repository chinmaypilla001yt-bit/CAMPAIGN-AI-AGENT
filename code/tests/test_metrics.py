import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from core.metrics import check_secondary, aggregate_secondary, parse_min_confirmed, parse_booking_constraint

def test_check_secondary():
    assert check_secondary("<=", 4, 10) is True
    assert check_secondary("<=", 12, 10) is False

def test_aggregate_pending():
    reports = [{"numerator": None, "denominator": 10}, {"numerator": 2, "denominator": 5}]
    status, value, pending = aggregate_secondary(reports)
    assert pending is True
    assert status == "pending"

def test_parse_min_confirmed():
    assert parse_min_confirmed("need at least 5 confirmed outcomes") == 5
    assert parse_min_confirmed("no threshold") is None

def test_booking_constraint():
    c = parse_booking_constraint("book at most one complete block, do not partially fund")
    assert c["at_most_one_complete_block"] is True
    assert c["no_partial_booking"] is True
