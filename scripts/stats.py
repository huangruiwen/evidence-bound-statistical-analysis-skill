#!/usr/bin/env python3
"""Pure-stdlib statistical distributions, tests, effect sizes and intervals.

SciPy is used opportunistically for exact/reference implementations; every core
routine has a deterministic stdlib fallback so the Skill never fails solely
because an optional package is missing. No module in this file reads or writes
files.
"""
from __future__ import annotations

import math
import random

try:
    import scipy.stats as _sstats  # optional
except Exception:
    _sstats = None

try:
    import numpy as _np  # optional
except Exception:
    _np = None

HAS_SCIPY = _sstats is not None
HAS_NUMPY = _np is not None
SQRT2 = math.sqrt(2.0)
EPS = 1e-12


# ----------------------------- distributions -----------------------------

def betacf(a, b, x):
    """Continued fraction for incomplete beta (Numerical Recipes)."""
    MAXIT, FPMIN = 300, 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < FPMIN:
        d = FPMIN
    d = 1.0 / d
    h = d
    for m in range(1, MAXIT + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 3e-14:
            break
    return h


def betai(a, b, x):
    """Regularized incomplete beta I_x(a,b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbeta = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
    front = math.exp(lbeta + a * math.log(x) + b * math.log1p(-x))
    if x < (a + 1.0) / (a + b + 2.0):
        return front * betacf(a, b, x) / a
    return 1.0 - math.exp(lbeta + b * math.log1p(-x) + a * math.log(x)) * betacf(b, a, 1.0 - x) / b


def gammainc_lower(a, x):
    """Regularized lower incomplete gamma P(a,x)."""
    if x <= 0.0:
        return 0.0
    if x < a + 1.0:
        ap, s, delta = a, 1.0 / a, 1.0 / a
        for _ in range(400):
            ap += 1.0
            delta *= x / ap
            s += delta
            if abs(delta) < abs(s) * 1e-14:
                break
        return s * math.exp(-x + a * math.log(x) - math.lgamma(a))
    return 1.0 - gammainc_upper(a, x)


def gammainc_upper(a, x):
    """Regularized upper incomplete gamma Q(a,x)."""
    if x <= 0.0:
        return 1.0
    if x < a + 1.0:
        return 1.0 - gammainc_lower(a, x)
    FPMIN = 1e-300
    b, c, d = x + 1.0 - a, 1e300, 1.0 / max(x + 1.0 - a, FPMIN)
    h = d
    for i in range(1, 400):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < FPMIN:
            d = FPMIN
        c = b + an / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-14:
            break
    return math.exp(-x + a * math.log(x) - math.lgamma(a)) * h


def norm_cdf(z):
    return 0.5 * math.erfc(-z / SQRT2)


def norm_sf(z):
    return 0.5 * math.erfc(z / SQRT2)


def norm_ppf(p):
    if p <= 0.0:
        return -math.inf
    if p >= 1.0:
        return math.inf
    if _sstats is not None:
        return float(_sstats.norm.ppf(p))
    lo, hi = -12.0, 12.0
    for _ in range(120):
        mid = 0.5 * (lo + hi)
        if norm_cdf(mid) < p:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def t_sf_two_sided(t, df):
    if df <= 0 or not math.isfinite(t):
        return None
    x = df / (df + t * t)
    return min(1.0, max(0.0, betai(0.5 * df, 0.5, x)))


def t_ppf(p, df):
    if p <= 0.5:
        return -t_ppf(1.0 - p, df)
    if p >= 1.0:
        return math.inf
    if _sstats is not None:
        return float(_sstats.t.ppf(p, df))
    lo, hi = 0.0, 100.0
    for _ in range(140):
        mid = 0.5 * (lo + hi)
        if 1.0 - 0.5 * t_sf_two_sided(mid, df) < p:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def f_sf(f, d1, d2):
    if f <= 0 or d1 <= 0 or d2 <= 0:
        return 1.0
    return min(1.0, max(0.0, betai(0.5 * d2, 0.5 * d1, d2 / (d2 + d1 * f))))


def f_ppf(p, d1, d2):
    if p <= 0:
        return 0.0
    if p >= 1:
        return math.inf
    if _sstats is not None:
        return float(_sstats.f.ppf(p, d1, d2))
    lo, hi = 0.0, 1000.0
    for _ in range(140):
        mid = 0.5 * (lo + hi)
        if 1.0 - f_sf(mid, d1, d2) < p:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def chi2_sf(x, k):
    if x <= 0 or k <= 0:
        return 1.0
    return min(1.0, max(0.0, gammainc_upper(0.5 * k, 0.5 * x)))


# ----------------------------- basic helpers -----------------------------

def clean_floats(xs):
    out = []
    for v in xs:
        if v is None:
            continue
        try:
            f = float(v)
        except (TypeError, ValueError):
            continue
        if math.isfinite(f):
            out.append(f)
    return out


def mean(xs):
    return sum(xs) / len(xs) if xs else None


def variance(xs, ddof=1):
    n = len(xs)
    if n <= ddof:
        return None
    m = sum(xs) / n
    return sum((x - m) ** 2 for x in xs) / (n - ddof)


def sd(xs):
    v = variance(xs)
    return math.sqrt(v) if v is not None and v >= 0 else None


def quantile(xs, q):
    """Type-7 linear interpolation quantile."""
    if not xs:
        return None
    s = sorted(xs)
    if len(s) == 1:
        return s[0]
    pos = (len(s) - 1) * q
    lo = int(math.floor(pos))
    hi = min(len(s) - 1, lo + 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def moments(xs):
    n = len(xs)
    if n < 3:
        return None, None
    m = mean(xs)
    s = sd(xs)
    if not s or s <= 0:
        return 0.0, -3.0
    g1 = sum(((x - m) / s) ** 3 for x in xs) / n
    g2 = sum(((x - m) / s) ** 4 for x in xs) / n - 3.0
    skew = math.sqrt(n * (n - 1)) / (n - 2) * g1
    kurt = ((n - 1) / ((n - 2) * (n - 3))) * ((n + 1) * g2 + 6)
    return skew, kurt


def ranks_with_ties(xs):
    """Average ranks, ties handled; returns ranks and tie correction denominator."""
    n = len(xs)
    idx = sorted(range(n), key=lambda i: xs[i])
    ranks = [0.0] * n
    tie_term = 0.0
    i = 0
    while i < n:
        j = i + 1
        while j < n and xs[idx[j]] == xs[idx[i]]:
            j += 1
        avg = (i + 1 + j) / 2.0
        for k in range(i, j):
            ranks[idx[k]] = avg
        t = j - i
        if t > 1:
            tie_term += t ** 3 - t
        i = j
    return ranks, tie_term


def describe(xs, unit=None, conf=0.95):
    vals = clean_floats(xs)
    n = len(vals)
    if n == 0:
        return {"n": 0, "unit": unit}
    m = mean(vals)
    s = sd(vals)
    se = s / math.sqrt(n) if s is not None else None
    ci_lo = ci_hi = None
    if s is not None and s > 0 and n >= 2:
        tcrit = t_ppf(0.5 + 0.5 * conf, n - 1)
        ci_lo, ci_hi = m - tcrit * se, m + tcrit * se
    q1, med, q3 = quantile(vals, 0.25), quantile(vals, 0.5), quantile(vals, 0.75)
    skew, kurt = moments(vals)
    return {
        "n": n, "unit": unit, "mean": m, "sd": s, "se": se,
        "ci95_lo": ci_lo, "ci95_hi": ci_hi,
        "min": min(vals), "q1": q1, "median": med, "q3": q3,
        "max": max(vals), "iqr": q3 - q1, "skewness": skew, "excess_kurtosis": kurt,
    }


def outlier_screen(xs, iqr_mult=1.5, mz_thresh=3.5):
    vals = clean_floats(xs)
    if len(vals) < 4:
        return {"n": len(vals), "iqr_fences": None, "iqr_count": 0, "modified_z_count": 0, "flagged_indices": []}
    q1, q3 = quantile(vals, 0.25), quantile(vals, 0.75)
    lo, hi = q1 - iqr_mult * (q3 - q1), q3 + iqr_mult * (q3 - q1)
    med = quantile(vals, 0.5)
    mad = quantile([abs(v - med) for v in vals], 0.5)
    iqr_idx = [i for i, v in enumerate(vals) if v < lo or v > hi]
    mz_idx = []
    if mad > 0:
        mz_idx = [i for i, v in enumerate(vals) if abs(0.6745 * (v - med) / mad) > mz_thresh]
    return {
        "n": len(vals), "iqr_fences": [lo, hi], "iqr_count": len(iqr_idx),
        "modified_z_count": len(mz_idx), "flagged_indices": sorted(set(iqr_idx) | set(mz_idx)),
        "method": "IQR(%.2f) + modified-Z(%.2f); flag only, never auto-removed" % (iqr_mult, mz_thresh),
    }


# ----------------------------- assumptions -------------------------------

def _anderson_darling_p(xs, seed=20261219, n_sim=2000):
    """Deterministic Monte-Carlo calibrated Anderson-Darling normality p-value."""
    n = len(xs)
    if n < 4:
        return None
    m = mean(xs)
    s = sd(xs)
    if not s or s <= 0:
        return 0.0
    z = sorted((v - m) / s for v in xs)
    z = [min(max(v, -8.0), 8.0) for v in z]

    def stat(sorted_z):
        total = 0.0
        for i, zi in enumerate(sorted_z):
            j = n - 1 - i
            a = norm_cdf(zi)
            b = norm_sf(sorted_z[j])
            total += (2 * i + 1) * (math.log(max(a, 1e-300)) + math.log(max(b, 1e-300)))
        return -n - total / n

    observed = stat(z)
    rng = random.Random(seed)
    extreme = 0
    for _ in range(n_sim):
        sim = sorted(rng.gauss(0.0, 1.0) for _ in range(n))
        if stat(sim) >= observed:
            extreme += 1
    return (extreme + 1) / (n_sim + 1)


def normality_test(xs, seed=20261219, n_sim=2000):
    vals = clean_floats(xs)
    n = len(vals)
    if n < 3:
        return {"method": "not_testable", "n": n, "statistic": None, "p": None,
                "note": "n<3；正态性无法检验"}
    if _sstats is not None and 3 <= n <= 5000:
        try:
            res = _sstats.shapiro(vals)
            return {"method": "shapiro_wilk", "n": n, "statistic": float(res.statistic),
                    "p": float(res.pvalue), "note": "p>=alpha 不证明正态；小样本功效低"}
        except Exception:
            pass
    if n <= 500:
        p = _anderson_darling_p(vals, seed=seed, n_sim=n_sim)
        return {"method": "anderson_darling_mc", "n": n, "statistic": None, "p": p,
                "note": "固定种子 %d、%d 次蒙特卡洛校准；p>=alpha 不证明正态" % (seed, n_sim)}
    # D'Agostino-Pearson K^2 for large samples
    skew, kurt = moments(vals)
    if skew is None:
        return {"method": "not_testable", "n": n, "statistic": None, "p": None, "note": "常数或样本不足"}
    # D'Agostino transformation of skewness (Yeo-Johnson approx)
    beta2 = 3.0 * (n * n + 27 * n - 70) * (n + 1) * (n + 3) / ((n - 2) * (n + 5) * (n + 7) * (n + 9))
    w2 = -1.0 + math.sqrt(2.0 * (beta2 - 1.0))
    delta = 1.0 / math.sqrt(0.5 * math.log(w2))
    alpha = math.sqrt(2.0 / (w2 - 1.0))
    y = skew * math.sqrt((w2 - 1.0) * beta2 / 2.0) * alpha
    z_skew = delta * math.asinh(y / alpha) if w2 > 1.0 else norm_ppf(min(0.999, max(0.001, 0.5 + skew / 6.0)))
    # Excess kurtosis normal approximation
    var_b2 = 24.0 * n * (n - 2) * (n - 3) / ((n + 1) ** 2 * (n + 3) * (n + 5))
    z_kurt = (kurt - 6.0 / (n + 1)) / math.sqrt(max(var_b2, 1e-12))
    k2 = z_skew ** 2 + z_kurt ** 2
    p = chi2_sf(k2, 2)
    return {"method": "dagostino_pearson_k2", "n": n, "statistic": k2, "p": p,
            "note": "大样本偏度/峰度近似；须结合图形与领域判断"}


def levene_brown_forsythe(groups):
    """Brown-Forsythe (median-centered) Levene test."""
    k = len(groups)
    N = sum(len(g) for g in groups)
    if k < 2 or N <= k:
        return {"method": "brown_forsythe_levene", "statistic": None, "p": None, "df": None,
                "note": "样本不足"}
    zs = []
    for g in groups:
        med = quantile(g, 0.5)
        zs.append([abs(v - med) for v in g])
    grand = mean([v for z in zs for v in z])
    num = sum(len(z) * (mean(z) - grand) ** 2 for z in zs)
    den = sum(sum((v - mean(z)) ** 2 for v in z) for z in zs)
    df1, df2 = k - 1, N - k
    if den <= 0:
        return {"method": "brown_forsythe_levene", "statistic": 0.0, "p": 1.0,
                "df": [df1, df2], "note": "组内绝对偏差无变异"}
    F = (num / df1) / (den / df2)
    return {"method": "brown_forsythe_levene", "statistic": F, "p": f_sf(F, df1, df2),
            "df": [df1, df2], "note": "p>=alpha 不证明方差齐"}


# ----------------------------- two-sample tests --------------------------

def student_t(x, y, conf=0.95):
    n1, n2 = len(x), len(y)
    if n1 < 2 or n2 < 2:
        return {"status": "not_testable", "reason": "每组 n>=2 才可检验"}
    m1, m2 = mean(x), mean(y)
    v1, v2 = variance(x), variance(y)
    sp2 = ((n1 - 1) * v1 + (n2 - 1) * v2) / (n1 + n2 - 2)
    if sp2 <= 0:
        return {"status": "not_testable", "reason": "合并方差为 0"}
    se = math.sqrt(sp2 * (1.0 / n1 + 1.0 / n2))
    diff = m1 - m2
    df = n1 + n2 - 2
    t = diff / se
    p = t_sf_two_sided(t, df)
    tc = t_ppf(0.5 + 0.5 * conf, df)
    d = diff / math.sqrt(sp2)
    J = 1.0 - 3.0 / (4.0 * (n1 + n2 - 2) - 1.0)
    return {"status": "ok", "method": "student_t", "statistic": t, "df": df, "p": p,
            "mean_diff": diff, "mean_diff_se": se, "ci": [diff - tc * se, diff + tc * se],
            "cohens_d": d, "hedges_g": J * d, "pooled_sd": math.sqrt(sp2)}


def welch_t(x, y, conf=0.95):
    n1, n2 = len(x), len(y)
    if n1 < 2 or n2 < 2:
        return {"status": "not_testable", "reason": "每组 n>=2 才可检验"}
    m1, m2 = mean(x), mean(y)
    v1, v2 = variance(x), variance(y)
    s1, s2 = v1 / n1, v2 / n2
    if s1 + s2 <= 0:
        return {"status": "not_testable", "reason": "两组方差均为 0"}
    diff = m1 - m2
    se = math.sqrt(s1 + s2)
    df = (s1 + s2) ** 2 / (s1 ** 2 / (n1 - 1) + s2 ** 2 / (n2 - 1))
    t = diff / se
    p = t_sf_two_sided(t, df)
    tc = t_ppf(0.5 + 0.5 * conf, df)
    sp2 = ((n1 - 1) * v1 + (n2 - 1) * v2) / (n1 + n2 - 2)
    d = diff / math.sqrt(sp2) if sp2 > 0 else None
    J = 1.0 - 3.0 / (4.0 * (n1 + n2 - 2) - 1.0) if sp2 > 0 else None
    return {"status": "ok", "method": "welch_t", "statistic": t, "df": df, "p": p,
            "mean_diff": diff, "mean_diff_se": se, "ci": [diff - tc * se, diff + tc * se],
            "cohens_d": d, "hedges_g": J * d if J is not None else None, "pooled_sd": math.sqrt(sp2) if sp2 > 0 else None}


def mann_whitney(x, y):
    n1, n2 = len(x), len(y)
    if n1 < 1 or n2 < 1:
        return {"status": "not_testable", "reason": "空组"}
    if _sstats is not None:
        try:
            res = _sstats.mannwhitneyu(x, y, alternative="two-sided", use_continuity=True, method="asymptotic")
            U = float(res.statistic)
            p = float(res.pvalue)
            return {"status": "ok", "method": "mann_whitney_u", "statistic": U, "p": p,
                    "rank_biserial": 2.0 * U / (n1 * n2) - 1.0, "note": "SciPy 渐近并列校正"}
        except Exception:
            pass
    combined = list(x) + list(y)
    r, tie = ranks_with_ties(combined)
    R1 = sum(r[:n1])
    U1 = R1 - n1 * (n1 + 1) / 2.0
    N = n1 + n2
    mu = n1 * n2 / 2.0
    var = n1 * n2 / 12.0 * ((N + 1) - tie / (N * (N - 1)))
    if var <= 0:
        return {"status": "not_testable", "reason": "所有观测完全相同"}
    z = (abs(U1 - mu) - 0.5) / math.sqrt(var)
    p = 2.0 * norm_sf(max(0.0, z))
    return {"status": "ok", "method": "mann_whitney_u", "statistic": U1, "z": z, "p": p,
            "rank_biserial": 2.0 * U1 / (n1 * n2) - 1.0,
            "note": "tie-corrected normal approximation with continuity correction"}


# ----------------------------- k-sample tests ----------------------------

def one_way_anova(groups):
    k = len(groups)
    N = sum(len(g) for g in groups)
    if k < 2 or any(len(g) < 1 for g in groups) or N <= k:
        return {"status": "not_testable", "reason": "组数或每组样本不足"}
    grand = mean([v for g in groups for v in g])
    ssb = sum(len(g) * (mean(g) - grand) ** 2 for g in groups)
    ssw = sum(sum((v - mean(g)) ** 2 for v in g) for g in groups)
    sst = ssb + ssw
    df1, df2 = k - 1, N - k
    msb, msw = ssb / df1, ssw / df2
    if msw <= 0:
        return {"status": "not_testable", "reason": "组内均方为 0"}
    F = msb / msw
    p = f_sf(F, df1, df2)
    eta2 = ssb / sst if sst > 0 else None
    omega2 = (ssb - df1 * msw) / (sst + msw) if (sst + msw) > 0 else None
    eps2 = (ssb - df1 * msw) / sst if sst > 0 else None
    return {"status": "ok", "method": "anova", "statistic": F, "df": [df1, df2], "p": p,
            "ss_between": ssb, "ss_within": ssw, "ss_total": sst,
            "eta_squared": eta2, "omega_squared": omega2, "epsilon_squared": eps2}


def welch_anova(groups):
    k = len(groups)
    if k < 2 or any(len(g) < 2 for g in groups):
        return {"status": "not_testable", "reason": "Welch ANOVA 要求每组 n>=2"}
    ns = [len(g) for g in groups]
    ms = [mean(g) for g in groups]
    vs = [variance(g) for g in groups]
    ws = [n / v for n, v in zip(ns, vs) if v > 0]
    if len(ws) != k:
        return {"status": "not_testable", "reason": "存在零方差组"}
    W = sum(ws)
    m_bar = sum(w * m for w, m in zip(ws, ms)) / W
    A = sum(w * (m - m_bar) ** 2 for w, m in zip(ws, ms)) / (k - 1)
    B = sum((1.0 - w / W) ** 2 / (n - 1) for w, n in zip(ws, ns))
    F = A / (1.0 + 2.0 * (k - 2) / (k * k - 1) * B)
    df1 = k - 1
    df2 = (k * k - 1) / (3.0 * B)
    p = f_sf(F, df1, df2)
    ssb = sum(n * (m - mean([v for g in groups for v in g])) ** 2 for n, m in zip(ns, ms))
    sst = sum((v - mean([v for g in groups for v in g])) ** 2 for g in groups for v in g)
    return {"status": "ok", "method": "welch_anova", "statistic": F, "df": [df1, df2], "p": p,
            "descriptive_eta_squared": ssb / sst if sst > 0 else None,
            "note": "Welch-Satterthwaite df；eta squared 仅描述性"}


def kruskal_wallis(groups):
    k = len(groups)
    all_v = [v for g in groups for v in g]
    N = len(all_v)
    if k < 2 or N <= k:
        return {"status": "not_testable", "reason": "样本不足"}
    ranks, tie = ranks_with_ties(all_v)
    pos = 0
    H = 0.0
    for g in groups:
        n = len(g)
        R = sum(ranks[pos:pos + n])
        H += R * R / n
        pos += n
    H = 12.0 / (N * (N + 1)) * H - 3.0 * (N + 1)
    denom = 1.0 - tie / (N ** 3 - N)
    if denom <= 0:
        return {"status": "not_testable", "reason": "并列校正退化"}
    H /= denom
    df = k - 1
    p = chi2_sf(H, df)
    eps2 = (H - k + 1) / (N - k) if N > k else None
    return {"status": "ok", "method": "kruskal_wallis", "statistic": H, "df": df, "p": p,
            "epsilon_squared": max(0.0, eps2) if eps2 is not None else None}


# ----------------------------- paired / one-sample -----------------------

def paired_t(x, y, conf=0.95):
    if len(x) != len(y) or len(x) < 2:
        return {"status": "not_testable", "reason": "配对数不足或长度不等"}
    d = [a - b for a, b in zip(x, y)]
    n = len(d)
    m, s = mean(d), sd(d)
    if not s or s <= 0:
        return {"status": "not_testable", "reason": "配对差方差为 0"}
    se = s / math.sqrt(n)
    t = m / se
    df = n - 1
    p = t_sf_two_sided(t, df)
    tc = t_ppf(0.5 + 0.5 * conf, df)
    return {"status": "ok", "method": "paired_t", "statistic": t, "df": df, "p": p,
            "mean_diff": m, "mean_diff_se": se, "ci": [m - tc * se, m + tc * se],
            "cohens_dz": m / s, "n_pairs": n}


def wilcoxon_signed_rank(x, y):
    if len(x) != len(y):
        return {"status": "not_testable", "reason": "配对长度不等"}
    d = [a - b for a, b in zip(x, y) if a - b != 0]
    n = len(d)
    if n < 2:
        return {"status": "not_testable", "reason": "非零配对差不足"}
    r, tie = ranks_with_ties([abs(v) for v in d])
    W_plus = sum(ri for ri, v in zip(r, d) if v > 0)
    N = n
    var = n * (n + 1) * (2 * n + 1) / 24.0 - tie / 48.0
    if var <= 0:
        return {"status": "not_testable", "reason": "方差退化"}
    z = (W_plus - n * (n + 1) / 4.0) / math.sqrt(var)
    p = 2.0 * norm_sf(abs(z))
    return {"status": "ok", "method": "wilcoxon_signed_rank", "statistic": W_plus, "z": z, "p": p,
            "n_nonzero": n, "note": "tie-corrected normal approximation"}


def one_sample_t(x, mu=0.0, conf=0.95):
    vals = clean_floats(x)
    n = len(vals)
    if n < 2:
        return {"status": "not_testable", "reason": "n<2"}
    m, s = mean(vals), sd(vals)
    if not s or s <= 0:
        return {"status": "not_testable", "reason": "方差为 0"}
    se = s / math.sqrt(n)
    t = (m - mu) / se
    df = n - 1
    tc = t_ppf(0.5 + 0.5 * conf, df)
    return {"status": "ok", "method": "one_sample_t", "statistic": t, "df": df,
            "p": t_sf_two_sided(t, df), "mean": m, "mu": mu, "mean_diff": m - mu,
            "ci": [m - tc * se, m + tc * se], "cohens_dz": (m - mu) / s}


# ----------------------------- association / regression ------------------

def pearson(x, y, conf=0.95):
    if len(x) != len(y) or len(x) < 3:
        return {"status": "not_testable", "reason": "配对数不足 3"}
    mx, my = mean(x), mean(y)
    sxy = sum((a - mx) * (b - my) for a, b in zip(x, y))
    sxx = sum((a - mx) ** 2 for a in x)
    syy = sum((b - my) ** 2 for b in y)
    if sxx <= 0 or syy <= 0:
        return {"status": "not_testable", "reason": "常数变量"}
    r = sxy / math.sqrt(sxx * syy)
    r = min(1.0, max(-1.0, r))
    n = len(x)
    df = n - 2
    if abs(r) >= 1.0:
        return {"status": "not_testable", "reason": "完全共线"}
    t = r * math.sqrt(df / (1.0 - r * r))
    p = t_sf_two_sided(t, df)
    z = math.atanh(r)
    se_z = 1.0 / math.sqrt(n - 3)
    zc = norm_ppf(0.5 + 0.5 * conf)
    lo, hi = math.tanh(z - zc * se_z), math.tanh(z + zc * se_z)
    return {"status": "ok", "method": "pearson", "statistic": r, "df": df, "p": p,
            "r": r, "r_squared": r * r, "ci": [lo, hi]}


def spearman(x, y):
    if len(x) != len(y) or len(x) < 3:
        return {"status": "not_testable", "reason": "配对数不足 3"}
    rx, _ = ranks_with_ties(x)
    ry, _ = ranks_with_ties(y)
    return pearson(rx, ry)


def kendall_tau_b(x, y):
    if len(x) != len(y) or len(x) < 3:
        return None
    if _sstats is not None:
        try:
            r = _sstats.kendalltau(x, y)
            return {"method": "kendall_tau_b", "statistic": float(r.statistic), "p": float(r.pvalue)}
        except Exception:
            pass
    return None


def contingency(table):
    """table: list of rows of non-negative counts."""
    R, C = len(table), len(table[0]) if table else 0
    if R < 2 or C < 2 or any(len(row) != C for row in table):
        return {"status": "not_testable", "reason": "列联表需至少 2x2"}
    N = sum(sum(r) for r in table)
    if N <= 0:
        return {"status": "not_testable", "reason": "总频数为 0"}
    rs = [sum(r) for r in table]
    cs = [sum(table[i][j] for i in range(R)) for j in range(C)]
    exp = [[rs[i] * cs[j] / N for j in range(C)] for i in range(R)]
    min_exp = min(v for row in exp for v in row)
    chi2 = sum((table[i][j] - exp[i][j]) ** 2 / exp[i][j]
               for i in range(R) for j in range(C) if exp[i][j] > 0)
    dof = (R - 1) * (C - 1)
    yates = (R == 2 and C == 2)
    if yates:
        chi2_y = sum((max(0.0, abs(table[i][j] - exp[i][j]) - 0.5) ** 2) / exp[i][j]
                     for i in range(2) for j in range(2))
    else:
        chi2_y = None
    method = "chi2_yates" if yates else "pearson_chi2"
    p = chi2_sf(chi2_y if yates else chi2, dof)
    V = math.sqrt(chi2 / (N * min(R - 1, C - 1))) if N > 0 else None
    out = {"status": "ok", "method": method, "statistic": chi2_y if yates else chi2,
           "p": p, "dof": dof, "min_expected": min_exp, "cramers_v": V, "expected": exp}
    if R == 2 and C == 2:
        a, b = table[0]
        c, d = table[1]
        out["odds_ratio"] = (a * d) / (b * c) if b * c > 0 else None
        if out["odds_ratio"] and min(a, b, c, d) >= 1:
            se_log = math.sqrt(1 / a + 1 / b + 1 / c + 1 / d)
            zc = norm_ppf(0.975)
            out["odds_ratio_ci95"] = [math.exp(math.log(out["odds_ratio"]) - zc * se_log),
                                      math.exp(math.log(out["odds_ratio"]) + zc * se_log)]
        if min_exp < 5:
            fp = fisher_exact_2x2(table)
            out["fisher_exact"] = fp
            out["method"] = "fisher_exact"
            out["p"] = fp["p"]
            out["note"] = "最小期望频数 <5，改用 Fisher 精确检验"
    return out


def fisher_exact_2x2(table):
    a, b = table[0]
    c, d = table[1]
    r1, r2 = a + b, c + d
    c1 = a + c
    N = r1 + r2

    def prob(k):
        return math.exp(math.lgamma(r1 + 1) + math.lgamma(r2 + 1) + math.lgamma(c1 + 1)
                        + math.lgamma(N - c1 + 1) - math.lgamma(N + 1)
                        - math.lgamma(k + 1) - math.lgamma(r1 - k + 1)
                        - math.lgamma(c1 - k + 1) - math.lgamma(r2 - c1 + k + 1))

    p_obs = prob(a)
    lo, hi = max(0, c1 - r2), min(r1, c1)
    p = sum(prob(k) for k in range(lo, hi + 1) if prob(k) <= p_obs * (1.0 + 1e-9))
    if _sstats is not None:
        try:
            p = float(_sstats.fisher_exact(table)[1])
        except Exception:
            pass
    return {"method": "fisher_exact", "p": min(1.0, p), "odds_ratio": (a * d) / (b * c) if b * c > 0 else None}


def solve_linear(A, b):
    """Gaussian elimination with partial pivoting."""
    n = len(b)
    M = [list(A[i]) + [b[i]] for i in range(n)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(M[r][col]))
        if abs(M[piv][col]) < 1e-12:
            return None
        M[col], M[piv] = M[piv], M[col]
        pval = M[col][col]
        for j in range(col, n + 1):
            M[col][j] /= pval
        for r in range(n):
            if r == col:
                continue
            f = M[r][col]
            if f == 0:
                continue
            for j in range(col, n + 1):
                M[r][j] -= f * M[col][j]
    return [M[i][n] for i in range(n)]


def ols_multiple(X, y, names, conf=0.95):
    """X includes intercept column already; returns coefficients and diagnostics."""
    n, p = len(y), len(names)
    if n <= p:
        return {"status": "not_testable", "reason": "n <= 参数个数"}
    XtX = [[sum(X[i][j] * X[i][k] for i in range(n)) for k in range(p)] for j in range(p)]
    Xty = [sum(X[i][j] * y[i] for i in range(n)) for j in range(p)]
    beta = solve_linear(XtX, Xty)
    if beta is None:
        return {"status": "not_testable", "reason": "设计矩阵不满秩"}
    yhat = [sum(X[i][j] * beta[j] for j in range(p)) for i in range(n)]
    resid = [y[i] - yhat[i] for i in range(n)]
    my = mean(y)
    sst = sum((v - my) ** 2 for v in y)
    sse = sum(r * r for r in resid)
    ssr = sst - sse
    df_res = n - p
    if df_res <= 0:
        return {"status": "not_testable", "reason": "残差自由度不足"}
    mse = sse / df_res
    try:
        inv = _inverse(XtX)
    except Exception:
        inv = None
    tc = t_ppf(0.5 + 0.5 * conf, df_res)
    coefs = []
    for j in range(p):
        se = math.sqrt(mse * inv[j][j]) if inv else None
        tval = beta[j] / se if se and se > 0 else None
        coefs.append({"term": names[j], "coefficient": beta[j], "std_error": se,
                      "t": tval, "p": t_sf_two_sided(tval, df_res) if tval is not None else None,
                      "ci95": [beta[j] - tc * se, beta[j] + tc * se] if se is not None else None})
    r2 = ssr / sst if sst > 0 else None
    adj = 1.0 - (1.0 - r2) * (n - 1) / df_res if r2 is not None else None
    F = (ssr / (p - 1)) / mse if p > 1 and mse > 0 else None
    return {"status": "ok", "method": "ols_multiple", "coefficients": coefs,
            "n": n, "p": p, "df_residual": df_res,
            "r_squared": r2, "adjusted_r_squared": adj,
            "f_statistic": F, "f_p": f_sf(F, p - 1, df_res) if F is not None else None,
            "cohen_f_squared": r2 / (1.0 - r2) if r2 is not None and r2 < 1 else None,
            "rmse": math.sqrt(mse),
            "residual_normality": normality_test(resid),
            "residuals_summary": describe(resid)}


def _inverse(M):
    n = len(M)
    A = [list(M[i]) + [1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(A[r][col]))
        A[col], A[piv] = A[piv], A[col]
        d = A[col][col]
        if abs(d) < 1e-12:
            raise ValueError("singular")
        for j in range(2 * n):
            A[col][j] /= d
        for r in range(n):
            if r == col:
                continue
            f = A[r][col]
            for j in range(2 * n):
                A[r][j] -= f * A[col][j]
    return [row[n:] for row in A]


# ----------------------------- multiplicity / bootstrap ------------------

def holm(pvals):
    m = len(pvals)
    order = sorted(range(m), key=lambda i: pvals[i] if pvals[i] is not None else 1.0)
    adj = [None] * m
    running = 0.0
    for rank, idx in enumerate(order):
        p = pvals[idx]
        if p is None:
            continue
        running = max(running, min(1.0, p * (m - rank)))
        adj[idx] = running
    return adj


def bh(pvals):
    m = len(pvals)
    order = sorted(range(m), key=lambda i: pvals[i] if pvals[i] is not None else 1.0)
    adj = [None] * m
    running = 1.0
    for rank in range(m - 1, -1, -1):
        idx = order[rank]
        p = pvals[idx]
        if p is None:
            continue
        running = min(running, p * m / (rank + 1))
        adj[idx] = min(1.0, running)
    return adj


def bootstrap_ci(values, stat_fn, n_resamples=999, conf=0.95, seed=20261219):
    vals = list(values)
    n = len(vals)
    if n < 3 or n_resamples < 10:
        return None
    rng = random.Random(seed)
    stats = []
    for _ in range(n_resamples):
        sample = [vals[rng.randrange(n)] for _ in range(n)]
        try:
            v = stat_fn(sample)
            if v is not None and math.isfinite(v):
                stats.append(v)
        except Exception:
            continue
    if len(stats) < max(20, int(0.5 * n_resamples)):
        return None
    stats.sort()
    a = (1.0 - conf) / 2.0
    lo = quantile(stats, a)
    hi = quantile(stats, 1.0 - a)
    return {"lo": lo, "hi": hi, "n_resamples": len(stats), "method": "bootstrap_percentile", "seed": seed}


def hedges_g_ci(x, y, n_resamples=999, conf=0.95, seed=20261219):
    def stat(sample):
        # paired resampling of two independent groups by split index
        n1 = len(x)
        a, b = sample[:n1], sample[n1:]
        v1, v2 = variance(a), variance(b)
        if v1 is None or v2 is None:
            return None
        sp2 = ((len(a) - 1) * v1 + (len(b) - 1) * v2) / (len(a) + len(b) - 2)
        if sp2 <= 0:
            return None
        J = 1.0 - 3.0 / (4.0 * (len(a) + len(b) - 2) - 1.0)
        return J * (mean(a) - mean(b)) / math.sqrt(sp2)
    return bootstrap_ci(list(x) + list(y), stat, n_resamples, conf, seed)
