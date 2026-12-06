# -*- coding: utf-8 -*-
"""Test fonctionnel de bout en bout dans QGIS (sans interface graphique).

python-qgis-ltr tests/test_qgis.py [dossier_sortie]

Enchaîne les 27 algorithmes Processing sur le jeu d'exemple synthétique,
vérifie les sorties et des propriétés scientifiques attendues du scénario
(déforestation détectée au bon endroit, modèle de biomasse prédictif,
conservation des surfaces...). Les téléchargements en ligne sont testés
seulement si --en-ligne est passé.
"""

import json
import os
import shutil
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from qgis.core import QgsApplication, QgsProcessingContext, QgsProcessingFeedback, QgsProject, QgsVectorLayer, QgsRasterLayer  # noqa: E402

QGIS_ROOT = os.environ.get("QGIS_PREFIX_PATH") or r"C:\Program Files\QGIS 3.44.15\apps\qgis-ltr"
QgsApplication.setPrefixPath(QGIS_ROOT, True)
# Interface activée mais hors écran : nécessaire pour le rendu des mises en page (polices, légende).
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
app = QgsApplication([], True)
app.initQgis()
sys.path.append(os.path.join(QGIS_ROOT, "python", "plugins"))
import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
from carbonmap_gis.processing_provider import CarbonMapProvider  # noqa: E402
from carbonmap_gis.core import raster_io, project as proj  # noqa: E402

PROVIDER = CarbonMapProvider()
QgsApplication.processingRegistry().addProvider(PROVIDER)
DATA = os.path.join(HERE, "..", "donnees_exemple")
if not os.path.isdir(DATA):  # clone du dépôt : seule la copie incluse dans l'extension est versionnée
    DATA = os.path.join(HERE, "..", "carbonmap_gis", "donnees_exemple")
ONLINE = "--en-ligne" in sys.argv


class FB(QgsProcessingFeedback):
    def pushInfo(self, m):
        print("      ", m)

    def pushWarning(self, m):
        print("       ATTENTION", m)

    def reportError(self, m, fatal=False):
        print("       ERREUR", m)


RESULTS = []


def run(alg, params, checks=None):
    t = time.time()
    print("\n== carbonmap:" + alg)
    ctx = QgsProcessingContext()
    ctx.setProject(QgsProject.instance())
    try:
        res = processing.run("carbonmap:" + alg, params, context=ctx, feedback=FB())
        if checks:
            checks(res)
        RESULTS.append((alg, "OK", time.time() - t, ""))
        print("   -> OK ({:.1f} s)".format(time.time() - t))
        return res
    except Exception as exc:  # noqa: BLE001
        import traceback

        traceback.print_exc()
        RESULTS.append((alg, "ÉCHEC", time.time() - t, str(exc)[:200]))
        return None


def d(name):
    return os.path.join(DATA, name)


def main():
    out = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else os.path.join(HERE, "..", "essais", "test_qgis")
    if os.path.isdir(out):
        shutil.rmtree(out)
    os.makedirs(out)
    o = lambda n: os.path.join(out, n)  # noqa: E731

    algs = [a.id() for a in QgsApplication.processingRegistry().providerById("carbonmap").algorithms()]
    print("Algorithmes enregistrés :", len(algs))
    assert len(algs) == 27, algs

    run("controle_qualite", {"LAYERS": [d("S2_2024_synthetique.tif"), d("placettes_synthetique.gpkg")],
                             "RANGE": "0,20000", "REPORT": o("qc.html"), "TABLE": o("qc.csv")},
        lambda r: (os.path.isfile(r["REPORT"]), r["ERRORS"] == 0) and None)

    # Module 2 : indices
    r18 = run("indices_vegetation", {"INPUT": d("S2_2018_synthetique.tif"), "SENSOR": 1, "INDICES": [0, 1, 3, 6, 7],
                                     "OUTPUT_FOLDER": o("indices_2018"), "PREFIX": "s2018_"})
    r24 = run("indices_vegetation", {"INPUT": d("S2_2024_synthetique.tif"), "SENSOR": 0, "INDICES": [0, 1, 3, 6, 7],
                                     "OUTPUT_FOLDER": o("indices_2024"), "PREFIX": "s2024_"})
    ndvi18 = o("indices_2018/s2018_NDVI.tif")
    ndvi24 = o("indices_2024/s2024_NDVI.tif")

    def check_ndvi(_):
        a = raster_io.read_band(ndvi24).data
        assert -1 <= np.nanmin(a) and np.nanmax(a) <= 1 and 0.1 < np.nanmean(a) < 0.8, (np.nanmin(a), np.nanmax(a))
    check_ndvi(None)

    f18 = run("couvert_forestier", {"INPUT": ndvi18, "MODE": 0, "THRESHOLD": -1, "MMU_HA": 0.5, "OUTPUT": o("foret_2018.tif")})
    f24 = run("couvert_forestier", {"INPUT": ndvi24, "MODE": 0, "THRESHOLD": f18["THRESHOLD"] if f18 else 0.5, "MMU_HA": 0.5, "OUTPUT": o("foret_2024.tif")})
    run("couvert_forestier", {"INPUT": d("occupation_sol_2024_synthetique.tif"), "MODE": 1, "CODES": "10", "MMU_HA": 0, "OUTPUT": o("foret_wc.tif")})

    def check_change(r):
        c = raster_io.read_band(r["OUTPUT"]).data
        block = c[45:85, 185:235]  # bloc déforesté simulé
        assert np.mean(block == 2) > 0.5, np.mean(block == 2)
        refo = c[235:275, 185:255]
        assert np.mean(refo == 4) > 0.5, np.mean(refo == 4)
        assert r["DEFORESTATION_HA"] > 50
    ch = run("changement_forestier", {"FOREST1": o("foret_2018.tif"), "FOREST2": o("foret_2024.tif"), "INDEX1": ndvi18, "INDEX2": ndvi24,
                                      "YEAR1": 2018, "YEAR2": 2024, "DROP": 0.1, "RISE": 0.1, "MMU_HA": 0.5,
                                      "OUTPUT": o("changements.tif"), "TABLE": o("changements.csv")}, check_change)

    def check_degr(r):
        c = raster_io.read_band(r["OUTPUT"]).data
        assert np.mean(c[105:135, 45:95] == 3) > 0.3, np.mean(c[105:135, 45:95] == 3)
    if ch:
        check_degr(ch)
    run("difference_indice", {"INDEX1": ndvi18, "INDEX2": ndvi24, "OUTPUT": o("dndvi.tif")})
    run("tendance_temporelle", {"LAYERS": [d("NDVI_{}_synthetique.tif".format(y)) for y in (2016, 2018, 2020, 2022, 2024)],
                                "YEARS": "2016,2018,2020,2022,2024", "SLOPE": o("pente_sen.tif"), "TAU": o("tau.tif")},
        lambda r: None if np.nanmean(raster_io.read_band(r["SLOPE"]).data[235:275, 185:255]) > 0 else (_ for _ in ()).throw(AssertionError("pente du reboisement non positive")))

    # Module 3 : inventaire
    trees = QgsVectorLayer("file:///{}?delimiter=;&detectTypes=yes".format(d("inventaire_arbres_synthetique.csv").replace("\\", "/")), "arbres", "delimitedtext")
    assert trees.isValid()
    inv = run("inventaire_placettes", {"TREES": trees, "PLOT_FIELD": "placette", "DBH_FIELD": "dhp_cm", "H_FIELD": "hauteur_m",
                                       "RHO_FIELD": "densite_bois", "EQUATION": 0, "RHO_DEFAULT": 0.58, "MIN_DBH": 5, "FIT_HD": True,
                                       "PLOT_AREA": 0.1, "RS_RATIO": 0.24, "CF": 0.47, "TARGET_U": 10,
                                       "PLOTS": d("placettes_synthetique.gpkg"), "PLOTS_ID": "id_placette", "PLOTS_AREA": "surface_ha",
                                       "OUTPUT": o("placettes_resultats.gpkg"), "TREES_OUT": o("arbres_detail.csv"), "REPORT": o("inventaire.html")},
              lambda r: None if r["N_PLOTS"] == 45 and 20 < r["MEAN_AGB"] < 300 else (_ for _ in ()).throw(AssertionError(r)))

    # Module 7 : modèle de biomasse
    bm = run("modele_biomasse", {"PLOTS": o("placettes_resultats.gpkg"), "AGB_FIELD": "agb_t_ha",
                                 "PREDICTORS": [ndvi24, o("indices_2024/s2024_NDMI.tif")], "MODEL": 0, "FOLDS": 5, "MAX_AGB": 600,
                                 "OUTPUT": o("agb_2024.tif"), "OUTPUT_SD": o("agb_2024_sd.tif"), "OUTPUT_EXTRAP": o("agb_extrap.tif"),
                                 "REPORT": o("modele_biomasse.html")},
             lambda r: None if r["R2_CV"] > 0.5 else (_ for _ in ()).throw(AssertionError("R² CV faible : {}".format(r["R2_CV"]))))
    if bm:
        print("   modèle retenu", bm["MODEL"], "R² CV", round(bm["R2_CV"], 3), "RMSE", round(bm["RMSE_CV"], 1))
    # carte 2018 avec le même modèle appliqué au NDVI 2018 (même capteur après conversion)
    run("modele_biomasse", {"PLOTS": o("placettes_resultats.gpkg"), "AGB_FIELD": "agb_t_ha", "PREDICTORS": [ndvi24], "MODEL": 2, "FOLDS": 5,
                            "MAX_AGB": 600, "OUTPUT": o("agb_modele_ndvi.tif")})
    run("biomasse_par_classe", {"INPUT": d("occupation_sol_2024_synthetique.tif"), "MAPPING": "10:120; 20:70; 30:5; 40:5; 50:0; 80:0",
                                "OUTPUT": o("agb_tier1.tif")})

    def check_stock(r):
        assert r["TOTAL_TC"] > 0 and 0 < r["U_PERCENT"] < 100
        assert abs(r["TOTAL_TCO2E"] / r["TOTAL_TC"] - 44 / 12) < 1e-9
    cs = run("stock_carbone", {"AGB": o("agb_2024.tif"), "BGB_METHOD": 2, "ZONE": 2, "SOC_METHOD": 2, "SOC_REF": 19, "F_LU": 1, "F_MG": 1, "F_I": 1,
                               "DEADWOOD": 0.05, "LITTER": 0.0, "CF": 0.47, "U_AGB": 20, "U_BGB": 30, "U_CF": 4, "U_SOC": 40,
                               "OUTPUT": o("carbone_2024.tif"), "OUTPUT_CO2": o("co2e_2024.tif"), "OUTPUT_POOLS": o("reservoirs_2024.tif"),
                               "REPORT": o("stock_carbone.html")}, check_stock)
    # carbone 2018 : même modèle sur NDVI 2018 (modèle puissance, 1 prédicteur)
    run("modele_biomasse", {"PLOTS": o("placettes_resultats.gpkg"), "AGB_FIELD": "agb_t_ha", "PREDICTORS": [ndvi24], "MODEL": 2, "FOLDS": 5,
                            "MAX_AGB": 600, "OUTPUT": o("agb_tmp.tif")})
    _apply_model_2018(o)
    run("stock_carbone", {"AGB": o("agb_2018.tif"), "BGB_METHOD": 2, "ZONE": 2, "SOC_METHOD": 0, "CF": 0.47, "OUTPUT": o("carbone_2018.tif")})
    run("stock_carbone", {"AGB": o("agb_2024_ndvi.tif"), "BGB_METHOD": 2, "ZONE": 2, "SOC_METHOD": 0, "CF": 0.47, "OUTPUT": o("carbone_2024_ndvi.tif")})

    # Module 4 : cartographie
    run("variation_stock", {"C1": o("carbone_2018.tif"), "C2": o("carbone_2024_ndvi.tif"), "YEARS": 6, "OUTPUT": o("variation_co2e.tif")},
        lambda r: None if r["LOSS_TCO2E_YR"] > 0 and r["GAIN_TCO2E_YR"] > 0 else (_ for _ in ()).throw(AssertionError(r)))
    run("emissions_deforestation", {"CHANGE": o("changements.tif"), "C1": o("carbone_2018.tif"), "C2": o("carbone_2024_ndvi.tif"),
                                    "C_AFTER": 0, "DEGRADATION": True, "OUTPUT": o("emissions.tif")},
        lambda r: None if r["TOTAL_TCO2E"] > 0 else (_ for _ in ()).throw(AssertionError(r)))
    run("potentiel_sequestration", {"CURRENT": o("carbone_2024_ndvi.tif"), "REF_VALUE": 110, "MATURITY": 25,
                                    "LANDCOVER": d("occupation_sol_2024_synthetique.tif"), "EXCLUDE": "50;80", "CLASS_METHOD": 0,
                                    "OUTPUT": o("potentiel.tif"), "OUTPUT_RATE": o("potentiel_annuel.tif"), "OUTPUT_LEVELS": o("potentiel_niveaux.tif")},
        lambda r: None if r["TOTAL_TCO2E"] > 0 else (_ for _ in ()).throw(AssertionError(r)))
    run("zones_prioritaires_amc", {"CRITERIA": [o("potentiel.tif"), d("pente_synthetique.tif")], "DIRECTIONS": "+,-", "WEIGHT_MODE": 1,
                                   "WEIGHTS": "1,3; 1/3,1", "CLASS_METHOD": 1, "OUTPUT": o("priorite_score.tif"), "OUTPUT_LEVELS": o("priorite_niveaux.tif")},
        lambda r: None if abs(r["WEIGHTS"][0] - 0.75) < 1e-6 else (_ for _ in ()).throw(AssertionError(r)))
    run("risque_perte_carbone", {"CHANGE": o("changements.tif"), "CARBON": o("carbone_2024_ndvi.tif"), "ROADS": d("routes_synthetique.gpkg"),
                                 "VILLAGES": d("villages_synthetique.gpkg"), "HALF_DEFO": 1000, "HALF_ROAD": 2000, "HALF_VILLAGE": 3000,
                                 "WEIGHTS": "0.5,0.25,0.25", "CLASS_METHOD": 0, "OUTPUT": o("risque.tif"), "OUTPUT_LEVELS": o("risque_niveaux.tif")})
    run("classer_niveaux", {"INPUT": o("carbone_2024.tif"), "CLASS_METHOD": 2, "OUTPUT": o("carbone_niveaux.tif")})
    run("classer_niveaux", {"INPUT": o("carbone_2024.tif"), "CLASS_METHOD": 3, "THRESHOLDS": "10,30,50,80", "OUTPUT": o("carbone_niveaux_fixes.tif")})

    # Module 7 : classifications
    run("classification_non_supervisee", {"INPUTS": [d("S2_2024_synthetique.tif")], "K": 5, "OUTPUT": o("kmeans.tif")})
    run("classification_supervisee", {"INPUTS": [d("S2_2024_synthetique.tif"), ndvi24], "TRAINING": d("apprentissage_synthetique.gpkg"),
                                      "CLASS_FIELD": "classe", "NAME_FIELD": "nom", "METHOD": 0, "TEST": 0.3, "TREES": 100, "MAX_SAMPLES": 3000,
                                      "OUTPUT": o("formations.tif"), "REPORT": o("classification.html")},
        lambda r: None if r["OVERALL_ACCURACY"] > 0.8 else (_ for _ in ()).throw(AssertionError(r)))

    # Module 6 : MRV
    def check_zonal(r):
        lyr = QgsVectorLayer(r["OUTPUT"], "z", "ogr")
        assert lyr.featureCount() == 3
        tot = sum(f["r1_total"] for f in lyr.getFeatures())
        g = raster_io.read_band(o("carbone_2024.tif"))
        ref = float(np.nansum(g.data * g.pixel_area_ha()))
        assert abs(tot - ref) / ref < 0.01, (tot, ref)  # communes = toute l'emprise
        defo = sum(f["ha_deforest"] for f in lyr.getFeatures())
        assert defo > 50
    run("statistiques_zonales", {"ZONES": d("communes_synthetique.gpkg"), "RASTERS": [o("carbone_2024.tif"), o("agb_2024.tif")],
                                 "CHANGE": o("changements.tif"), "OUTPUT": o("communes_stats.gpkg"), "XLSX": o("communes_stats.xlsx")}, check_zonal)

    root = o("projets")
    p = proj.new_project("Projet fictif de restauration", organization="ONG de démonstration", country="Pays fictif",
                         perimeter_path=d("perimetre_projet_synthetique.gpkg"), project_type=proj.PROJECT_TYPES[2],
                         area_ha=2700, start_year=2018, target_tco2e=50000, target_area_ha=200)
    proj.add_intervention(p, "2019-07-15", "reboisement", 120, "Plantation d'essences locales", "Khaya senegalensis", 48000, 72)
    proj.add_intervention(p, "2021-07-10", "agroforesterie", 40, "Parcs à karité", "Vitellaria paradoxa", 4000, 85)
    ppath = proj.save_project(root, p)
    run("enregistrement_suivi_mrv", {"PROJECT": ppath, "YEAR": 2018, "LABEL": "référence", "FOREST": o("foret_2018.tif"),
                                     "CARBON": o("carbone_2018.tif"), "AGB": o("agb_2018.tif"), "U_PERCENT": 22, "METHOD": "Modèle puissance NDVI calibré sur 45 placettes"})
    run("enregistrement_suivi_mrv", {"PROJECT": ppath, "YEAR": 2024, "LABEL": "suivi 1", "FOREST": o("foret_2024.tif"),
                                     "CARBON": o("carbone_2024_ndvi.tif"), "AGB": o("agb_2024_ndvi.tif"), "CHANGE": o("changements.tif"),
                                     "U_PERCENT": 22, "METHOD": "Modèle puissance NDVI calibré sur 45 placettes"})
    pj = proj.load_project(ppath)
    assert len(pj["monitoring"]) == 2 and pj["monitoring"][1]["deforested_area_ha"] > 0, pj["monitoring"]
    run("reductions_emissions", {"BASELINE": 30000, "PROJECT_EM": 12000, "REMOVALS": 8000, "LEAKAGE": 0.1, "BUFFER": 0.2,
                                 "U_PERCENT": 15, "U_TOL": 0, "PROJECT": ppath, "REPORT": o("reductions.html")},
        lambda r: None if abs(r["ESTIMATED_NET_TCO2E"] - (26000 - 1800) * 0.85 * 0.8) < 1e-6 else (_ for _ in ()).throw(AssertionError(r)))

    # Module 8 : rapports
    lyr_c = QgsRasterLayer(o("carbone_2024.tif"), "Carbone 2024 (t C/ha)")
    lyr_z = QgsVectorLayer(d("communes_synthetique.gpkg"), "Communes", "ogr")
    QgsProject.instance().addMapLayers([lyr_c, lyr_z])
    run("carte_pdf", {"LAYERS": [lyr_z.id(), lyr_c.id()], "TITLE": "Stock de carbone 2024 (données synthétiques)", "SUBTITLE": "Jeu d'exemple CARBONMAP GIS",
                      "OUTPUT": o("carte_carbone.pdf")}, lambda r: None if os.path.getsize(r["OUTPUT"]) > 10000 else (_ for _ in ()).throw(AssertionError("PDF vide")))
    run("carte_pdf", {"LAYERS": [lyr_z.id(), lyr_c.id()], "TITLE": "Stock de carbone 2024", "DPI": 120, "OUTPUT": o("carte_carbone.png")})
    run("rapport_projet", {"PROJECT": ppath, "TRACE": out, "HTML": o("rapport_projet.html"), "PDF": o("rapport_projet.pdf"), "XLSX": o("rapport_projet.xlsx")},
        lambda r: None if os.path.getsize(r["PDF"]) > 5000 else (_ for _ in ()).throw(AssertionError("PDF vide")))
    run("aligner_raster", {"INPUT": d("pente_synthetique.tif"), "REFERENCE": o("kmeans.tif"), "METHOD": 1, "BAND": 1, "OUTPUT": o("pente_alignee.tif")})

    if ONLINE:
        ext = "-8.02,-7.98,12.60,12.64 [EPSG:4326]"
        run("telecharger_worldcover", {"EXTENT": ext, "YEAR": 1, "OUTPUT": o("wc_en_ligne.tif")})
        run("telecharger_hansen_gfw", {"EXTENT": ext, "LAYER": 1, "VERSION": "GFC-2023-v1.11", "OUTPUT": o("hansen_en_ligne.tif")})
        run("telecharger_sentinel_landsat", {"EXTENT": ext, "COLLECTION": 0, "DATE_FROM": "2024-01-01", "DATE_TO": "2024-02-28",
                                             "MAX_CLOUD": 10, "OUTPUT": o("s2_en_ligne.tif")})

    print("\n================ BILAN ================")
    tested = set()
    for a, st, t, msg in RESULTS:
        tested.add(a)
        print("{:<34} {:<6} {:6.1f} s  {}".format(a, st, t, msg))
    untested = [a for a in algs if a.split(":")[-1] not in tested]
    print("Non testés :", untested)
    n_fail = sum(1 for r in RESULTS if r[1] != "OK")
    print("{} exécutions, {} échec(s)".format(len(RESULTS), n_fail))
    return n_fail


def _apply_model_2018(o):
    """AGB 2018 et 2024 avec le même modèle puissance (NDVI) que celui ajusté en 2024."""
    from carbonmap_gis.core import biomass_model
    lyr = QgsVectorLayer(o("placettes_resultats.gpkg"), "p", "ogr")
    g24 = raster_io.read_band(o("indices_2024/s2024_NDVI.tif"))
    X, y = [], []
    gt = g24.geotransform
    for f in lyr.getFeatures():
        pt = f.geometry().asPoint()
        c, r = int((pt.x() - gt[0]) / gt[1]), int((pt.y() - gt[3]) / gt[5])
        X.append([float(np.nanmean(g24.data[r - 1:r + 2, c - 1:c + 2]))])
        y.append(f["agb_t_ha"])
    m = biomass_model.fit("power", np.array(X), np.array(y))
    for year in ("2018", "2024"):
        g = raster_io.read_band(o("indices_{0}/s{0}_NDVI.tif".format(year)))
        agb, _ = biomass_model.predict_rasters(m, [g.data], 0, 600)
        raster_io.write_grid(g.like(agb), o("agb_2018.tif" if year == "2018" else "agb_2024_ndvi.tif"))


if __name__ == "__main__":
    n = main()
    app.exitQgis()
    sys.exit(1 if n else 0)
