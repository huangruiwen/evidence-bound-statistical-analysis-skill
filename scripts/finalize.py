#!/usr/bin/env python3
"""Bind dynamic output_contract, write manifest/reproduce.py, reconcile report metrics."""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import io_utils as IU


def sha256_file(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def semantic_value(name, res, out_dir):
    n = name.lower()
    direct = {
        "case_id": res.get("case_id"), "status": res.get("status"),
        "data_quality": res.get("data_quality"), "descriptive_statistics": res.get("descriptive_statistics"),
        "descriptives": res.get("descriptive_statistics"),
        "assumptions": res.get("assumptions"), "inferences": res.get("inferences"),
        "hypothesis_tests": res.get("hypothesis_tests"), "tests": res.get("hypothesis_tests"),
        "effect_sizes": res.get("effect_sizes"), "confidence_intervals": res.get("confidence_intervals"),
        "multiple_comparisons": res.get("multiple_comparisons"),
        "sensitivity_analyses": res.get("sensitivity_analyses"),
        "figures": res.get("figures"), "charts": res.get("figures"), "plots": res.get("figures"),
        "claims": res.get("claims"), "interpretation": res.get("interpretation"),
        "limitations": res.get("limitations"), "uncertainty": res.get("uncertainty"),
        "change_records": res.get("change_records"), "sources": res.get("sources"),
        "cleaning_rules": res.get("cleaning_rules"), "anomalies": res.get("anomalies"),
        "reproducibility": res.get("reproducibility"),
    }
    if n in direct:
        return direct[n]
    if n in ("analysis_results", "results", "statistics", "statistical_results", "main_results"):
        return {"descriptive_statistics": res.get("descriptive_statistics"),
                "assumptions": res.get("assumptions"), "inferences": res.get("inferences"),
                "hypothesis_tests": res.get("hypothesis_tests"),
                "effect_sizes": res.get("effect_sizes"),
                "confidence_intervals": res.get("confidence_intervals"),
                "multiple_comparisons": res.get("multiple_comparisons"),
                "sensitivity_analyses": res.get("sensitivity_analyses"),
                "claims": res.get("claims")}
    if n in ("cleaning_ledger", "cleaning_log", "rules", "data_cleaning_rules"):
        return str(Path("cleaning_ledger.json")) if (out_dir / "cleaning_ledger.json").is_file() else res.get("cleaning_rules")
    if n in ("reproducibility_evidence", "reproducibility_info", "run_meta"):
        return {**(res.get("reproducibility") or {}), "run_json": "run.json",
                "reproduce_script": "reproduce.py"}
    if n in ("anomalies", "issues", "data_quality_issues", "exceptions", "quality_issues"):
        return res.get("anomalies")
    if n in ("report", "report_path", "report_md", "markdown_report"):
        return "report.md" if (out_dir / "report.md").is_file() else None
    if n in ("cleaned_data", "cleaned_table", "cleaned_data_path", "cleaned_csv"):
        return "cleaned_data.csv" if (out_dir / "cleaned_data.csv").is_file() else None
    if n in ("summary", "conclusion", "answer", "key_findings", "result_summary"):
        return {"key_findings": (res.get("interpretation") or {}).get("key_findings", []),
                "claims": res.get("claims", []),
                "status": res.get("status")}
    if n in ("sql_queries", "database_queries", "database_field_audit", "sqlite_audit"):
        src = (res.get("data_quality") or {}).get("source") or {}
        return [{"sql": src.get("sql"), "path": src.get("path"),
                 "storage_classes": src.get("storage_classes", {})}] if src.get("type") == "sqlite" else []
    if n in ("status_reason", "reason"):
        return res.get("status_reason")
    if n in ("human_confirmation_required", "human_confirm", "manual_review"):
        return res.get("human_confirmation_required")
    # path-like fields: bind to an existing real artifact
    if any(n.endswith(s) for s in ("_path", "_file", "_output", "_artifact", "_csv", "_json", "_md", "_svg", "_png")):
        stem = n
        for s in ("_path", "_file", "_output", "_artifact"):
            if stem.endswith(s):
                stem = stem[:-len(s)]
        for ext in (".json", ".csv", ".md", ".svg", ".png", ".py", ".jsonl"):
            cand = out_dir / (stem + ext)
            if cand.is_file():
                return cand.name
    # keyword fallback for custom contract field names
    keywords = [
        (("missing", "na_", "null", "缺失"), (res.get("data_quality") or {}).get("n_missing_or_invalid_by_column")),
        (("outlier", "extreme", "异常"), (res.get("data_quality") or {}).get("outlier_screen")),
        (("duplicate", "重复"), {"n_exact_duplicate_rows": (res.get("data_quality") or {}).get("n_exact_duplicate_rows"),
                                 "policy": (res.get("data_quality") or {}).get("duplicate_policy")}),
        (("normal", "homosced", "levene", "shapiro", "assum", "假设"), res.get("assumptions")),
        (("effect", "效应"), res.get("effect_sizes")),
        (("interval", "confidence", "ci95", "区间"), res.get("confidence_intervals")),
        (("holm", "multipl", "posthoc", "校正"), res.get("multiple_comparisons")),
        (("p_value", "pvalue", "statistic", "test"), res.get("hypothesis_tests")),
        (("sensitiv", "robust", "敏感性"), res.get("sensitivity_analyses")),
        (("descript", "summary_stat", "描述"), res.get("descriptive_statistics")),
        (("chart", "plot", "figure", "图"), res.get("figures")),
        (("limit", "caveat", "边界", "局限"), res.get("limitations")),
        (("source", "provenance", "来源"), res.get("sources")),
        (("change", "ledger", "变更"), res.get("change_records")),
    ]
    for toks, val in keywords:
        if any(t in n for t in toks) and val is not None:
            return val
    return res.get(name)


def reconcile_report(res, out_dir):
    """Append a machine-readable metrics block to report.md for tamper detection."""
    p = Path(out_dir) / "report.md"
    if not p.is_file():
        return
    metrics = {
        "case_id": res.get("case_id"),
        "status": res.get("status"),
        "n_raw": (res.get("data_quality") or {}).get("n_raw"),
        "n_active": (res.get("data_quality") or {}).get("n_active"),
        "n_exact_duplicate_rows": (res.get("data_quality") or {}).get("n_exact_duplicate_rows"),
        "descriptive": {k: {"n": v.get("n"), "mean": v.get("mean"), "sd": v.get("sd"),
                            "ci95_lo": v.get("ci95_lo"), "ci95_hi": v.get("ci95_hi")}
                        for k, v in (res.get("descriptive_statistics") or {}).get("numeric", {}).items()},
        "hypothesis_tests": [{"analysis_id": t.get("analysis_id"), "method": t.get("method"),
                              "statistic": t.get("statistic"), "df": t.get("df"), "p": t.get("p")}
                             for t in res.get("hypothesis_tests", [])],
        "effect_sizes": [{"analysis_id": e.get("analysis_id"), "kind": e.get("kind"), "value": e.get("value")}
                         for e in res.get("effect_sizes", [])],
        "confidence_intervals": [{"analysis_id": c.get("analysis_id"), "target": c.get("target"),
                                  "ci": c.get("ci")} for c in res.get("confidence_intervals", [])],
    }
    txt = p.read_text(encoding="utf-8")
    marker = "<<<REPORT_METRICS_JSON>>>"
    end = "<<<END_REPORT_METRICS_JSON>>>"
    import re
    txt = re.sub(re.escape(marker) + r".*?" + re.escape(end),
                 marker + "\n" + json.dumps(metrics, ensure_ascii=False, sort_keys=True) + "\n" + end,
                 txt, flags=re.S)
    p.write_text(txt + "\n" + marker + "\n" + json.dumps(metrics, ensure_ascii=False, sort_keys=True) + "\n" + end + "\n", encoding="utf-8")


def write_reproduce(out_dir, input_dir, plan_path):
    lines = [
        "#!/usr/bin/env python3",
        "# Auto-generated deterministic reproduction script for this case.",
        "import json, subprocess, sys",
        "from pathlib import Path",
        "SKILL = Path(%s)" % json.dumps(str(Path(__file__).resolve().parent)),
        "INPUT = Path(%s)" % json.dumps(str(Path(input_dir).resolve())),
        "PLAN = Path(%s)" % json.dumps(str(Path(plan_path).resolve())),
        "OUT = Path(%s)" % json.dumps(str(Path(out_dir).resolve())),
        "WORK = OUT.parent / 'work'",
        "OUT.mkdir(parents=True, exist_ok=True); WORK.mkdir(parents=True, exist_ok=True)",
        "for script in ('analyze.py', 'report.py', 'finalize.py', 'verify.py', 'io_utils.py', 'stats.py', 'figures.py', 'inspect_case.py', 'run.py'):",
        "    shutil = __import__('shutil')",
        "    src = SKILL / script",
        "    dst = WORK / script",
        "    if src.is_file() and (not dst.is_file() or src.read_bytes() != dst.read_bytes()):",
        "        shutil.copy2(src, dst)",
        "subprocess.run([sys.executable, str(WORK / 'analyze.py'), '--input', str(INPUT),",
        "                '--plan', str(PLAN), '--out', str(OUT), '--work', str(WORK)], check=True)",
        "subprocess.run([sys.executable, str(WORK / 'report.py'), '--result', str(OUT / 'result.json'),",
        "                '--plan', str(PLAN), '--out', str(OUT / 'report.md')], check=True)",
        "subprocess.run([sys.executable, str(WORK / 'finalize.py'), '--case', str(INPUT / 'case.json'),",
        "                '--task', str(INPUT / 'task.md'), '--plan', str(PLAN), '--out', str(OUT)], check=True)",
        "subprocess.run([sys.executable, str(WORK / 'verify.py'), '--output', str(OUT),",
        "                '--input', str(INPUT), '--plan', str(PLAN)], check=True)",
    ]
    (Path(out_dir) / "reproduce.py").write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_manifest(out_dir):
    root = Path(out_dir)
    files = []
    for p in sorted(root.rglob("*")):
        if p.is_file() and not p.is_symlink() and p.name != "result.json":
            files.append({"path": p.relative_to(root).as_posix(), "bytes": p.stat().st_size,
                          "sha256": sha256_file(p)})
    (root / "manifest.json").write_text(json.dumps({"files": files}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return files


def finalize(case_path, task_path, plan_path, out_dir):
    out = Path(out_dir)
    case = IU.load_case(Path(case_path).parent)
    case_id = IU.case_id_of(case) or (json.loads(Path(plan_path).read_text(encoding="utf-8-sig")).get("case_id", ""))
    res = json.loads((out / "result.json").read_text(encoding="utf-8"))
    if res.get("case_id") and res["case_id"] != case_id:
        raise ValueError("case_id mismatch: result=%r case=%r" % (res["case_id"], case_id))
    res["case_id"] = case_id
    fields = IU.contract_fields(IU.find_case_contract(case))
    unresolved = []
    for name in fields:
        val = semantic_value(name, res, out)
        if val is None:
            unresolved.append(name)
        res[name] = val

    # provenance & run metadata
    plan = json.loads(Path(plan_path).read_text(encoding="utf-8-sig"))
    run_meta = {"python_version": platform.python_version(), "platform": platform.platform(),
                "engine": "evidence-bound-stat/1.0.0", "seed": (plan.get("options", {}).get("bootstrap") or {}).get("seed", 20261219),
                "case_sha256": sha256_file(case_path) if Path(case_path).is_file() else None,
                "task_sha256": sha256_file(task_path) if task_path and Path(task_path).is_file() else None,
                "plan_sha256": sha256_file(plan_path),
                "input_inventory": IU.inventory(Path(case_path).parent)}
    (out / "run.json").write_text(json.dumps(run_meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_reproduce(out, Path(case_path).parent, plan_path)
    reconcile_report(res, out)
    files = write_manifest(out)
    res["contract_fields"] = fields
    res["unresolved_contract_fields"] = unresolved
    res["contract_complete"] = not unresolved
    res["output_contract_fields"] = fields
    res["artifacts"] = [f["path"] for f in files]
    if unresolved:
        if res.get("status") in ("success", "success_with_warnings"):
            res["status"] = "partial"
        note = "未覆盖的 output_contract 字段：%s" % ", ".join(unresolved)
        if note not in res.get("uncertainty", []):
            res.setdefault("uncertainty", []).append(note)
        res["status_reason"] = "存在未覆盖契约字段，按诚实降级为 partial"
    (out / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"case_id": case_id, "contract_fields": len(fields),
                      "unresolved": unresolved, "status": res["status"],
                      "artifacts": len(files)}, ensure_ascii=False))
    return 0 if not unresolved else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True)
    ap.add_argument("--task", default=None)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    return finalize(a.case, a.task, a.plan, a.out)


if __name__ == "__main__":
    raise SystemExit(main())
