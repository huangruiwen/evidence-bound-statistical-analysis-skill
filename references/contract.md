# 运行时结果契约与状态语义

## 1. 解析 output_contract

`/input/case.json` 的 `output_contract` 可能是：
- `dict`：`{"fields": [...]}`、`{"properties": {...}}`、`{"outputs": {...}}`、`{"required": [...]}` 或直接以字段名作键；
- `list`：字符串列表或 `{"name": ...}` 对象列表；
- 嵌套在 `case_metadata` / `contract` / `requirements` 下。

`finalize.py` 递归提取字段名，忽略 schema 元键（`title`/`description`/`type`/`version`/`$schema`/`additionalProperties`/`required`/`required_fields`）。

## 2. 逐字段映射策略

对每个合同字段按优先级：
1. 顶层已有同名真实值 → 保留；
2. 语义别名表（`analysis_results`/`statistics`/`results` → 推断与描述统计摘要；`cleaning_rules`/`cleaning_ledger` → 清洗规则/台账；`reproducibility_evidence`/`reproducibility` → 复现证据；`anomalies`/`issues` → 异常；`charts`/`plots`/`figures` → 图清单；`sql_queries` → 只读 SQL 与 storage class 审计；`report`/`report_path` → 报告路径；`conclusion`/`answer`/`summary` → 基于真实数字的结论；`status` → 诚实状态；`case_id` → 原 case_id）；
3. 若同名或别名指向 `/app/output` 中实际文件 → 填相对路径；
4. 仍无法给出有依据的值 → 置 `null`，加入 `unresolved_contract_fields`，并把成功态降级 `partial`。

**绝不把未覆盖字段填成占位字符串或编造统计量**。

## 3. 状态语义

| status | 条件 |
|---|---|
| `success` | 全部预声明分析完成、独立核验全过、合同字段全覆盖 |
| `success_with_warnings` | 结果可用，存在非阻断警告（单位未知、非参数近似、极端值剔除敏感性波动等） |
| `partial` | 有真实可交付结果，但部分分析 `not_testable`、核验失败或合同字段未覆盖；`limitations` 写明边界 |
| `failed` | 输入不可读、关键数据为空或查询完全失败 |

## 4. 复现清单

`run.json` 记录 `python_version`、可选包版本、输入/计划 SHA-256、原始文件清单、随机种子、排除记录；`reproduce.py` 是独立可执行的重跑脚本（读取实际输入与计划，使用同一引擎与种子）；`manifest.json` 记录输出目录除 `result.json` 外所有文件的 SHA-256。
