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
                    try:
                        _, srecs, _ = IU.load_table({"type": "sqlite", "path": rel, "table": t["table"]}, input_dir)
                        sprof = profile_columns([c["name"] for c in t["columns"]], srecs[:2000])
                    except Exception:
                        sprof = []
                    cands.append({"type": "sqlite", "path": rel, "table": t["table"],
                                  "n_rows": t["n_rows"], "n_cols": len(t["columns"]),
                                  "columns": [c["name"] for c in t["columns"]],
                                  "columns_profile": sprof,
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


GROUP_HINT = re.compile(r"group|gr[ou]p|treat|class|species|variety|cultivar|type|label|condition|arm|cohort|分组|组别|类别|品种|配方|处理", re.I)
OUTCOME_HINT = re.compile(r"strength|value|measurement|score|conc|yield|response|outcome|target|mass|length|width|petal|sepal|density|age|error|rate|count|指标|强度|含量|数值", re.I)
UNIT_HINT = re.compile(r"\(([^)]{1,20})\)|\[([^\]]{1,20})\]|unit[:=：]\s*([A-Za-zμµ%/\w^·-]+)", re.I)


def guess_unit(header, task_text, hints):
    m = UNIT_HINT.search(header)
    if m:
        return next(x for x in m.groups() if x)
    m = re.search(r"`%s`\s*(?:unit|单位)\s*[:=：]\s*([^\s,;，；\n]+)" % re.escape(header), task_text or "", re.I)
    if m:
        return m.group(1)
    if hints.get("unit_hint") and len(hints["unit_hint"]) <= 20:
        return hints["unit_hint"]
    return None


def make_draft(case, cands, hints, task_text="", input_dir="."):
    cid = IU.case_id_of(case)
    chosen = None
    for c in cands:
        if "error" in c or not c.get("columns"):
            continue
        if c.get("n_rows", 0) >= 3:
            chosen = c
            break
    variables = {}
    group_col = outcome_col = None
    if chosen:
        for p in chosen.get("columns_profile", []):
            name = p["name"]
            t = p["inferred_type"]
            role = "numeric" if t == "numeric" else "categorical"
            variables[name] = {"type": role, "label": name, "unit": guess_unit(name, task_text, hints) if role == "numeric" else None}
        cat = [p for p in chosen.get("columns_profile", []) if p["inferred_type"] != "numeric" and 2 <= p["n_unique"] <= 12]
        num = [p for p in chosen.get("columns_profile", []) if p["inferred_type"] == "numeric"]
        hint_g = hints.get("group_column_hint")
        hint_o = hints.get("outcome_column_hint")
        group_col = next((p["name"] for p in cat if hint_g and hint_g.lower() in p["name"].lower()), None)
        if not group_col:
            group_col = next((p["name"] for p in cat if GROUP_HINT.search(p["name"])), None)
        if not group_col and cat:
            group_col = sorted(cat, key=lambda p: p["n_unique"])[0]["name"]
        outcome_col = next((p["name"] for p in num if hint_o and hint_o.lower() in p["name"].lower()), None)
        if not outcome_col:
            outcome_col = next((p["name"] for p in num if OUTCOME_HINT.search(p["name"])), None)
        if not outcome_col and num:
            outcome_col = num[0]["name"]
        if group_col:
            try:
                _, recs, _ = IU.load_table(source, str(Path(input_dir)))
                variables[group_col]["levels"] = sorted({str(r.get(group_col)).strip()
                                                        for r in recs if r.get(group_col) is not None})[:12]
            except Exception:
                variables[group_col].pop("levels", None)
    source = {"type": "file", "path": "REPLACE_WITH_ACTUAL_INPUT"}
    if chosen:
        source = {"type": chosen["type"], "path": chosen["path"]}
        if chosen["type"] == "sqlite":
            source["table"] = chosen.get("table")
        if chosen["type"] == "json":
            source["pointer"] = chosen.get("pointer", "$")
    if group_col and outcome_col:
        primary = {"id": "primary", "kind": "auto", "outcome": outcome_col, "group": group_col,
                   "family": "confirmatory"}
        nums = [p["name"] for p in chosen.get("columns_profile", []) if p["inferred_type"] == "numeric" and p["name"] != outcome_col]
        secondary = [{"id": "corr_primary", "kind": "correlation", "x": outcome_col, "y": nums[0],
                      "family": "exploratory"}] if nums else []
    else:
        primary = {"id": "primary", "kind": "auto"}
        secondary = []
    return {
        "schema_version": "evidence-bound-stat/1",
        "draft": True,
        "draft_note": "机械草稿：请按真实 task.md/数据字典审阅分组顺序、单位与缺失码；使用 --auto 时引擎会按预声明 auto 门控确定性解析并执行。",
        "case_id": cid,
        "title": case.get("title") or "待填写任务标题",
        "question": case.get("task") or case.get("question") or "待按 task.md 填写研究统计问题",
        "source": source,
        "candidate_sources": [{k: v for k, v in c.items() if k != "columns_profile"} for c in cands],
        "variables": variables,
        "primary": primary,
        "secondary": secondary,
        "cleaning": {"missing_codes": [], "duplicates": "flag",
                     "outliers": {"method": "iqr", "multiplier": 1.5, "modified_z": 3.5, "action": "flag"}},
        "options": {"alpha": 0.05, "confidence_level": 0.95, "multiple_comparison": "holm",
                    "bootstrap": {"enabled": True, "n_resamples": 999, "seed": 20261219},
                    "practical_threshold": None},
        "hints": hints,
    }


def run(input_dir, task_path, out_dir, approve=False):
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
    draft = make_draft(case, cands, hints, task, input_dir)
    if approve:
        draft.pop("draft", None)
        draft.pop("draft_note", None)
        draft["plan_mode"] = "deterministic_auto"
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
    ap.add_argument("--approve", action="store_true",
                    help="emit a deterministic auto-approved plan based on revealed structure (still review units/direction)")
    a = ap.parse_args()
    return run(a.input, a.task, a.out, a.approve)


if __name__ == "__main__":
    raise SystemExit(main())
