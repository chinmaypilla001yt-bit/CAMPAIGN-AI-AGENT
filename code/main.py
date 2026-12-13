import csv, json
from pathlib import Path
from orchestrator import process_case
from config import OUT_CSV, DATASET

def main():
    req_path = DATASET / "marketing_requests.csv"
    rows = list(csv.DictReader(open(req_path, encoding="utf-8")))
    out_rows = []
    for row in rows:
        res = process_case(row)
        out_rows.append(res)
    fieldnames = ["case_id","allocations_json","unallocated_budget_usd","decision_metrics_json","creative_recommendations_json","comparisons_json","evidence_refs_json","rationale"]
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, quoting=csv.QUOTE_MINIMAL, lineterminator="\n")
        w.writeheader()
        for r in out_rows:
            w.writerow({
                "case_id": r["case_id"],
                "allocations_json": json.dumps(r["allocations_json"], separators=(",",":")),
                "unallocated_budget_usd": r["unallocated_budget_usd"],
                "decision_metrics_json": json.dumps(r["decision_metrics_json"], separators=(",",":")),
                "creative_recommendations_json": json.dumps(r["creative_recommendations_json"], separators=(",",":")),
                "comparisons_json": json.dumps(r["comparisons_json"], separators=(",",":")),
                "evidence_refs_json": json.dumps(r["evidence_refs_json"], separators=(",",":")),
                "rationale": r["rationale"],
            })
    try:
        from gemini_client import tracker
        import json as _j
        print("TRACKER", _j.dumps(tracker.to_dict()))
        Path(__file__).resolve().parent.joinpath("traces", "usage_tracker.json").write_text(_j.dumps(tracker.to_dict(), indent=2), encoding="utf-8")
    except Exception as e:
        print("tracker save failed", e)
    print("done", len(out_rows))

if __name__ == "__main__":
    main()
