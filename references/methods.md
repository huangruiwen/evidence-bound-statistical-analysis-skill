# 方法矩阵与计算口径

## 1. 分布与检验（纯标准库实现，SciPy 可用时优先精确实现）

- 正态分布函数用 `math.erfc`；t/F/χ² 尾概率用正则化不完全 beta / gamma 连分式（精度约 1e-10）；分位数用单调二分。
- 正态性：SciPy 可用时 Shapiro–Wilk；否则 Anderson–Darling（固定种子 20261219 的 2000 次蒙特卡洛校准，n≤500）；n>500 时用 D'Agostino–Pearson K² 或大样本诊断并在报告注明。所有 p 只是诊断，不是证明。
- 方差齐性：Brown–Forsythe（中位数中心化）Levene 检验，F(k−1, N−k)。
- 两组独立：Student 合并方差 t（df=n1+n2−2）、Welch t（Satterthwaite df）、Mann–Whitney U（并列校正 + 连续性校正正态近似；SciPy 可用时用精确/渐近实现）。
- 配对：配对 t（df=n−1）或 Wilcoxon 符号秩（并列校正正态近似）。
- 多组：one-way ANOVA（F(k−1, N−k)）、Welch ANOVA（Satterthwaite df）、Kruskal–Wallis H（并列校正，χ²(k−1)）。
- 关联：Pearson r（t 检验 + Fisher z CI）、Spearman ρ（秩相关 + bootstrap CI）、Kendall τ-b（SciPy 可用时）。
- 列联：Pearson χ²（2×2 带 Yates）、2×2 Fisher 精确（超几何分布精确求和）、Cramér's V、Haldane–Woolf OR 与 CI。
- 回归：带截距 OLS（高斯消元/主元，或 numpy.linalg.lstsq）；系数 SE/t/p/CI、标准化 β、R²/调整 R²、整体 F/p、Cohen's f²、残差 AD/BP 诊断、VIF、Cook 距离。

## 2. 描述统计口径

样本 SD 用 n−1；分位数用线性插值（type 7）；偏度/峰度为样本矩的无偏修正（Fisher–Pearson 调整，报告“超额峰度”）；均值 CI = mean ± t_{α/2, n−1}·s/√n。单位只来自字典/题面，未知写 `unit: null`。

## 3. 效应量与区间

| 设计 | 效应量 | 区间 |
|---|---|---|
| 两独立组 | 均值差（原单位）、Cohen's d = (m1−m2)/s_pooled、Hedges' g = J(n1+n2−2)·d、rank-biserial = 2U/(n1n2)−1 | 均值差 Welch/合并 t CI；g 的 bootstrap 百分位 CI（固定种子）与 d 的正态近似 SE |
| 配对 | 均值差、Cohen's dz = mean(diff)/sd(diff) | 均值差 t CI；dz 的 bootstrap CI |
| 多组 | η² = SS_between/SS_total、ω² = (SS_between−(k−1)MS_within)/(SS_total+MS_within)、ε² = (H−k+1)/(N−k) | 效果量不伪造精确 CI；成对比较逐对给均值差 CI 与 Hedges' g |
| 相关 | r / ρ、r² | Fisher z（r）；bootstrap（ρ） |
| 列联 | Cramér's V、OR（2×2） | Woolf log-OR CI；V 不伪造精确 CI |
| 回归 | 系数、标准化 β、R²、f² = R²/(1−R²) | 系数 t CI |

Bootstrap 固定种子 `20261219`，百分位法，报告 `n_resamples` 与是否收敛；样本极小时如实写 `unavailable`。

## 4. 多重比较

每个 `family` 内收集全部原始 p：Holm 逐步下降法与 Benjamini–Hochberg 同时输出，主结论按 Holm。成对事后比较的族名为 `<analysis_id>:pairwise`，族大小 m 明确记录；2 组无事后比较。绝不事后改 family 或挑方法。

## 5. 敏感性分析

- 极端值标记者剔除后的主检验重算（仅作敏感性，不改主表）；
- 重复行存在时 `drop_exact` 敏感性；
- 参数路线与替代非参数/稳健路线并列（例如 Welch ANOVA vs Kruskal–Wallis）；
- 主结论若随敏感性翻转，在 `interpretation` 与 `limitations` 中明确标“不稳健”。
