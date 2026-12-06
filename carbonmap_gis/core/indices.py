# -*- coding: utf-8 -*-
"""Spectral vegetation indices and sensor band presets.

Indices are computed on surface reflectance (0-1). Each sensor preset
gives the reflectance scale/offset and the default position of each
spectral role in a stacked raster; the user can override positions.
"""

import numpy as np

# Spectral roles used by the indices.
ROLES = ("blue", "green", "red", "nir", "swir1", "swir2")

# Scale/offset convert stored digital numbers to reflectance.
# - Sentinel-2 L2A, processing baseline >= 04.00 (25 Jan 2022):
#   reflectance = (DN - 1000) / 10000 ; before that DN / 10000.
# - Landsat 8/9 Collection 2 Level-2: reflectance = DN * 0.0000275 - 0.2.
SENSORS = {
    "sentinel2_l2a": {
        "label": "Sentinel-2 L2A (B2,B3,B4,B8,B11,B12 empilées, baseline >= 04.00)",
        "scale": 0.0001,
        "offset": -0.1,
        "bands": {"blue": 1, "green": 2, "red": 3, "nir": 4, "swir1": 5, "swir2": 6},
        "resolution_m": 10,
    },
    "sentinel2_l2a_old": {
        "label": "Sentinel-2 L2A sans décalage (avant 2022, ou téléchargée par CARBONMAP via Earth Search)",
        "scale": 0.0001,
        "offset": 0.0,
        "bands": {"blue": 1, "green": 2, "red": 3, "nir": 4, "swir1": 5, "swir2": 6},
        "resolution_m": 10,
    },
    "sentinel2_full": {
        "label": "Sentinel-2 L2A 12 bandes (B1..B12 sans B10, ordre SAFE)",
        "scale": 0.0001,
        "offset": -0.1,
        "bands": {"blue": 2, "green": 3, "red": 4, "nir": 8, "swir1": 11, "swir2": 12},
        "resolution_m": 10,
    },
    "landsat_c2l2": {
        "label": "Landsat 8/9 C2 L2 (SR_B2..SR_B7 empilées)",
        "scale": 0.0000275,
        "offset": -0.2,
        "bands": {"blue": 1, "green": 2, "red": 3, "nir": 4, "swir1": 5, "swir2": 6},
        "resolution_m": 30,
    },
    "reflectance": {
        "label": "Réflectance déjà en 0-1 (B,G,R,PIR,SWIR1,SWIR2)",
        "scale": 1.0,
        "offset": 0.0,
        "bands": {"blue": 1, "green": 2, "red": 3, "nir": 4, "swir1": 5, "swir2": 6},
        "resolution_m": None,
    },
}

SENSOR_KEYS = list(SENSORS.keys())

# name -> (required roles, description, formula)
INDICES = {
    "NDVI": (("nir", "red"), "Normalized Difference Vegetation Index", "(PIR - R) / (PIR + R)"),
    "EVI": (("nir", "red", "blue"), "Enhanced Vegetation Index", "2.5 (PIR - R) / (PIR + 6 R - 7.5 B + 1)"),
    "EVI2": (("nir", "red"), "EVI à deux bandes", "2.5 (PIR - R) / (PIR + 2.4 R + 1)"),
    "SAVI": (("nir", "red"), "Soil Adjusted Vegetation Index (L = 0.5)", "1.5 (PIR - R) / (PIR + R + 0.5)"),
    "MSAVI": (("nir", "red"), "Modified SAVI (Qi et al. 1994)", "(2 PIR + 1 - sqrt((2 PIR + 1)^2 - 8 (PIR - R))) / 2"),
    "GNDVI": (("nir", "green"), "Green NDVI", "(PIR - V) / (PIR + V)"),
    "NDMI": (("nir", "swir1"), "Normalized Difference Moisture Index", "(PIR - SWIR1) / (PIR + SWIR1)"),
    "NBR": (("nir", "swir2"), "Normalized Burn Ratio", "(PIR - SWIR2) / (PIR + SWIR2)"),
    "NDWI": (("green", "nir"), "Normalized Difference Water Index (McFeeters)", "(V - PIR) / (V + PIR)"),
    "BSI": (("swir1", "red", "nir", "blue"), "Bare Soil Index", "((SWIR1 + R) - (PIR + B)) / ((SWIR1 + R) + (PIR + B))"),
}

INDEX_NAMES = list(INDICES.keys())


def _safe_ratio(num, den):
    with np.errstate(divide="ignore", invalid="ignore"):
        out = num / den
    out[~np.isfinite(out)] = np.nan
    return out


def compute_index(name, bands, savi_l=0.5):
    """Compute an index from a dict of reflectance arrays keyed by role.

    Values are clipped to physically meaningful ranges ([-1, 1] for
    normalized differences, [-1, 2.5] for EVI) to suppress artefacts on
    clouds or saturated pixels.
    """
    name = name.upper()
    if name not in INDICES:
        raise ValueError("Indice inconnu : {}".format(name))
    missing = [r for r in INDICES[name][0] if r not in bands or bands[r] is None]
    if missing:
        raise ValueError("Bandes manquantes pour {} : {}".format(name, ", ".join(missing)))
    b = {k: np.asarray(v, dtype="float64") for k, v in bands.items() if v is not None}
    if name == "NDVI":
        out = _safe_ratio(b["nir"] - b["red"], b["nir"] + b["red"])
        lo, hi = -1.0, 1.0
    elif name == "EVI":
        out = 2.5 * _safe_ratio(b["nir"] - b["red"], b["nir"] + 6.0 * b["red"] - 7.5 * b["blue"] + 1.0)
        lo, hi = -1.0, 2.5
    elif name == "EVI2":
        out = 2.5 * _safe_ratio(b["nir"] - b["red"], b["nir"] + 2.4 * b["red"] + 1.0)
        lo, hi = -1.0, 2.5
    elif name == "SAVI":
        out = (1.0 + savi_l) * _safe_ratio(b["nir"] - b["red"], b["nir"] + b["red"] + savi_l)
        lo, hi = -1.5, 1.5
    elif name == "MSAVI":
        t = 2.0 * b["nir"] + 1.0
        with np.errstate(invalid="ignore"):
            out = (t - np.sqrt(np.clip(t * t - 8.0 * (b["nir"] - b["red"]), 0, None))) / 2.0
        lo, hi = -1.0, 1.0
    elif name == "GNDVI":
        out = _safe_ratio(b["nir"] - b["green"], b["nir"] + b["green"])
        lo, hi = -1.0, 1.0
    elif name == "NDMI":
        out = _safe_ratio(b["nir"] - b["swir1"], b["nir"] + b["swir1"])
        lo, hi = -1.0, 1.0
    elif name == "NBR":
        out = _safe_ratio(b["nir"] - b["swir2"], b["nir"] + b["swir2"])
        lo, hi = -1.0, 1.0
    elif name == "NDWI":
        out = _safe_ratio(b["green"] - b["nir"], b["green"] + b["nir"])
        lo, hi = -1.0, 1.0
    elif name == "BSI":
        a = b["swir1"] + b["red"]
        c = b["nir"] + b["blue"]
        out = _safe_ratio(a - c, a + c)
        lo, hi = -1.0, 1.0
    out = np.where(np.isnan(out), np.nan, np.clip(out, lo, hi))
    return out


def required_roles(index_names):
    roles = set()
    for n in index_names:
        roles.update(INDICES[n.upper()][0])
    return [r for r in ROLES if r in roles]


def load_reflectance(path, sensor, band_overrides=None, roles=None):
    """Read the bands needed for ``roles`` from a stacked raster.

    Returns (dict role -> Grid, reference Grid).
    """
    from . import raster_io

    preset = SENSORS[sensor]
    mapping = dict(preset["bands"])
    if band_overrides:
        mapping.update({k: int(v) for k, v in band_overrides.items() if v})
    n = raster_io.band_count(path)
    roles = roles or list(ROLES)
    grids = {}
    for r in roles:
        idx = mapping.get(r)
        if idx is None or idx > n:
            continue
        g = raster_io.read_band(path, idx, preset["scale"], preset["offset"])
        grids[r] = g
    if not grids:
        raise ValueError("Aucune bande lisible : vérifier le capteur et l'ordre des bandes.")
    ref = next(iter(grids.values()))
    return grids, ref


def reflectance_sanity(grids):
    """Return warnings when reflectance values look badly scaled."""
    warnings = []
    for role, g in grids.items():
        v = g.data[~np.isnan(g.data)]
        if v.size == 0:
            warnings.append("Bande {} entièrement vide.".format(role))
            continue
        med = float(np.median(v))
        if med > 1.5:
            warnings.append(
                "Bande {} : médiane {:.1f}, valeurs non converties en réflectance "
                "(vérifier le capteur choisi).".format(role, med))
        if med < -0.05:
            warnings.append("Bande {} : médiane négative ({:.3f}), offset probablement erroné.".format(role, med))
    return warnings
