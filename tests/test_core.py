# -*- coding: utf-8 -*-
"""Tests scientifiques du cœur de calcul (sans QGIS).

Lancement : python-qgis-ltr tests/test_core.py   (ou pytest tests/test_core.py)
Chaque test compare un résultat à une valeur calculée à la main ou à une
propriété mathématique connue.
"""

import math
import os
import sys
import tempfile

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from carbonmap_gis.core import (allometry, biomass_model, carbon, change, classification,  # noqa: E402
                                indices, inventory, mcda, mrv, params, project, provenance,
                                raster_io, reporting, zonal, connectors, quality)
from osgeo import gdal, ogr, osr  # noqa: E402


def close(a, b, rel=1e-6, abs_=1e-9):
    return abs(a - b) <= max(abs_, rel * max(abs(a), abs(b)))


# ------------------------------------------------------------- indices
def test_ndvi_values():
    b = {"nir": np.array([0.5, 0.3, 0.0]), "red": np.array([0.1, 0.3, 0.0])}
    r = indices.compute_index("NDVI", b)
    assert close(r[0], 0.4 / 0.6)
    assert r[1] == 0
    assert np.isnan(r[2])  # 0/0 -> NaN


def test_evi_savi():
    b = {"nir": np.array([0.4]), "red": np.array([0.05]), "blue": np.array([0.03])}
    evi = indices.compute_index("EVI", b)[0]
    assert close(evi, 2.5 * 0.35 / (0.4 + 0.3 - 0.225 + 1))
    savi = indices.compute_index("SAVI", b)[0]
    assert close(savi, 1.5 * 0.35 / (0.45 + 0.5))


def test_index_missing_band():
    try:
        indices.compute_index("NBR", {"nir": np.ones(2)})
    except ValueError as e:
        assert "swir2" in str(e)
    else:
        raise AssertionError("bande manquante non détectée")


# ----------------------------------------------------------- allometry
def test_chave2014_eq4():
    # D = 30 cm, H = 20 m, rho = 0.6 -> 0.0673 * (0.6*900*20)^0.976
    v = float(allometry.chave2014_eq4(30, 20, 0.6))
    assert close(v, 0.0673 * (10800.0 ** 0.976))
    assert 570 < v < 590  # 0.0673 x 10800^0.976 = 581 kg


def test_chave2014_eq7():
    v = float(allometry.chave2014_eq7(30, 0.6, 0.0))
    ln = math.log(30)
    assert close(v, math.exp(-1.803 + 0.976 * math.log(0.6) + 2.673 * ln - 0.0299 * ln * ln))


def test_custom_equation_and_security():
    v = allometry.evaluate_expression("0.0673*(rho*D^2*H)^0.976", D=30, H=20, rho=0.6)
    assert close(float(v), float(allometry.chave2014_eq4(30, 20, 0.6)))
    for bad in ("__import__('os')", "D.real", "open('x')", "[1,2]", "lambda: 1"):
        try:
            allometry.validate_expression(bad)
        except allometry.EquationError:
            continue
        raise AssertionError("expression dangereuse acceptée : " + bad)


def test_height_model():
    D = np.array([10, 15, 20, 30, 40, 50, 60.0])
    H = 3.0 * D ** 0.6
    a, b, rse, n = allometry.fit_height_diameter(D, H)
    assert close(b, 0.6, rel=1e-6) and close(math.exp(a), 3.0, rel=1e-6) and rse < 1e-8


# -------------------------------------------------------------- carbon
def test_carbon_conversions():
    assert close(float(carbon.biomass_to_carbon(100)), 47.0)
    assert close(float(carbon.carbon_to_co2e(12)), 44.0)
    assert close(float(carbon.co2e_to_carbon(44)), 12.0)


def test_bgb_zone_thresholds():
    agb = np.array([10.0, 50.0])
    bgb = carbon.bgb_zone(agb, "tropical_dry")
    assert close(bgb[0], 10 * 0.56) and close(bgb[1], 50 * 0.28)
    bgb2 = carbon.bgb_zone(np.array([100.0, 200.0]), "tropical_moist_deciduous")
    assert close(bgb2[0], 20.0) and close(bgb2[1], 48.0)


def test_soc_and_total():
    assert close(float(carbon.soc_tier1(40, 0.8, 1.0, 1.1)), 35.2)
    assert close(float(carbon.soc_from_density(10, 1.3, 30)), 39.0)
    pools = carbon.total_carbon_density(np.array([100.0]), np.array([24.0]), np.array([30.0]))
    assert close(pools["total"][0], 124 * 0.47 + 30)


def test_uncertainty():
    assert close(carbon.u_product(10, 20), math.sqrt(500))
    assert close(carbon.u_sum([100, 100], [10, 10]), math.sqrt(2) * 1000 / 200)
    mc = carbon.monte_carlo(lambda a, b: a * b, {"a": (100, 10), "b": (2, 0)}, n=20000)
    assert close(mc["mean"], 200, rel=0.01)
    assert 8.5 < mc["u_percent"] < 11.5
    assert close(carbon.conservative_value(100, 20), 80)
    assert carbon.conservative_value(100, 8, tolerance_percent=10) == 100


def test_deforestation_emissions():
    e = float(carbon.deforestation_emissions(10, 60, 5))
    assert close(e, 10 * 55 * 44 / 12)


# -------------------------------------------------------------- change
def test_change_codes():
    f1 = np.array([1, 1, 0, 0, 1, np.nan])
    f2 = np.array([1, 0, 1, 0, 1, 1])
    i1 = np.array([0.8, 0.8, 0.2, 0.2, 0.8, 0.5])
    i2 = np.array([0.6, 0.2, 0.7, 0.2, 0.8, 0.5])
    c = change.detect_change(f1, f2, i1, i2, 0.1)
    assert list(c[:5]) == [3, 2, 4, 0, 1] and np.isnan(c[5])


def test_otsu_bimodal():
    rng = np.random.default_rng(1)
    v = np.concatenate([rng.normal(0.2, 0.05, 5000), rng.normal(0.75, 0.05, 5000)])
    t = change.otsu_threshold(v)
    assert 0.35 < t < 0.6


def test_transition_matrix_area():
    a = np.array([[1, 1], [0, 0]], dtype=float)
    b = np.array([[1, 0], [0, 1]], dtype=float)
    cls, m = change.transition_matrix(a, b, 0.04)
    assert cls == [0, 1]
    assert close(m.sum(), 0.16) and close(m[1, 0], 0.04) and close(m[0, 1], 0.04)


def test_trend():
    years = [2018, 2019, 2020, 2021, 2022]
    stack = np.array([np.full((2, 2), 0.5 + 0.02 * i) for i in range(5)])
    slope, tau = change.temporal_trend(stack, years)
    assert np.allclose(slope, 0.02) and np.allclose(tau, 1.0)


def test_puyravaud():
    r = change.annual_change_rate(1000, 900, 10)
    assert close(r, 100 * math.log(0.9) / 10)


# ------------------------------------------------------ classification
def test_accuracy_and_olofsson():
    # Matrice et surfaces d'exemple (lignes = carte, colonnes = référence)
    m = np.array([[66, 0, 1, 2], [0, 55, 0, 1], [5, 8, 153, 9], [4, 12, 11, 313]], dtype=float)
    A = np.array([200000, 150000, 3200000, 6450000], dtype=float) * 0.09  # pixels Landsat -> ha
    met = classification.accuracy_metrics(m)
    assert 0 < met["kappa"] < met["overall_accuracy"] <= 1
    est = classification.olofsson_area_estimate(m, A)
    assert close(sum(est["area_ha"]), A.sum())  # les surfaces ajustées conservent le total
    assert all(s >= 0 for s in est["se_ha"])
    n = classification.required_sample_size(A, [0.7, 0.6, 0.9, 0.95], 0.01)
    assert n > 100


def test_classifiers():
    rng = np.random.default_rng(0)
    X = np.vstack([rng.normal(0, 0.1, (100, 2)), rng.normal(1, 0.1, (100, 2))])
    y = np.array([1] * 100 + [2] * 100)
    md = classification.train_classifier(X, y, "md")
    assert (md.predict(X) == y).mean() > 0.98
    lab, _ = classification.kmeans(X, 2)
    agree = max((lab == (y - 1)).mean(), (lab != (y - 1)).mean())
    assert agree > 0.98
    if classification.has_sklearn():
        rf = classification.train_classifier(X, y, "rf", 50)
        assert (rf.predict(X) == y).mean() > 0.98


# -------------------------------------------------------- biomass model
def test_biomass_models():
    rng = np.random.default_rng(3)
    x = rng.uniform(0.2, 0.9, 60)
    y = 15 * np.exp(3.0 * x) * np.exp(rng.normal(0, 0.1, 60))
    m = biomass_model.fit("exponential", x.reshape(-1, 1), y)
    assert close(m.coef[1], 3.0, rel=0.1)
    met, _ = biomass_model.cross_validate("exponential", x.reshape(-1, 1), y, k=5)
    assert met["r2"] > 0.9
    rows = biomass_model.compare_models(x.reshape(-1, 1), y, ["linear", "exponential", "power"])
    assert rows[0]["model"] == "exponential"
    agb, sd = biomass_model.predict_rasters(m, [np.array([[0.5, np.nan]])])
    assert np.isfinite(agb[0, 0]) and np.isnan(agb[0, 1])


# ---------------------------------------------------------------- mcda
def test_ahp():
    w, cons = mcda.ahp_weights([[1, 2, 4], [0.5, 1, 2], [0.25, 0.5, 1]])
    assert close(w[0], 4 / 7, rel=1e-6) and cons["cr"] < 1e-6
    _, bad = mcda.ahp_weights([[1, 9, 1 / 9], [1 / 9, 1, 9], [9, 1 / 9, 1]])
    assert not bad["consistent"]


def test_classify_levels():
    v = np.arange(100, dtype=float)
    br = mcda.class_breaks(v, "quantile", 5)
    lv = mcda.classify(v, br)
    assert set(np.unique(lv)) == {1, 2, 3, 4, 5}
    assert all(np.sum(lv == k) == 20 for k in range(1, 6))
    jb = mcda.jenks_breaks(np.array([1, 2, 3, 20, 21, 22, 50, 51, 52.0]), 3)
    assert jb[1] == 3 and jb[2] == 22


def test_weighted_overlay():
    s = mcda.weighted_overlay([np.array([1.0, 0.0]), np.array([0.0, 1.0])], [3, 1], np.array([0, 1]))
    assert close(s[0], 0.75) and s[1] == 0


# ----------------------------------------------------------- inventory
def test_inventory_chain():
    trees = [{"plot": "P1", "dbh": 30, "height": 20, "rho": 0.6},
             {"plot": "P1", "dbh": 3, "height": 4, "rho": 0.6},
             {"plot": "P2", "dbh": "25,5", "height": "", "rho": ""}]
    hd = (math.log(2.0), 0.8, 0.0)
    t, warn = inventory.compute_trees(trees, "chave2014_h", 0.58, min_dbh=5, hd_model=hd)
    assert t[1]["agb_kg"] is None and t[0]["status"] == "ok"
    assert close(t[2]["height_used"], 2.0 * 25.5 ** 0.8)
    plots = inventory.aggregate_plots(t, plot_area_ha=0.1, rs_ratio=0.24)
    p1 = [p for p in plots if p["plot"] == "P1"][0]
    assert close(p1["agb_t_ha"], t[0]["agb_kg"] / 1000 / 0.1)
    st = inventory.sample_statistics([100, 120, 80, 110, 90])
    assert close(st["mean"], 100) and st["u_percent"] > 0
    assert inventory.required_plots(30, 10) == 36


# ------------------------------------------------------------------ MRV
def test_emission_reductions():
    r = mrv.emission_reductions(10000, 4000, 1000, leakage_rate=0.1, buffer_rate=0.2, uncertainty_percent=10)
    assert close(r["gross_tco2e"], 7000)
    assert close(r["leakage_tco2e"], 600)
    assert close(r["net_tco2e"], 6400)
    assert close(r["estimated_net_tco2e"], 6400 * 0.9 * 0.8)
    assert r["statut"] == "estimation non certifiée"


def test_baseline_and_indicators():
    b = mrv.historical_baseline(100, 10, 50)
    assert close(b["annual_baseline_tco2e"], 10 * 50 * 44 / 12)
    p = project.new_project("Test", target_tco2e=1000, target_area_ha=100)
    project.add_intervention(p, "2024-06-01", "plantation", 40, survival_rate=80)
    recs = [{"year": 2020, "forest_area_ha": 1000, "carbon_stock_tc": 50000},
            {"year": 2024, "forest_area_ha": 1040, "carbon_stock_tc": 50120}]
    ind = mrv.performance_indicators(p, recs)
    assert close(ind["variation_stock_co2e_t"], 120 * 44 / 12)
    assert close(ind["avancement_surface_pct"], 40)
    cmp_ = mrv.compare_periods(recs)
    assert any(c["indicator"] == "forest_area_ha" and c["delta"] == 40 for c in cmp_)


# -------------------------------------------------------------- rasters
def _utm_grid(arr, res=20.0):
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(32630)
    return raster_io.Grid(arr.astype(float), (500000, res, 0, 1400000, 0, -res), srs.ExportToWkt())


def test_pixel_area():
    g = _utm_grid(np.zeros((3, 3)))
    assert close(g.pixel_area_ha(), 0.04)
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)
    gg = raster_io.Grid(np.zeros((1, 1)), (0, 1, 0, 1, 0, -1), srs.ExportToWkt())
    # 1° x 1° à l'équateur : environ 1 236 600 ha
    assert 1.22e6 < float(gg.pixel_area_ha()[0, 0]) < 1.25e6


def test_raster_roundtrip_and_zonal():
    tmp = tempfile.mkdtemp()
    g = _utm_grid(np.arange(100, dtype=float).reshape(10, 10))
    g.data[0, 0] = np.nan
    p = raster_io.write_grid(g, os.path.join(tmp, "a.tif"))
    r = raster_io.read_band(p)
    assert np.isnan(r.data[0, 0]) and r.data[9, 9] == 99
    # polygone couvrant la moitié gauche
    vp = os.path.join(tmp, "z.gpkg")
    ds = ogr.GetDriverByName("GPKG").CreateDataSource(vp)
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(32630)
    lyr = ds.CreateLayer("z", srs, ogr.wkbPolygon)
    lyr.CreateField(ogr.FieldDefn("nom", ogr.OFTString))
    f = ogr.Feature(lyr.GetLayerDefn())
    f.SetField("nom", "gauche")
    f.SetGeometry(ogr.CreateGeometryFromWkt("POLYGON((500000 1400000,500100 1400000,500100 1399800,500000 1399800,500000 1400000))"))
    lyr.CreateFeature(f)
    ds = None
    idx, attrs = zonal.zone_index_grid(vp, r)
    rows = zonal.zonal_stats(r, idx, len(attrs))
    assert attrs[0]["nom"] == "gauche"
    assert rows[0]["pixels"] == 49 and close(rows[0]["area_ha"], 2.0)
    expected = sum(v for i in range(10) for j in range(5) for v in [i * 10 + j] if (i, j) != (0, 0)) * 0.04
    assert close(rows[0]["total"], expected)
    prox = zonal.proximity(r.like((r.data == 55).astype(float)))
    assert prox.data[5, 5] == 0 and close(prox.data[5, 7], 40.0)


def test_sieve_and_align():
    arr = np.zeros((20, 20))
    arr[5:15, 5:15] = 1
    arr[0, 0] = 1  # pixel isolé
    g = _utm_grid(arr)
    s = raster_io.sieve(g, 4)
    assert s.data[0, 0] == 0 and s.data[10, 10] == 1
    coarse = raster_io.Grid(np.ones((5, 5)), (500000, 80, 0, 1400000, 0, -80), g.wkt)
    al = raster_io.align([g, coarse])
    assert al[1].shape == g.shape


def test_reporting_and_provenance():
    tmp = tempfile.mkdtemp()
    rows = [{"a": 1.5, "b": "x"}, {"a": 2.0, "b": "y"}]
    p = reporting.write_csv(rows, os.path.join(tmp, "t.csv"))
    back = reporting.read_csv(p)
    assert back[0]["b"] == "x" and back[0]["a"] == "1,5"
    out = reporting.write_xlsx([("Feuille", rows, None)], os.path.join(tmp, "t.xlsx"))
    assert os.path.isfile(out[0])
    html = reporting.html_report("Titre", [("S", reporting.html_table(rows))])
    assert "non certifiée" in html
    rec = provenance.record("test", {"x": 1}, [p], [out[0]])
    assert rec["inputs"][0]["sha256"]
    provenance.append(rec, tmp)
    assert len(provenance.read_log(tmp)) == 1


def test_project_io():
    tmp = tempfile.mkdtemp()
    p = project.new_project("Forêt de Kita")
    path = project.save_project(tmp, p)
    lst = project.list_projects(tmp)
    assert len(lst) == 1 and lst[0][1]["name"] == "Forêt de Kita"
    assert project.validate_project({"name": "", "start_year": 3000})


def test_connector_tiles():
    assert connectors.worldcover_tiles((-8.5, 12.5, -7.5, 13.0)) == ["N12W009"]
    assert connectors.hansen_tiles((-8.5, 12.5, -7.5, 13.0)) == ["20N_010W"]
    assert set(connectors.hansen_tiles((-1, -1, 1, 1))) == {"10N_010W", "10N_000E", "00N_010W", "00N_000E"}


def test_s2_offset():
    # Earth Search retire déjà le décalage BOA : aucune correction à appliquer
    assert connectors.s2_offset({"properties": {"s2:processing_baseline": "05.10", "earthsearch:boa_offset_applied": True}}) == 0.0
    assert connectors.s2_offset({"properties": {"s2:processing_baseline": "05.10"}}) == -0.1
    assert connectors.s2_offset({"properties": {"s2:processing_baseline": "02.14"}}) == 0.0


def test_params():
    d = params.load_defaults()
    assert d["carbon_fraction"]["value"] == 0.47
    assert "tropical_dry" in params.root_shoot_zones()


def run_all():
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    failed = 0
    for name, f in tests:
        try:
            f()
            print("OK    ", name)
        except Exception as exc:  # noqa: BLE001
            failed += 1
            import traceback

            print("ÉCHEC ", name, "->", repr(exc))
            traceback.print_exc()
    print("\n{} tests, {} échec(s)".format(len(tests), failed))
    return failed


if __name__ == "__main__":
    sys.exit(1 if run_all() else 0)
