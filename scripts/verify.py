#!/usr/bin/env python3
"""Independent verification: recompute from actual outputs without importing analyze.py."""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import io_utils as IU
import stats as ST


def close(a, b, tol=1e-5):
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) <= tol * max(1.0, abs(float(a)), abs(float(b)))
    return a == b


def read_csv(path):
    with Path(path).open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def run(output_dir, input_dir, plan_path):
    out = Path(output_dir)
    res = json.loads((out / "result.json").read_text(encoding="utf-8"))
    plan = json.loads(Path(plan_path).read_text(encoding="utf-8-sig"))
    resolved = out / "analysis_plan_resolved.json"
    if resolved.is_file():
        rplan = json.loads(resolved.read_text(encoding="utf-8"))
        plan["primary"], plan["secondary"] = rplan.get("primary"), rplan.get("secondary")
    case = IU.load_case(input_dir)
    checks = []

    def add(name, ok, detail=""):
        checks.append({"check": name, "pass": bool(ok), "detail": detail})

    cid = IU.case_id_of(case) or plan.get("case_id", "")
    add("case_id_matches", res.get("case_id") == cid, "result=%r expected=%r" % (res.get("case_id"), cid))

    contract = IU.find_case_contract(case)
    fields = IU.contract_fields(contract)
    missing = [f for f in fields if res.get(f) is None]
    add("output_contract_covered", not missing, "missing=" + repr(missing))

    source = plan.get("source") or {}
    try:
        _, raw_records, _ = IU.load_table(source, input_dir)
    except Exception as e:
        raw_records = None
        add("source_readable", False, str(e))
    if raw_records is not None:
        add("source_readable", True, "n=%d" % len(raw_records))
        snap = read_csv(out / "raw_snapshot.csv")
        add("raw_snapshot_rows_match", len(snap) == len(raw_records), "snapshot=%d source=%d" % (len(snap), len(raw_records)))
        cleaned = read_csv(out / "cleaned_data.csv")
        dq = res.get("data_quality") or {}
        add("cleaned_rows_match", len(cleaned) == dq.get("n_active"), "cleaned=%d declared=%d" % (len(cleaned), dq.get("n_active")))
        # no missing -> 0 conversion: compare declared missing cells to empty cleaned cells
        missing_codes = {str(x).strip().upper() for x in (set(IU.POLICY["missing_tokens"]) |
                         {str(x) for x in (plan.get("cleaning", {}).get("missing_codes") or [])})}
        numeric_cols = [h for h, v in (plan.get("variables") or {}).items() if v.get("type") == "numeric"]
        by_src = {int(r["source_row_id"]): r for r in cleaned if r.get("source_row_id", "").isdigit()}
        bad_zero = 0
        for idx, row in enumerate(raw_records, 1):
            c_row = by_src.get(idx)
            if c_row is None:
                continue
            for col in numeric_cols:
                if str(row.get(col, "")).strip().upper() in missing_codes and c_row.get(col) == "0":
                    bad_zero += 1
        add("no_missing_as_zero", bad_zero == 0, "conversions=%d" % bad_zero)

        # recompute descriptives from cleaned_data
        desc = (res.get("descriptive_statistics") or {}).get("numeric") or {}
        desc_bad = []
        for col, d in desc.items():
            if col not in (cleaned[0] if cleaned else {}):
                continue
            vals = [float(r[col]) for r in cleaned if r.get(col) not in (None, "") and IU.parse_numeric(r[col])[1] == "ok"]
            rec = ST.describe(vals)
            for key in ("n", "mean", "sd", "median", "q1", "q3", "ci95_lo", "ci95_hi"):
                if not close(d.get(key), rec.get(key), 1e-4):
                    desc_bad.append((col, key, d.get(key), rec.get(key)))
        add("descriptives_recomputed", not desc_bad, "mismatches=" + repr(desc_bad[:6]))

        # recompute primary/secondary hypothesis tests independently
        inferences = res.get("inferences") or {}
        test_bad = []
        for spec in [plan.get("primary")] + list(plan.get("secondary") or []):
            if not spec:
                continue
            aid = spec.get("id", "primary")
            e = inferences.get(aid) or {}
            kind = spec.get("kind")
            if kind == "group_comparison" and e.get("status") == "ok":
                gcol, ocol = spec["group"], spec["outcome"]
                groups = {}
                for r in cleaned:
                    if r.get(gcol) is not None and r.get(ocol):
                        f, st = IU.parse_numeric(r[ocol])
                        if st == "ok":
                            groups.setdefault(str(r[gcol]), []).append(f)
                gkeys = sorted(groups)
                method = e.get("method")
                if method in ("student_t", "welch_t"):
                    rec = ST.student_t(groups[gkeys[0]], groups[gkeys[1]]) if method == "student_t" else ST.welch_t(groups[gkeys[0]], groups[gkeys[1]])
                elif method == "mann_whitney":
                    rec = ST.mann_whitney(groups[gkeys[0]], groups[gkeys[1]])
                elif method == "anova":
                    rec = ST.one_way_anova([groups[k] for k in gkeys])
                elif method == "welch_anova":
                    rec = ST.welch_anova([groups[k] for k in gkeys])
                elif method == "kruskal":
                    rec = ST.kruskal_wallis([groups[k] for k in gkeys])
                else:
                    rec = None
                if rec is not None:
                    if not close(e.get("statistic"), rec.get("statistic"), 1e-4) or not close(e.get("p"), rec.get("p"), 1e-3):
                        test_bad.append((aid, method, e.get("statistic"), rec.get("statistic"), e.get("p"), rec.get("p")))
            elif kind == "correlation" and e.get("status") == "ok":
                xcol, ycol = spec["x"], spec["y"]
                pairs = [(IU.parse_numeric(r[xcol])[0], IU.parse_numeric(r[ycol])[0]) for r in cleaned]
                pairs = [(a, b) for a, b in pairs if a is not None and b is not None]
                rec = ST.pearson([a for a, _ in pairs], [b for _, b in pairs]) if e.get("method") == "pearson" else \
                      ST.spearman([a for a, _ in pairs], [b for _, b in pairs])
                if not close(e.get("statistic"), rec.get("statistic"), 1e-4) or not close(e.get("p"), rec.get("p"), 1e-3):
                    test_bad.append((aid, e.get("method"), e.get("statistic"), rec.get("statistic"), e.get("p"), rec.get("p")))
        add("primary_inferences_recomputed", not test_bad, "mismatches=" + repr(test_bad[:6]))

    # Holm recheck
    holm_bad = []
    for fam, obj in (res.get("multiple_comparisons") or {}).items():
        ps = [x.get("p") for x in obj.get("items", [])]
        rec = ST.holm(ps)
        for it, r in zip(obj.get("items", []), rec):
            if not close(it.get("p_holm"), r, 1e-5):
                holm_bad.append((fam, it.get("id"), it.get("p_holm"), r))
    add("holm_recomputed", not holm_bad, "mismatches=" + repr(holm_bad[:4]))

    # report reconciliation
    rep = (out / "report.md").read_text(encoding="utf-8") if (out / "report.md").is_file() else ""
    m = re.search(r"<<<REPORT_METRICS_JSON>>>\s*(\{.*?\})\s*<<<END_REPORT_METRICS_JSON>>>", rep, re.S)
    if not m:
        add("report_metrics_reconciled", False, "metrics block missing")
    else:
        try:
            rep_m = json.loads(m.group(1))
            checks_expected = {
                "case_id": res.get("case_id"), "status": res.get("status"),
                "n_raw": (res.get("data_quality") or {}).get("n_raw"),
                "n_active": (res.get("data_quality") or {}).get("n_active"),
                "hypothesis_tests": [{"analysis_id": t.get("analysis_id"), "method": t.get("method"),
                                      "statistic": t.get("statistic"), "df": t.get("df"), "p": t.get("p")}
                                     for t in res.get("hypothesis_tests", [])],
                "effect_sizes": [{"analysis_id": e.get("analysis_id"), "kind": e.get("kind"), "value": e.get("value")}
                                 for e in res.get("effect_sizes", [])],
            }
            bad = [k for k, v in checks_expected.items() if rep_m.get(k) != v]
            add("report_metrics_reconciled", not bad, "mismatched=" + repr(bad))
        except Exception as e:
            add("report_metrics_reconciled", False, str(e))

    # figures exist and SVG data hashes present
    figs = res.get("figures") or []
    fig_bad = [f["path"] for f in figs if not (out / f["path"]).is_file()]
    add("figures_present", not fig_bad, "missing=" + repr(fig_bad))
    svg_with_hash = sum(1 for f in figs if f.get("kind") != "contact_sheet_png" and f.get("data_sha256"))
    add("figures_data_bound", svg_with_hash >= max(0, len(figs) - 1), "bound=%d total=%d" % (svg_with_hash, len(figs)))

    # reproduction artifacts
    add("reproducibility_artifacts", all((out / f).is_file() for f in ("run.json", "reproduce.py", "manifest.json", "cleaning_ledger.json", "change_log.jsonl")), "")

    # status consistency
    unresolved = res.get("unresolved_contract_fields") or []
    st_ok = (not unresolved) or res.get("status") == "partial"
    add("status_consistent", st_ok, "unresolved=%r status=%r" % (unresolved, res.get("status")))

    ver = {"pass": all(c["pass"] for c in checks), "checks": checks,
           "failed": [c["check"] for c in checks if not c["pass"]]}
    (out / "verification.json").write_text(json.dumps(ver, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"pass": ver["pass"], "checks": len(checks), "failed": ver["failed"]}, ensure_ascii=False))
    return 0 if ver["pass"] else 2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", required=True)
    ap.add_argument("--input", required=True)
    ap.add_argument("--plan", required=True)
    a = ap.parse_args()
    return run(a.output, a.input, a.plan)


if __name__ == "__main__":
    raise SystemExit(main())
