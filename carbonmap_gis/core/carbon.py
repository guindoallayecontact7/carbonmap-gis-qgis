# -*- coding: utf-8 -*-
"""Carbon pools, CO2-equivalent conversions and uncertainty propagation.

Conventions
-----------
* Biomass densities in t of dry matter per hectare (t dm/ha).
* Carbon densities in t C/ha; CO2e in t CO2e.
* A *stock* is the carbon present at a date. A *sequestration* (removal)
  is a stock increase over a period; an *emission* is a stock decrease.
* Nothing computed here is a carbon credit: credits only exist once a
  standard has verified and issued them.

Uncertainties follow IPCC 2006 Vol. 1 chap. 3 (approach 1): U is the
half-width of the 95 % confidence interval as a percentage of the mean.
"""

import math

import numpy as np

from . import params as P


# ------------------------------------------------------------------ pools
def bgb_ratio(agb, ratio):
    """Below-ground biomass with a constant root:shoot ratio."""
    return np.asarray(agb, dtype="float64") * float(ratio)


def bgb_zone(agb, zone, params=None):
    """BGB with IPCC 2006 table 4.4 ratios, using AGB thresholds when the
    zone has them (moist deciduous: 125 t/ha, dry forest: 20 t/ha)."""
    agb = np.asarray(agb, dtype="float64")
    entries = [e for e in P.root_shoot_entries(params) if e["id"] == zone or e["id"].startswith(zone + "_")]
    if not entries:
        raise ValueError("Zone écologique inconnue pour le ratio racines/tiges : {}".format(zone))
    ratio = np.full(agb.shape, np.nan)
    for e in entries:
        lo = -np.inf if e.get("agb_min") is None else e["agb_min"]
        hi = np.inf if e.get("agb_max") is None else e["agb_max"]
        sel = (agb >= lo) & (agb < hi) if e.get("agb_max") is not None else (agb >= lo)
        ratio = np.where(sel & np.isnan(ratio), e["ratio"], ratio)
    return agb * ratio


def bgb_mokany(agb, params=None):
    """BGB = a AGB^b (Mokany et al. 2006)."""
    m = (params or P.load_defaults())["mokany_2006"]
    agb = np.asarray(agb, dtype="float64")
    with np.errstate(invalid="ignore"):
        return m["a"] * np.power(np.clip(agb, 0, None), m["b"])


def biomass_to_carbon(biomass, cf=None, params=None):
    cf = P.carbon_fraction(params) if cf is None else float(cf)
    return np.asarray(biomass, dtype="float64") * cf


def carbon_to_co2e(c, params=None):
    return np.asarray(c, dtype="float64") * P.co2_per_c(params)


def co2e_to_carbon(co2, params=None):
    return np.asarray(co2, dtype="float64") / P.co2_per_c(params)


def soc_tier1(soc_ref, f_lu=1.0, f_mg=1.0, f_i=1.0):
    """IPCC Tier 1 soil organic carbon (0-30 cm): SOC = SOCref x FLU x FMG x FI."""
    return np.asarray(soc_ref, dtype="float64") * float(f_lu) * float(f_mg) * float(f_i)


def soc_from_density(soc_g_per_kg, bulk_density_g_cm3, depth_cm, coarse_fraction=0.0):
    """SOC stock (t C/ha) from concentration and bulk density.

    SOC = OC (g/kg) x BD (g/cm3) x depth (cm) x (1 - coarse fragments) / 10
    """
    oc = np.asarray(soc_g_per_kg, dtype="float64")
    bd = np.asarray(bulk_density_g_cm3, dtype="float64")
    return oc * bd * float(depth_cm) * (1.0 - float(coarse_fraction)) / 10.0


def total_carbon_density(agb, bgb=None, soc=None, deadwood=None, litter=None, cf=None, params=None):
    """Carbon density (t C/ha) of all available pools.

    AGB/BGB/deadwood/litter are biomass (t dm/ha) converted with the carbon
    fraction; SOC is already carbon. Returns a dict of pool arrays and
    'total'. Missing pools are skipped (not counted as zero in metadata).
    """
    pools = {}
    pools["agb_c"] = biomass_to_carbon(agb, cf, params)
    if bgb is not None:
        pools["bgb_c"] = biomass_to_carbon(bgb, cf, params)
    if deadwood is not None:
        pools["deadwood_c"] = biomass_to_carbon(deadwood, cf, params)
    if litter is not None:
        pools["litter_c"] = biomass_to_carbon(litter, cf, params)
    if soc is not None:
        pools["soc_c"] = np.asarray(soc, dtype="float64")
    total = None
    for v in pools.values():
        total = v.copy() if total is None else total + v
    pools["total"] = total
    return pools


def density_to_stock(density_per_ha, pixel_area_ha):
    """Per-pixel stock (t) = density (t/ha) x pixel area (ha)."""
    return np.asarray(density_per_ha, dtype="float64") * pixel_area_ha


def lookup_by_class(class_array, table, default=np.nan):
    """Assign a value per class code, e.g. Tier 1 AGB per land-cover class.

    ``table`` maps class code (int) -> value.
    """
    cls = np.asarray(class_array)
    out = np.full(cls.shape, default, dtype="float64")
    for code, value in table.items():
        if value is None:
            continue
        out[cls == int(code)] = float(value)
    out[np.isnan(cls.astype("float64"))] = np.nan
    return out


# --------------------------------------------------------- stock changes
def stock_difference(c_t1, c_t2, years):
    """Annual stock change (t C/ha/yr) by the stock-difference method.

    Positive = net sequestration, negative = net emission.
    """
    if years <= 0:
        raise ValueError("La durée de la période doit être positive.")
    return (np.asarray(c_t2, dtype="float64") - np.asarray(c_t1, dtype="float64")) / float(years)


def deforestation_emissions(area_ha, c_before, c_after=0.0, params=None):
    """Emissions (t CO2e) = area x (C before - C after) x 44/12."""
    return carbon_to_co2e(np.asarray(area_ha) * (np.asarray(c_before) - np.asarray(c_after)), params)


def sequestration_potential(c_current, c_reference, maturity_years=None):
    """Carbon gap to a reference stock (t C/ha), and annual rate if a
    maturity period is given. Negative gaps (already above reference) are
    set to 0."""
    gap = np.clip(np.asarray(c_reference, dtype="float64") - np.asarray(c_current, dtype="float64"), 0, None)
    if maturity_years:
        return gap, gap / float(maturity_years)
    return gap, None


# ------------------------------------------------------------ uncertainty
def u_product(*u_percent):
    """Combined uncertainty (%) of a product of independent quantities."""
    return math.sqrt(sum(float(u) ** 2 for u in u_percent))


def u_sum(values, u_percent):
    """Combined uncertainty (%) of a sum of independent quantities."""
    values = [float(v) for v in values]
    tot = sum(values)
    if tot == 0:
        return float("nan")
    num = math.sqrt(sum((v * float(u)) ** 2 for v, u in zip(values, u_percent)))
    return num / abs(tot)


def monte_carlo(func, distributions, n=10000, seed=42):
    """Monte Carlo propagation (IPCC approach 2).

    ``distributions`` maps argument name -> (mean, u_percent) for a normal
    distribution with sd = mean x U / 196, or -> ('uniform', low, high).
    Returns dict with mean, median, ci95 bounds and U% (half-width / mean).
    """
    rng = np.random.default_rng(seed)
    samples = {}
    for k, d in distributions.items():
        if isinstance(d, (tuple, list)) and d and d[0] == "uniform":
            samples[k] = rng.uniform(d[1], d[2], n)
        else:
            mean, u = float(d[0]), float(d[1])
            samples[k] = rng.normal(mean, abs(mean) * u / 196.0, n)
    res = np.asarray(func(**samples), dtype="float64")
    lo, hi = np.percentile(res, [2.5, 97.5])
    mean = float(np.mean(res))
    return {
        "mean": mean,
        "median": float(np.median(res)),
        "ci95_low": float(lo),
        "ci95_high": float(hi),
        "u_percent": float((hi - lo) / 2.0 / abs(mean) * 100.0) if mean else float("nan"),
        "n": int(n),
    }


def conservative_value(estimate, u_percent, tolerance_percent=0.0):
    """Conservative estimate for reporting: lower bound of the 95 % CI,
    estimate x (1 - U/100). When U is within ``tolerance_percent`` (a
    threshold some standards apply before discounting) the estimate is
    returned unchanged. The applicable rule must be taken from the
    methodology actually used by the project."""
    u = float(u_percent)
    if u <= float(tolerance_percent):
        return float(estimate)
    return float(estimate) * (1.0 - u / 100.0)
