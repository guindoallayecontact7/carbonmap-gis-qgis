# -*- coding: utf-8 -*-
"""Spatial biomass estimation calibrated on field plots (GeoAI module).

There is no universal relation between a vegetation index and biomass:
the model must be fitted on local plots and validated before use. This
module fits several candidate models, reports cross-validated metrics,
and applies the chosen one to predictor rasters with a per-pixel
uncertainty when the model allows it.

Models
------
linear       AGB = a + b x
exponential  AGB = a exp(b x)            (fitted on ln AGB, bias corrected)
power        AGB = a x^b                 (fitted on ln-ln, bias corrected)
multiple     AGB = a + sum b_i x_i       (ordinary least squares)
rf           Random Forest regression    (scikit-learn), sd of trees as uncertainty
"""

import math

import numpy as np

MODELS = ["linear", "exponential", "power", "multiple", "rf"]
MODEL_LABELS = {
    "linear": "Linéaire (1 prédicteur)",
    "exponential": "Exponentielle (1 prédicteur)",
    "power": "Puissance (1 prédicteur)",
    "multiple": "Régression linéaire multiple",
    "rf": "Forêt aléatoire (scikit-learn)",
}


class FittedModel(object):
    def __init__(self, kind, coef, rse=None, sk_model=None, n_features=1):
        self.kind = kind
        self.coef = coef
        self.rse = rse
        self.sk_model = sk_model
        self.n_features = n_features

    def predict(self, X):
        X = np.atleast_2d(np.asarray(X, dtype="float64"))
        if X.shape[0] == self.n_features and X.shape[1] != self.n_features:
            X = X.T
        k = self.kind
        if k == "linear":
            return self.coef[0] + self.coef[1] * X[:, 0]
        if k == "exponential":
            return math.exp(self.coef[0]) * np.exp(self.coef[1] * X[:, 0]) * math.exp(self.rse ** 2 / 2.0)
        if k == "power":
            with np.errstate(invalid="ignore", divide="ignore"):
                return math.exp(self.coef[0]) * np.power(np.clip(X[:, 0], 1e-9, None), self.coef[1]) * math.exp(self.rse ** 2 / 2.0)
        if k == "multiple":
            return self.coef[0] + X @ np.asarray(self.coef[1:])
        if k == "rf":
            return self.sk_model.predict(X)
        raise ValueError(k)

    def predict_sd(self, X):
        """Per-sample spread of the RF trees (None for other models)."""
        if self.kind != "rf":
            return None
        X = np.atleast_2d(np.asarray(X, dtype="float64"))
        preds = np.stack([t.predict(X) for t in self.sk_model.estimators_])
        return preds.std(axis=0)

    def describe(self):
        k = self.kind
        c = self.coef
        if k == "linear":
            return "AGB = {:.4g} + {:.4g} x".format(c[0], c[1])
        if k == "exponential":
            return "AGB = {:.4g} exp({:.4g} x) (correction de biais incluse : x{:.4f})".format(
                math.exp(c[0]), c[1], math.exp(self.rse ** 2 / 2))
        if k == "power":
            return "AGB = {:.4g} x^{:.4g} (correction de biais incluse : x{:.4f})".format(
                math.exp(c[0]), c[1], math.exp(self.rse ** 2 / 2))
        if k == "multiple":
            return "AGB = {:.4g} + ".format(c[0]) + " + ".join("{:.4g} x{}".format(b, i + 1) for i, b in enumerate(c[1:]))
        if k == "rf":
            return "Forêt aléatoire ({} arbres)".format(len(self.sk_model.estimators_))
        return k


def fit(kind, X, y, n_trees=300, seed=0):
    X = np.atleast_2d(np.asarray(X, dtype="float64"))
    if X.shape[0] != len(y):
        X = X.T
    y = np.asarray(y, dtype="float64")
    if kind in ("linear", "exponential", "power") and X.shape[1] != 1:
        X = X[:, :1]
    x = X[:, 0]
    if kind == "linear":
        b, a = np.polyfit(x, y, 1)
        return FittedModel(kind, [a, b])
    if kind == "exponential":
        ok = y > 0
        b, a = np.polyfit(x[ok], np.log(y[ok]), 1)
        res = np.log(y[ok]) - (a + b * x[ok])
        rse = float(np.sqrt(np.sum(res ** 2) / max(1, ok.sum() - 2)))
        return FittedModel(kind, [a, b], rse)
    if kind == "power":
        ok = (y > 0) & (x > 0)
        b, a = np.polyfit(np.log(x[ok]), np.log(y[ok]), 1)
        res = np.log(y[ok]) - (a + b * np.log(x[ok]))
        rse = float(np.sqrt(np.sum(res ** 2) / max(1, ok.sum() - 2)))
        return FittedModel(kind, [a, b], rse)
    if kind == "multiple":
        A = np.column_stack([np.ones(len(y)), X])
        coef, *_ = np.linalg.lstsq(A, y, rcond=None)
        return FittedModel(kind, coef.tolist(), n_features=X.shape[1])
    if kind == "rf":
        try:
            from sklearn.ensemble import RandomForestRegressor
        except Exception:
            raise RuntimeError("scikit-learn absent : la forêt aléatoire n'est pas disponible.")
        rf = RandomForestRegressor(n_estimators=n_trees, random_state=seed, min_samples_leaf=2, n_jobs=-1)
        rf.fit(X, y)
        return FittedModel(kind, [], sk_model=rf, n_features=X.shape[1])
    raise ValueError("Modèle inconnu : {}".format(kind))


def metrics(y_obs, y_pred):
    y_obs = np.asarray(y_obs, dtype="float64")
    y_pred = np.asarray(y_pred, dtype="float64")
    ok = np.isfinite(y_obs) & np.isfinite(y_pred)
    y_obs, y_pred = y_obs[ok], y_pred[ok]
    if y_obs.size < 2:
        return {"n": int(y_obs.size)}
    res = y_pred - y_obs
    ss_res = float(np.sum(res ** 2))
    ss_tot = float(np.sum((y_obs - y_obs.mean()) ** 2))
    rmse = math.sqrt(ss_res / y_obs.size)
    return {
        "n": int(y_obs.size),
        "r2": 1 - ss_res / ss_tot if ss_tot > 0 else float("nan"),
        "rmse": rmse,
        "rmse_percent": rmse / y_obs.mean() * 100 if y_obs.mean() else float("nan"),
        "bias": float(res.mean()),
        "mae": float(np.abs(res).mean()),
    }


def cross_validate(kind, X, y, k=5, seed=0, n_trees=300):
    """k-fold cross-validation (leave-one-out when n <= k)."""
    X = np.atleast_2d(np.asarray(X, dtype="float64"))
    if X.shape[0] != len(y):
        X = X.T
    y = np.asarray(y, dtype="float64")
    n = y.size
    k = min(k, n)
    rng = np.random.default_rng(seed)
    order = rng.permutation(n)
    folds = np.array_split(order, k)
    pred = np.full(n, np.nan)
    for f in folds:
        train = np.setdiff1d(order, f)
        if train.size < 3:
            continue
        m = fit(kind, X[train], y[train], n_trees=n_trees, seed=seed)
        pred[f] = m.predict(X[f])
    return metrics(y, pred), pred


def compare_models(X, y, kinds=None, k=5, seed=0):
    """Cross-validated comparison; returns list sorted by RMSE."""
    rows = []
    X = np.atleast_2d(np.asarray(X, dtype="float64"))
    if X.shape[0] != len(y):
        X = X.T
    for kind in kinds or MODELS:
        if kind in ("linear", "exponential", "power") and X.shape[1] > 1:
            continue
        if kind == "multiple" and X.shape[1] < 2:
            continue
        try:
            met, _ = cross_validate(kind, X, y, k=k, seed=seed)
        except RuntimeError:
            continue
        met["model"] = kind
        rows.append(met)
    return sorted(rows, key=lambda r: r.get("rmse", float("inf")))


def predict_rasters(model, predictor_arrays, clip_min=0.0, clip_max=None):
    """Apply a model to aligned predictor arrays. Returns (agb, sd or None)."""
    X_full = np.stack([np.asarray(a, dtype="float64") for a in predictor_arrays])
    valid = np.all(np.isfinite(X_full), axis=0)
    X = X_full[:, valid].T
    out = np.full(valid.shape, np.nan)
    sd_out = None
    if X.shape[0]:
        p = model.predict(X)
        p = np.clip(p, clip_min, clip_max if clip_max is not None else None)
        out[valid] = p
        sd = model.predict_sd(X)
        if sd is not None:
            sd_out = np.full(valid.shape, np.nan)
            sd_out[valid] = sd
    return out, sd_out


def extrapolation_mask(predictor_arrays, X_train):
    """1 where a pixel lies outside the range of training predictors
    (the model extrapolates there and should not be trusted)."""
    X_train = np.atleast_2d(np.asarray(X_train, dtype="float64"))
    out = None
    for i, arr in enumerate(predictor_arrays):
        a = np.asarray(arr, dtype="float64")
        lo, hi = np.nanmin(X_train[:, i]), np.nanmax(X_train[:, i])
        m = (a < lo) | (a > hi)
        out = m if out is None else (out | m)
    res = out.astype("float64")
    res[~np.all(np.isfinite(np.stack(predictor_arrays)), axis=0)] = np.nan
    return res
