# -*- coding: utf-8 -*-
"""Measurement, Reporting and Verification (MRV) calculations.

Everything returned here is an *estimate* produced from maps and field
data. It is not a certified, verified or issued carbon credit; those only
exist after validation and verification by an accredited body under a
standard (Verra VCS, Gold Standard, Article 6, etc.).
"""

import math

from . import carbon

DISCLAIMER = (
    "Estimation géospatiale non certifiée. Ces valeurs ne constituent pas des crédits carbone : "
    "un crédit n'existe qu'après validation, vérification par un organisme accrédité et émission "
    "par un registre selon une méthodologie approuvée.")


IND_LABELS = {
    "periode": "Période",
    "variation_surface_forestiere_ha": "Variation de la surface forestière (ha)",
    "taux_annuel_variation_forestiere_pct": "Taux annuel de variation forestière (%/an)",
    "variation_stock_carbone_tc": "Variation du stock de carbone (t C)",
    "variation_stock_co2e_t": "Variation du stock (t CO2e)",
    "sequestration_nette_annuelle_tco2e": "Séquestration nette annuelle (t CO2e/an)",
    "avancement_objectif_pct": "Avancement de l'objectif carbone (%)",
    "surface_plantee_declaree_ha": "Surface plantée déclarée (ha)",
    "avancement_surface_pct": "Avancement de l'objectif de surface (%)",
    "taux_survie_moyen_pct": "Taux de survie moyen pondéré (%)",
}


def compare_periods(records):
    """Differences between consecutive monitoring records.

    Each record is a dict with at least 'year' and numeric indicators.
    Returns a list of dicts: indicator, from, to, delta, annual_delta.
    """
    recs = sorted(records, key=lambda r: r["year"])
    out = []
    keys = ["forest_area_ha", "carbon_stock_tc", "agb_t", "planted_area_ha", "deforested_area_ha", "degraded_area_ha"]
    for a, b in zip(recs[:-1], recs[1:]):
        years = float(b["year"]) - float(a["year"])
        for k in keys:
            if a.get(k) is None or b.get(k) is None:
                continue
            d = float(b[k]) - float(a[k])
            out.append({
                "indicator": k,
                "year_from": a["year"],
                "year_to": b["year"],
                "value_from": float(a[k]),
                "value_to": float(b[k]),
                "delta": d,
                "annual_delta": d / years if years else None,
                "percent": d / float(a[k]) * 100.0 if float(a[k]) else None,
            })
    return out


def performance_indicators(project, records):
    """Key indicators for a project against its objectives."""
    recs = sorted(records, key=lambda r: r["year"])
    ind = {}
    if not recs:
        return ind
    first, last = recs[0], recs[-1]
    years = float(last["year"]) - float(first["year"])
    ind["periode"] = "{}-{}".format(first["year"], last["year"])
    if first.get("forest_area_ha") and last.get("forest_area_ha") is not None:
        ind["variation_surface_forestiere_ha"] = last["forest_area_ha"] - first["forest_area_ha"]
        if years > 0 and last["forest_area_ha"] > 0:
            ind["taux_annuel_variation_forestiere_pct"] = 100.0 * math.log(last["forest_area_ha"] / first["forest_area_ha"]) / years
    if first.get("carbon_stock_tc") is not None and last.get("carbon_stock_tc") is not None:
        dc = last["carbon_stock_tc"] - first["carbon_stock_tc"]
        ind["variation_stock_carbone_tc"] = dc
        ind["variation_stock_co2e_t"] = float(carbon.carbon_to_co2e(dc))
        if years > 0:
            ind["sequestration_nette_annuelle_tco2e"] = ind["variation_stock_co2e_t"] / years
    target = project.get("target_tco2e")
    if target and ind.get("variation_stock_co2e_t") is not None:
        ind["avancement_objectif_pct"] = ind["variation_stock_co2e_t"] / float(target) * 100.0
    planted = sum(float(i.get("area_ha") or 0) for i in project.get("interventions", []) if i.get("type") in ("plantation", "reboisement", "restauration", "agroforesterie"))
    if planted:
        ind["surface_plantee_declaree_ha"] = planted
    if project.get("target_area_ha") and planted:
        ind["avancement_surface_pct"] = planted / float(project["target_area_ha"]) * 100.0
    surv = [i for i in project.get("interventions", []) if i.get("survival_rate") not in (None, "")]
    if surv:
        w = sum(float(i.get("area_ha") or 1) for i in surv)
        ind["taux_survie_moyen_pct"] = sum(float(i["survival_rate"]) * float(i.get("area_ha") or 1) for i in surv) / w
    return ind


def historical_baseline(deforested_area_ha, reference_years, mean_forest_carbon_tc_ha, post_carbon_tc_ha=0.0):
    """Annual baseline emissions (t CO2e/yr) from a historical reference
    period: mean annual deforestation x (C forest - C after) x 44/12."""
    if reference_years <= 0:
        raise ValueError("Durée de référence invalide.")
    annual_area = float(deforested_area_ha) / float(reference_years)
    return {
        "annual_deforestation_ha": annual_area,
        "emission_factor_tco2e_ha": float(carbon.carbon_to_co2e(mean_forest_carbon_tc_ha - post_carbon_tc_ha)),
        "annual_baseline_tco2e": float(carbon.deforestation_emissions(annual_area, mean_forest_carbon_tc_ha, post_carbon_tc_ha)),
    }


def emission_reductions(baseline_tco2e, project_emissions_tco2e, removals_tco2e=0.0,
                        leakage_rate=0.0, buffer_rate=0.0, uncertainty_percent=0.0,
                        uncertainty_tolerance=0.0):
    """Estimated net emission reductions/removals over a period.

    gross    = baseline - project emissions + removals
    leakage  = leakage_rate x max(0, baseline - project emissions)
    net      = gross - leakage
    adjusted = conservative lower bound given U% (unchanged if U <= tolerance)
    buffer   = buffer_rate x adjusted (non-permanence risk pool)
    estimate = adjusted - buffer
    Rates are fractions (0.1 = 10 %).
    """
    for name, r in (("fuite", leakage_rate), ("tampon", buffer_rate)):
        if not 0 <= r < 1:
            raise ValueError("Le taux de {} doit être compris entre 0 et 1.".format(name))
    avoided = float(baseline_tco2e) - float(project_emissions_tco2e)
    gross = avoided + float(removals_tco2e)
    leakage = float(leakage_rate) * max(0.0, avoided)
    net = gross - leakage
    adjusted = carbon.conservative_value(net, uncertainty_percent, uncertainty_tolerance) if net > 0 else net
    buffer = float(buffer_rate) * adjusted if adjusted > 0 else 0.0
    return {
        "baseline_tco2e": float(baseline_tco2e),
        "project_emissions_tco2e": float(project_emissions_tco2e),
        "removals_tco2e": float(removals_tco2e),
        "avoided_emissions_tco2e": avoided,
        "gross_tco2e": gross,
        "leakage_tco2e": leakage,
        "net_tco2e": net,
        "uncertainty_percent": float(uncertainty_percent),
        "uncertainty_deduction_tco2e": net - adjusted,
        "buffer_tco2e": buffer,
        "estimated_net_tco2e": adjusted - buffer,
        "statut": "estimation non certifiée",
        "avertissement": DISCLAIMER,
    }
