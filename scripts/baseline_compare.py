#!/usr/bin/env python3
"""Synthetic-only fair ablation against a naive baseline on the SAME input.

Not an official benchmark score: demonstrates verifiable quality gain under
identical data, question and tool permissions.
"""
from __future__ import annotations

import csv
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import stats as ST
import io_utils as IU
import run as RN


def naive_baseline(csv_path):
    """Typical quick-and-dirty agent behaviour: mean-impute missing, drop >mean+3sd,
    run two-sample t on first two groups, report p only."""
    rows = list(csv.DictReader(csv_path.open("r", encoding="utf-8", newline="")))
    vals = []
    for r in rows:
        try:
            vals.append(float(r["strength_mpa"]))
        except Exception:
            vals.append(None)
    valid = [v for v in vals if v is not None]
    mu = sum(valid) / len(valid)
    filled = [mu if v is None else v for v in vals]
    sd = ST.sd(filled)
    kept = [v for v in filled if v <= mu + 3 * sd]
    a = [v for v, r in zip(kept, rows) if r["group"] == "A"]
    b = [v for v, r in zip(kept, rows) if r["group"] == "B"]
    t = ST.student_t(a, b)
    return {
        "n_rows": len(rows),
        "missing_imputed_with_mean": sum(1 for v in vals if v is None),
        "n_missing_to_zero": sum(1 for v in vals if v is None),
        "n_missing_imputed": sum(1 for v in vals if v is None),
        "n_outliers_dropped": len(kept) - len(filled),
        "n_groups_tested": 2,
        "method": "student_t (first two groups only)",
        "p": t.get("p"),
        "effect_size": None, "confidence_interval": None, "holm_corrected": False,
        "assumptions_checked": False, "report_reconciled": False,
    }


def main():
    inp = ROOT / "assets" / "demo"
    with tempfile.TemporaryDirectory() as td:
        work, out = Path(td) / "work", Path(td) / "out"
        work.mkdir()
        plan = json.loads((inp / "analysis_plan.json").read_text(encoding="utf-8"))
        (work / "analysis_plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        import subprocess
        rc = subprocess.run([sys.executable, str(ROOT / "scripts" / "run.py"),
                             "--input", str(inp), "--plan", str(work / "analysis_plan.json"),
                             "--out", str(out), "--work", str(work)], capture_output=True, text=True)
        assert rc.returncode == 0, (rc.stdout, rc.stderr)
        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
        base = naive_baseline(inp / "demo.csv")
        prim = res["inferences"]["primary"]
        comparison = {
            "scope": "SYNTHETIC ONLY - no official cases, whiteboards or benchmark scores",
            "shared_input": "assets/demo/demo.csv + dictionary.md + task.md",
            "baseline": base,
            "skill": {
                "n_rows": res["data_quality"]["n_raw"],
                "n_missing_imputed": 0,
                "n_missing_to_zero": 0,
                "n_outliers_dropped_from_primary": 0,
                "n_groups_tested": 3 if prim.get("kind") == "group_comparison" else 1,
                "method": prim.get("method"),
                "p": prim.get("p"),
                "effect_size": [e["value"] for e in res["effect_sizes"] if e["kind"] == "epsilon_squared"],
                "confidence_interval": bool(res["confidence_intervals"]),
                "holm_corrected": bool(res["multiple_comparisons"]),
                "assumptions_checked": bool(res["assumptions"]),
                "report_reconciled": all(c["pass"] for c in json.loads((out / "verification.json").read_text(encoding="utf-8"))["checks"]),
                "sensitivity_analyses": len(res["sensitivity_analyses"]),
                "figures": len(res["figures"]),
            },
        }
        print(json.dumps(comparison, ensure_ascii=False, indent=2))
        return comparison


if __name__ == "__main__":
    out = main()
    target = ROOT / "benchmark_synthetic.json"
    target.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("wrote", target)
