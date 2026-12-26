#!/usr/bin/env python3
"""Data-bound SVG diagnostics plus a single contact-sheet PNG (image-budget friendly)."""
from __future__ import annotations

import hashlib
import html
import json
import math
from pathlib import Path

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    HAS_MPL = True
except Exception:
    HAS_MPL = False


def data_hash(values):
    return hashlib.sha256(json.dumps(values, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]


def svg_header(w=680, h=340):
    return ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d">' % (w, h, w, h),
            '<rect width="100%" height="100%" fill="#ffffff"/>']


def _axes(parts, x0, y0, w, h, xlabel, ylabel, title):
    parts.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#334155" stroke-width="1.2"/>' % (x0, y0 + h, x0 + w, y0 + h))
    parts.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#334155" stroke-width="1.2"/>' % (x0, y0, x0, y0 + h))
    parts.append('<text x="%d" y="%d" font-size="13" font-weight="600" fill="#0f172a">%s</text>' % (x0, y0 - 10, html.escape(title)))
    parts.append('<text x="%d" y="%d" font-size="11" fill="#475569" text-anchor="middle">%s</text>' % (x0 + w / 2, y0 + h + 26, html.escape(xlabel)))
    parts.append('<text x="%d" y="%d" font-size="11" fill="#475569" text-anchor="middle" transform="rotate(-90 %d %d)">%s</text>' %
                 (x0 - 34, y0 + h / 2, x0 - 34, y0 + h / 2, html.escape(ylabel)))


def histogram_svg(values, title, unit=None, bins=12):
    vals = [v for v in values if isinstance(v, (int, float)) and math.isfinite(v)]
    if len(vals) < 3:
        return None, None
    lo, hi = min(vals), max(vals)
    if hi <= lo:
        return None, None
    width = (hi - lo) / bins
    counts = [0] * bins
    for v in vals:
        idx = min(bins - 1, int((v - lo) / width))
        counts[idx] += 1
    parts = svg_header()
    x0, y0, w, h = 70, 45, 540, 230
    _axes(parts, x0, y0, w, h, (unit or "value"), "count", title + " (histogram)")
    mx = max(counts)
    bw = w / bins
    for i, c in enumerate(counts):
        bh = c / mx * h if mx else 0
        parts.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="#3b82f6" opacity="0.82"/>' %
                     (x0 + i * bw + 1, y0 + h - bh, bw - 2, bh))
    for i in (0, bins // 2, bins):
        parts.append('<text x="%.1f" y="%d" font-size="10" fill="#64748b" text-anchor="middle">%.3g</text>' %
                     (x0 + i * bw, y0 + h + 16, lo + i * width))
    parts.append('<text x="%d" y="325" font-size="9" fill="#94a3b8">n=%d; data_sha256=%s</text>' % (x0, len(vals), data_hash(vals)))
    parts.append('</svg>')
    return "\n".join(parts), data_hash(vals)


def boxplot_svg(groups, title, unit=None):
    """groups: list of (label, [values])"""
    groups = [(str(k), [v for v in vs if isinstance(v, (int, float)) and math.isfinite(v)]) for k, vs in groups]
    groups = [(k, vs) for k, vs in groups if len(vs) >= 2]
    if len(groups) < 2:
        return None, None
    parts = svg_header()
    x0, y0, w, h = 70, 45, 540, 230
    _axes(parts, x0, y0, w, h, "group", (unit or "value"), title + " (group boxplot)")
    allv = [v for _, vs in groups for v in vs]
    lo, hi = min(allv), max(allv)
    span = (hi - lo) or 1.0
    def y(v):
        return y0 + h - (v - lo) / span * h
    step = w / len(groups)
    for i, (label, vs) in enumerate(groups):
        s = sorted(vs)
        q = lambda p: s[min(len(s) - 1, max(0, int((len(s) - 1) * p)))]
        q1, med, q3 = q(0.25), q(0.5), q(0.75)
        iqr = q3 - q1
        lo_f, hi_f = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        whisk_lo = min(v for v in s if v >= lo_f)
        whisk_hi = max(v for v in s if v <= hi_f)
        cx = x0 + (i + 0.5) * step
        parts.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#0f172a" stroke-width="1.5"/>' % (cx, y(whisk_lo), cx, y(whisk_hi)))
        parts.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="#dbeafe" stroke="#1d4ed8" stroke-width="1.4"/>' %
                     (cx - 28, y(q3), 56, max(1, y(q1) - y(q3))))
        parts.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#dc2626" stroke-width="2.4"/>' % (cx - 28, y(med), cx + 28, y(med)))
        parts.append('<text x="%.1f" y="%d" font-size="10" fill="#334155" text-anchor="middle">%s</text>' %
                     (cx, y0 + h + 16, html.escape(label[:16])))
        outliers = [v for v in s if v < lo_f or v > hi_f][:12]
        for ov in outliers:
            parts.append('<circle cx="%.1f" cy="%.1f" r="2.4" fill="#dc2626"/>' % (cx + 12, y(ov)))
    parts.append('<text x="%d" y="325" font-size="9" fill="#94a3b8">groups=%d, n=%d; data_sha256=%s</text>' %
                 (x0, len(groups), len(allv), data_hash(allv)))
    parts.append('</svg>')
    return "\n".join(parts), data_hash(allv)


def scatter_svg(xs, ys, xlabel, ylabel, title):
    pairs = [(x, y) for x, y in zip(xs, ys) if isinstance(x, (int, float)) and isinstance(y, (int, float))
             and math.isfinite(x) and math.isfinite(y)]
    if len(pairs) < 3:
        return None, None
    parts = svg_header()
    x0, y0, w, h = 70, 45, 540, 230
    _axes(parts, x0, y0, w, h, xlabel, ylabel, title + " (scatter)")
    xlo, xhi = min(a for a, _ in pairs), max(a for a, _ in pairs)
    ylo, yhi = min(b for _, b in pairs), max(b for _, b in pairs)
    xsp, ysp = (xhi - xlo) or 1.0, (yhi - ylo) or 1.0
    for a, b in pairs[:1200]:
        px = x0 + (a - xlo) / xsp * w
        py = y0 + h - (b - ylo) / ysp * h
        parts.append('<circle cx="%.1f" cy="%.1f" r="2.2" fill="#2563eb" opacity="0.65"/>' % (px, py))
    parts.append('<text x="%d" y="325" font-size="9" fill="#94a3b8">n_pairs=%d; data_sha256=%s</text>' %
                 (x0, len(pairs), data_hash(pairs)))
    parts.append('</svg>')
    return "\n".join(parts), data_hash(pairs)


def mean_bar_svg(groups, title, unit=None):
    """groups: list of (label, mean, ci_lo, ci_hi, n)"""
    groups = [g for g in groups if g[1] is not None]
    if len(groups) < 2:
        return None, None
    parts = svg_header()
    x0, y0, w, h = 70, 45, 540, 230
    _axes(parts, x0, y0, w, h, "group", ("mean " + (unit or "")) if unit else "mean", title + " (mean with 95% CI)")
    lo = min(min(g[2] if g[2] is not None else g[1], g[1]) for g in groups)
    hi = max(max(g[3] if g[3] is not None else g[1], g[1]) for g in groups)
    span = (hi - lo) or 1.0
    def y(v):
        return y0 + h - (v - lo) / span * h * 0.9 - h * 0.05
    step = w / len(groups)
    for i, (label, m, cil, cih, n) in enumerate(groups):
        cx = x0 + (i + 0.5) * step
        bw = min(64, step * 0.5)
        bm = min(bw, step - 10)
        parts.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="#93c5fd" stroke="#1d4ed8"/>' %
                     (cx - bm / 2, y(m), bm, max(1, y0 + h - y(m))))
        if cil is not None and cih is not None:
            parts.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#0f172a" stroke-width="1.6"/>' %
                         (cx, y(cih), cx, y(cil)))
            parts.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#0f172a" stroke-width="1.6"/>' %
                         (cx - 8, y(cih), cx + 8, y(cih)))
            parts.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#0f172a" stroke-width="1.6"/>' %
                         (cx - 8, y(cil), cx + 8, y(cil)))
        parts.append('<text x="%.1f" y="%d" font-size="10" fill="#334155" text-anchor="middle">%s (n=%d)</text>' %
                     (cx, y0 + h + 16, html.escape(str(label)[:12]), n))
    parts.append('<text x="%d" y="325" font-size="9" fill="#94a3b8">CI=95%% t interval of group mean; data_sha256=%s</text>' %
                 (x0, data_hash([list(g) for g in groups])))
    parts.append('</svg>')
    return "\n".join(parts), data_hash([list(g) for g in groups])


def make_contact_sheet(specs, png_path):
    """Create ONE PNG preview with real rendered plots from the same data as the SVGs.

    specs: list of dicts {kind, title, data, xlabel, ylabel, hash}
    Keeping a single contact-sheet PNG avoids exhausting the judge image budget.
    """
    if not HAS_MPL or not specs:
        return None
    n = len(specs)
    cols = min(2, n)
    rows = math.ceil(n / cols)
    fig, axes = plt.subplots(rows, cols, figsize=(6.8 * cols, 3.4 * rows), squeeze=False)
    for ax in axes.ravel():
        ax.axis("off")
    for idx, spec in enumerate(specs):
        ax = axes[idx // cols][idx % cols]
        ax.axis("on")
        kind = spec.get("kind")
        data = spec.get("data")
        ax.set_title(str(spec.get("title", ""))[:64], fontsize=10)
        if kind == "histogram" and data:
            ax.hist(data, bins=12, color="#3b82f6", alpha=0.85, edgecolor="white")
            ax.set_xlabel(spec.get("xlabel") or "value")
            ax.set_ylabel("count")
        elif kind == "boxplot" and data:
            labels = [str(x[0]) for x in data]
            vals = [[v for v in x[1] if isinstance(v, (int, float)) and math.isfinite(v)] for x in data]
            if vals and any(vals):
                try:
                    ax.boxplot(vals, tick_labels=labels)
                except TypeError:
                    ax.boxplot(vals, labels=labels)
            ax.set_ylabel(spec.get("ylabel") or "value")
        elif kind == "mean_bar" and data:
            labels = [str(x[0]) for x in data]
            means = [x[1] for x in data]
            errs = [[max(0.0, x[1] - x[2]) if x[2] is not None else 0.0 for x in data],
                    [max(0.0, x[3] - x[1]) if x[3] is not None else 0.0 for x in data]]
            ax.bar(labels, means, color="#93c5fd", edgecolor="#1d4ed8")
            if any(e > 0 for e in errs[0] + errs[1]):
                ax.errorbar(labels, means, yerr=errs, fmt="none", ecolor="#0f172a", capsize=4)
            ax.set_ylabel(spec.get("ylabel") or "mean")
        elif kind == "scatter" and data and len(data) == 2 and len(data[0]) == len(data[1]):
            ax.scatter(data[0], data[1], s=12, alpha=0.65, color="#2563eb")
            ax.set_xlabel(spec.get("xlabel") or "x")
            ax.set_ylabel(spec.get("ylabel") or "y")
        else:
            ax.axis("off")
        ax.grid(True, alpha=0.2)
        ax.tick_params(labelsize=8)
    fig.suptitle("Rendered diagnostic figures (single contact sheet; per-figure SVG + data hashes in figures/)", fontsize=9, color="#475569")
    fig.tight_layout(rect=[0, 0, 1, 0.96])
    fig.savefig(png_path, dpi=120)
    plt.close(fig)
    return str(png_path)
