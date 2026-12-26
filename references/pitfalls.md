# 常见失败与处置

1. **标签与实际数据不符**：UCI Concrete/Iris(bezdek)/Wine 快照与 SQLite 可能来自任一来源；以实际行数、列、SHA-256、字典为准，不按数据集名补造单位或分组。
2. **SQLite 字段陷阱**：数值列可能以 TEXT 存储；用 `typeof()` 审计 storage class，逐格记录数值字符串转浮点，不静默比较字符串大小。连接用只读 URI + `query_only` + authorizer，拒绝写语句、堆叠语句、CTE 前缀与 PRAGMA 赋值。
3. **缺失与哨兵**：空串、`NA`、`NaN`、`NULL`、`-999`、`<LOD>`、`ND` 只按字典/题面声明转换，且记入 `change_log.jsonl`；绝不把缺失当 0 或均值填补。
4. **真 0 与异常值**：0 是合法观测，不是缺失码；IQR/修正 Z 只标记极端值候选并在敏感性分析中显示影响，主表保留。
5. **重复行**：先精确匹配标记；仅在任务/字典明确要求时用 `drop_exact` 或主键 `drop_key`，记录被删行号与依据；重复个体不是行去重能解决的，写进 `human_confirmation_required`。
6. **三组塞进两样本 t**：引擎在组数 >2 时拒绝 `student_t`/`welch_t`/`mann_whitney`，返回错误而非硬算。
7. **小样本与零方差**：n<2、常数列、差值全 0 时返回 `not_testable` 与 `null`，保留描述统计并标 `partial`。
8. **单位未知**：`unit: null`，列入人工确认，不从“Concrete/Iris/Wine”等名称推断。
9. **图表与评审图片预算**：生成真实 SVG + 一张拼图 PNG（`figures/contact_sheet.png`），每图带数据哈希与选图理由；不逐页生成大量 PNG。
10. **时间与请求预算**：64 请求 / 900 秒；先跑 `run.py` 落盘完整可读结果，再人工审阅解释，不在多次试错中反复换方法。
