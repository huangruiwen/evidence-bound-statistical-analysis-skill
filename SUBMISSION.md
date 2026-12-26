# 提交说明｜evidence-bound-statistical-analysis（challenge-c0e1e220）

## 一、好任务：解决什么真实问题，为什么值得做

科研人员拿到的数据表往往带缺失码、哨兵值、重复转录与极端值，且字段单位、分组设计与数据库存储类型未必清楚。多数 AI Agent 能在几分钟内输出一串 p 值，却常犯以下错误：缺失当 0 或静默整行删除、异常值直接进均值、三组塞进两样本 t 检验、不做正态性与方差齐性诊断、只报 p 不报效应量与置信区间、多重比较不校正、单位靠数据集名臆测、报告数字与结果表对不上。

本题要求把「描述统计—假设检验—效应量—置信区间—结果解释」做成能真实运行、独立复核、可复跑的最小成果，覆盖缺失值、异常值、重复记录、统计假设、图表选择、代码运行、数据库字段七类情形。它的价值在于把统计结论从“一串不可追溯的数字”变成“每个数字都能回到原始行、清洗规则、预声明方法、假设诊断与区间”的科研证据链。

## 二、好作品：怎么用，关键流程、输入输出与适用条件

### 调用方式

**快速确定性路径（一条命令，适合预算有限时）**：

```bash
python /skills/weekly-skill/scripts/run.py --auto --input /input --out /app/output --work /app/work
```

`--auto` 由 `inspect_case.py --approve` 从真实输入结构推导预声明 `auto` 计划（分组列、结局列、水平顺序、变量角色与来源），引擎按确定性门控解析为具体检验并把解析计划写入 `analysis_plan_resolved.json`，避免复杂手写计划带来的列名/角色错误。

**精细路径（复杂设计推荐）**：

```bash
python /skills/weekly-skill/scripts/inspect_case.py --input /input --task /input/task.md --out /app/work
# 审阅 /app/work/case_inspection.json 与 task.md/字典，补全 /app/work/analysis_plan.json（删除 draft 标记）
python /skills/weekly-skill/scripts/run.py --input /input --plan /app/work/analysis_plan.json --out /app/output --work /app/work
python /skills/weekly-skill/scripts/verify.py --output /app/output --input /input --plan /app/work/analysis_plan.json
```

`run.py` 先落盘诚实骨架再增量完善，依次执行 `analyze.py` → `report.py` → `finalize.py` → `verify.py`，并在报告带上核验结果后再次对账。

### 关键流程与设计

1. **事实优先的输入盘点**：`inspect_case.py` 递归盘点真实 `/input`，计算 SHA-256，探测编码与分隔符，识别 CSV/TSV/JSON（含嵌在 `case.json` 中的表）与 SQLite（只读 `mode=ro` + `query_only`，用 `typeof()` 审计实际 storage class，区分 TEXT 存储的数值字段）。
2. **预声明分析计划**：`analysis_plan.json` 固定 `case_id`、来源、变量角色/单位/组顺序、主分析与次要分析、α、置信水平、Holm 族、实用阈值与随机种子；`draft:true` 会被引擎拒绝，迫使先读真实任务再定方法，杜绝按 p 值事后换方法。
3. **保守清洗与逐格台账**：缺失码按字典/计划转 `null`，绝不插补或变 0；真 0 保留；重复行与极端值候选（IQR 1.5 + 修正 Z 3.5）只标记不默认删除；`raw_snapshot.csv`、`cleaned_data.csv`、`change_log.jsonl`、`cleaning_ledger.json` 全部保留。
4. **假设门控的推断矩阵**：2 组 Student/Welch t 或 Mann–Whitney U；≥3 组 ANOVA/Welch ANOVA/Kruskal–Wallis，并对 3+ 组拒绝两样本 t；配对 t / Wilcoxon；Pearson/Spearman；χ²/Yates/Fisher；带截距 OLS。每组正态性（SciPy Shapiro–Wilk 或固定种子 Anderson–Darling 蒙特卡洛校准）与 Brown–Forsythe Levene 一律记录，替代方法敏感性并列输出。
5. **效应量、区间与多重性**：均值差（原单位）、Cohen's d、Hedges' g + bootstrap CI、rank-biserial、η²/ω²/ε²、Cramér's V、OR、r²、Cohen's f²；Holm 与 BH 同时输出，事后成对比较归入独立族；极端值剔除与重复行敏感性单列，不修改主表。
6. **证据绑定图表与解释**：由真实数据生成 SVG 直方图/箱线图/均值±CI 柱图/散点图，每图附选图理由与 `data_sha256`；另生成**单张**拼图 PNG 供预览以控制评审图片预算。`report.md` 的数字全部由同一 `result.json` 渲染，并附机器可读指标块供核验。
7. **动态 `output_contract` 与诚实降级**：`finalize.py` 递归提取合同字段，经语义别名表与真实产物路径逐字段回填；无法给出有依据值的字段保留 `null`、列入 `unresolved_contract_fields` 并把状态降级 `partial`，绝不臆造。
8. **独立核验与复现**：`verify.py` 不导入 `analyze.py`，从原始输入与分析用表重算描述统计、主检验、Holm 与报告指标块；`reproduce.py`、`run.json`、`manifest.json` 记录固定种子、版本、输入/计划哈希与逐文件 SHA-256。

### 适用条件与边界

适用于横截面/配对数值比较、分类关联、相关与带截距 OLS；**不覆盖**混合效应/聚类模型、生存分析、正则化回归、多重插补、因果识别、自动单位修复。零方差、n<2、全列缺失返回 `not_testable` 与 `null` 并降级；单位未知写 `null` 与 `human_confirmation_required`。统计显著 ≠ 实际重要 ≠ 因果；95% CI 是总体参数区间而非个体取值范围。

### 最小调用示例

`assets/demo/` 提供合成 CSV、数据字典、任务说明、计划与 `case.json`；`assets/demo/expected_summary.json` 标明示意输出格式，不冒充官方案例结果。

## 三、好效果：公平对照与可验证增益

`benchmark_synthetic.json` 记录在同一份合成数据（`assets/demo/demo.csv`，含 1 个 `NA`、1 个 `-999` 哨兵、1 个极端值 99.9、1 行完全重复、A/B/C 三组）上的公平对照，使用完全相同的输入与工具权限，明确标注 **SYNTHETIC ONLY，不是官方分数**：

| 指标 | 朴素基线 | 本 Skill |
|---|---|---|
| 缺失处理 | 1 个均值插补、1 个哨兵 `-999` 直接入算 | 0 插补、0 转 0、哨兵记缺失 |
| 极端值 | 0 标记、主表直接纳入 | 1 格标记并做剔除敏感性 |
| 检验覆盖 | 仅对前 2 组跑 Student t（p≈0.297） | 3 组假设门控 Kruskal–Wallis（p≈3e-6）+ 假设诊断 |
| 效应量 / 95% CI | 无 / 无 | ε²=0.6811 + 成对均值差 CI、Hedges' g bootstrap CI |
| 多重比较 | 无 | Holm + BH 成对家族 |
| 报告对账 / 复现脚本 | 无 | 14/14 独立核验通过，含 `reproduce.py` |

工程验证：`python scripts/selftest.py` **9/9 通过**，覆盖 auto 模式、SQLite auto 模式、demo 端到端、已知数值参考（Welch/Student t、Holm/BH、χ²/Fisher）、SQLite TEXT 存储审计、三组拒用两样本 t、全缺失降级、报告篡改检出与未知契约降级、复现脚本重跑。主引擎仅依赖标准库，SciPy/NumPy/Matplotlib 可选加速，避免运行环境包版本差异导致失败。

## 四、作品链接

公开仓库见根目录 `GITHUB_URL.txt` 第一行；未登录可直接打开查看全部 27 个文本文件。
