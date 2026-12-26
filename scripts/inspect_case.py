#!/usr/bin/env python3
"""Mechanical inspection of the real /input directory; emits case_inspection.json and a plan draft."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import io_utils as IU


def profile_columns(headers, records):
    prof = []
    for h in headers:
        vals = [r.get(h) for r in records]
        nonmiss = [v for v in vals if not IU.is_missing(v)]
        nums = []
        for v in nonmiss:
            try:
                f = float(str(v).strip())
                if f == f and abs(f) < 1e308:
                    nums.append(f)
            except ValueError:
                pass
        uniq = sorted(set(str(v).strip() for v in nonmiss))
        kind = "numeric" if nums and len(nums) == len(nonmiss) else "categorical"
        if kind == "numeric" and len(uniq) <= 3 and len(nonmiss) > 0:
            kind = "categorical_or_binary"
        prof.append({"name": h, "inferred_type": kind, "n_nonmissing": len(nonmiss),
                     "n_missing": len(vals) - len(nonmiss), "n_unique": len(uniq),
                     "sample_values": uniq[:8],
                     "min": min(nums) if nums else None, "max": max(nums) if nums else None})
    return prof


def candidate_tables(input_dir, case):
    cands = []
    for item in IU.inventory(input_dir):
        ext = item["ext"]
        rel = item["relative_path"]
        if ext in (".csv", ".tsv"):
            try:
                h, recs, delim = IU.parse_delimited(IU.read_text_safe(item["path"])[0])
                cands.append({"type": "file", "path": rel, "n_rows": len(recs), "n_cols": len(h),
                              "columns": h, "encoding": item["encoding"], "delimiter": delim,
                              "columns_profile": profile_columns(h, recs)})
            except Exception as e:
                cands.append({"type": "file", "path": rel, "error": str(e)})
        elif ext in (".db", ".sqlite", ".sqlite3"):
            try:
                audit = IU.sqlite_inspect(item["path"])
                for t in audit["tables"]:
                    cands.append({"type": "sqlite", "path": rel, "table": t["table"],
                                  "n_rows": t["n_rows"], "n_cols": len(t["columns"]),
                                  "columns": [c["name"] for c in t["columns"]],
                                  "storage_classes": t["storage_classes"],
                                  "sha256": audit["sha256"]})
            except Exception as e:
                cands.append({"type": "sqlite", "path": rel, "error": str(e)})
    # inline tables in case.json
    def walk(obj, ptr="$"):
        if isinstance(obj, list) and obj and isinstance(obj[0], dict) and len(obj) >= 3:
            h = list(dict.fromkeys(k for r in obj if isinstance(r, dict) for k in r.keys()))
            cands.append({"type": "json", "path": "case.json", "pointer": ptr,
                          "n_rows": len(obj), "n_cols": len(h), "columns": h,
                          "columns_profile": profile_columns(h, obj)})
        elif isinstance(obj, dict):
            for k, v in obj.items():
                walk(v, ptr + "." + k)
    walk(case)
    return cands


def extract_hints(task_text):
    hints = {}
    for key, pat in [
        ("group_column_hint", r"(?:group|分组|组别|treatment|class)\s*[:=：]\s*[\"'`]?([A-Za-z0-9_\u4e00-\u9fff.-]+)"),
        ("outcome_column_hint", r"(?:outcome|结局|指标|target|response|value)\s*[:=：]\s*[\"'`]?([A-Za-z0-9_\u4e00-\u9fff.-]+)"),
        ("unit_hint", r"(?:unit|单位)\s*[:=：]\s*[\"'`]?([A-Za-z\u03bc\u00b5/%0-9^·\-\u4e00-\u9fff]+)"),
        ("missing_codes_hint", r"(?:missing\s*code|缺失码|哨兵)\s*[:=：]\s*([^\n]+)"),
        ("practical_threshold_hint", r"(?:practical|实际意义|阈值)\s*[:=：]\s*([^\n]+)"),
    ]:
        m = re.search(pat, task_text or "", re.I)
        if m:
            hints[key] = m.group(1).strip()
    return hints


def make_draft(case, cands, hints):
    cid = IU.case_id_of(case)
    chosen = None
    for c in cands:
        if "error" in c or not c.get("columns"):
            continue
        if c.get("n_rows", 0) >= 3:
            chosen = c
            break
    variables = {}
    if chosen:
        for p in chosen.get("columns_profile", []):
            variables[p["name"]] = {"type": p["inferred_type"], "label": p["name"], "unit": None}
    source = {"type": "file", "path": "REPLACE_WITH_ACTUAL_INPUT"}
    if chosen:
        source = {"type": chosen["type"], "path": chosen["path"]}
        if chosen["type"] == "sqlite":
            source["table"] = chosen.get("table")
        if chosen["type"] == "json":
            source["pointer"] = chosen.get("pointer", "$")
    return {
        "schema_version": "evidence-bound-stat/1",
        "draft": True,
        "draft_note": "机械草稿：必须按真实 task.md/数据字典审阅并删除 draft 标记，补全 case_id、来源、变量单位、分组顺序与主分析问题后才能运行。",
        "case_id": cid,
        "title": case.get("title") or "待填写任务标题",
        "question": case.get("task") or case.get("question") or "待按 task.md 填写研究统计问题",
        "source": source,
        "candidate_sources": [{k: v for k, v in c.items() if k != "columns_profile"} for c in cands],
        "variables": variables,
        "primary": {"id": "primary", "kind": "descriptive_only"},
        "secondary": [],
        "cleaning": {"missing_codes": [], "duplicates": "flag",
                     "outliers": {"method": "iqr", "multiplier": 1.5, "modified_z": 3.5, "action": "flag"}},
        "options": {"alpha": 0.05, "confidence_level": 0.95, "multiple_comparison": "holm",
                    "bootstrap": {"enabled": True, "n_resamples": 999, "seed": 20261219},
                    "practical_threshold": None},
        "hints": hints,
    }


def run(input_dir, task_path, out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    case = IU.load_case(input_dir)
    task = ""
    if task_path and Path(task_path).is_file():
        task, _ = IU.read_text_safe(task_path)
    elif (Path(input_dir) / "task.md").is_file():
        task, _ = IU.read_text_safe(Path(input_dir) / "task.md")
    cands = candidate_tables(input_dir, case)
    hints = extract_hints(task)
    contract = IU.find_case_contract(case)
    fields = IU.contract_fields(contract)
    inspection = {
        "case_id": IU.case_id_of(case),
        "case_file": str(Path(input_dir) / "case.json"),
        "case_sha256": IU.sha256_file(Path(input_dir) / "case.json") if (Path(input_dir) / "case.json").is_file() else None,
        "task_sha256": IU.sha256_file(task_path) if task_path and Path(task_path).is_file() else None,
        "case_top_level_keys": list(case.keys()),
        "case_text_fields": {k: str(v)[:1500] for k, v in case.items()
                             if isinstance(v, str) and len(v) > 20},
        "output_contract_fields": fields,
        "output_contract_raw": contract,
        "input_files": IU.inventory(input_dir),
        "candidate_tables": cands,
        "hints": hints,
        "task_text": task[:8000],
        "instruction": "实际输入与字典是事实依据；草稿计划须人工确认后使用。",
    }
    (out / "case_inspection.json").write_text(json.dumps(inspection, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    draft = make_draft(case, cands, hints)
    (out / "analysis_plan.json").write_text(json.dumps(draft, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"case_id": inspection["case_id"], "contract_fields": fields,
                      "candidate_tables": len(cands), "input_files": len(inspection["input_files"]),
                      "draft_plan": str(out / "analysis_plan.json")}, ensure_ascii=False))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--task", default=None)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    return run(a.input, a.task, a.out)


if __name__ == "__main__":
    raise SystemExit(main())
