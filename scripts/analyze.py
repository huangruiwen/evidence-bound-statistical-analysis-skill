#!/usr/bin/env python3
"""Evidence-bound statistical analysis engine (stdlib first; predeclared plan only)."""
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
import figures as FG

SCHEMA = "evidence-bound-stat/1"


def rnd(v, digits=6):
    if v is None:
        return None
    if isinstance(v, float):
        if not math.isfinite(v):
            return None
        return round(v, digits)
    if isinstance(v, dict):
        return {k: rnd(x, digits) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [rnd(x, digits) for x in v]
    return v


def write_csv(path, headers, rows):
    with Path(path).open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(headers)
        for r in rows:
            w.writerow(r)


def write_skeleton(out_dir, case, plan):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    skel = {
        "schema_version": SCHEMA,
        "case_id": IU.case_id_of(case) or plan.get("case_id", ""),
        "status": "partial",
        "status_reason": "skeleton written before analysis; replaced on completion",
        "data_quality": {}, "descriptive_statistics": {}, "assumptions": {},
        "inferences": {}, "hypothesis_tests": [], "effect_sizes": [],
        "confidence_intervals": [], "multiple_comparisons": {},
        "sensitivity_analyses": [], "figures": [], "claims": [],
        "interpretation": {}, "limitations": [], "self_checks": [],
        "reproducibility": {}, "sources": [], "uncertainty": [],
        "change_records": [], "human_confirmation_required": [],
    }
    (out / "result.json").write_text(json.dumps(skel, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_clean(input_dir, plan, policy, out_dir, work_dir):
    headers, records, meta = IU.load_table(plan["source"], input_dir)
    n_raw = len(records)
    write_csv(out_dir / "raw_snapshot.csv", headers, [[r.get(h, "") for h in headers] for r in records])
    (work_dir / "source_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    variables = plan.get("variables") or {}
    missing_codes = list(policy["missing_tokens"]) + [str(x) for x in (plan.get("cleaning", {}).get("missing_codes") or [])]
    missing_set = {x.strip().upper() for x in missing_codes}
    roles = {}
    for h in headers:
        v = variables.get(h, {})
        t = v.get("type")
        if t == "categorical_or_binary":
            t = "categorical"
        if t in ("numeric", "categorical", "id"):
            roles[h] = t
        else:
            vals = [r.get(h) for r in records]
            nonempty = [v for v in vals if not IU.is_missing(v, [])]
            nums = 0
            for v in nonempty:
                try:
                    float(str(v).strip())
                    nums += 1
                except ValueError:
                    pass
            uniq = len(set(str(v).strip() for v in nonempty))
            roles[h] = "numeric" if nonempty and nums == len(nonempty) and uniq > 4 else "categorical"
    for h in headers:
        variables.setdefault(h, {})
        variables[h]["type"] = roles[h]

    numeric_cols = [h for h in headers if roles.get(h) == "numeric"]
    cat_cols = [h for h in headers if roles.get(h) == "categorical"]
    id_cols = [h for h in headers if roles.get(h) == "id"]

    changes = []
    cells = []
    for i, rec in enumerate(records):
        src_row = i + 1
        row = {"row_id": src_row, "raw": dict(rec)}
        for h in headers:
            raw = rec.get(h)
            s = "" if raw is None else str(raw).strip()
            is_miss = s.upper() in missing_set
            val = None
            status = "missing" if is_miss else "ok"
            if h in numeric_cols and not is_miss:
                f, st = IU.parse_numeric(raw, [])
                if st == "ok":
                    val = f
                else:
                    status = st
                    changes.append({"source_row_id": src_row, "column": h, "action": "mark_invalid",
                                    "before": s, "after": None, "reason": st, "reversible": True})
            elif not is_miss:
                val = s
            if is_miss and s and s.upper() not in {x.upper() for x in IU.POLICY["missing_tokens"]}:
                changes.append({"source_row_id": src_row, "column": h, "action": "missing_code_to_null",
                                "before": s, "after": None, "reason": "declared missing code in plan/policy",
                                "reversible": True})
            row[h] = val
            row[h + "__status"] = status
        cells.append(row)

    # duplicate detection (exact on raw normalized strings)
    dup_cfg = plan.get("cleaning", {}).get("duplicates", "flag")
    norm_key_fn = lambda r: tuple("" if r["raw"].get(h) is None else str(r["raw"].get(h)).strip().upper() for h in headers)
    seen = {}
    exact_dup_rows = []
    for row in cells:
        k = norm_key_fn(row)
        if k in seen:
            row["duplicate_of"] = seen[k]
            exact_dup_rows.append(row["row_id"])
        else:
            seen[k] = row["row_id"]
            row["duplicate_of"] = None
    # explicit key duplicates (informational)
    key_dups = []
    if isinstance(dup_cfg, dict) and dup_cfg.get("key"):
        keys = dup_cfg["key"]
        ks = {}
        for row in cells:
            k = tuple(str(row.get(c)) for c in keys)
            if k in ks:
                key_dups.append({"row_id": row["row_id"], "duplicate_of": ks[k]})
            else:
                ks[k] = row["row_id"]
    drop_dups = dup_cfg in ("drop_exact", "drop_key") or (isinstance(dup_cfg, dict) and dup_cfg.get("mode") in ("drop_exact", "drop_key"))
    active = [r for r in cells if not (drop_dups and r["duplicate_of"] is not None)]
    if drop_dups:
        for row in cells:
            if row["duplicate_of"] is not None:
                changes.append({"source_row_id": row["row_id"], "column": "*", "action": "duplicate_drop",
                                "before": "row present", "after": None,
                                "reason": "explicit duplicate policy in plan: %s" % dup_cfg,
                                "reversible": True})

    # outlier screen (flag only)
    outlier_cfg = plan.get("cleaning", {}).get("outliers") or {}
    iqr_m = outlier_cfg.get("multiplier", policy["outlier_iqr_multiplier"])
    mz = outlier_cfg.get("modified_z", policy["outlier_modified_z_threshold"])
    outliers = {}
    for h in numeric_cols:
        vals = [r[h] for r in active if r[h] is not None]
        sc = ST.outlier_screen(vals, iqr_m, mz)
        flagged = set(sc["flagged_indices"])
        pos = 0
        flagged_rows = []
        for row in active:
            if row[h] is not None:
                if pos in flagged:
                    flagged_rows.append(row["row_id"])
                pos += 1
        outliers[h] = {**sc, "flagged_source_row_ids": flagged_rows}
        for rid in flagged_rows:
            changes.append({"source_row_id": rid, "column": h, "action": "outlier_flag",
                            "before": cells[rid - 1]["raw"].get(h), "after": None,
                            "reason": "IQR/modified-Z screen; retained in primary analysis", "reversible": True})

    clean_headers = headers + ["source_row_id"]
    write_csv(out_dir / "cleaned_data.csv", clean_headers,
              [[r.get(h, "") for h in headers] + [r["row_id"]] for r in active])
    (out_dir / "change_log.jsonl").write_text(
        "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in changes), encoding="utf-8")
    ledger = {
        "source": meta, "n_raw_rows": n_raw, "n_active_rows": len(active),
        "n_exact_duplicate_rows": len(exact_dup_rows), "duplicate_policy": dup_cfg,
        "key_duplicates": key_dups, "missing_codes": sorted(missing_set),
        "numeric_columns": numeric_cols, "categorical_columns": cat_cols, "id_columns": id_cols,
        "outlier_screen": outliers, "n_cell_changes": len(changes),
        "cleaning_rules": [
            {"rule": "missing_to_null", "basis": "plan.cleaning.missing_codes + policy.missing_tokens",
             "effect": "标记缺失，绝不插补或转为 0"},
            {"rule": "numeric_parse", "basis": "plan.variables numeric roles",
             "effect": "数值字符串解析为 float，解析失败仅标为 invalid"},
            {"rule": "duplicate_handling", "basis": "plan.cleaning.duplicates", "effect": str(dup_cfg)},
            {"rule": "outlier_screen", "basis": "plan.cleaning.outliers",
             "effect": "IQR(%.2f)+modified-Z(%.2f) 仅标记，主分析保留" % (iqr_m, mz)},
        ],
    }
    (out_dir / "cleaning_ledger.json").write_text(json.dumps(rnd(ledger), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"headers": headers, "records": cells, "active": active, "meta": meta,
            "numeric_cols": numeric_cols, "cat_cols": cat_cols, "id_cols": id_cols,
            "changes": changes, "ledger": ledger, "outliers": outliers}


def descriptive_stats(ctx, plan, conf):
    headers = ctx["headers"]
    active = ctx["active"]
    variables = plan.get("variables") or {}
    num, cat = {}, {}
    for h in headers:
        unit = (variables.get(h) or {}).get("unit")
        if unit is not None:
            (num if h in ctx["numeric_cols"] else cat)[h] = None
        if h in ctx["numeric_cols"]:
            vals = [r[h] for r in active if r[h] is not None]
            d = ST.describe(vals, unit=unit, conf=conf)
            d["n_missing_or_invalid"] = len(active) - len(vals)
            d["missing_rate"] = (len(active) - len(vals)) / len(active) if active else None
            d["outlier_flagged"] = len(ctx["outliers"].get(h, {}).get("flagged_source_row_ids", []))
            num[h] = d
        elif h in ctx["cat_cols"]:
            counts = {}
            for r in active:
                v = r[h]
                if v is not None:
                    counts[str(v)] = counts.get(str(v), 0) + 1
            cat[h] = {"n": sum(counts.values()), "n_missing": len(active) - sum(counts.values()),
                      "unit": unit, "levels": counts, "n_unique": len(counts)}
    return {"numeric": num, "categorical": cat, "n_active": len(active), "n_raw": len(ctx["records"])}


def group_values(ctx, group, outcome, levels=None):
    groups = {}
    for r in ctx["active"]:
        g = r.get(group)
        v = r.get(outcome)
        if g is None or v is None:
            continue
        groups.setdefault(str(g), []).append(float(v))
    if levels:
        ordered = [str(x) for x in levels]
        keys = [k for k in ordered if k in groups] + [k for k in sorted(groups) if k not in ordered]
    else:
        keys = sorted(groups)
    return [(k, groups[k]) for k in keys]


OUTCOME_HINT = re.compile(r"strength|value|measurement|score|conc|yield|response|outcome|target|mass|length|width|petal|sepal|density|age|error|rate|count|指标|强度|含量|数值", re.I)
GROUP_HINT = re.compile(r"group|treatment|class|species|variety|cultivar|type|label|condition|arm|cohort|分组|组别|类别|品种|配方|处理", re.I)


def resolve_auto_specs(ctx, plan, out_dir):
    """Deterministically resolve kind='auto' from revealed column structure."""
    variables = plan.get("variables") or {}
    specs = ([plan["primary"]] if plan.get("primary") else []) + list(plan.get("secondary") or [])
    changed = False
    for spec in specs:
        if spec.get("kind") != "auto":
            continue
        changed = True
        num = list(ctx["numeric_cols"])
        cat = [c for c in ctx["cat_cols"] if 2 <= len({str(r[c]) for r in ctx["active"] if r.get(c) is not None}) <= 12 and
               len({str(r[c]) for r in ctx["active"] if r.get(c) is not None}) < len(ctx["active"])]
        group = spec.get("group") or next((c for c in cat if GROUP_HINT.search(c)), None) or (cat[0] if cat else None)
        outcome = spec.get("outcome") or next((c for c in num if OUTCOME_HINT.search(c)), None) or (num[0] if num else None)
        if group and outcome and group in ctx["cat_cols"] and outcome in ctx["numeric_cols"]:
            levels = (variables.get(group) or {}).get("levels")
            if not levels:
                levels = sorted({str(r[group]) for r in ctx["active"] if r.get(group) is not None})
                variables.setdefault(group, {})["levels"] = levels
            spec["kind"] = "group_comparison"
            spec["group"], spec["outcome"] = group, outcome
            spec.setdefault("family", "confirmatory")
        elif num:
            spec["kind"] = "one_sample"
            spec["outcome"] = outcome or num[0]
            spec.setdefault("mu", 0.0)
        else:
            spec["kind"] = "descriptive_only"
    if changed:
        plan["analysis_plan_resolved"] = {"primary": plan.get("primary"), "secondary": plan.get("secondary")}
        (Path(out_dir) / "analysis_plan_resolved.json").write_text(
            json.dumps(plan["analysis_plan_resolved"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return plan


def run_analysis(ctx, plan, policy, desc, out_dir, case_id=""):
    conf = plan.get("options", {}).get("confidence_level", policy["confidence_level"])
    alpha = plan.get("options", {}).get("alpha", policy["alpha"])
    mc = plan.get("options", {}).get("multiple_comparison", policy["multiple_comparison"])
    boot = plan.get("options", {}).get("bootstrap") or policy["bootstrap"]
    practical = plan.get("options", {}).get("practical_threshold")
    seed = boot.get("seed", 20261219)
    n_boot = boot.get("n_resamples", 999) if boot.get("enabled", True) else 0

    analyses = []
    if plan.get("primary"):
        analyses.append((plan["primary"], "primary"))
    for i, a in enumerate(plan.get("secondary") or []):
        analyses.append((a, "secondary"))
    if not analyses:
        analyses.append(({"id": "descriptive", "kind": "descriptive_only"}, "primary"))

    families = {}
    inferences = {}
    tests = []
    effects = []
    cis = []
    assumptions = {}
    sensitivities = []
    figures_specs = []
    warnings = []
    limitations = []
    human_confirm = []
    key_findings = []

    def family_add(fam, aid, p):
        families.setdefault(fam, []).append({"id": aid, "p": p})

    for spec, tier in analyses:
        aid = spec.get("id", "analysis_%d" % len(inferences))
        kind = spec.get("kind")
        fam = spec.get("family") or (aid if tier == "primary" else "exploratory")
        entry = {"id": aid, "tier": tier, "kind": kind, "family": fam, "status": "ok"}

        if kind == "descriptive_only":
            entry["status"] = "descriptive_only"
            entry["note"] = "预声明仅描述统计，未执行推断检验"
            inferences[aid] = entry
            continue

        if kind == "group_comparison":
            outcome = spec["outcome"]
            group = spec["group"]
            variables = plan.get("variables") or {}
            levels = (variables.get(group) or {}).get("levels") or spec.get("levels")
            unit = (variables.get(outcome) or {}).get("unit")
            groups = group_values(ctx, group, outcome, levels)
            k = len(groups)
            def _group_row(g, v):
                d = ST.describe(v, conf=conf)
                ci = [d["ci95_lo"], d["ci95_hi"]] if d["ci95_lo"] is not None and d["ci95_hi"] is not None else None
                return {"label": g, "n": len(v), "mean": d["mean"], "sd": d["sd"],
                        "se": d["se"], "median": d["median"], "ci95": ci}
            entry.update({"outcome": outcome, "group": group, "unit": unit,
                          "groups": [_group_row(g, v) for g, v in groups]})
            if k < 2 or any(len(v) < 2 for _, v in groups):
                entry.update({"status": "not_testable", "reason": "组数不足或某组 n<2",
                              "p": None, "statistic": None, "df": None, "effect_size": None, "ci": None})
                inferences[aid] = entry
                tests.append({"analysis_id": aid, "status": "not_testable", "reason": entry["reason"]})
                limitations.append("%s: 样本量不足，未执行组间推断" % aid)
                continue
            n_per = [len(v) for _, v in groups]
            ratio = max(n_per) / max(1, min(n_per))
            norm = {g: ST.normality_test(v, seed=seed, n_sim=policy["mc_normality"]["n_resamples"]) for g, v in groups}
            lev = ST.levene_brown_forsythe([v for _, v in groups])
            assumptions[aid] = {"normality": norm, "homoscedasticity": lev,
                                "all_normal": all((x.get("p") or 0) >= alpha for x in norm.values()),
                                "equal_variance": (lev.get("p") or 0) >= alpha,
                                "group_size_ratio": ratio,
                                "note": "诊断 p>=alpha 不证明假设成立；同时报告替代方法敏感性"}
            all_normal = assumptions[aid]["all_normal"]
            eq_var = assumptions[aid]["equal_variance"]
            balanced = ratio <= policy["balanced_group_ratio_threshold"]
            large_balanced = balanced and min(n_per) >= policy["large_sample_min_n"]
            forced = spec.get("method")

            if k == 2:
                x, y = groups[0][1], groups[1][1]
                if forced:
                    if forced not in ("student_t", "welch_t", "mann_whitney"):
                        raise ValueError("2 groups cannot use %s" % forced)
                    method = forced
                elif all_normal and eq_var and balanced:
                    method = "student_t"
                elif all_normal:
                    method = "welch_t"
                else:
                    method = "mann_whitney"
                primary = {"student_t": lambda: ST.student_t(x, y, conf),
                           "welch_t": lambda: ST.welch_t(x, y, conf),
                           "mann_whitney": lambda: ST.mann_whitney(x, y)}[method]()
                alts = {}
                for alt in ("student_t", "welch_t", "mann_whitney"):
                    if alt != method:
                        alts[alt] = {"student_t": lambda: ST.student_t(x, y, conf),
                                     "welch_t": lambda: ST.welch_t(x, y, conf),
                                     "mann_whitney": lambda: ST.mann_whitney(x, y)}[alt]()
                if primary.get("status") != "ok":
                    entry.update({"status": "not_testable", "reason": primary.get("reason"), "p": None})
                    inferences[aid] = entry
                    tests.append({"analysis_id": aid, **primary})
                    continue
                entry.update({"method": method, "method_reason": "预声明门控：%s" %
                              ("显式指定" if forced else ("正态+齐性+平衡" if method == "student_t" else
                               ("正态/齐性或平衡不满足" if method == "welch_t" else "正态性不满足"))),
                              "statistic": primary["statistic"], "df": primary.get("df"), "p": primary["p"],
                              "direction": "%s - %s" % (groups[0][0], groups[1][0]),
                              "mean_diff": primary.get("mean_diff"), "ci": primary.get("ci"),
                              "alternative_sensitivity": rnd(alts)})
                if primary.get("mean_diff") is not None:
                    effects.append({"analysis_id": aid, "kind": "hedges_g",
                                    "value": primary.get("hedges_g"), "cohens_d": primary.get("cohens_d"),
                                    "direction": entry["direction"], "unit": unit,
                                    "ci": ST.hedges_g_ci(x, y, n_boot, conf, seed) if n_boot else None,
                                    "rank_biserial": primary.get("rank_biserial")})
                    if primary.get("ci"):
                        cis.append({"analysis_id": aid, "target": "mean_diff (%s - %s)" % (groups[0][0], groups[1][0]),
                                    "unit": unit, "value": primary["mean_diff"], "ci": primary["ci"], "level": conf})
                family_add(fam, aid, primary["p"])
                tests.append({"analysis_id": aid, "method": method, "statistic": primary["statistic"],
                              "df": primary.get("df"), "p": primary["p"], "n": [len(x), len(y)]})
                # sensitivity: outlier-flagged removal
                out_cols = [outcome]
                flagged = set()
                for col in out_cols:
                    flagged.update(ctx["outliers"].get(col, {}).get("flagged_source_row_ids", []))
                if flagged:
                    sx, sy = [r[outcome] for r in ctx["active"] if r["row_id"] not in flagged and r.get(group) == groups[0][0] and r[outcome] is not None], \
                             [r[outcome] for r in ctx["active"] if r["row_id"] not in flagged and r.get(group) == groups[1][0] and r[outcome] is not None]
                    if len(sx) >= 2 and len(sy) >= 2:
                        alt_res = ST.welch_t(sx, sy, conf)
                        sensitivities.append({"analysis_id": aid, "variant": "exclude_outlier_flagged_rows",
                                              "n_removed": len(flagged), "result": rnd(alt_res),
                                              "conclusion_changed": (alt_res.get("p") is not None and primary["p"] is not None and
                                                                     ((alt_res["p"] < alpha) != (primary["p"] < alpha)))})
                figures_specs.append({"kind": "boxplot", "title": "%s by %s" % (outcome, group),
                                      "ylabel": unit or outcome,
                                      "data": [(g, v) for g, v in groups]})
                figures_specs.append({"kind": "mean_bar", "title": "%s mean ± 95%% CI" % outcome,
                                      "ylabel": ("mean (" + unit + ")") if unit else "mean",
                                      "data": [(g, ST.mean(v), d["ci95"][0] if d["ci95"] else None, d["ci95"][1] if d["ci95"] else None, len(v))
                                               for (g, v), d in zip(groups, entry["groups"])]})
                key_findings.append("%s: %s (差值 %s%s, %.2f, 95%% CI [%.2f, %.2f], p=%.4g)" %
                                    (aid, method, entry["direction"], (" " + unit) if unit else "",
                                     primary["mean_diff"], primary["ci"][0], primary["ci"][1], primary["p"]))
            else:
                forced = spec.get("method")
                if forced in ("student_t", "welch_t", "mann_whitney"):
                    raise ValueError("three or more groups cannot be forced into a two-sample test: %s" % forced)
                if forced:
                    method = forced
                elif all_normal and eq_var:
                    method = "anova"
                elif all_normal and balanced:
                    method = "anova"
                elif all_normal:
                    method = "welch_anova"
                elif large_balanced:
                    method = "anova"
                else:
                    method = "kruskal"
                fn = {"anova": ST.one_way_anova, "welch_anova": ST.welch_anova,
                      "kruskal": ST.kruskal_wallis}[method]
                primary = fn([v for _, v in groups])
                alts = {alt: {"anova": ST.one_way_anova, "welch_anova": ST.welch_anova,
                              "kruskal": ST.kruskal_wallis}[alt]([v for _, v in groups])
                        for alt in ("anova", "welch_anova", "kruskal") if alt != method}
                if primary.get("status") != "ok":
                    entry.update({"status": "not_testable", "reason": primary.get("reason"), "p": None})
                    inferences[aid] = entry
                    tests.append({"analysis_id": aid, **primary})
                    continue
                entry.update({"method": method, "method_reason": "预声明门控：%s" %
                              ("显式指定" if forced else ("全正态+齐性/平衡" if method == "anova" else
                               ("全正态但不平衡" if method == "welch_anova" else
                                ("非正态但大样本平衡" if method == "anova" else "非正态或设计不平衡")))),
                              "statistic": primary["statistic"], "df": primary.get("df"), "p": primary["p"],
                              "alternative_sensitivity": rnd(alts)})
                family_add(fam, aid, primary["p"])
                tests.append({"analysis_id": aid, "method": method, "statistic": primary["statistic"],
                              "df": primary.get("df"), "p": primary["p"], "n": [len(v) for _, v in groups]})
                eff = primary.get("eta_squared", primary.get("descriptive_eta_squared", primary.get("epsilon_squared")))
                effects.append({"analysis_id": aid, "kind": "eta_squared" if method != "kruskal" else "epsilon_squared",
                                "value": eff, "omega_squared": primary.get("omega_squared"),
                                "direction": "omni (k=%d)" % k, "unit": unit, "ci": None})
                # pairwise with Holm family
                pw_family = aid + ":pairwise"
                pw_rows = []
                # ensure pairwise family includes all k*(k-1)/2 pairs
                for i in range(k):
                    for j in range(i + 1, k):
                        g1, v1 = groups[i]
                        g2, v2 = groups[j]
                        sub = {"student_t": ST.student_t, "welch_t": ST.welch_t}[("student_t" if eq_var and balanced else "welch_t")](v1, v2, conf)
                        nonp = ST.mann_whitney(v1, v2)
                        chosen = sub if all_normal else nonp
                        pw_rows.append({"group_a": g1, "group_b": g2,
                                        "direction": "%s - %s" % (g1, g2),
                                        "test": "welch_t" if sub["method"] == "welch_t" else ("student_t" if sub["method"] == "student_t" else "mann_whitney_u"),
                                        "p": chosen.get("p"), "mean_diff": sub.get("mean_diff"),
                                        "mean_diff_ci95": sub.get("ci"), "hedges_g": sub.get("hedges_g"),
                                        "rank_biserial": nonp.get("rank_biserial"),
                                        "parametric_p": sub.get("p"), "nonparametric_p": nonp.get("p"),
                                        "family": pw_family})
                raw_p = [r["p"] for r in pw_rows]
                h_adj = ST.holm(raw_p)
                b_adj = ST.bh(raw_p)
                for r, hp, bp in zip(pw_rows, h_adj, b_adj):
                    r["p_holm"] = hp
                    r["p_bh"] = bp
                    r["significant_holm"] = (hp is not None and hp < alpha)
                    family_add(pw_family, "%s:%s_vs_%s" % (aid, r["group_a"], r["group_b"]), r["p"])
                    if r["mean_diff_ci95"]:
                        cis.append({"analysis_id": aid, "target": "%s - %s" % (r["group_a"], r["group_b"]),
                                    "unit": unit, "value": r["mean_diff"], "ci": r["mean_diff_ci95"], "level": conf})
                    effects.append({"analysis_id": aid, "kind": "hedges_g",
                                    "value": r["hedges_g"], "direction": r["direction"], "unit": unit,
                                    "pairwise_p_holm": hp,
                                    "ci": ST.hedges_g_ci(groups[i][1], groups[j][1], n_boot, conf, seed) if n_boot else None})
                entry["posthoc"] = pw_rows
                flagged_multi = set(ctx["outliers"].get(outcome, {}).get("flagged_source_row_ids", []))
                if flagged_multi:
                    sub_groups = {}
                    for r in ctx["active"]:
                        if r["row_id"] in flagged_multi or r.get(group) is None or r.get(outcome) is None:
                            continue
                        sub_groups.setdefault(str(r[group]), []).append(float(r[outcome]))
                    sub_vals = [sub_groups[g] for g, _ in groups if len(sub_groups.get(g, [])) >= 2]
                    if len(sub_vals) == k:
                        alt_res = ST.one_way_anova(sub_vals) if method in ("anova", "welch_anova") else ST.kruskal_wallis(sub_vals)
                        sensitivities.append({"analysis_id": aid, "variant": "exclude_outlier_flagged_rows",
                                              "n_removed": len(flagged_multi), "result": rnd(alt_res),
                                              "conclusion_changed": (alt_res.get("p") is not None and primary["p"] is not None and
                                                                     ((alt_res["p"] < alpha) != (primary["p"] < alpha)))})
                figures_specs.append({"kind": "boxplot", "title": "%s by %s" % (outcome, group),
                                      "ylabel": unit or outcome, "data": [(g, v) for g, v in groups]})
                figures_specs.append({"kind": "mean_bar", "title": "%s mean ± 95%% CI" % outcome,
                                      "ylabel": ("mean (" + unit + ")") if unit else "mean",
                                      "data": [(g, ST.mean(v), d["ci95"][0] if d["ci95"] else None, d["ci95"][1] if d["ci95"] else None, len(v))
                                               for (g, v), d in zip(groups, entry["groups"])]})
                key_findings.append("%s: %s (F/H=%.4g, p=%.4g, 效应量=%.4g)" %
                                    (aid, method, primary["statistic"], primary["p"], eff or 0.0))

        elif kind == "correlation":
            xcol, ycol = spec["x"], spec["y"]
            variables = plan.get("variables") or {}
            xs = [r[xcol] for r in ctx["active"] if r.get(xcol) is not None and r.get(ycol) is not None]
            ys = [r[ycol] for r in ctx["active"] if r.get(xcol) is not None and r.get(ycol) is not None]
            nx = ST.normality_test(xs, seed=seed, n_sim=policy["mc_normality"]["n_resamples"])
            ny = ST.normality_test(ys, seed=seed, n_sim=policy["mc_normality"]["n_resamples"])
            assumptions[aid] = {"normality_x": nx, "normality_y": ny,
                                "note": "用于选择 Pearson/Spearman；相关不代表因果"}
            forced = spec.get("method", "auto")
            if forced == "auto":
                method = "pearson" if (nx.get("p") or 0) >= alpha and (ny.get("p") or 0) >= alpha else "spearman"
            else:
                method = forced
            p_res = ST.pearson(xs, ys, conf) if method == "pearson" else ST.spearman(xs, ys)
            comp = ST.spearman(xs, ys) if method == "pearson" else ST.pearson(xs, ys, conf)
            tau = ST.kendall_tau_b(xs, ys)
            entry.update({"method": method, "x": xcol, "y": ycol, "n_pairs": len(xs),
                          "statistic": p_res.get("statistic"), "df": p_res.get("df"), "p": p_res.get("p"),
                          "r": p_res.get("statistic"), "r_squared": p_res.get("r_squared"),
                          "ci": p_res.get("ci"), "companion_method": comp,
                          "kendall": tau,
                          "units": {"x": (variables.get(xcol) or {}).get("unit"),
                                    "y": (variables.get(ycol) or {}).get("unit")}})
            if p_res.get("status") != "ok":
                entry.update({"status": "not_testable", "reason": p_res.get("reason")})
                limitations.append("%s: %s" % (aid, p_res.get("reason")))
            else:
                family_add(fam, aid, p_res["p"])
                effects.append({"analysis_id": aid, "kind": "r_squared" if method == "pearson" else "rho_squared",
                                "value": p_res.get("r_squared"), "direction": "%s vs %s" % (xcol, ycol), "ci": None})
                if p_res.get("ci"):
                    cis.append({"analysis_id": aid, "target": "%s (%s vs %s)" % (method, xcol, ycol),
                                "unit": None, "value": p_res["statistic"], "ci": p_res["ci"], "level": conf})
                figures_specs.append({"kind": "scatter", "title": "%s vs %s" % (ycol, xcol),
                                      "xlabel": xcol, "ylabel": ycol, "data": [xs, ys]})
                key_findings.append("%s: %s r/rho=%.4g, p=%.4g (n=%d)" %
                                    (aid, method, p_res["statistic"], p_res["p"], len(xs)))
            tests.append({"analysis_id": aid, "method": method, "statistic": p_res.get("statistic"),
                          "df": p_res.get("df"), "p": p_res.get("p"), "n": len(xs)})

        elif kind == "contingency":
            rc, cc = spec["row"], spec["column"]
            levels_r = (plan.get("variables", {}).get(rc) or {}).get("levels")
            levels_c = (plan.get("variables", {}).get(cc) or {}).get("levels")
            lr = levels_r or sorted({str(r[rc]) for r in ctx["active"] if r.get(rc) is not None})
            lc = levels_c or sorted({str(r[cc]) for r in ctx["active"] if r.get(cc) is not None})
            table = [[0 for _ in lc] for _ in lr]
            for r in ctx["active"]:
                if r.get(rc) is not None and r.get(cc) is not None:
                    try:
                        table[lr.index(str(r[rc]))][lc.index(str(r[cc]))] += 1
                    except ValueError:
                        pass
            res = ST.contingency(table)
            entry.update({"row": rc, "column": cc, "row_levels": lr, "column_levels": lc,
                          "table": table, **{k: v for k, v in res.items() if k != "expected"}})
            if res.get("status") == "ok":
                family_add(fam, aid, res["p"])
                effects.append({"analysis_id": aid, "kind": "cramers_v", "value": res.get("cramers_v"),
                                "odds_ratio": res.get("odds_ratio"), "odds_ratio_ci95": res.get("odds_ratio_ci95"),
                                "direction": "%s x %s" % (rc, cc), "unit": None, "ci": None})
                key_findings.append("%s: %s (statistic=%.4g, df=%s, p=%.4g, Cramer V=%.4g)" %
                                    (aid, res["method"], res["statistic"], res["dof"], res["p"], res.get("cramers_v") or 0))
            else:
                limitations.append("%s: %s" % (aid, res.get("reason")))
            tests.append({"analysis_id": aid, "method": res.get("method"), "statistic": res.get("statistic"),
                          "df": res.get("dof"), "p": res.get("p"), "n": sum(sum(r) for r in table)})

        elif kind == "one_sample":
            col = spec["outcome"]
            mu = spec.get("mu", 0.0)
            vals = [r[col] for r in ctx["active"] if r.get(col) is not None]
            res = ST.one_sample_t(vals, mu, conf)
            entry.update({"outcome": col, "mu": mu, **res})
            n_res = ST.normality_test(vals, seed=seed, n_sim=policy["mc_normality"]["n_resamples"])
            assumptions[aid] = {"normality": n_res}
            if res.get("status") == "ok":
                family_add(fam, aid, res["p"])
                effects.append({"analysis_id": aid, "kind": "cohens_dz", "value": res.get("cohens_dz"),
                                "direction": "mean - %.4g" % mu, "unit": None, "ci": None})
                cis.append({"analysis_id": aid, "target": "mean of %s" % col, "unit": None,
                            "value": res["mean"], "ci": res["ci"], "level": conf})
            tests.append({"analysis_id": aid, "method": res.get("method"), "statistic": res.get("statistic"),
                          "df": res.get("df"), "p": res.get("p"), "n": len(vals)})

        elif kind == "paired":
            c1, c2 = spec["columns"]
            xs = [r[c1] for r in ctx["active"] if r.get(c1) is not None and r.get(c2) is not None]
            ys = [r[c2] for r in ctx["active"] if r.get(c1) is not None and r.get(c2) is not None]
            d = [a - b for a, b in zip(xs, ys)]
            nd = ST.normality_test(d, seed=seed, n_sim=policy["mc_normality"]["n_resamples"])
            assumptions[aid] = {"paired_diff_normality": nd, "direction": "%s - %s" % (c1, c2)}
            method = "paired_t" if (nd.get("p") or 0) >= alpha else "wilcoxon"
            if spec.get("method"):
                method = spec["method"]
            res = ST.paired_t(xs, ys, conf) if method == "paired_t" else ST.wilcoxon_signed_rank(xs, ys)
            entry.update({"columns": [c1, c2], **res})
            if res.get("status") == "ok":
                family_add(fam, aid, res["p"])
                if res.get("mean_diff") is not None:
                    effects.append({"analysis_id": aid, "kind": "cohens_dz", "value": res.get("cohens_dz"),
                                    "direction": "%s - %s" % (c1, c2), "unit": None, "ci": None})
                    cis.append({"analysis_id": aid, "target": "mean paired diff (%s - %s)" % (c1, c2),
                                "unit": None, "value": res["mean_diff"], "ci": res["ci"], "level": conf})
            tests.append({"analysis_id": aid, "method": res.get("method"), "statistic": res.get("statistic"),
                          "df": res.get("df"), "p": res.get("p"), "n": res.get("n_pairs", len(xs))})

        elif kind == "linear_regression":
            target = spec["response"]
            preds = list(spec["predictors"])
            variables = plan.get("variables") or {}
            rows = [r for r in ctx["active"] if r.get(target) is not None and all(r.get(p) is not None for p in preds)]
            X = [[1.0] + [float(r[p]) for p in preds] for r in rows]
            y = [float(r[target]) for r in rows]
            res = ST.ols_multiple(X, y, ["intercept"] + preds, conf)
            entry.update({"response": target, "predictors": preds, "unit": (variables.get(target) or {}).get("unit"), **res})
            if res.get("status") == "ok":
                for c in res["coefficients"][1:]:
                    family_add(fam, aid + ":" + c["term"], c["p"])
                    if c["ci95"]:
                        cis.append({"analysis_id": aid + ":" + c["term"], "target": "coefficient " + c["term"],
                                    "unit": entry["unit"], "value": c["coefficient"], "ci": c["ci95"], "level": conf})
                effects.append({"analysis_id": aid, "kind": "cohen_f_squared", "value": res.get("cohen_f_squared"),
                                "r_squared": res.get("r_squared"), "direction": "in-sample OLS", "unit": None, "ci": None})
                key_findings.append("%s: OLS R2=%.4g, F=%.4g (p=%.4g, n=%d)" %
                                    (aid, res["r_squared"] or 0, res["f_statistic"] or 0, res["f_p"] or 1, res["n"]))
            else:
                limitations.append("%s: %s" % (aid, res.get("reason")))
            tests.append({"analysis_id": aid, "method": "ols_multiple", "statistic": res.get("f_statistic"),
                          "df": [len(preds), res.get("df_residual")], "p": res.get("f_p"), "n": len(rows)})
        else:
            raise ValueError("unknown analysis kind: %s" % kind)
        inferences[aid] = entry

    # multiplicity correction per family
    multi = {}
    for fam, items in families.items():
        ps = [x["p"] for x in items]
        h_adj = ST.holm(ps)
        b_adj = ST.bh(ps)
        multi[fam] = {"family_size": len(items), "method": mc,
                      "items": [{**it, "p_holm": hp, "p_bh": bp,
                                 "significant_holm": (hp is not None and hp < alpha)}
                                for it, hp, bp in zip(items, h_adj, b_adj)]}
        for it, hp in zip(items, h_adj):
            if it["id"] in inferences and isinstance(inferences[it["id"]], dict):
                inferences[it["id"]]["p_holm"] = hp
                inferences[it["id"]]["significant_holm"] = (hp is not None and hp < alpha)

    # render figures
    fig_dir = Path(out_dir) / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)
    fig_entries = []
    svg_paths = []
    for idx, sp in enumerate(figures_specs[:6], 1):
        kind = sp["kind"]
        if kind == "histogram":
            svg, h = FG.histogram_svg(sp["data"], sp["title"], sp.get("xlabel"))
        elif kind == "boxplot":
            svg, h = FG.boxplot_svg(sp["data"], sp["title"], sp.get("ylabel"))
        elif kind == "mean_bar":
            svg, h = FG.mean_bar_svg(sp["data"], sp["title"], sp.get("ylabel"))
        elif kind == "scatter":
            svg, h = FG.scatter_svg(sp["data"][0], sp["data"][1], sp.get("xlabel"), sp.get("ylabel"), sp["title"])
        else:
            svg, h = None, None
        if svg:
            name = "%02d_%s.svg" % (idx, kind)
            (fig_dir / name).write_text(svg, encoding="utf-8")
            svg_paths.append(str(fig_dir / name))
            reason = {"histogram": "显示单变量分布形态与尾部分布，用于正态性诊断",
                      "boxplot": "显示组间位置、离散与极端值候选，辅助异常值判断",
                      "mean_bar": "显示组均值与 95% CI，直接对应组间差异估计与精度",
                      "scatter": "显示两数值变量线性/单调关系与离群点"}[kind]
            fig_entries.append({"kind": kind, "path": "figures/" + name, "title": sp["title"],
                                "selection_reason": reason, "data_sha256": h})
    import figures as _FG
    png = _FG.make_contact_sheet(figures_specs[:6], fig_dir / "contact_sheet.png")
    if png:
        fig_entries.append({"kind": "contact_sheet_png", "path": "figures/contact_sheet.png",
                            "title": "单张拼图预览（控制评审图片预算）",
                            "selection_reason": "由同一真实数据渲染的合并预览", "data_sha256": None})
    write_csv(fig_dir / "index.csv", ["kind", "path", "title", "selection_reason", "data_sha256"],
              [[f["kind"], f["path"], f["title"], f["selection_reason"], f["data_sha256"] or ""] for f in fig_entries])

    # interpretation claims bound to real numbers
    claims = []
    for aid, e in inferences.items():
        if e.get("status") != "ok":
            continue
        if e.get("kind") == "group_comparison" and e.get("p") is not None:
            ph = e.get("p_holm")
            sig = ph is not None and ph < alpha
            mag = ""
            if e.get("mean_diff") is not None:
                mag = "；差值 %+.4g%s" % (e["mean_diff"], (" " + str(e["unit"])) if e.get("unit") else "")
                if e.get("ci"):
                    mag += "，95%% CI [%.4g, %.4g]" % (e["ci"][0], e["ci"][1])
            if practical is not None and e.get("mean_diff") is not None:
                practical_txt = ("达到" if abs(e["mean_diff"]) >= practical else "未达到") + \
                                "预声明实用阈值 %s %s" % (practical, e.get("unit") or "")
            else:
                practical_txt = "未提供实用意义阈值，需领域确认"
            stmt = "%s 主检验 %s：p=%.4g%s（Holm p=%s，%s）" % (
                aid, e["method"], e["p"], mag,
                ("%.4g" % ph) if ph is not None else "n/a",
                "统计学显著" if sig else "未检出统计学差异")
            claims.append({"kind": "inferential", "analysis_id": aid, "statement": stmt,
                           "practical": practical_txt,
                           "evidence_pointer": "/inferences/%s" % aid,
                           "caveats": "p 不是 H0 为真的概率；不显著不等于等效；观察性设计不支持因果推断"})
        elif e.get("kind") == "correlation" and e.get("p") is not None:
            claims.append({"kind": "association", "analysis_id": aid,
                           "statement": "%s: %s r/rho=%.4g (p=%.4g, n=%d)" %
                                        (aid, e["method"], e["statistic"], e["p"], e["n_pairs"]),
                           "practical": "相关不代表因果；线性/单调口径见方法",
                           "evidence_pointer": "/inferences/%s" % aid,
                           "caveats": "未控制混杂；区间仅描述总体关联参数"})

    # data-quality warnings & human confirmation
    high_missing = [(h, d["missing_rate"]) for h, d in desc["numeric"].items()
                    if d.get("missing_rate") and d["missing_rate"] > 0.2]
    if high_missing:
        warnings.append("缺失率 >20%% 的数值列: %s" % high_missing)
        limitations.append("高比例缺失未插补，分析采用逐分析完整病例")
        human_confirm.append("确认高缺失列的缺失机制与采集故障来源")
    unknown_units = [h for h, v in (plan.get("variables") or {}).items() if v.get("type") == "numeric" and v.get("unit") is None]
    if unknown_units:
        warnings.append("以下数值列单位未提供: %s" % unknown_units)
        human_confirm.append("请依据数据字典确认数值列单位：%s" % unknown_units)
    if ctx["ledger"]["n_exact_duplicate_rows"]:
        warnings.append("检出完全重复行 %d 行；当前策略 %s" %
                        (ctx["ledger"]["n_exact_duplicate_rows"], repr(ctx["ledger"]["duplicate_policy"])))
        human_confirm.append("确认重复行是否为独立观测或转录冗余")
    flagged_total = sum(len(v.get("flagged_source_row_ids", [])) for v in ctx["outliers"].values())
    if flagged_total:
        warnings.append("极端值候选 %d 格；主分析保留，仅做敏感性" % flagged_total)
        human_confirm.append("核查极端值候选是否为真实观测或录入错误")
    if practical is None:
        limitations.append("未给出实际意义阈值；统计显著不等于实际重要")
        human_confirm.append("提供领域实用阈值以判断效应实际意义")
    limitations.append("正态性/方差齐性检验是诊断，p>=alpha 不证明假设成立；已给替代敏感性")
    limitations.append("95% CI 为总体参数区间，不是个体取值范围")
    # storage-class warning
    sc = ctx["meta"].get("storage_classes") or {}
    text_numeric = {col: dist for col, dist in sc.items() if "text" in dist and sum(dist.values()) > 0}
    if text_numeric:
        warnings.append("SQLite 存在 TEXT 存储列（已审计 storage class）: %s" % text_numeric)

    result = {
        "schema_version": SCHEMA,
        "case_id": case_id or plan.get("case_id", ""),
        "status": "success_with_warnings" if warnings else "success",
        "status_reason": "预声明计划执行完成；独立核验与契约绑定见后续步骤",
        "data_quality": rnd({"n_raw": len(ctx["records"]), "n_active": len(ctx["active"]),
                             "n_rows_removed": len(ctx["records"]) - len(ctx["active"]),
                             "duplicate_policy": ctx["ledger"]["duplicate_policy"],
                             "n_exact_duplicate_rows": ctx["ledger"]["n_exact_duplicate_rows"],
                             "key_duplicates": ctx["ledger"]["key_duplicates"],
                             "n_missing_or_invalid_by_column": {
                                 h: sum(1 for r in ctx["active"] if r[h + "__status"] != "ok") for h in ctx["headers"]},
                             "outlier_screen": ctx["outliers"],
                             "sqlite_storage_classes": sc, "source": ctx["meta"]}),
        "descriptive_statistics": rnd(desc),
        "assumptions": rnd(assumptions),
        "inferences": rnd(inferences),
        "hypothesis_tests": rnd(tests),
        "effect_sizes": rnd(effects),
        "confidence_intervals": rnd(cis),
        "multiple_comparisons": rnd(multi),
        "sensitivity_analyses": rnd(sensitivities),
        "figures": fig_entries,
        "claims": rnd(claims),
        "interpretation": {"key_findings": key_findings, "warnings": warnings,
                           "alpha": alpha, "confidence_level": conf,
                           "multiple_comparison": mc, "practical_threshold": practical,
                           "statement_boundary": "统计显著≠实际重要≠因果；未检出差异≠等效"},
        "limitations": limitations,
        "self_checks": [],
        "reproducibility": {"seed": seed, "bootstrap_resamples": n_boot,
                            "python": sys.version.split()[0], "scipy": ST.HAS_SCIPY, "numpy": ST.HAS_NUMPY,
                            "matplotlib": FG.HAS_MPL, "engine": "evidence-bound-stat/1.0.0"},
        "sources": [{"claim": "原始输入", "source": ctx["meta"].get("path") or str(plan["source"]),
                     "sha256": ctx["meta"].get("sha256"), "confidence": "computed"},
                    {"claim": "清洗规则", "source": "cleaning_ledger.json", "confidence": "computed"}],
        "uncertainty": warnings,
        "change_records": rnd(ctx["changes"]),
        "human_confirmation_required": human_confirm,
        "cleaning_rules": ctx["ledger"]["cleaning_rules"],
        "charts": fig_entries,
        "anomalies": rnd({"missing": ctx["ledger"]["n_cell_changes"],
                          "exact_duplicate_rows": ctx["ledger"]["n_exact_duplicate_rows"],
                          "outliers": flagged_total, "cell_changes": ctx["changes"][:500]}),
    }
    (Path(out_dir) / "statistics.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result, plan


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--work", default=None)
    ap.add_argument("--policy", default=None)
    a = ap.parse_args()
    out = Path(a.out)
    work = Path(a.work or out.parent / "work")
    out.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    plan = json.loads(Path(a.plan).read_text(encoding="utf-8-sig"))
    if plan.get("draft"):
        raise SystemExit("ERROR: draft plan must be reviewed and have 'draft' removed before running")
    case = IU.load_case(a.input)
    policy = IU.load_policy(a.policy)
    write_skeleton(out, case, plan)
    ctx = load_clean(a.input, plan, policy, out, work)
    plan = resolve_auto_specs(ctx, plan, out)
    desc = descriptive_stats(ctx, plan, plan.get("options", {}).get("confidence_level", policy["confidence_level"]))
    result, plan = run_analysis(ctx, plan, policy, desc, out, IU.case_id_of(case))
    (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"case_id": result["case_id"], "status": result["status"],
                      "n_raw": result["data_quality"]["n_raw"], "n_active": result["data_quality"]["n_active"],
                      "tests": len(result["hypothesis_tests"]), "figures": len(result["figures"]),
                      "claims": len(result["claims"])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
