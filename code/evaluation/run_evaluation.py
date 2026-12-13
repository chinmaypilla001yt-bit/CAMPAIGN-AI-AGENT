import csv, json, os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agents.evaluator import evaluate
from config import DATASET

def main():
    root = Path(__file__).resolve().parent.parent.parent
    out_csv = root / "output.csv"
    req_path = DATASET / "marketing_requests.csv"
    rows = list(csv.DictReader(open(req_path, encoding="utf-8")))
    req_map = {r["case_id"]: r for r in rows}
    out_rows = list(csv.DictReader(open(out_csv, encoding="utf-8")))

    # coverage checks
    out_ids = [r["case_id"] for r in out_rows]
    req_ids = [r["case_id"] for r in rows]
    missing = set(req_ids) - set(out_ids)
    dup = [x for x in set(out_ids) if out_ids.count(x) > 1]
    if missing:
        print("MISSING", len(missing), list(sorted(missing))[:10])
    if dup:
        print("DUP", dup)

    results = []
    for orow in out_rows:
        cid = orow["case_id"]
        row = req_map[cid]
        as_of = row["as_of"]
        res = evaluate(row, orow, as_of)
        results.append(res)

    eval_path = Path(__file__).resolve().parent / "evaluation.md"
    lines = ["# Independent Evaluation Report", "", f"Cases evaluated: {len(results)}", ""]
    from collections import Counter
    c = Counter(r["verdict"] for r in results)
    lines.append(f"Verdicts: {dict(c)}")
    lines.append(f"Coverage: scored={len(req_ids)}, output={len(out_ids)}, missing={len(missing)}, duplicates={len(dup)}")
    lines.append("")
    for r in results:
        lines.append(f"## {r['case_id']}")
        lines.append(f"- Overall: {r['verdict']}")
        lines.append(f"- Checks: {', '.join(r.get('checks', []))}")
        if r.get("warnings"):
            for w in r["warnings"]:
                lines.append(f"  - Warning: {w}")
        if r.get("reasons"):
            for reason in r["reasons"]:
                lines.append(f"  - Failure: {reason}")
        else:
            lines.append("  - No failures.")
        if r.get("evidence"):
            lines.append(f"  - Evidence: {', '.join(r['evidence'][:10])}")
        lines.append("")
    eval_path.write_text("\n".join(lines), encoding="utf-8")
    print("eval done", len(results), dict(c), "missing", len(missing), "dup", len(dup))

if __name__ == "__main__":
    main()
