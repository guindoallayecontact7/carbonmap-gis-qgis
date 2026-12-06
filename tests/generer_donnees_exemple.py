# -*- coding: utf-8 -*-
"""Génère le jeu de données d'exemple SYNTHÉTIQUE de CARBONMAP GIS.

python-qgis-ltr tests/generer_donnees_exemple.py [dossier]

Zone fictive de 6 km x 6 km (UTM 30N), pixels de 20 m. Les valeurs sont
simulées pour tester les outils : elles ne décrivent aucun lieu réel.
Scénario entre 2018 et 2024 : un bloc déforesté, un bloc dégradé, un bloc
reboisé. La biomasse « vraie » sert à simuler un inventaire de 45
placettes cohérent avec les images.
"""

import csv
import json
import math
import os
import sys

import numpy as np
from osgeo import gdal, ogr, osr
from scipy import ndimage

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from carbonmap_gis.core import allometry  # noqa: E402

RES = 20.0
N = 300
X0, Y0 = 400000.0, 1400000.0  # coin haut-gauche, EPSG:32630
EPSG = 32630


def srs():
    s = osr.SpatialReference()
    s.ImportFromEPSG(EPSG)
    return s


def write_tif(path, arrays, dtype=gdal.GDT_Float32, nodata=-9999, names=None):
    arrays = arrays if isinstance(arrays, list) else [arrays]
    ds = gdal.GetDriverByName("GTiff").Create(path, N, N, len(arrays), dtype, ["COMPRESS=DEFLATE"])
    ds.SetGeoTransform((X0, RES, 0, Y0, 0, -RES))
    ds.SetProjection(srs().ExportToWkt())
    for i, a in enumerate(arrays, 1):
        b = ds.GetRasterBand(i)
        b.WriteArray(a)
        b.SetNoDataValue(nodata)
        if names:
            b.SetDescription(names[i - 1])
    ds = None


def xy(r, c):
    return X0 + (c + 0.5) * RES, Y0 - (r + 0.5) * RES


def vector(path, geom_type, features, fields):
    if os.path.exists(path):
        os.remove(path)
    ds = ogr.GetDriverByName("GPKG").CreateDataSource(path)
    lyr = ds.CreateLayer(os.path.splitext(os.path.basename(path))[0], srs(), geom_type)
    for name, t in fields:
        lyr.CreateField(ogr.FieldDefn(name, t))
    for wkt, attrs in features:
        f = ogr.Feature(lyr.GetLayerDefn())
        for k, v in attrs.items():
            f.SetField(k, v)
        f.SetGeometry(ogr.CreateGeometryFromWkt(wkt))
        lyr.CreateFeature(f)
    ds = None


def rect(r0, c0, r1, c1):
    xa, ya = X0 + c0 * RES, Y0 - r0 * RES
    xb, yb = X0 + c1 * RES, Y0 - r1 * RES
    return "POLYGON(({a} {b},{c} {b},{c} {d},{a} {d},{a} {b}))".format(a=xa, b=ya, c=xb, d=yb)


def main(out):
    os.makedirs(out, exist_ok=True)
    rng = np.random.default_rng(2024)
    # couvert forestier 0-1 (champ lisse)
    f = ndimage.gaussian_filter(rng.normal(0, 1, (N, N)), 18)
    f = (f - f.min()) / (f.max() - f.min())
    f = np.clip((f - 0.25) * 1.6, 0, 1)
    rows, cols = np.mgrid[0:N, 0:N]
    river = np.abs(rows - (150 + 40 * np.sin(cols / 45.0))) < 2.5
    crops = (rows > 220) & (cols < 90)
    f[crops] = 0.08
    f[river] = 0.0
    f2018 = f.copy()
    f2024 = f.copy()
    defo = (rows > 40) & (rows < 90) & (cols > 180) & (cols < 240)
    degr = (rows > 100) & (rows < 140) & (cols > 40) & (cols < 100)
    refo = (rows > 230) & (rows < 280) & (cols > 180) & (cols < 260)
    f2018[defo] = np.maximum(f2018[defo], 0.75)
    f2018[degr] = 0.80
    f2018[refo] = 0.10
    f2024[:] = f2018
    f2024[defo] = 0.05
    f2024[degr] = 0.56
    f2024[refo] = 0.62
    for a in (f2018, f2024):
        a[river] = 0.0

    def stack(fc, offset, noise_seed):
        r = np.random.default_rng(noise_seed)
        n = lambda: r.normal(0, 0.006, fc.shape)  # noqa: E731
        refl = [0.08 - 0.05 * fc + n(), 0.10 - 0.04 * fc + n(), 0.13 - 0.10 * fc + n(),
                0.20 + 0.20 * fc + n(), 0.30 - 0.15 * fc + n(), 0.22 - 0.13 * fc + n()]
        refl[3] = np.where(river, 0.03, refl[3])
        refl[1] = np.where(river, 0.07, refl[1])
        return [np.clip(np.round(x * 10000 + offset), 1, 65535).astype("uint16") for x in refl]

    names = ["B2_bleu", "B3_vert", "B4_rouge", "B8_PIR", "B11_SWIR1", "B12_SWIR2"]
    write_tif(os.path.join(out, "S2_2018_synthetique.tif"), stack(f2018, 0, 1), gdal.GDT_UInt16, 0, names)
    write_tif(os.path.join(out, "S2_2024_synthetique.tif"), stack(f2024, 1000, 2), gdal.GDT_UInt16, 0, names)

    # série NDVI pour la tendance
    for i, yr in enumerate([2016, 2018, 2020, 2022, 2024]):
        fc = f2018 + (f2024 - f2018) * max(0, (yr - 2018) / 6.0)
        ndvi = (0.07 + 0.30 * fc) / (0.33 + 0.10 * fc) + rng.normal(0, 0.01, fc.shape)
        write_tif(os.path.join(out, "NDVI_{}_synthetique.tif".format(yr)), ndvi.astype("float32"))

    # occupation du sol type WorldCover (2024)
    lc = np.where(f2024 > 0.5, 10, np.where(f2024 > 0.25, 20, 30)).astype("uint8")
    lc[crops] = 40
    lc[river] = 80
    villages = [(60, 60), (200, 140), (270, 40), (30, 270)]
    for (r, c) in villages:
        lc[max(0, r - 4):r + 4, max(0, c - 4):c + 4] = 50
    write_tif(os.path.join(out, "occupation_sol_2024_synthetique.tif"), lc, gdal.GDT_Byte, 0)

    # pente (critère multicritère)
    z = ndimage.gaussian_filter(rng.normal(0, 1, (N, N)), 30)
    z = (z - z.min()) / (z.max() - z.min()) * 150 + 300
    gy, gx = np.gradient(z, RES)
    slope = np.degrees(np.arctan(np.hypot(gx, gy))) * 8
    write_tif(os.path.join(out, "pente_synthetique.tif"), slope.astype("float32"))

    # inventaire de 45 placettes de 0,1 ha (2024)
    agb_true = 260.0 * f2024 ** 1.4
    plots, trees = [], []
    forestish = np.argwhere((~river) & (~crops))
    pick = forestish[rng.choice(len(forestish), 45, replace=False)]
    pick = sorted(pick.tolist(), key=lambda rc: -agb_true[rc[0], rc[1]])
    for k, (r, c) in enumerate(pick):
        pid = "P{:02d}".format(k + 1)
        target = agb_true[r, c] * np.exp(rng.normal(0, 0.12)) * 0.1 * 1000  # kg sur 0,1 ha
        total = 0.0
        n_t = 0
        while total < target or n_t < 3:
            d = float(np.clip(rng.weibull(1.6) * 22 + 5, 5, 120))
            h = float(np.clip(2.2 * d ** 0.62 * np.exp(rng.normal(0, 0.08)), 2, 45))
            rho = float(np.round(rng.uniform(0.45, 0.80), 2))
            total += float(allometry.chave2014_eq4(d, h, rho))
            n_t += 1
            trees.append({"placette": pid, "arbre": n_t, "espece": rng.choice(["Isoberlinia doka", "Pterocarpus erinaceus",
                                                                              "Vitellaria paradoxa", "Daniellia oliveri",
                                                                              "Khaya senegalensis", "Afzelia africana"]),
                          "dhp_cm": round(d, 1), "hauteur_m": round(h, 1) if rng.random() > 0.3 else "",
                          "densite_bois": rho if rng.random() > 0.15 else ""})
            if total > target and n_t >= 3:
                break
        # quelques tiges sous le diamètre de recensement
        trees.append({"placette": pid, "arbre": n_t + 1, "espece": "Combretum glutinosum", "dhp_cm": 3.5, "hauteur_m": 2.5, "densite_bois": 0.7})
        x, y = xy(r, c)
        plots.append(("POINT({} {})".format(x, y), {"id_placette": pid, "surface_ha": 0.1, "annee": 2024}))
    with open(os.path.join(out, "inventaire_arbres_synthetique.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["placette", "arbre", "espece", "dhp_cm", "hauteur_m", "densite_bois"], delimiter=";")
        w.writeheader()
        for t in trees:
            w.writerow(t)
    vector(os.path.join(out, "placettes_synthetique.gpkg"), ogr.wkbPoint, plots,
           [("id_placette", ogr.OFTString), ("surface_ha", ogr.OFTReal), ("annee", ogr.OFTInteger)])

    # périmètre du projet, communes, routes, villages
    vector(os.path.join(out, "perimetre_projet_synthetique.gpkg"), ogr.wkbPolygon,
           [(rect(20, 20, 290, 280), {"nom": "Projet fictif de restauration"})], [("nom", ogr.OFTString)])
    vector(os.path.join(out, "communes_synthetique.gpkg"), ogr.wkbPolygon,
           [(rect(0, 0, 150, 150), {"commune": "Commune A"}), (rect(0, 150, 150, 300), {"commune": "Commune B"}),
            (rect(150, 0, 300, 300), {"commune": "Commune C"})], [("commune", ogr.OFTString)])
    road = "LINESTRING({} {},{} {},{} {})".format(*xy(0, 70), *xy(150, 130), *xy(299, 200))
    road2 = "LINESTRING({} {},{} {})".format(*xy(60, 60), *xy(30, 270))
    vector(os.path.join(out, "routes_synthetique.gpkg"), ogr.wkbLineString,
           [(road, {"type": "piste"}), (road2, {"type": "piste"})], [("type", ogr.OFTString)])
    vector(os.path.join(out, "villages_synthetique.gpkg"), ogr.wkbPoint,
           [("POINT({} {})".format(*xy(r, c)), {"nom": "Village {}".format(i + 1)}) for i, (r, c) in enumerate(villages)],
           [("nom", ogr.OFTString)])

    # polygones d'apprentissage (classification)
    classes = {1: ("Forêt dense", lambda a: a > 0.65), 2: ("Forêt claire / savane boisée", lambda a: (a > 0.3) & (a < 0.5)),
               3: ("Savane herbeuse / jachère", lambda a: (a > 0.02) & (a < 0.15) & ~crops), 4: ("Eau", lambda a: river)}
    feats = []
    for code, (name, cond) in classes.items():
        m = cond(f2024)
        m = ndimage.binary_erosion(m, iterations=3) if code != 4 else m
        cand = np.argwhere(m)
        if len(cand) == 0:
            continue
        sel = cand[rng.choice(len(cand), min(12, len(cand)), replace=False)]
        for r, c in sel:
            s = 1 if code == 4 else 3
            feats.append((rect(r - s, c - s, r + s + 1, c + s + 1), {"classe": code, "nom": name}))
    vector(os.path.join(out, "apprentissage_synthetique.gpkg"), ogr.wkbPolygon, feats,
           [("classe", ogr.OFTInteger), ("nom", ogr.OFTString)])

    with open(os.path.join(out, "LISEZMOI.txt"), "w", encoding="utf-8") as fh:
        fh.write(LISEZMOI)
    print("Jeu d'exemple écrit dans", out)


LISEZMOI = """JEU DE DONNÉES D'EXEMPLE - CARBONMAP GIS
==========================================

ATTENTION : toutes ces données sont SYNTHÉTIQUES (simulées). Elles servent à
tester et apprendre les outils. Elles ne décrivent aucun lieu, aucune forêt et
aucun projet réels. Ne pas en tirer de chiffres de carbone.

Zone fictive de 6 km x 6 km, système UTM zone 30 Nord (EPSG:32630), pixels de 20 m.

Fichiers
- S2_2018_synthetique.tif, S2_2024_synthetique.tif : images 6 bandes (B2, B3, B4, B8,
  B11, B12) en valeurs numériques Sentinel-2 L2A. 2018 : capteur « avant 2022 » ;
  2024 : capteur « baseline >= 04.00 » (décalage de 1000).
- NDVI_2016..2024_synthetique.tif : série NDVI pour l'analyse de tendance.
- occupation_sol_2024_synthetique.tif : classes au format ESA WorldCover
  (10 arbres, 20 arbustes, 30 herbacées, 40 cultures, 50 bâti, 80 eau).
- pente_synthetique.tif : critère pour l'analyse multicritère.
- inventaire_arbres_synthetique.csv : 45 placettes de 0,1 ha, un arbre par ligne
  (placette, dhp_cm, hauteur_m parfois vide, densite_bois parfois vide).
- placettes_synthetique.gpkg : position des placettes (champ id_placette).
- perimetre_projet_synthetique.gpkg, communes_synthetique.gpkg, routes_synthetique.gpkg,
  villages_synthetique.gpkg : couches vecteur.
- apprentissage_synthetique.gpkg : polygones d'apprentissage (champ classe 1 à 4).

Scénario simulé entre 2018 et 2024 : un bloc déforesté au nord-est, un bloc dégradé
à l'ouest, un bloc reboisé au sud.
"""


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "donnees_exemple"))
