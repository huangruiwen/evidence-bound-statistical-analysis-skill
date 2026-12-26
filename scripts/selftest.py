#!/usr/bin/env python3
"""Synthetic end-to-end and negative self-tests (no official cases or scores)."""
from __future__ import annotations

import csv
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import stats as ST
import io_utils as IU
import run as RN


def run_cmd(script, *args):
    return subprocess.run([sys.executable, str(ROOT / "scripts" / script)] + list(args),
                          capture_output=True, text=True)


def test_demo():
    with tempfile.TemporaryDirectory() as td:
        inp = ROOT / "assets" / "demo"
        work, out = Path(td) / "work", Path(td) / "out"
        r = run_cmd("inspect_case.py", "--input", str(inp), "--task", str(inp / "task.md"), "--out", str(work))
        assert r.returncode == 0, r.stderr
        plan = json.loads((inp / "analysis_plan.json").read_text(encoding="utf-8"))
        (work / "analysis_plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        rc = RN.main if False else None
        p = run_cmd("run.py", "--input", str(inp), "--plan", str(work / "analysis_plan.json"),
                    "--out", str(out), "--work", str(work))
        assert p.returncode == 0, (p.stdout, p.stderr)
        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
        assert res["case_id"] == "synthetic-demo-001"
        assert res["contract_complete"] and not res["unresolved_contract_fields"]
        assert res["data_quality"]["n_exact_duplicate_rows"] == 1
        assert res["data_quality"]["n_missing_or_invalid_by_column"]["strength_mpa"] == 2
        assert res["inferences"]["primary"]["method"] == "kruskal"
        assert len(res["inferences"]["primary"]["posthoc"]) == 3
        assert all(x["p_holm"] is not None for x in res["inferences"]["primary"]["posthoc"])
        assert (out / "figures" / "contact_sheet.png").is_file()
        assert len(res["sensitivity_analyses"]) >= 1
        print("PASS test_demo")


def test_known_numeric_reference():
    x = [10.0, 12.0, 11.0, 13.0, 14.0, 12.5]
    y = [20.0, 21.0, 19.5, 22.0, 20.5, 21.5, 20.0]
    w = ST.welch_t(x, y)
    s = ST.student_t(x, y)
    assert w["method"] == "welch_t" and w["df"] > 0 and 0 < w["p"] < 0.01
    assert s["method"] == "student_t" and abs(s["df"] - (len(x) + len(y) - 2)) < 1e-9
    assert w["mean_diff"] < 0
    assert ST.holm([0.01, 0.02, 0.04, 0.5]) == [0.04, 0.06, 0.08, 0.5]
    assert ST.bh([0.01, 0.02, 0.04, 0.5]) == [0.04, 0.04, 0.05333333333333334, 0.5]
    # chi-square 2x2 with Yates and Fisher fallback
    tab = [[12, 5], [3, 14]]
    c = ST.contingency(tab)
    assert c["method"] in ("chi2_yates", "fisher_exact") and c["p"] < 0.02
    assert 0 < c["cramers_v"] < 1
    print("PASS test_known_numeric_reference")


def test_sqlite_text_storage_and_welch():
    with tempfile.TemporaryDirectory() as td:
        inp = Path(td) / "in"; inp.mkdir()
        db = inp / "study.db"
        con = sqlite3.connect(str(db))
        con.execute("CREATE TABLE measurements (sid TEXT, grp TEXT, val TEXT)")
        for i, v in enumerate([1.1, 1.4, 1.2, 1.3, 1.5, 1.6] + [3.1, 3.4, 3.0, 3.2, 3.3, 3.5, 3.6]):
            con.execute("INSERT INTO measurements VALUES (?,?,?)", ("S%d" % i, "A" if i < 6 else "B", str(v)))
        con.commit(); con.close()
        case = {"case_id": "synthetic-sqlite-001", "output_contract": {"sql_queries": "array", "analysis_results": "object"}}
        (inp / "case.json").write_text(json.dumps(case), encoding="utf-8")
        (inp / "task.md").write_text("SQLite data, compare A vs B val.", encoding="utf-8")
        plan = {"schema_version": "evidence-bound-stat/1", "case_id": "synthetic-sqlite-001",
                "question": "A vs B", "source": {"type": "sqlite", "path": "study.db", "table": "measurements"},
                "variables": {"sid": {"type": "id"}, "grp": {"type": "categorical", "levels": ["A", "B"]},
                              "val": {"type": "numeric", "unit": "mg/L"}},
                "primary": {"id": "primary", "kind": "group_comparison", "outcome": "val", "group": "grp"},
                "secondary": [], "cleaning": {"missing_codes": [], "duplicates": "flag"},
                "options": {"alpha": 0.05, "confidence_level": 0.95, "bootstrap": {"enabled": True, "n_resamples": 99, "seed": 42}}}
        (inp / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
        p = run_cmd("run.py", "--input", str(inp), "--plan", str(inp / "plan.json"),
                    "--out", str(Path(td) / "out"), "--work", str(Path(td) / "work"))
        assert p.returncode == 0, (p.stdout, p.stderr)
        res = json.loads((Path(td) / "out" / "result.json").read_text(encoding="utf-8"))
        sc = res["data_quality"]["sqlite_storage_classes"]
        assert sc["val"]["text"] == 13, sc
        assert res["inferences"]["primary"]["method"] in ("student_t", "welch_t")
        assert res["inferences"]["primary"]["mean_diff"] < 0
        assert res["sql_queries"] and res["contract_complete"]
        print("PASS test_sqlite_text_storage_and_welch")


def test_three_groups_rejects_two_sample_t():
    with tempfile.TemporaryDirectory() as td:
        inp = Path(td) / "in"; inp.mkdir()
        with (inp / "d.csv").open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f); w.writerow(["g", "v"])
            for g, base in (("A", 1), ("B", 2), ("C", 3)):
                for i in range(5):
                    w.writerow([g, base + i * 0.1])
        (inp / "case.json").write_text(json.dumps({"case_id": "synthetic-neg-001"}), encoding="utf-8")
        plan = {"schema_version": "evidence-bound-stat/1", "case_id": "synthetic-neg-001", "question": "neg",
                "source": {"type": "file", "path": "d.csv"},
                "variables": {"g": {"type": "categorical", "levels": ["A", "B", "C"]}, "v": {"type": "numeric"}},
                "primary": {"id": "primary", "kind": "group_comparison", "outcome": "v", "group": "g", "method": "student_t"},
                "secondary": [], "cleaning": {}, "options": {"bootstrap": {"enabled": False}}}
        (inp / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
        p = run_cmd("analyze.py", "--input", str(inp), "--plan", str(inp / "plan.json"),
                    "--out", str(Path(td) / "out"))
        assert p.returncode != 0 and "two-sample" in p.stderr
        print("PASS test_three_groups_rejects_two_sample_t")


def test_all_missing_and_zero_variance_partial():
    with tempfile.TemporaryDirectory() as td:
        inp = Path(td) / "in"; inp.mkdir()
        (inp / "d.csv").write_text("g,v\nA,NA\nB,NA\nA,NA\nB,NA\n", encoding="utf-8")
        (inp / "case.json").write_text(json.dumps({"case_id": "synthetic-empty-001"}), encoding="utf-8")
        plan = {"schema_version": "evidence-bound-stat/1", "case_id": "synthetic-empty-001", "question": "empty",
                "source": {"type": "file", "path": "d.csv"},
                "variables": {"g": {"type": "categorical"}, "v": {"type": "numeric"}},
                "primary": {"id": "primary", "kind": "group_comparison", "outcome": "v", "group": "g"},
                "secondary": [], "cleaning": {}, "options": {"bootstrap": {"enabled": False}}}
        (inp / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
        p = run_cmd("run.py", "--input", str(inp), "--plan", str(inp / "plan.json"),
                    "--out", str(Path(td) / "out"), "--work", str(Path(td) / "work"))
        assert p.returncode in (0, 2), (p.stdout, p.stderr)
        res = json.loads((Path(td) / "out" / "result.json").read_text(encoding="utf-8"))
        assert res["inferences"]["primary"]["status"] == "not_testable"
        assert res["inferences"]["primary"]["p"] is None
        print("PASS test_all_missing_and_zero_variance_partial")


def test_report_tamper_and_unknown_contract():
    with tempfile.TemporaryDirectory() as td:
        inp = ROOT / "assets" / "demo"
        work, out = Path(td) / "work", Path(td) / "out"
        work.mkdir(parents=True, exist_ok=True)
        plan = json.loads((inp / "analysis_plan.json").read_text(encoding="utf-8"))
        (work / "analysis_plan.json").write_text(json.dumps(plan), encoding="utf-8")
        p = run_cmd("run.py", "--input", str(inp), "--plan", str(work / "analysis_plan.json"),
                    "--out", str(out), "--work", str(work))
        assert p.returncode == 0
        rep = out / "report.md"
        txt = rep.read_text(encoding="utf-8").replace('"status": "success_with_warnings"', '"status": "success"', 1)
        rep.write_text(txt, encoding="utf-8")
        v = run_cmd("verify.py", "--output", str(out), "--input", str(inp), "--plan", str(work / "analysis_plan.json"))
        assert v.returncode != 0
        ver = json.loads((out / "verification.json").read_text(encoding="utf-8"))
        assert "report_metrics_reconciled" in ver["failed"]
        # unknown contract field -> partial downgrade
        case2 = Path(td) / "case2"; case2.mkdir()
        for f in inp.iterdir():
            shutil.copy2(f, case2 / f.name)
        c = json.loads((case2 / "case.json").read_text(encoding="utf-8"))
        c["output_contract"]["totally_custom_evidence_blob"] = "object"
        (case2 / "case.json").write_text(json.dumps(c), encoding="utf-8")
        p2 = run_cmd("finalize.py", "--case", str(case2 / "case.json"), "--task", str(case2 / "task.md"),
                     "--plan", str(work / "analysis_plan.json"), "--out", str(out))
        assert p2.returncode == 1
        r2 = json.loads((out / "result.json").read_text(encoding="utf-8"))
        assert r2["status"] == "partial" and "totally_custom_evidence_blob" in r2["unresolved_contract_fields"]
        print("PASS test_report_tamper_and_unknown_contract")


def test_reproduce_script():
    with tempfile.TemporaryDirectory() as td:
        inp = ROOT / "assets" / "demo"
        work, out = Path(td) / "work", Path(td) / "out"
        work.mkdir(parents=True, exist_ok=True)
        plan = json.loads((inp / "analysis_plan.json").read_text(encoding="utf-8"))
        (work / "analysis_plan.json").write_text(json.dumps(plan), encoding="utf-8")
        p = run_cmd("run.py", "--input", str(inp), "--plan", str(work / "analysis_plan.json"),
                    "--out", str(out), "--work", str(work))
        assert p.returncode == 0
        r1 = json.loads((out / "statistics.json").read_text(encoding="utf-8"))
        # rerun reproduce.py inside a clean output directory copy
        script = (out / "reproduce.py").read_text(encoding="utf-8")
        alt = script.replace("OUT = Path(%s)" % json.dumps(str(out.resolve())),
                             "OUT = Path(%s)" % json.dumps(str((Path(td) / "repro_out").resolve())))
        (Path(td) / "repro.py").write_text(alt, encoding="utf-8")
        rp = subprocess.run([sys.executable, str(Path(td) / "repro.py")], capture_output=True, text=True)
        assert rp.returncode == 0, (rp.stdout, rp.stderr)
        r2 = json.loads((Path(td) / "repro_out" / "statistics.json").read_text(encoding="utf-8"))
        assert r2["hypothesis_tests"] == r1["hypothesis_tests"]
        print("PASS test_reproduce_script")


def test_auto_mode():
    with tempfile.TemporaryDirectory() as td:
        inp = ROOT / "assets" / "demo"
        work, out = Path(td) / "work", Path(td) / "out"
        p = run_cmd("run.py", "--auto", "--input", str(inp), "--out", str(out), "--work", str(work))
        assert p.returncode == 0, (p.stdout, p.stderr)
        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
        plan = json.loads((work / "analysis_plan.json").read_text(encoding="utf-8"))
        assert "draft" not in plan and plan.get("plan_mode") == "deterministic_auto"
        assert (out / "analysis_plan_resolved.json").is_file()
        assert res["inferences"]["primary"]["kind"] == "group_comparison"
        assert res["inferences"]["primary"]["method"] in ("student_t", "welch_t", "mann_whitney",
                                                          "anova", "welch_anova", "kruskal")
        assert res["inferences"]["primary"]["p"] is not None
        assert res["contract_complete"]
        print("PASS test_auto_mode")


def test_auto_sqlite_case():
    with tempfile.TemporaryDirectory() as td:
        inp = Path(td) / "in"; inp.mkdir()
        db = inp / "exp.db"
        con = sqlite3.connect(str(db))
        con.execute("CREATE TABLE records (sample_id TEXT, group_name TEXT, strength TEXT)")
        for i in range(20):
            g = "CTRL" if i < 10 else "TREAT"
            v = 10 + i * 0.2 if i < 10 else 14 + i * 0.25
            con.execute("INSERT INTO records VALUES (?,?,?)", ("S%d" % i, g, str(v)))
        con.commit(); con.close()
        (inp / "case.json").write_text(json.dumps({"case_id": "synthetic-auto-sqlite",
            "output_contract": {"analysis_results": "object", "sql_queries": "array",
                                "custom_outlier_flags": "array"}}), encoding="utf-8")
        (inp / "task.md").write_text("Compare strength between group_name CTRL and TREAT.", encoding="utf-8")
        p = run_cmd("run.py", "--auto", "--input", str(inp), "--out", str(Path(td) / "out"),
                    "--work", str(Path(td) / "work"))
        assert p.returncode == 0, (p.stdout, p.stderr)
        res = json.loads((Path(td) / "out" / "result.json").read_text(encoding="utf-8"))
        assert res["inferences"]["primary"]["method"] in ("student_t", "welch_t")
        assert res["contract_complete"] and res["sql_queries"]
        print("PASS test_auto_sqlite_case")


if __name__ == "__main__":
    test_auto_mode()
    test_auto_sqlite_case()
    test_demo()
    test_known_numeric_reference()
    test_sqlite_text_storage_and_welch()
    test_three_groups_rejects_two_sample_t()
    test_all_missing_and_zero_variance_partial()
    test_report_tamper_and_unknown_contract()
    test_reproduce_script()
    print("ALL SELFTESTS PASSED")
