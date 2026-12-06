# -*- coding: utf-8 -*-
"""Land cover classification and accuracy assessment.

* Unsupervised: k-means (scikit-learn if present, NumPy fallback).
* Supervised: Random Forest (scikit-learn) or minimum distance (NumPy).
* Accuracy: confusion matrix, overall accuracy, kappa, user's/producer's
  accuracy, and area-adjusted estimates with standard errors
  (Olofsson et al. 2014, Remote Sensing of Environment 148:42-57).
"""

import math

import numpy as np


def has_sklearn():
    try:
        import sklearn  # noqa: F401

        return True
    except Exception:
        return False


def stack_features(arrays):
    """(n_features, rows, cols) -> (pixels, features) + valid mask."""
    st = np.stack([np.asarray(a, dtype="float64") for a in arrays])
    valid = np.all(np.isfinite(st), axis=0)
    X = st[:, valid].T
    return X, valid


def kmeans(X, k, max_iter=100, seed=0, sample=200000):
    """Return labels (0..k-1) for X. Uses scikit-learn when available."""
    rng = np.random.default_rng(seed)
    if has_sklearn():
        from sklearn.cluster import KMeans

        fit_X = X if X.shape[0] <= sample else X[rng.choice(X.shape[0], sample, replace=False)]
        km = KMeans(n_clusters=k, n_init=4, random_state=seed, max_iter=max_iter).fit(fit_X)
        return km.predict(X), km.cluster_centers_
    fit_X = X if X.shape[0] <= sample else X[rng.choice(X.shape[0], sample, replace=False)]
    centers = fit_X[rng.choice(fit_X.shape[0], k, replace=False)]
    for _ in range(max_iter):
        d = ((fit_X[:, None, :] - centers[None, :, :]) ** 2).sum(axis=2)
        lab = d.argmin(axis=1)
        new = np.array([fit_X[lab == i].mean(axis=0) if np.any(lab == i) else centers[i] for i in range(k)])
        if np.allclose(new, centers):
            break
        centers = new
    d = ((X[:, None, :] - centers[None, :, :]) ** 2).sum(axis=2)
    return d.argmin(axis=1), centers


def train_classifier(X, y, method="rf", n_trees=200, seed=0):
    """Train a classifier. Returns an object with ``predict``."""
    if method == "rf":
        if not has_sklearn():
            raise RuntimeError("scikit-learn absent : utiliser la méthode « distance minimale ».")
        from sklearn.ensemble import RandomForestClassifier

        clf = RandomForestClassifier(n_estimators=n_trees, random_state=seed, n_jobs=-1, oob_score=True)
        clf.fit(X, y)
        return clf
    return MinimumDistance().fit(X, y)


class MinimumDistance(object):
    """Minimum distance to class means (standardised features)."""

    def fit(self, X, y):
        self.mu = X.mean(axis=0)
        self.sd = X.std(axis=0)
        self.sd[self.sd == 0] = 1
        Z = (X - self.mu) / self.sd
        self.classes_ = np.unique(y)
        self.centers = np.array([Z[y == c].mean(axis=0) for c in self.classes_])
        return self

    def predict(self, X):
        Z = (X - self.mu) / self.sd
        d = ((Z[:, None, :] - self.centers[None, :, :]) ** 2).sum(axis=2)
        return self.classes_[d.argmin(axis=1)]


def split_train_test(y, test_fraction=0.3, seed=0, groups=None):
    """Stratified split; if ``groups`` (e.g. polygon ids) are given, whole
    groups go to the same side to limit spatial autocorrelation."""
    rng = np.random.default_rng(seed)
    y = np.asarray(y)
    test = np.zeros(y.size, dtype=bool)
    for c in np.unique(y):
        idx = np.where(y == c)[0]
        if groups is not None:
            g = np.unique(np.asarray(groups)[idx])
            rng.shuffle(g)
            ntest = max(1, int(round(len(g) * test_fraction))) if len(g) > 1 else 0
            test_groups = set(g[:ntest])
            test[idx] = np.isin(np.asarray(groups)[idx], list(test_groups))
        else:
            rng.shuffle(idx)
            test[idx[: int(round(idx.size * test_fraction))]] = True
    return ~test, test


def confusion_matrix(ref, pred, classes=None):
    ref = np.asarray(ref)
    pred = np.asarray(pred)
    if classes is None:
        classes = sorted(set(np.unique(ref)) | set(np.unique(pred)))
    idx = {c: i for i, c in enumerate(classes)}
    m = np.zeros((len(classes), len(classes)), dtype="float64")
    for r, p in zip(ref, pred):
        if r in idx and p in idx:
            m[idx[p], idx[r]] += 1  # rows = map (predicted), columns = reference
    return list(classes), m


def accuracy_metrics(matrix):
    """OA, kappa, user's and producer's accuracy, F1 per class.
    Matrix rows = map classes, columns = reference classes."""
    m = np.asarray(matrix, dtype="float64")
    n = m.sum()
    if n == 0:
        return {}
    diag = np.diag(m)
    oa = diag.sum() / n
    pe = (m.sum(axis=0) * m.sum(axis=1)).sum() / (n * n)
    kappa = (oa - pe) / (1 - pe) if pe < 1 else float("nan")
    with np.errstate(divide="ignore", invalid="ignore"):
        ua = diag / m.sum(axis=1)
        pa = diag / m.sum(axis=0)
        f1 = 2 * ua * pa / (ua + pa)
    return {"overall_accuracy": float(oa), "kappa": float(kappa), "users_accuracy": ua.tolist(),
            "producers_accuracy": pa.tolist(), "f1": f1.tolist(), "n": int(n)}


def olofsson_area_estimate(matrix, mapped_area_ha):
    """Area-adjusted estimates (Olofsson et al. 2014, eqs. 9-11).

    ``matrix``: sample counts, rows = map classes, columns = reference.
    ``mapped_area_ha``: mapped area per map class (same order).
    Returns per reference class: area, standard error, 95 % CI, and
    adjusted user's/producer's/overall accuracies.
    """
    n = np.asarray(matrix, dtype="float64")
    A = np.asarray(mapped_area_ha, dtype="float64")
    Atot = A.sum()
    W = A / Atot
    ni = n.sum(axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        p = (W[:, None] * n) / ni[:, None]
    p[~np.isfinite(p)] = 0
    area_prop = p.sum(axis=0)
    with np.errstate(divide="ignore", invalid="ignore"):
        nij_ni = n / ni[:, None]
        var_terms = (W[:, None] ** 2) * nij_ni * (1 - nij_ni) / (ni[:, None] - 1)
    var_terms[~np.isfinite(var_terms)] = 0
    se_prop = np.sqrt(var_terms.sum(axis=0))
    area = area_prop * Atot
    se_area = se_prop * Atot
    oa = float(np.trace(p))
    with np.errstate(divide="ignore", invalid="ignore"):
        ua = np.diag(p) / p.sum(axis=1)
        pa = np.diag(p) / p.sum(axis=0)
    return {
        "area_ha": area.tolist(),
        "se_ha": se_area.tolist(),
        "ci95_ha": (1.96 * se_area).tolist(),
        "overall_accuracy": oa,
        "users_accuracy": ua.tolist(),
        "producers_accuracy": pa.tolist(),
    }


def required_sample_size(mapped_area_ha, expected_ua, target_se_oa=0.01):
    """Total sample size for stratified random sampling (Olofsson 2014 eq. 13):
    n = (sum W_i S_i / S(O))^2, with S_i = sqrt(U_i (1 - U_i))."""
    A = np.asarray(mapped_area_ha, dtype="float64")
    W = A / A.sum()
    U = np.asarray(expected_ua, dtype="float64")
    S = np.sqrt(U * (1 - U))
    return int(math.ceil((np.sum(W * S) / target_se_oa) ** 2))
