# -*- coding: utf-8 -*-
"""Forest cover and forest change mapping.

Change codes (raster ``change``):
    0 = stable non-forest
    1 = stable forest
    2 = deforestation (forest -> non-forest)
    3 = degradation (forest kept, index drop beyond threshold)
    4 = reforestation / regrowth (non-forest -> forest)
    5 = stable forest with gain (index increase beyond threshold)
"""

import numpy as np

CHANGE_CODES = {
    0: "Non-forêt stable",
    1: "Forêt stable",
    2: "Déforestation",
    3: "Dégradation",
    4: "Reboisement / regain",
    5: "Forêt en amélioration",
}

CHANGE_COLORS = {
    0: "#e8e2c8",
    1: "#1b7837",
    2: "#d7301f",
    3: "#fd8d3c",
    4: "#41ab5d",
    5: "#78c679",
}


def forest_mask_threshold(index, threshold):
    """Forest (1) / non-forest (0) from an index threshold; NaN stays NaN."""
    idx = np.asarray(index, dtype="float64")
    out = np.where(idx >= threshold, 1.0, 0.0)
    out[np.isnan(idx)] = np.nan
    return out


def forest_mask_from_classes(class_array, forest_codes):
    cls = np.asarray(class_array, dtype="float64")
    out = np.isin(cls, [float(c) for c in forest_codes]).astype("float64")
    out[np.isnan(cls)] = np.nan
    return out


def otsu_threshold(values, bins=256):
    """Otsu threshold on finite values (useful default for NDVI forest/non-forest)."""
    v = np.asarray(values, dtype="float64")
    v = v[np.isfinite(v)]
    if v.size < 10:
        raise ValueError("Trop peu de valeurs pour le seuil d'Otsu.")
    hist, edges = np.histogram(v, bins=bins)
    centers = (edges[:-1] + edges[1:]) / 2.0
    w0 = np.cumsum(hist)
    w1 = w0[-1] - w0
    m = np.cumsum(hist * centers)
    mt = m[-1]
    with np.errstate(divide="ignore", invalid="ignore"):
        mu0 = m / w0
        mu1 = (mt - m) / w1
        between = w0 * w1 * (mu0 - mu1) ** 2
    between[~np.isfinite(between)] = -1
    return float(centers[int(np.argmax(between))])


def detect_change(forest_t1, forest_t2, index_t1=None, index_t2=None, degradation_drop=0.1, gain_rise=0.1):
    """Combine two forest masks (and optionally index values) into change codes.

    ``degradation_drop`` is the index decrease (absolute, e.g. 0.1 NDVI)
    inside stable forest flagged as degradation.
    """
    f1 = np.asarray(forest_t1, dtype="float64")
    f2 = np.asarray(forest_t2, dtype="float64")
    out = np.full(f1.shape, np.nan)
    valid = ~np.isnan(f1) & ~np.isnan(f2)
    out[valid & (f1 == 0) & (f2 == 0)] = 0
    out[valid & (f1 == 1) & (f2 == 1)] = 1
    out[valid & (f1 == 1) & (f2 == 0)] = 2
    out[valid & (f1 == 0) & (f2 == 1)] = 4
    if index_t1 is not None and index_t2 is not None:
        d = np.asarray(index_t2, dtype="float64") - np.asarray(index_t1, dtype="float64")
        stable = valid & (out == 1) & np.isfinite(d)
        out[stable & (d <= -abs(degradation_drop))] = 3
        out[stable & (d >= abs(gain_rise))] = 5
    return out


def index_difference(index_t1, index_t2):
    return np.asarray(index_t2, dtype="float64") - np.asarray(index_t1, dtype="float64")


def transition_matrix(class_t1, class_t2, area_ha, classes=None):
    """Area (ha) of every class-to-class transition.

    Returns (classes, matrix) with matrix[i, j] = area from classes[i] at
    t1 to classes[j] at t2.
    """
    a = np.asarray(class_t1, dtype="float64")
    b = np.asarray(class_t2, dtype="float64")
    area = np.broadcast_to(area_ha, a.shape)
    valid = np.isfinite(a) & np.isfinite(b)
    if classes is None:
        classes = sorted(set(np.unique(a[valid]).astype(int)) | set(np.unique(b[valid]).astype(int)))
    idx = {c: i for i, c in enumerate(classes)}
    m = np.zeros((len(classes), len(classes)))
    av, bv, arv = a[valid].astype(int), b[valid].astype(int), area[valid]
    for ci in classes:
        sel = av == ci
        if not sel.any():
            continue
        for cj in classes:
            s2 = sel & (bv == cj)
            if s2.any():
                m[idx[ci], idx[cj]] = float(arv[s2].sum())
    return classes, m


def area_by_code(codes, area_ha, labels=None):
    """Area (ha) and share (%) of each code."""
    c = np.asarray(codes, dtype="float64")
    area = np.broadcast_to(area_ha, c.shape)
    valid = np.isfinite(c)
    total = float(area[valid].sum())
    rows = []
    for code in sorted(np.unique(c[valid]).astype(int)):
        a = float(area[valid & (c == code)].sum())
        rows.append({
            "code": int(code),
            "label": (labels or {}).get(int(code), str(code)),
            "area_ha": a,
            "percent": a / total * 100.0 if total else 0.0,
        })
    return rows, total


def annual_change_rate(area_t1, area_t2, years):
    """Annual rate of change (Puyravaud 2003): r = (1/(t2-t1)) ln(A2/A1), in %/yr."""
    if area_t1 <= 0 or area_t2 <= 0 or years <= 0:
        return float("nan")
    return 100.0 * np.log(area_t2 / area_t1) / years


def temporal_trend(stack, years):
    """Per-pixel Theil-Sen slope and Mann-Kendall S statistic over a time
    series of index images (shape: n_dates x rows x cols).

    Returns (slope per year, kendall_tau). Pixels with fewer than 3 valid
    dates are NaN. Memory: O(n^2) pairs per pixel, fine for n <= 30.
    """
    s = np.asarray(stack, dtype="float64")
    t = np.asarray(years, dtype="float64")
    n = s.shape[0]
    if n < 3:
        raise ValueError("Au moins trois dates sont nécessaires pour une tendance.")
    slopes = []
    signs = []
    for i in range(n - 1):
        for j in range(i + 1, n):
            dt = t[j] - t[i]
            if dt == 0:
                continue
            d = s[j] - s[i]
            slopes.append(d / dt)
            signs.append(np.sign(d))
    slopes = np.stack(slopes)
    signs = np.stack(signs)
    with np.errstate(all="ignore"):
        slope = np.nanmedian(slopes, axis=0)
        npairs = np.sum(np.isfinite(signs), axis=0)
        tau = np.nansum(signs, axis=0) / np.where(npairs > 0, npairs, np.nan)
    nvalid = np.sum(np.isfinite(s), axis=0)
    slope[nvalid < 3] = np.nan
    tau[nvalid < 3] = np.nan
    return slope, tau
