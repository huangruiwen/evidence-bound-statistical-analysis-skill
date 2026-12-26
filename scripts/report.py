#!/usr/bin/env python3
"""Render a human-readable report strictly from the same result.json numbers."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def fmt(v, digits=4):
    if v is None:
        return "NA"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float):
        if abs(v) < 1e-4 and v != 0:
            return "%.3e" % v
        return ("%." + str(digits) + "f") % v
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(fmt(x, digits) for x in v) + "]"
    return str(v)


def render(res, plan, verification=None):
    L = []
    L.append("# 统计分析与结果解读报告\n")
    L.append("- case_id: `%s`" % res.get("case_id", ""))
    L.append("- 状态: **%s** — %s" % (res.get("status"), res.get("status_reason", "")))
    L.append("- 研究问题: %s" % plan.get("question", ""))
    L.append("- 数据来源: `%s`（SHA-256 `%s`）" %
             ((res.get("data_quality", {}).get("source") or {}).get("path", "n/a"),
              (res.get("data_quality", {}).get("source") or {}).get("sha256", "n/a")))
    L.append("- 计划与分析口径: α=%s，置信水平=%s，多重比较=%s，随机种子=%s" %
             (fmt((res.get("interpretation") or {}).get("alpha")),
              fmt((res.get("interpretation") or {}).get("confidence_level")),
              (res.get("interpretation") or {}).get("multiple_comparison"),
              (res.get("reproducibility") or {}).get("seed")))
    L.append("- 计算环境: Python %s; SciPy=%s; NumPy=%s; Matplotlib=%s\n" %
             (res.get("reproducibility", {}).get("python"),
              res.get("reproducibility", {}).get("scipy"),
              res.get("reproducibility", {}).get("numpy"),
              res.get("reproducibility", {}).get("matplotlib")))

    dq = res.get("data_quality", {})
    L.append("## 1. 数据质量与清洗口径\n")
    L.append("原始行数 %s，分析用行数 %s，移除 %s 行；完全重复行 %s 行（策略 `%s`）。" %
             (fmt(dq.get("n_raw"), 0), fmt(dq.get("n_active"), 0), fmt(dq.get("n_rows_removed"), 0),
              fmt(dq.get("n_exact_duplicate_rows"), 0), dq.get("duplicate_policy")))
    L.append("缺失/无效值**不插补、不转为 0**，逐分析采用完整病例；极端值候选只标记并做敏感性分析。\n")
    for rule in res.get("cleaning_rules", []):
        L.append("- `%s`（依据：%s）：%s" % (rule["rule"], rule["basis"], rule["effect"]))
    L.append("")
    miss = dq.get("n_missing_or_invalid_by_column", {})
    if miss:
        L.append("缺失/无效格数：" + "；".join("`%s`=%s" % (k, v) for k, v in miss.items()) + "\n")
    sc = dq.get("sqlite_storage_classes") or {}
    if sc:
        L.append("SQLite storage class 审计：%s\n" % json.dumps(sc, ensure_ascii=False))

    L.append("## 2. 描述统计\n")
    desc = res.get("descriptive_statistics", {})
    num = desc.get("numeric", {})
    if num:
        L.append("| 变量 | 单位 | n | 均值 | SD | 中位数 | Q1–Q3 | 均值 95% CI | 偏度 | 极端值标记 |")
        L.append("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|")
        for col, d in num.items():
            L.append("| `%s` | %s | %s | %s | %s | %s | %s – %s | %s | %s | %s |" % (
                col, d.get("unit") or "未提供", fmt(d.get("n"), 0), fmt(d.get("mean")), fmt(d.get("sd")),
                fmt(d.get("median")), fmt(d.get("q1")), fmt(d.get("q3")),
                fmt([d.get("ci95_lo"), d.get("ci95_hi")]), fmt(d.get("skewness")),
                fmt(d.get("outlier_flagged"), 0)))
        L.append("")
    cat = desc.get("categorical", {})
    if cat:
        for col, d in cat.items():
            L.append("- `%s`（类别数 %s，n=%s，缺失 %s）：%s" %
                     (col, d.get("n_unique"), fmt(d.get("n"), 0), fmt(d.get("n_missing"), 0),
                      json.dumps(d.get("levels", {}), ensure_ascii=False)))
        L.append("")

    L.append("## 3. 假设检查与方法选择\n")
    for aid, a in (res.get("assumptions") or {}).items():
        norm = a.get("normality", a.get("normality_x"))
        L.append("- `%s`: %s" % (aid, json.dumps(a, ensure_ascii=False, default=str)[:900]))
        if norm:
            L.append("  正态性诊断只是参考，p≥α 不证明正态；已报告替代方法敏感性。")
    L.append("")

    L.append("## 4. 推断统计、效应量与区间\n")
    for t in res.get("hypothesis_tests", []):
        L.append("- `%s` `%s`: statistic=%s, df=%s, p=%s, n=%s" %
                 (t.get("analysis_id"), t.get("method"), fmt(t.get("statistic")),
                  fmt(t.get("df")), fmt(t.get("p")), fmt(t.get("n"))))
    L.append("")
    for aid, e in (res.get("inferences") or {}).items():
        if e.get("method_reason"):
            L.append("- `%s` 方法依据：%s；方向：%s。" % (aid, e["method_reason"], e.get("direction", "omni")))
        if e.get("posthoc"):
            L.append("\n  `%s` 事后成对比较（族 `%s`，Holm 校正）：\n" % (aid, e["posthoc"][0]["family"]))
            L.append("  | 对比 | 检验 | 均值差 | 95% CI | Hedges g | 原始 p | Holm p | 显著 |")
            L.append("  |---|---|---:|---:|---:|---:|---:|---|")
            for p in e["posthoc"]:
                L.append("  | %s − %s | %s | %s | %s | %s | %s | %s | %s |" %
                         (p["group_a"], p["group_b"], p["test"], fmt(p.get("mean_diff")),
                          fmt(p.get("mean_diff_ci95")), fmt(p.get("hedges_g")),
                          fmt(p.get("p")), fmt(p.get("p_holm")), "yes" if p.get("significant_holm") else "no"))
            L.append("")
    if res.get("effect_sizes"):
        L.append("效应量清单：")
        for e in res["effect_sizes"]:
            L.append("- `%s` `%s` = %s（%s；unit=%s）" %
                     (e.get("analysis_id"), e.get("kind"), fmt(e.get("value")),
                      e.get("direction", ""), e.get("unit") or "未提供"))
        L.append("")
    if res.get("confidence_intervals"):
        L.append("关键 95%% 区间（总体参数，不是个体取值范围）：")
        for c in res["confidence_intervals"][:20]:
            L.append("- `%s` %s = %s, CI %s (level=%s)" %
                     (c.get("analysis_id"), c.get("target"), fmt(c.get("value")), fmt(c.get("ci")), fmt(c.get("level"))))
        L.append("")
    if res.get("sensitivity_analyses"):
        L.append("敏感性分析（不修改主表）：")
        for s in res["sensitivity_analyses"]:
            L.append("- `%s` `%s`: 剔除 %s 行，结论是否翻转=%s" %
                     (s.get("analysis_id"), s.get("variant"), fmt(s.get("n_removed"), 0), s.get("conclusion_changed")))
        L.append("")

    L.append("## 5. 图表选择与证据\n")
    for f in res.get("figures", []):
        L.append("- `%s`（%s）：%s；data_sha256=%s" %
                 (f["path"], f["kind"], f.get("selection_reason", ""), f.get("data_sha256") or "见 index.csv"))
    L.append("")

    L.append("## 6. 结果解释与适用边界\n")
    for c in res.get("claims", []):
        L.append("- **%s**：%s；实际意义：%s（证据 `%s`）" %
                 (c["kind"], c["statement"], c["practical"], c["evidence_pointer"]))
    L.append("")
    for x in res.get("limitations", []):
        L.append("- 局限：%s" % x)
    if res.get("human_confirmation_required"):
        L.append("")
        for x in res["human_confirmation_required"]:
            L.append("- 需人工确认：%s" % x)
    L.append("")
    if verification:
        L.append("## 7. 独立核验\n")
        L.append("- 状态: **%s**（通过 %s / 总 %s）" %
                 ("PASS" if verification.get("pass") else "FAIL",
                  sum(1 for c in verification.get("checks", []) if c["pass"]),
                  len(verification.get("checks", []))))
        for c in verification.get("checks", []):
            if not c["pass"]:
                L.append("  - FAIL `%s`: %s" % (c["check"], c["detail"]))
        L.append("")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--result", required=True)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--verification", default=None)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    res = json.loads(Path(a.result).read_text(encoding="utf-8"))
    plan = json.loads(Path(a.plan).read_text(encoding="utf-8"))
    ver = json.loads(Path(a.verification).read_text(encoding="utf-8")) if a.verification and Path(a.verification).is_file() else None
    Path(a.out).write_text(render(res, plan, ver), encoding="utf-8")
    print("wrote", a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
