# -*- coding: utf-8 -*-
"""Multi-criteria analysis and classification into potential levels.

* Criterion normalisation (min-max or user bounds, benefit or cost).
* Weights from direct values or from an AHP pairwise matrix with its
  consistency ratio (Saaty).
* Weighted linear combination with exclusion masks.
* Classification into 5 levels by quantiles, equal intervals, natural
  breaks (Jenks on a sample) or fixed thresholds.
"""

import numpy as np

LEVEL_LABELS = {1: "Très faible", 2: "Faible", 3: "Moyen", 4: "Élevé", 5: "Très élevé"}
LEVEL_COLORS = {1: "#f7fcb9", 2: "#addd8e", 3: "#78c679", 4: "#31a354", 5: "#006837"}
RISK_COLORS = {1: "#ffffb2", 2: "#fecc5c", 3: "#fd8d3c", 4: "#f03b20", 5: "#bd0026"}

RANDOM_INDEX = [0.0, 0.0, 0.58, 0.90, 1.12, 1.24, 1.32, 1.41, 1.45, 1.49]


def normalize(arr, direction="benefit", vmin=None, vmax=None):
    """Scale to 0-1. ``direction`` = 'benefit' (high is good) or 'cost'."""
    a = np.asarray(arr, dtype="float64")
    lo = np.nanpercentile(a, 2) if vmin is None else float(vmin)
    hi = np.nanpercentile(a, 98) if vmax is None else float(vmax)
    if hi == lo:
        out = np.where(np.isnan(a), np.nan, 1.0)
    else:
        out = np.clip((a - lo) / (hi - lo), 0, 1)
    if direction == "cost":
        out = 1.0 - out
    return out


def ahp_weights(matrix):
    """Principal eigenvector weights and consistency ratio (CR).
    CR < 0.10 is the usual acceptance threshold."""
    m = np.asarray(matrix, dtype="float64")
    n = m.shape[0]
    if m.shape != (n, n):
        raise ValueError("La matrice AHP doit être carrée.")
    if not np.allclose(m * m.T, 1.0, atol=1e-6):
        raise ValueError("La matrice AHP doit être réciproque (a_ji = 1 / a_ij).")
    vals, vecs = np.linalg.eig(m)
    k = int(np.argmax(vals.real))
    w = np.abs(vecs[:, k].real)
    w = w / w.sum()
    lam = float(vals[k].real)
    ci = (lam - n) / (n - 1) if n > 1 else 0.0
    ri = RANDOM_INDEX[n - 1] if n <= len(RANDOM_INDEX) else 1.49
    cr = ci / ri if ri > 0 else 0.0
    return w.tolist(), {"lambda_max": lam, "ci": ci, "cr": cr, "consistent": cr < 0.10}


def weighted_overlay(criteria, weights, exclusion=None):
    """Weighted linear combination of normalised criteria (0-1).

    Pixels where any criterion is NaN are NaN; ``exclusion`` (1 = excluded)
    sets the score to 0 (still valid, explicitly unsuitable)."""
    w = np.asarray(weights, dtype="float64")
    if w.sum() <= 0:
        raise ValueError("La somme des poids doit être positive.")
    w = w / w.sum()
    score = None
    for c, wi in zip(criteria, w):
        part = np.asarray(c, dtype="float64") * wi
        score = part if score is None else score + part
    if exclusion is not None:
        ex = np.asarray(exclusion, dtype="float64")
        score = np.where((ex == 1) & np.isfinite(score), 0.0, score)
    return score


def jenks_breaks(values, n_classes=5, sample=1000, seed=0):
    """Fisher-Jenks natural breaks on a random sample (O(n^2 k))."""
    v = np.asarray(values, dtype="float64")
    v = v[np.isfinite(v)]
    if v.size == 0:
        raise ValueError("Aucune valeur pour les seuils naturels.")
    if v.size > sample:
        v = np.random.default_rng(seed).choice(v, sample, replace=False)
    v = np.sort(v)
    n = v.size
    k = min(n_classes, n)
    mat1 = np.zeros((n + 1, k + 1), dtype=int)
    mat2 = np.full((n + 1, k + 1), np.inf)
    mat1[1, 1:] = 1
    mat2[1, 1:] = 0
    for lev in range(2, n + 1):
        s1 = s2 = w = 0.0
        for m in range(1, lev + 1):
            i3 = lev - m + 1
            val = v[i3 - 1]
            s2 += val * val
            s1 += val
            w += 1
            var = s2 - s1 * s1 / w
            i4 = i3 - 1
            if i4 != 0:
                for j in range(2, k + 1):
                    if mat2[lev, j] >= var + mat2[i4, j - 1]:
                        mat1[lev, j] = i3
                        mat2[lev, j] = var + mat2[i4, j - 1]
        mat1[lev, 1] = 1
        mat2[lev, 1] = var
    breaks = [0.0] * (k + 1)
    breaks[k] = v[-1]
    breaks[0] = v[0]
    count = k
    idx = n
    while count >= 2:
        i = int(mat1[idx, count]) - 2
        breaks[count - 1] = v[i]
        idx = int(mat1[idx, count]) - 1
        count -= 1
    return breaks


def class_breaks(values, method="quantile", n_classes=5, thresholds=None):
    """Return the inner break values (n_classes - 1)."""
    v = np.asarray(values, dtype="float64")
    v = v[np.isfinite(v)]
    if method == "fixed":
        if not thresholds or len(thresholds) != n_classes - 1:
            raise ValueError("Il faut {} seuils pour {} classes.".format(n_classes - 1, n_classes))
        return sorted(float(t) for t in thresholds)
    if v.size == 0:
        raise ValueError("Aucune valeur valide à classer.")
    if method == "quantile":
        return np.percentile(v, np.linspace(0, 100, n_classes + 1)[1:-1]).tolist()
    if method == "equal":
        return np.linspace(v.min(), v.max(), n_classes + 1)[1:-1].tolist()
    if method == "jenks":
        return jenks_breaks(v, n_classes)[1:-1]
    raise ValueError("Méthode de classification inconnue : {}".format(method))


def classify(arr, breaks):
    """Levels 1..len(breaks)+1 (NaN preserved)."""
    a = np.asarray(arr, dtype="float64")
    out = np.digitize(a, breaks, right=False).astype("float64") + 1
    out[np.isnan(a)] = np.nan
    return out


def proximity_decay(distance_m, half_distance_m):
    """Exponential decay 0-1: 1 at distance 0, 0.5 at ``half_distance_m``."""
    d = np.asarray(distance_m, dtype="float64")
    return np.exp(-np.log(2) * d / float(half_distance_m))
