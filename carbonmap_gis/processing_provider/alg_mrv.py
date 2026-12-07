# -*- coding: utf-8 -*-
"""Module 6 - MRV: zonal statistics, monitoring records, emission reductions."""

import json
import os

import numpy as np
from qgis.core import (QgsFeature, QgsFeatureSink, QgsField, QgsFields, QgsProcessing, QgsProcessingException,
                       QgsProcessingParameterFeatureSink, QgsProcessingParameterFile,
                       QgsProcessingParameterFileDestination, QgsProcessingParameterMultipleLayers,
                       QgsProcessingParameterNumber, QgsProcessingParameterRasterLayer,
                       QgsProcessingParameterString, QgsProcessingParameterVectorLayer)
from qgis.PyQt.QtCore import QVariant

from ..core import carbon, change, mrv, project as proj, raster_io, reporting, zonal
from .base import CarbonAlgorithm, vector_file_source


class ZonalCarbon(CarbonAlgorithm):
    ALG_ID = "statistiques_zonales"
    ALG_NAME = "Statistiques par zone (commune, région, projet)"
    ALG_GROUP = "mrv"
    ALG_HELP = ("Pour chaque polygone (communes, régions, périmètres de projets) et chaque raster de densité "
                "(t/ha : biomasse, carbone, CO2e, potentiel...) : moyenne, écart-type, minimum, maximum et total "
                "intégré sur la surface (somme de densité x surface des pixels). Une carte des changements forestiers "
                "peut être ajoutée pour obtenir les surfaces de forêt, déforestation, dégradation et reboisement par "
                "zone. Sorties : couche de polygones enrichie et classeur Excel.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterVectorLayer("ZONES", "Zones (polygones)", [QgsProcessing.SourceType.TypeVectorPolygon]))
        self.addParameter(QgsProcessingParameterMultipleLayers("RASTERS", "Rasters de densité (t/ha)", QgsProcessing.SourceType.TypeRaster, optional=True))
        self.addParameter(QgsProcessingParameterRasterLayer("CHANGE", "Carte des changements forestiers (optionnel)", optional=True))
        self.addParameter(QgsProcessingParameterFeatureSink("OUTPUT", "Zones avec statistiques", QgsProcessing.SourceType.TypeVectorPolygon))
        self.addParameter(QgsProcessingParameterFileDestination("XLSX", "Classeur Excel", "Excel (*.xlsx)", optional=True))

    def processAlgorithm(self, parameters, context, feedback):
        zl = self.parameterAsVectorLayer(parameters, "ZONES", context)
        zpath = vector_file_source(zl, context)
        rpaths = self.raster_paths(parameters, "RASTERS", context)
        pch = self.raster_path(parameters, "CHANGE", context, False)
        if not rpaths and not pch:
            raise QgsProcessingException("Fournir au moins un raster ou une carte des changements.")
        fields = QgsFields(zl.fields())
        results = [dict() for _ in range(zl.featureCount())]
        sheets = []
        for k, rp in enumerate(rpaths):
            g = raster_io.read_band(rp)
            idx, attrs = zonal.zone_index_grid(zpath, g)
            stats = zonal.zonal_stats(g, idx, len(attrs))
            short = "r{}".format(k + 1)
            feedback.pushInfo("{} = {}".format(short, os.path.basename(rp)))
            for name in ("mean", "sd", "min", "max", "total"):
                fields.append(QgsField("{}_{}".format(short, name), QVariant.Double))
            fields.append(QgsField("{}_cov".format(short), QVariant.Double))
            rows = []
            for i, st in enumerate(stats):
                for name in ("mean", "sd", "min", "max", "total"):
                    results[i]["{}_{}".format(short, name)] = st[name]
                results[i]["{}_cov".format(short)] = st["coverage_percent"]
                row = {k2: v for k2, v in attrs[i].items() if not k2.startswith("_")}
                row.update({"surface_ha": st["area_ha"], "moyenne_t_ha": st["mean"], "ecart_type": st["sd"],
                            "total_t": st["total"], "couverture_pct": st["coverage_percent"]})
                rows.append(row)
            sheets.append((os.path.splitext(os.path.basename(rp))[0][:28], rows, None))
            feedback.setProgress(100.0 * (k + 1) / (len(rpaths) + 1))
        if pch:
            g = raster_io.read_band(pch)
            idx, attrs = zonal.zone_index_grid(zpath, g)
            areas = zonal.zonal_class_areas(g, idx, len(attrs), list(change.CHANGE_CODES))
            names = {0: "nf_stable", 1: "f_stable", 2: "deforest", 3: "degrad", 4: "reboise", 5: "f_amelio"}
            for code, n in names.items():
                fields.append(QgsField("ha_" + n, QVariant.Double))
            rows = []
            for i, a in enumerate(areas):
                for code, n in names.items():
                    results[i]["ha_" + n] = a.get(code, 0.0)
                row = {k2: v for k2, v in attrs[i].items() if not k2.startswith("_")}
                row.update({change.CHANGE_CODES[c]: a.get(c, 0.0) for c in names})
                rows.append(row)
            sheets.append(("Changements (ha)", rows, None))
        sink, dest = self.parameterAsSink(parameters, "OUTPUT", context, fields, zl.wkbType(), zl.crs())
        for i, f in enumerate(zl.getFeatures()):
            nf = QgsFeature(fields)
            nf.setGeometry(f.geometry())
            attrs = f.attributes() + [results[i].get(fields.at(j).name()) for j in range(len(zl.fields()), fields.count())]
            nf.setAttributes(attrs)
            sink.addFeature(nf, QgsFeatureSink.Flag.FastInsert)
        xlsx = self.parameterAsFileOutput(parameters, "XLSX", context)
        if xlsx:
            reporting.write_xlsx(sheets, xlsx, ["Rasters : " + "; ".join("r{} = {}".format(i + 1, p) for i, p in enumerate(rpaths))])
        self.log_provenance(parameters, rpaths + [pch, zpath], [xlsx], feedback)
        return {"OUTPUT": dest, "XLSX": xlsx}


class MonitoringRecord(CarbonAlgorithm):
    ALG_ID = "enregistrement_suivi_mrv"
    ALG_NAME = "Enregistrer une mesure de suivi MRV dans un projet"
    ALG_GROUP = "mrv"
    ALG_HELP = ("Calcule, dans le périmètre du projet, la surface forestière (masque forêt), le stock de carbone "
                "(raster t C/ha) et, en option, les surfaces déforestées, dégradées et reboisées (carte des changements), "
                "puis ajoute cette mesure datée au fichier projet (projet.json). Une mesure de même année et même "
                "libellé est remplacée. Les sources et méthodes sont conservées pour la traçabilité.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFile("PROJECT", "Fichier projet (projet.json)", extension="json"))
        self.addParameter(QgsProcessingParameterNumber("YEAR", "Année de la mesure", QgsProcessingParameterNumber.Type.Integer, 2024))
        self.addParameter(QgsProcessingParameterString("LABEL", "Libellé (ex. référence, suivi 1)", "", optional=True))
        self.addParameter(QgsProcessingParameterVectorLayer("PERIMETER", "Périmètre (vide = périmètre du projet)", [QgsProcessing.SourceType.TypeVectorPolygon], optional=True))
        self.addParameter(QgsProcessingParameterRasterLayer("FOREST", "Masque forestier (optionnel)", optional=True))
        self.addParameter(QgsProcessingParameterRasterLayer("CARBON", "Carbone (t C/ha, optionnel)", optional=True))
        self.addParameter(QgsProcessingParameterRasterLayer("AGB", "Biomasse aérienne (t/ha, optionnel)", optional=True))
        self.addParameter(QgsProcessingParameterRasterLayer("CHANGE", "Carte des changements (optionnel)", optional=True))
        self.addParameter(QgsProcessingParameterNumber("U_PERCENT", "Incertitude du stock (%)", QgsProcessingParameterNumber.Type.Double, 0, minValue=0))
        self.addParameter(QgsProcessingParameterString("METHOD", "Méthode / sources (texte libre)", "", optional=True))

    def processAlgorithm(self, parameters, context, feedback):
        ppath = self.parameterAsFile(parameters, "PROJECT", context)
        p = proj.load_project(ppath)
        pl = self.parameterAsVectorLayer(parameters, "PERIMETER", context)
        perim = vector_file_source(pl, context) if pl else p.get("perimeter_path")
        if not perim:
            raise QgsProcessingException("Aucun périmètre : le définir dans le projet ou le fournir ici.")
        rec = {"year": self.parameterAsInt(parameters, "YEAR", context),
               "label": self.parameterAsString(parameters, "LABEL", context),
               "method": self.parameterAsString(parameters, "METHOD", context),
               "sources": {}}
        inputs = []

        def zone_total(path, density=True, value_filter=None):
            g = raster_io.read_band(path)
            if value_filter is not None:
                g = g.like(np.where(np.isnan(g.data), np.nan, np.where(value_filter(g.data), 1.0, 0.0)))
            idx, attrs = zonal.zone_index_grid(perim, g)
            idx = np.where(idx >= 0, 0, -1)  # whole perimeter as one zone
            return zonal.zonal_stats(g, idx, 1)[0]

        pf = self.raster_path(parameters, "FOREST", context, False)
        if pf:
            st = zone_total(pf, value_filter=lambda a: a == 1)
            rec["forest_area_ha"] = st["total"]
            rec["perimeter_area_ha"] = st["area_ha"]
            rec["sources"]["forest"] = pf
            inputs.append(pf)
        pc = self.raster_path(parameters, "CARBON", context, False)
        if pc:
            st = zone_total(pc)
            rec["carbon_stock_tc"] = st["total"]
            rec["carbon_mean_tc_ha"] = st["mean"]
            rec["co2e_stock_t"] = float(carbon.carbon_to_co2e(st["total"]))
            rec["perimeter_area_ha"] = st["area_ha"]
            rec["sources"]["carbon"] = pc
            inputs.append(pc)
        pa = self.raster_path(parameters, "AGB", context, False)
        if pa:
            rec["agb_t"] = zone_total(pa)["total"]
            rec["sources"]["agb"] = pa
            inputs.append(pa)
        pch = self.raster_path(parameters, "CHANGE", context, False)
        if pch:
            for code, key in ((2, "deforested_area_ha"), (3, "degraded_area_ha"), (4, "planted_area_ha")):
                rec[key] = zone_total(pch, value_filter=lambda a, c=code: a == c)["total"]
            rec["sources"]["change"] = pch
            inputs.append(pch)
        u = self.parameterAsDouble(parameters, "U_PERCENT", context)
        if u:
            rec["uncertainty_percent"] = u
        if len(rec) <= 4:
            raise QgsProcessingException("Fournir au moins un raster (forêt, carbone, biomasse ou changements).")
        proj.add_monitoring_record(p, rec)
        proj.save_in_place(ppath, p)
        for k, v in rec.items():
            if k != "sources":
                feedback.pushInfo("{} : {}".format(k, v))
        self.log_provenance(parameters, inputs, [ppath], feedback)
        return {"PROJECT": ppath, "RECORD": json.dumps(rec, ensure_ascii=False)}


class EmissionReductions(CarbonAlgorithm):
    ALG_ID = "reductions_emissions"
    ALG_NAME = "Réductions d'émissions et absorptions estimées (non certifiées)"
    ALG_GROUP = "mrv"
    ALG_HELP = ("Calcule les réductions nettes estimées sur une période : (émissions du scénario de référence - "
                "émissions du projet + absorptions) - fuites, puis déduction d'incertitude (borne basse de l'IC 95 %) "
                "et mise en réserve tampon pour le risque de non-permanence. Les taux de fuite, de tampon et la règle "
                "d'incertitude dépendent de la méthodologie et du standard visés. Résultat : une estimation, pas des "
                "crédits carbone ; un crédit n'existe qu'après vérification par un organisme accrédité et émission par "
                "un registre.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterNumber("BASELINE", "Émissions du scénario de référence (t CO2e)", QgsProcessingParameterNumber.Type.Double, 0))
        self.addParameter(QgsProcessingParameterNumber("PROJECT_EM", "Émissions du projet (t CO2e)", QgsProcessingParameterNumber.Type.Double, 0))
        self.addParameter(QgsProcessingParameterNumber("REMOVALS", "Absorptions du projet (t CO2e)", QgsProcessingParameterNumber.Type.Double, 0))
        self.addParameter(QgsProcessingParameterNumber("LEAKAGE", "Taux de fuite (0-1)", QgsProcessingParameterNumber.Type.Double, 0.1, minValue=0, maxValue=0.99))
        self.addParameter(QgsProcessingParameterNumber("BUFFER", "Taux de réserve tampon (0-1)", QgsProcessingParameterNumber.Type.Double, 0.2, minValue=0, maxValue=0.99))
        self.addParameter(QgsProcessingParameterNumber("U_PERCENT", "Incertitude (%, IC 95 %)", QgsProcessingParameterNumber.Type.Double, 15, minValue=0))
        self.addParameter(QgsProcessingParameterNumber("U_TOL", "Incertitude tolérée sans déduction (%)", QgsProcessingParameterNumber.Type.Double, 0, minValue=0))
        self.addParameter(QgsProcessingParameterFile("PROJECT", "Fichier projet à mettre à jour (optionnel)", extension="json", optional=True))
        self.addParameter(QgsProcessingParameterFileDestination("REPORT", "Rapport HTML", "HTML (*.html)", optional=True))

    def processAlgorithm(self, parameters, context, feedback):
        r = mrv.emission_reductions(
            self.parameterAsDouble(parameters, "BASELINE", context),
            self.parameterAsDouble(parameters, "PROJECT_EM", context),
            self.parameterAsDouble(parameters, "REMOVALS", context),
            self.parameterAsDouble(parameters, "LEAKAGE", context),
            self.parameterAsDouble(parameters, "BUFFER", context),
            self.parameterAsDouble(parameters, "U_PERCENT", context),
            self.parameterAsDouble(parameters, "U_TOL", context))
        for k, v in r.items():
            if k != "avertissement":
                feedback.pushInfo("{} : {}".format(k, round(v, 2) if isinstance(v, float) else v))
        feedback.pushWarning(mrv.DISCLAIMER)
        ppath = self.parameterAsFile(parameters, "PROJECT", context)
        if ppath:
            p = proj.load_project(ppath)
            p.setdefault("baseline", {})["last_estimate"] = r
            proj.save_in_place(ppath, p)
        rpt = self.parameterAsFileOutput(parameters, "REPORT", context)
        if rpt:
            rows = [{"Poste": k, "Valeur (t CO2e)": v} for k, v in r.items() if isinstance(v, float)]
            self.write_html_report(rpt, "Réductions d'émissions estimées", [("Calcul", reporting.html_table(rows))])
        return dict({"REPORT": rpt}, **{k.upper(): v for k, v in r.items() if isinstance(v, float)})
