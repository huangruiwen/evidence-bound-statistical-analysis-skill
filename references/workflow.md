# 工作流与计划 Schema

## 1. 执行路径

**快速确定性路径（一条命令）**：`run.py --auto --input /input --out /app/output --work /app/work`。内部调用 `inspect_case.py --approve` 生成预声明 `auto` 计划，由引擎按数据揭示的结构确定性解析并写入 `analysis_plan_resolved.json`，再完成分析、报告、契约绑定与独立核验。

**精细路径**：
1. `inspect_case.py --input /input --task /input/task.md --out /app/work`
   产出 `case_inspection.json`（输入清单、SHA-256、表格候选、SQLite schema/storage class、字段画像、合同字段）与 `analysis_plan.json` 草稿（`"draft": true`）。
2. **Agent 审阅并改写草稿**：确认 `case_id`、真实主问题、`source`、变量角色与单位、分组顺序、主分析类型、预声明 α/置信水平/多重比较族、实用阈值。草稿不能直接当正式计划运行（`analyze.py` 会拒绝 `"draft": true`）。
3. `run.py --input /input --plan /app/work/analysis_plan.json --out /app/output --work /app/work`
   顺序执行 `analyze.py`（先写骨架、再写完整结果）→ `finalize.py`（动态合同绑定、manifest、reproduce.py）→ `verify.py`（独立重算对账）。
4. 阅读 `/app/output/report.md` 与 `result.json` 的 `status`、`key_findings`、`self_checks`、`limitations`，必要时按真实问题补充分析并重新核验。

## 2. analysis_plan.json 结构

```json
{
  "schema_version": "evidence-bound-stat/1",
  "case_id": "与 case.json 完全一致",
  "title": "任务标题",
  "question": "研究统计问题（忠实于 task.md）",
  "source": {"type": "file", "path": "data.csv", "encoding": null, "delimiter": null},
  "variables": {
    "outcome_col": {"type": "numeric", "label": "结局", "unit": null},
    "group_col": {"type": "categorical", "label": "分组", "levels": ["A", "B"]}
  },
  "primary": {"id": "primary", "kind": "group_comparison", "outcome": "outcome_col", "group": "group_col", "family": "confirmatory"},
  "secondary": [],
  "cleaning": {"missing_codes": [], "duplicates": "flag", "outliers": {"method": "iqr", "multiplier": 1.5, "modified_z": 3.5, "action": "flag"}},
  "options": {"alpha": 0.05, "confidence_level": 0.95, "multiple_comparison": "holm", "bootstrap": {"enabled": true, "n_resamples": 999, "seed": 20261219}, "practical_threshold": null}
}
```

- `source.type`：`file`（CSV/TSV/JSON）、`json`（case.json 内 JSON Pointer，如 `$.data.records`）、`sqlite`（`table` 或只读 `sql`）、`inline`（`columns` + `rows`）。
- `primary.kind`：`group_comparison`、`correlation`、`contingency`、`linear_regression`、`one_sample`、`paired`、`descriptive_only`。`secondary` 为探索性分析，各 `id` 唯一。
- `group_comparison` 可指定 `method` 覆盖自动门控（`student_t`/`welch_t`/`mann_whitney`/`anova`/`welch_anova`/`kruskal`），但必须同时记录假设诊断与替代敏感性；组顺序取 `variables[group].levels` 或排序后的唯一值，差值为前−后。
- `cleaning.duplicates`：`flag`（默认，只报告）或 `drop_exact`（需字典/任务明确要求）；`drop_key` 需给 `key`。
- `options.practical_threshold`：任务/字典给出的实际意义阈值（原单位）；未提供则 `null` 并写进局限性。

## 3. 最小调用示例（合成，非官方案例）

```bash
python scripts/inspect_case.py --input assets/demo --task assets/demo/task.md --out /app/work
cp assets/demo/analysis_plan.json /app/work/analysis_plan.json
python scripts/run.py --input assets/demo --plan /app/work/analysis_plan.json --out /app/output --work /app/work
python scripts/verify.py --output /app/output --input assets/demo --plan /app/work/analysis_plan.json
```

示意输出见 `assets/demo/expected_summary.json`（仅示意字段与格式，不冒充正式案例结果）。
