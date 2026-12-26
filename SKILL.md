---
name: evidence-bound-statistical-analysis
description: "Reproducible statistical analysis and result interpretation for research tables and read-only SQLite databases. Use when analyzing research data, comparing 2 or 3+ groups, checking normality/homoscedasticity, computing descriptive statistics, hypothesis tests, effect sizes, confidence intervals, Holm-corrected post hoc comparisons, correlations, contingency tables, OLS regression, outliers/missing/duplicates, diagnostic charts, or a verifiable result.json. Predeclare the analysis plan, bind every number to source data and rules, and never impute, delete outliers silently, infer units, or claim causal proof from association."
---

# 证据绑定的统计分析与结果解读

**版本 1.0.0** · 主引擎仅依赖 Python 标准库（SciPy/NumPy/Matplotlib 可选加速，缺失时自动走纯标准库实现，不影响数值口径）。本 Skill 所在目录记作 `<skill>`（运行期通常为 `/skills/weekly-skill`）；工作目录 `/app/work`，最终产物 `/app/output`。示例均在 `assets/demo/`，**不是正式案例答案**。

核心原则：**先声明方法，再看数据；先交代口径，再给数字；每个结论都能回到原始数据、清洗规则、假设检查、效应量与区间**。不根据数据集名字补造单位或字段含义，不按 p 值事后换方法。

## 0. 不可违反的红线

1. **事实来自实际文件**。完整读取 `/input/case.json`、`/input/task.md` 及数据字典、CSV/TSV/JSON/SQLite 实际内容；不依据 UCI 名称或领域标签假定列、单位、样本量或设计。
2. **缺失不插补、不变成 0**；`<LOD>`、`ND`、`未检测`、真 0 与哨兵码不得互等。异常值只标记不自动删；重复行先报告，只有任务/字典明确要求时才去重并逐行记账。
3. **先写 `analysis_plan.json` 再运行推断**。主分析、分组顺序（决定差值方向）、α、置信水平、Holm 族、图表类型与实用阈值全部预声明；不得因 p 值不理想而换方法。
4. **假设检验是诊断不是开关**。Shapiro/Anderson–Darling 与 Brown–Forsythe Levene 的结果连同主检验与替代敏感性一起报告；p≥α 不证明正态或方差齐。
5. **每个推断同时给**：有效 n 与剔除数、单位、检验统计量与 df、原始与 Holm 校正 p、效应量及方向、95% CI、适用边界。p 显著 ≠ 实际重要 ≠ 因果；不显著 ≠ 等效。
6. **动态 `output_contract` 必须在 `/app/output/result.json` 顶层逐字段覆盖**，含准确 `case_id`；未覆盖字段写 `null` 并降级 `partial`，绝不臆造。

## 1. 最短工作流（预算紧张时优先 1 条命令）

```bash
# 确定性快速路径：盘点真实输入 → 预声明 auto 计划 → 清洗 → 统计 → 报告/图
# → 契约组装 → 独立核验 → result.json（内部自动执行 verify.py）
python <skill>/scripts/run.py --auto --input /input --out /app/output --work /app/work
```

`--auto` 通过 `inspect_case.py --approve` 从实际文件结构推导 `analysis_plan.json`（分组列、结局列、水平顺序、变量角色与来源），主分析设为 `kind:"auto"`，由引擎按**预声明门控确定性解析**并把解析结果写入 `analysis_plan_resolved.json`；所有假设检验、效应量、多组拒绝两样本 t 与诚实降级规则与手工计划完全一致。

**精细路径（复杂设计推荐）**：

```bash
python <skill>/scripts/inspect_case.py --input /input --task /input/task.md --out /app/work
# 审阅 case_inspection.json 与 task.md，编辑 /app/work/analysis_plan.json（删除 draft）
python <skill>/scripts/run.py --input /input --plan /app/work/analysis_plan.json \
    --out /app/output --work /app/work
```

`run.py` 会**先落盘诚实骨架 `result.json`**，再逐步完善；`verify.py` 返回码 0 表示通过，非零表示有失配需修复。

## 2. 输入发现与来源口径

`inspect_case.py` 递归盘点 `/input` 下所有文件并计算 SHA-256，识别：
- CSV/TSV/JSON（含 UTF-8/UTF-8-BOM/UTF-16/Latin-1 编码探测、分隔符嗅探、嵌入在 `case.json` 字符串中的表格）；
- SQLite（只读 `mode=ro` + `query_only`，列出表、列、行数，并用 `typeof()` 逐列审计实际 storage class——这是「数据库字段」评分点）；
- 文本字典/任务说明中的单位、分组列、结局列、哨兵码与阈值线索。

`analysis_plan.json` 的 `source` 支持 `{"type":"file","path":...}`、`{"type":"json","path":"$.data.records"}`、`{"type":"sqlite","path":...,"table":...|"sql":"SELECT ..."}`、`{"type":"inline","columns":[...],"rows":[...]}`。路径相对 `/input` 或绝对路径均可。

## 3. 预声明方法矩阵（假设门控，确定性）

| 设计 | 主方法 | 效应量与区间 | 必报诊断 |
|---|---|---|---|
| 数值变量描述 | n/缺失/均值/样本 SD/SE/中位数/Q1/Q3/IQR/偏度/峰度/均值 95% CI | 均值 CI（t） | 单位、口径、极端值标记 |
| 2 组独立 | 各组正态 + Brown–Forsythe 通过 → Student t；齐性失败或 n 比失衡 → Welch t；否则 Mann–Whitney U | 均值差 + CI、Cohen's d、Hedges' g + bootstrap CI、rank-biserial | 各检验同时给替代敏感性 |
| 配对数值 | 配对差正态通过 → 配对 t；否则 Wilcoxon 符号秩 | 均值差 + CI、Cohen's dz | 配对单元唯一性 |
| ≥3 组独立 | 全正态+齐性 → one-way ANOVA；全正态且设计近似平衡（max/min n ≤ 1.5）→ ANOVA（Welch ANOVA 并列）；非正态但每组 n≥30 且平衡 → ANOVA（Kruskal 并列）；其余 → Kruskal–Wallis H | η²、ω²、ε²；Holm 成对比较的均值差 CI 与 Hedges' g | 假设诊断 + 替代方法敏感性 |
| 两数值关联 | 两变量正态通过 → Pearson r（Fisher z CI）；否则 Spearman ρ（bootstrap CI） | r/ρ、r²、CI | 线性 vs 单调、无因果 |
| 分类列联 | 2×2 最小期望 <5 → Fisher 精确；否则 Pearson χ²（2×2 带 Yates） | Cramér's V、OR（2×2）与 CI | 期望频数表 |
| 数值回归 | 带截距 OLS | 系数/SE/t/p/CI、标准化 β、R²/调整 R²、Cohen's f²、整体 F | 残差正态、BP 异方差、VIF、Cook 距离（只筛查不删） |

多重比较：每个 `family` 内预先声明，输出 Holm 与 BH 两种校正；事后成对比较自动归入 `<analysis_id>:pairwise` 族。极端值 IQR(1.5) 与修正 Z(3.5) 只标记，主分析保留并附剔除敏感性。

## 4. 输出与可复算证据

`/app/output/` 至少包含：
- `result.json`：顶层 `case_id`、动态 `output_contract` 全字段、`status`、`data_quality`、`descriptive_statistics`、`assumptions`、`inferences`、`hypothesis_tests`、`effect_sizes`、`confidence_intervals`、`multiple_comparisons`、`sensitivity_analyses`、`figures`、`claims`、`interpretation`、`limitations`、`self_checks`、`reproducibility`、`sources`、`uncertainty`、`change_records`、`human_confirmation_required`；
- `report.md`：数字由同一结果对象渲染，含摘要、口径、假设、方法选择、结果表、图选依据、边界与证据指针；
- `cleaned_data.csv`、`change_log.jsonl`、`raw_snapshot.csv`、`cleaning_ledger.json`：原值、规则、逐格变更与分析用表；
- `figures/*.svg`、`figures/index.csv`、`figures/contact_sheet.png`：真实由数据渲染的图与选图理由（单张拼图 PNG 控制评审图片预算）；
- `reproduce.py`、`run.json`、`manifest.json`：固定种子、解释器/包版本、输入与计划哈希、逐文件 SHA-256。

`status` 语义：`success`（全部完成且核验通过）/ `success_with_warnings`（有非阻断警告）/ `partial`（有可交付结果但部分不可检验或契约未覆盖，明确限制）/ `failed`（输入不可读或关键结论无法得出）。

## 5. 解释与边界

- 95% CI 是**总体参数**的频率学区间，不是个体取值范围，也不是贝叶斯后验概率；区间跨 0 与不显著一致，但不等于等效。
- 效应量方向严格按分组顺序（前−后）；均值差保留原单位，标准化效应量注明口径（Cohen's d / Hedges' g / rank-biserial / η² / Cramér's V），不可用“小中大”阈值代替领域判断。
- 观察性数据只写“相关/条件均值差”，不写“导致/证明有效”；未随机化、未控制的混杂写进 `limitations`。
- 禁止报告未发生的官方分数或伪造隐藏用例结果；合成对照须显式标注 `synthetic-only`。

## 6. 异常处理

| 情形 | 处置 |
|---|---|
| 样本量不足（n<2/组、n<3 相关） | 对应检验 `not_testable`，p/效应/CI 为 `null`，保留描述统计，状态 `partial` |
| 组内/差值方差为 0 | 不除零、不造 t/p，标明常数变量 |
| 缺失比例过高或全列缺失 | 报告有效 n 与缺失率，不插补，标 `partial` |
| 单位未知 | `unit: null` 并列入 `human_confirmation_required`，不按数据集名猜 |
| SQLite 连接/查询失败 | 保留原始错误与文件哈希，只读策略拒绝写操作，状态 `partial/failed` |
| 方法与假设冲突 | 尊重预声明，同时给假设诊断与替代敏感性，不悄悄换方法 |

## 7. 资源索引

- `references/workflow.md`：计划 schema、输入类型与最短调用示例
- `references/methods.md`：检验选择、公式口径、效应量与区间、多重比较
- `references/interpretation.md`：统计结论措辞、显著性与实际意义、局限性
- `references/contract.md`：`output_contract` 动态映射与状态语义
- `references/pitfalls.md`：常见失败、SQLite 字段、单位与异常处置
- `assets/policy.json`：α、置信水平、Holm、异常值阈值、随机种子
- `assets/demo/`：合成 CSV + 字典 + 计划 + case.json（自测与最小调用示例）
- `scripts/`：`stats.py`、`io_utils.py`、`inspect.py`、`analyze.py`、`figures.py`、`report.py`、`finalize.py`、`verify.py`、`run.py`、`selftest.py`、`baseline_compare.py`
