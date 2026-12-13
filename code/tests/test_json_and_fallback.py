import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from gemini_client import client as gemini

def test_fallback_returns_fallback():
    obj, used = gemini.generate_json("hello", fallback={"x": 1})
    # without API key, used must be False and fallback returned
    assert used is False
    assert obj == {"x": 1}

def test_json_roundtrip():
    s = json.dumps([{"a": 1}], separators=(",", ":"))
    assert json.loads(s) == [{"a": 1}]
