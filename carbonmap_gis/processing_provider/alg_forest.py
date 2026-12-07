# -*- coding: utf-8 -*-
"""Module 2 - Forest Monitoring algorithms."""

import os

import numpy as np
from osgeo import gdal
from qgis.core import (QgsProcessingException, QgsProcessingParameterEnum, QgsProcessingParameterFileDestination,
                       QgsProcessingParameterFolderDestination, QgsProcessingParameterMultipleLayers,
                       QgsProcessingParameterNumber, QgsProcessingParameterRasterDestination,
                       QgsProcessingParameterRasterLayer, QgsProcessingParameterString,
                       QgsProcessing, QgsProcessingContext)

from ..core import change, indices, raster_io, reporting
from .base import CarbonAlgorithm, parse_numbers


class VegetationIndices(CarbonAlgorithm):
    ALG_ID = "indices_vegetation"
    ALG_NAME = "Indices de végétation (NDVI, EVI, SAVI, NDMI, NBR...)"
    ALG_GROUP = "forest"
    ALG_HELP = ("Calcule un ou plusieurs indices spectraux à partir d'une image multibande Sentinel-2, Landsat 8/9 "
                "ou d'un empilement déjà en réflectance. Le capteur fixe la conversion en réflectance et l'ordre "
                "des bandes ; l'ordre peut être modifié (ex. « nir=8;red=4 »). Un indice par fichier GeoTIFF "
                "dans le dossier de sortie. Les valeurs sont bornées à leur plage physique.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterRasterLayer("INPUT", "Image multibande"))
        self.addParameter(QgsProcessingParameterEnum("SENSOR", "Capteur / format",
                                                     [indices.SENSORS[k]["label"] for k in indices.SENSOR_KEYS], defaultValue=0))
        self.addParameter(QgsProcessingParameterEnum("INDICES", "Indices", indices.INDEX_NAMES, allowMultiple=True, defaultValue=[0]))
        self.addParameter(QgsProcessingParameterString("BANDS", "Ordre des bandes à forcer (ex. blue=1;red=3;nir=4)", optional=True, defaultValue=""))
        self.addParameter(QgsProcessingParameterFolderDestination("OUTPUT_FOLDER", "Dossier de sortie"))
        self.addParameter(QgsProcessingParameterString("PREFIX", "Préfixe des fichiers", "", optional=True))

    def processAlgorithm(self, parameters, context, feedback):
        path = self.raster_path(parameters, "INPUT", context)
        sensor = indices.SENSOR_KEYS[self.parameterAsEnum(parameters, "SENSOR", context)]
        names = [indices.INDEX_NAMES[i] for i in self.parameterAsEnums(parameters, "INDICES", context)]
        if not names:
            raise QgsProcessingException("Choisir au moins un indice.")
        overrides = {}
        for part in self.parameterAsString(parameters, "BANDS", context).split(";"):
            if "=" in part:
                k, v = part.split("=", 1)
                k = k.strip().lower()
                if k not in indices.ROLES:
                    raise QgsProcessingException("Rôle de bande inconnu : {} ({}).".format(k, ", ".join(indices.ROLES)))
                overrides[k] = int(v)
        folder = self.parameterAsString(parameters, "OUTPUT_FOLDER", context)
        os.makedirs(folder, exist_ok=True)
        prefix = self.parameterAsString(parameters, "PREFIX", context) or os.path.splitext(os.path.basename(path.split("|")[0]))[0] + "_"
        roles = indices.required_roles(names)
        grids, ref = indices.load_reflectance(path, sensor, overrides, roles)
        for w in indices.reflectance_sanity(grids):
            feedback.pushWarning(w)
        outputs = {}
        for i, n in enumerate(names):
            feedback.setProgress(100.0 * i / len(names))
            missing = [r for r in indices.INDICES[n][0] if r not in grids]
            if missing:
                feedback.pushWarning("{} ignoré : bandes absentes ({}).".format(n, ", ".join(missing)))
                continue
            arr = indices.compute_index(n, {r: g.data for r, g in grids.items()})
            out = os.path.join(folder, "{}{}.tif".format(prefix, n))
            self.write_raster(ref.like(arr), out, feedback, band_names=[n])
            st = raster_io.stack_stats(ref.like(arr))
            feedback.pushInfo("{} : moyenne {:.3f}, min {:.3f}, max {:.3f}".format(n, st["mean"] or 0, st["min"] or 0, st["max"] or 0))
            from .styles import save_qml
            save_qml(out, "ndvi" if n not in ("BSI", "NDWI") else "diff")
            context.addLayerToLoadOnCompletion(out, QgsProcessingContext.LayerDetails(n, context.project(), n))
            outputs[n] = out
        self.log_provenance(parameters, [path], list(outputs.values()), feedback, ["Capteur : " + sensor])
        return {"OUTPUT_FOLDER": folder, "OUTPUTS": list(outputs.values())}


class ForestCover(CarbonAlgorithm):
    ALG_ID = "couvert_forestier"
    ALG_NAME = "Carte forêt / non-forêt"
    ALG_GROUP = "forest"
    ALG_HELP = ("Produit un masque forêt (1) / non-forêt (0) : soit par seuil sur un indice (NDVI...) avec seuil "
                "automatique d'Otsu si la valeur est laissée à -1, soit à partir d'une carte d'occupation du sol en "
                "indiquant les codes forestiers (ex. WorldCover : 10;95). L'unité minimale de cartographie supprime "
                "les îlots plus petits (filtre de tamisage). Le seuil doit être validé sur le terrain ou par "
                "photo-interprétation : la définition nationale de la forêt (couvert, hauteur, surface) prime.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterRasterLayer("INPUT", "Indice ou carte d'occupation du sol"))
        self.addParameter(QgsProcessingParameterEnum("MODE", "Méthode", ["Seuil sur indice", "Codes de classes"], defaultValue=0))
        self.addParameter(QgsProcessingParameterNumber("THRESHOLD", "Seuil (-1 = Otsu automatique)", QgsProcessingParameterNumber.Type.Double, -1.0))
        self.addParameter(QgsProcessingParameterString("CODES", "Codes forestiers (mode classes)", "10;95", optional=True))
        self.addParameter(QgsProcessingParameterNumber("MMU_HA", "Unité minimale de cartographie (ha)", QgsProcessingParameterNumber.Type.Double, 0.5, minValue=0))
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT", "Masque forestier"))

    def processAlgorithm(self, parameters, context, feedback):
        path = self.raster_path(parameters, "INPUT", context)
        g = raster_io.read_band(path)
        mode = self.parameterAsEnum(parameters, "MODE", context)
        if mode == 0:
            t = self.parameterAsDouble(parameters, "THRESHOLD", context)
            if t == -1:
                t = change.otsu_threshold(g.data)
                feedback.pushInfo("Seuil d'Otsu calculé : {:.3f}".format(t))
            mask = change.forest_mask_threshold(g.data, t)
        else:
            codes = [int(c) for c in parse_numbers(self.parameterAsString(parameters, "CODES", context))]
            if not codes:
                raise QgsProcessingException("Indiquer au moins un code forestier.")
            mask = change.forest_mask_from_classes(g.data, codes)
            t = None
        mg = g.like(mask)
        mmu = self.parameterAsDouble(parameters, "MMU_HA", context)
        pa = np.mean(g.pixel_area_ha())
        if mmu > 0:
            npx = int(round(mmu / pa))
            mg = raster_io.sieve(mg, npx)
            feedback.pushInfo("Tamisage : îlots < {} pixels supprimés".format(npx))
        out = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        self.write_raster(mg, out, feedback, gdal.GDT_Byte, 255)
        rows, total = change.area_by_code(mg.data, mg.pixel_area_ha(), {0: "Non-forêt", 1: "Forêt"})
        for r in rows:
            feedback.pushInfo("{} : {:.1f} ha ({:.1f} %)".format(r["label"], r["area_ha"], r["percent"]))
        forest = sum(r["area_ha"] for r in rows if r["code"] == 1)
        from .styles import save_qml
        save_qml(out, "forest")
        self.log_provenance(parameters, [path], [out], feedback, ["Seuil : {}".format(t)])
        return {"OUTPUT": out, "FOREST_HA": forest, "TOTAL_HA": total, "THRESHOLD": t}


class ForestChange(CarbonAlgorithm):
    ALG_ID = "changement_forestier"
    ALG_NAME = "Détection des changements forestiers (déforestation, dégradation, reboisement)"
    ALG_GROUP = "forest"
    ALG_HELP = ("Compare deux dates. Entrées : masques forêt/non-forêt des deux dates (obligatoires) et, en option, "
                "l'indice des deux dates pour détecter la dégradation (baisse de l'indice en forêt maintenue) et "
                "l'amélioration. Codes : 0 non-forêt stable, 1 forêt stable, 2 déforestation, 3 dégradation, "
                "4 reboisement/regain, 5 forêt en amélioration. Sorties : raster des changements, tableau des "
                "surfaces, taux annuel de variation (Puyravaud 2003). Les rasters sont alignés sur le premier masque.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterRasterLayer("FOREST1", "Masque forestier date 1"))
        self.addParameter(QgsProcessingParameterRasterLayer("FOREST2", "Masque forestier date 2"))
        self.addParameter(QgsProcessingParameterRasterLayer("INDEX1", "Indice date 1 (optionnel)", optional=True))
        self.addParameter(QgsProcessingParameterRasterLayer("INDEX2", "Indice date 2 (optionnel)", optional=True))
        self.addParameter(QgsProcessingParameterNumber("YEAR1", "Année date 1", QgsProcessingParameterNumber.Type.Integer, 2018))
        self.addParameter(QgsProcessingParameterNumber("YEAR2", "Année date 2", QgsProcessingParameterNumber.Type.Integer, 2024))
        self.addParameter(QgsProcessingParameterNumber("DROP", "Baisse d'indice signalant une dégradation", QgsProcessingParameterNumber.Type.Double, 0.10, minValue=0))
        self.addParameter(QgsProcessingParameterNumber("RISE", "Hausse d'indice signalant une amélioration", QgsProcessingParameterNumber.Type.Double, 0.10, minValue=0))
        self.addParameter(QgsProcessingParameterNumber("MMU_HA", "Unité minimale de changement (ha)", QgsProcessingParameterNumber.Type.Double, 0.5, minValue=0))
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT", "Changements forestiers"))
        self.addParameter(QgsProcessingParameterFileDestination("TABLE", "Tableau des surfaces (CSV)", "CSV (*.csv)", optional=True))

    def processAlgorithm(self, parameters, context, feedback):
        p1 = self.raster_path(parameters, "FOREST1", context)
        p2 = self.raster_path(parameters, "FOREST2", context)
        f1 = raster_io.read_band(p1)
        f2 = raster_io.align([p2], f1, "near")[0]
        i1 = i2 = None
        ip1 = self.raster_path(parameters, "INDEX1", context, False)
        ip2 = self.raster_path(parameters, "INDEX2", context, False)
        if ip1 and ip2:
            i1 = raster_io.align([ip1], f1)[0].data
            i2 = raster_io.align([ip2], f1)[0].data
        y1 = self.parameterAsInt(parameters, "YEAR1", context)
        y2 = self.parameterAsInt(parameters, "YEAR2", context)
        if y2 <= y1:
            raise QgsProcessingException("L'année 2 doit être postérieure à l'année 1.")
        codes = change.detect_change(f1.data, f2.data, i1, i2,
                                     self.parameterAsDouble(parameters, "DROP", context),
                                     self.parameterAsDouble(parameters, "RISE", context))
        cg = f1.like(codes)
        mmu = self.parameterAsDouble(parameters, "MMU_HA", context)
        if mmu > 0:
            npx = int(round(mmu / np.mean(f1.pixel_area_ha())))
            cg = raster_io.sieve(cg, npx)
        out = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        self.write_raster(cg, out, feedback, gdal.GDT_Byte, 255)
        rows, total = change.area_by_code(cg.data, cg.pixel_area_ha(), change.CHANGE_CODES)
        years = y2 - y1
        a1 = float(np.nansum(np.where(f1.data == 1, 1, 0) * f1.area_ha_array()))
        a2 = float(np.nansum(np.where(f2.data == 1, 1, 0) * f1.area_ha_array()))
        rate = change.annual_change_rate(a1, a2, years)
        for r in rows:
            r["area_ha_per_year"] = r["area_ha"] / years
            feedback.pushInfo("{} : {:.1f} ha ({:.2f} %), {:.1f} ha/an".format(r["label"], r["area_ha"], r["percent"], r["area_ha_per_year"]))
        feedback.pushInfo("Forêt {} : {:.1f} ha ; {} : {:.1f} ha ; taux annuel {:.2f} %/an".format(y1, a1, y2, a2, rate))
        table = self.parameterAsFileOutput(parameters, "TABLE", context)
        if table:
            reporting.write_csv(rows + [{"code": "", "label": "Taux annuel de variation forestière (%/an)", "area_ha": rate}], table)
        from .styles import save_qml
        save_qml(out, "change")
        self.log_provenance(parameters, [p1, p2, ip1, ip2], [out, table], feedback)
        defo = sum(r["area_ha"] for r in rows if r["code"] == 2)
        return {"OUTPUT": out, "TABLE": table, "FOREST1_HA": a1, "FOREST2_HA": a2, "DEFORESTATION_HA": defo,
                "ANNUAL_RATE_PCT": rate}


class IndexDifference(CarbonAlgorithm):
    ALG_ID = "difference_indice"
    ALG_NAME = "Différence d'indice entre deux dates (dNDVI, dNBR)"
    ALG_GROUP = "forest"
    ALG_HELP = "Calcule indice(date 2) - indice(date 1) sur la grille de la date 1. Valeurs négatives : perte de vigueur ou de couvert."

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterRasterLayer("INDEX1", "Indice date 1"))
        self.addParameter(QgsProcessingParameterRasterLayer("INDEX2", "Indice date 2"))
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT", "Différence"))

    def processAlgorithm(self, parameters, context, feedback):
        p1 = self.raster_path(parameters, "INDEX1", context)
        p2 = self.raster_path(parameters, "INDEX2", context)
        a = raster_io.read_band(p1)
        b = raster_io.align([p2], a)[0]
        out = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        self.write_raster(a.like(change.index_difference(a.data, b.data)), out, feedback)
        from .styles import save_qml
        save_qml(out, "diff", symmetric=True)
        self.log_provenance(parameters, [p1, p2], [out], feedback)
        return {"OUTPUT": out}


class TemporalTrend(CarbonAlgorithm):
    ALG_ID = "tendance_temporelle"
    ALG_NAME = "Tendance multitemporelle (pente de Sen, tau de Kendall)"
    ALG_GROUP = "forest"
    ALG_HELP = ("Analyse une série d'au moins trois rasters d'indice (même zone). Pour chaque pixel : pente de "
                "Theil-Sen (unités d'indice par an) et tau de Kendall (-1 à 1, cohérence du sens de la tendance). "
                "Indiquer les années dans l'ordre des couches (ex. 2016,2018,2020,2022,2024).")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterMultipleLayers("LAYERS", "Rasters d'indice (ordre chronologique)", QgsProcessing.SourceType.TypeRaster))
        self.addParameter(QgsProcessingParameterString("YEARS", "Années (séparées par des virgules)"))
        self.addParameter(QgsProcessingParameterRasterDestination("SLOPE", "Pente de Sen (/an)"))
        self.addParameter(QgsProcessingParameterRasterDestination("TAU", "Tau de Kendall", optional=True))

    def processAlgorithm(self, parameters, context, feedback):
        paths = self.raster_paths(parameters, "LAYERS", context)
        years = parse_numbers(self.parameterAsString(parameters, "YEARS", context))
        if len(paths) != len(years):
            raise QgsProcessingException("{} rasters mais {} années.".format(len(paths), len(years)))
        if len(paths) < 3:
            raise QgsProcessingException("Au moins trois dates sont nécessaires.")
        ref = raster_io.read_band(paths[0])
        stack = [ref.data] + [g.data for g in raster_io.align(paths[1:], ref)]
        slope, tau = change.temporal_trend(np.stack(stack), years)
        out = self.parameterAsOutputLayer(parameters, "SLOPE", context)
        self.write_raster(ref.like(slope), out, feedback)
        from .styles import save_qml
        save_qml(out, "diff", symmetric=True)
        res = {"SLOPE": out}
        tout = self.parameterAsOutputLayer(parameters, "TAU", context)
        if tout:
            self.write_raster(ref.like(tau), tout, feedback)
            save_qml(tout, "diff", symmetric=True)
            res["TAU"] = tout
        self.log_provenance(parameters, paths, [out, tout], feedback)
        return res
