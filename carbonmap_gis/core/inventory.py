# -*- coding: utf-8 -*-
"""Forest inventory processing: tree lists -> plot biomass and carbon.

Input is a table of trees (one row per stem) with at least a plot id and
a DBH. Plot area (ha) comes either from a column or a constant. Trees
below the minimum DBH are excluded. Results are field *measurements*
(with allometric model error), kept separate from satellite *estimates*.
"""

import math

import numpy as np

from . import allometry, carbon


def _t_value(df):
    """Two-sided 95 % Student t quantile (scipy if available)."""
    try:
        from scipy import stats

        return float(stats.t.ppf(0.975, df))
    except Exception:
        table = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306,
                 9: 2.262, 10: 2.228, 15: 2.131, 20: 2.086, 30: 2.042, 60: 2.000}
        keys = sorted(table)
        for k in keys:
            if df <= k:
                return table[k]
        return 1.96


def compute_trees(trees, equation, default_rho=0.58, E=None, custom_expr=None, min_dbh=5.0, hd_model=None):
    """Add AGB (kg) to each tree dict.

    ``trees``: list of dicts with keys plot, dbh, height (opt), rho (opt).
    When the equation needs H and a tree has none, ``hd_model`` (a, b, rse)
    is used if given, otherwise the tree is flagged.
    Returns (trees, warnings).
    """
    warnings = []
    needs_h = equation == "custom" and "H" in allometry.validate_expression(custom_expr or "") or (
        equation in allometry.EQUATIONS and "H" in allometry.EQUATIONS[equation][1])
    D = np.array([_f(t.get("dbh")) for t in trees])
    H = np.array([_f(t.get("height")) for t in trees])
    rho = np.array([_f(t.get("rho")) for t in trees])
    n_rho_default = int(np.isnan(rho).sum())
    rho = np.where(np.isnan(rho), default_rho, rho)
    if n_rho_default:
        warnings.append("{} arbres sans densité de bois : valeur par défaut {} g/cm3.".format(n_rho_default, default_rho))
    if needs_h:
        miss = np.isnan(H)
        if miss.any():
            if hd_model is not None:
                H = np.where(miss, allometry.predict_height(D, *hd_model), H)
                warnings.append("{} hauteurs estimées par le modèle H-D.".format(int(miss.sum())))
            else:
                warnings.append("{} arbres sans hauteur exclus (équation avec hauteur).".format(int(miss.sum())))
    agb = allometry.tree_agb_kg(equation, D, H if needs_h or equation == "custom" else None, rho,
                                E if E is not None else None, custom_expr)
    excluded_small = 0
    for i, t in enumerate(trees):
        d = D[i]
        if np.isnan(d) or d <= 0:
            t["agb_kg"] = None
            t["status"] = "DHP manquant"
        elif d < min_dbh:
            t["agb_kg"] = None
            t["status"] = "sous le diamètre minimal"
            excluded_small += 1
        elif np.isnan(agb[i]):
            t["agb_kg"] = None
            t["status"] = "biomasse non calculable"
        else:
            t["agb_kg"] = float(agb[i])
            t["status"] = "ok"
            t["height_used"] = None if np.isnan(H[i]) else float(H[i])
            t["rho_used"] = float(rho[i])
    if excluded_small:
        warnings.append("{} tiges sous {} cm ignorées.".format(excluded_small, min_dbh))
    big = D[np.isfinite(D)]
    if big.size and big.max() > 300:
        warnings.append("DHP maximum {:.0f} cm : vérifier l'unité (cm attendu).".format(big.max()))
    return trees, warnings


def aggregate_plots(trees, plot_area_ha=None, area_field_values=None, rs_ratio=0.24, cf=0.47):
    """Plot-level AGB, BGB and carbon per hectare.

    ``area_field_values`` maps plot id -> area (ha) and overrides
    ``plot_area_ha``. Returns a list of plot dicts.
    """
    plots = {}
    for t in trees:
        pid = t.get("plot")
        plots.setdefault(pid, {"plot": pid, "n_trees": 0, "agb_kg": 0.0})
        if t.get("agb_kg") is not None:
            plots[pid]["n_trees"] += 1
            plots[pid]["agb_kg"] += t["agb_kg"]
    out = []
    for pid, p in plots.items():
        area = None
        if area_field_values and pid in area_field_values:
            area = area_field_values[pid]
        elif plot_area_ha:
            area = plot_area_ha
        if not area or area <= 0:
            raise ValueError("Surface inconnue pour la placette {}.".format(pid))
        agb_ha = p["agb_kg"] / 1000.0 / area
        bgb_ha = agb_ha * rs_ratio
        c_ha = (agb_ha + bgb_ha) * cf
        out.append({
            "plot": pid,
            "area_ha": area,
            "n_trees": p["n_trees"],
            "density_stems_ha": p["n_trees"] / area,
            "agb_t_ha": agb_ha,
            "bgb_t_ha": bgb_ha,
            "carbon_t_ha": c_ha,
            "co2e_t_ha": float(carbon.carbon_to_co2e(c_ha)),
        })
    return sorted(out, key=lambda r: str(r["plot"]))


def sample_statistics(values):
    """Mean, standard deviation, 95 % CI and U% of plot values (simple
    random sampling)."""
    v = np.asarray([x for x in values if x is not None and np.isfinite(x)], dtype="float64")
    n = v.size
    if n == 0:
        return {"n": 0}
    mean = float(v.mean())
    if n < 2:
        return {"n": 1, "mean": mean, "sd": None, "se": None, "ci95": None, "u_percent": None}
    sd = float(v.std(ddof=1))
    se = sd / math.sqrt(n)
    t = _t_value(n - 1)
    half = t * se
    return {
        "n": n,
        "mean": mean,
        "sd": sd,
        "se": se,
        "ci95": (mean - half, mean + half),
        "u_percent": half / mean * 100.0 if mean else None,
        "cv_percent": sd / mean * 100.0 if mean else None,
    }


def required_plots(cv_percent, target_u_percent, t=2.0):
    """Number of plots for a target precision (simple random sampling):
    n = (t x CV / E)^2."""
    if target_u_percent <= 0:
        raise ValueError("Précision cible invalide.")
    return int(math.ceil((t * cv_percent / target_u_percent) ** 2))


def _f(v):
    if v is None:
        return float("nan")
    try:
        if isinstance(v, str):
            v = v.replace(",", ".").strip()
            if not v:
                return float("nan")
        return float(v)
    except (TypeError, ValueError):
        return float("nan")
