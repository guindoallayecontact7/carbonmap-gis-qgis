# -*- coding: utf-8 -*-
"""Data quality checks for rasters, vectors and inventory tables."""

import os

import numpy as np
from osgeo import gdal, ogr, osr

gdal.UseExceptions()


def check_raster(path, expected_range=None, max_nodata_percent=30.0):
    """Return (report dict, list of (level, message))."""
    issues = []
    ds = gdal.Open(path)
    if ds is None:
        return {}, [("erreur", "Raster illisible : {}".format(path))]
    srs = osr.SpatialReference()
    wkt = ds.GetProjection()
    rep = {
        "fichier": os.path.basename(path),
        "colonnes": ds.RasterXSize,
        "lignes": ds.RasterYSize,
        "bandes": ds.RasterCount,
        "type": gdal.GetDataTypeName(ds.GetRasterBand(1).DataType),
    }
    if not wkt:
        issues.append(("erreur", "Aucun système de coordonnées défini."))
        rep["scr"] = None
    else:
        srs.ImportFromWkt(wkt)
        rep["scr"] = srs.GetAuthorityCode(None) and "EPSG:{}".format(srs.GetAuthorityCode(None)) or srs.GetName()
        rep["geographique"] = bool(srs.IsGeographic())
        if srs.IsGeographic():
            issues.append(("info", "SCR géographique : les surfaces sont calculées par latitude (sphère authalique)."))
    gt = ds.GetGeoTransform()
    rep["resolution"] = (abs(gt[1]), abs(gt[5]))
    if gt[2] != 0 or gt[4] != 0:
        issues.append(("attention", "Raster avec rotation : à rééchantillonner avant traitement."))
    bands = []
    for i in range(1, ds.RasterCount + 1):
        b = ds.GetRasterBand(i)
        nd = b.GetNoDataValue()
        step = max(1, int(max(ds.RasterXSize, ds.RasterYSize) / 1000))
        arr = b.ReadAsArray(buf_xsize=max(1, ds.RasterXSize // step), buf_ysize=max(1, ds.RasterYSize // step)).astype("float64")
        nod = np.isnan(arr) if nd is None else ((arr == nd) | np.isnan(arr))
        pct = float(nod.mean() * 100.0)
        v = arr[~nod]
        info = {"bande": i, "nodata": nd, "pct_vide": pct}
        if v.size:
            info.update({"min": float(v.min()), "max": float(v.max()), "moyenne": float(v.mean())})
            if expected_range:
                lo, hi = expected_range
                out = float(((v < lo) | (v > hi)).mean() * 100.0)
                info["pct_hors_plage"] = out
                if out > 1.0:
                    issues.append(("attention", "Bande {} : {:.1f} % des valeurs hors de la plage [{}, {}].".format(i, out, lo, hi)))
        if nd is None:
            issues.append(("info", "Bande {} sans valeur NoData déclarée.".format(i)))
        if pct > max_nodata_percent:
            issues.append(("attention", "Bande {} : {:.1f} % de pixels vides (nuages, bords ?).".format(i, pct)))
        if v.size and v.min() == v.max():
            issues.append(("attention", "Bande {} constante ({}).".format(i, v.min())))
        bands.append(info)
    rep["bandes_stats"] = bands
    return rep, issues


def check_vector(path):
    issues = []
    lname = None
    if "|" in path:
        path, lname = path.split("|", 1)
    ds = ogr.Open(path)
    if ds is None:
        return {}, [("erreur", "Couche vecteur illisible : {}".format(path))]
    lyr = ds.GetLayerByName(lname) if lname else ds.GetLayer(0)
    srs = lyr.GetSpatialRef()
    rep = {"fichier": os.path.basename(path), "entites": lyr.GetFeatureCount(),
           "geometrie": ogr.GeometryTypeToName(lyr.GetGeomType())}
    if srs is None:
        issues.append(("erreur", "Aucun système de coordonnées défini."))
    invalid = empty = 0
    for f in lyr:
        g = f.GetGeometryRef()
        if g is None or g.IsEmpty():
            empty += 1
        elif not g.IsValid():
            invalid += 1
    rep["geometries_invalides"] = invalid
    rep["geometries_vides"] = empty
    if invalid:
        issues.append(("attention", "{} géométries invalides (corriger avec « Réparer les géométries »).".format(invalid)))
    if empty:
        issues.append(("attention", "{} entités sans géométrie.".format(empty)))
    if rep["entites"] == 0:
        issues.append(("erreur", "Couche vide."))
    return rep, issues


def check_inventory(trees, dbh_range=(1, 300), height_range=(1.3, 80), rho_range=(0.1, 1.3)):
    """Checks on tree records (dicts with dbh, height, rho, plot)."""
    issues = []
    n = len(trees)
    if n == 0:
        return {"arbres": 0}, [("erreur", "Aucun arbre dans la table.")]

    def bad(key, rng):
        c = 0
        for t in trees:
            v = t.get(key)
            if v in (None, ""):
                continue
            try:
                x = float(str(v).replace(",", "."))
            except ValueError:
                c += 1
                continue
            if not (rng[0] <= x <= rng[1]):
                c += 1
        return c

    rep = {"arbres": n, "placettes": len(set(t.get("plot") for t in trees))}
    for key, rng, label in (("dbh", dbh_range, "DHP (cm)"), ("height", height_range, "hauteur (m)"),
                            ("rho", rho_range, "densité du bois (g/cm3)")):
        b = bad(key, rng)
        rep["hors_plage_" + key] = b
        if b:
            issues.append(("attention", "{} valeurs de {} hors de la plage {}-{}.".format(b, label, rng[0], rng[1])))
    missing_dbh = sum(1 for t in trees if t.get("dbh") in (None, ""))
    if missing_dbh:
        issues.append(("attention", "{} arbres sans DHP.".format(missing_dbh)))
    return rep, issues
