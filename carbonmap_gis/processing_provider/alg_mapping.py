# -*- coding: utf-8 -*-
"""Module 4 - Carbon Potential Mapping algorithms."""

import numpy as np
from osgeo import gdal
from qgis.core import (QgsProcessing, QgsProcessingException, QgsProcessingParameterBoolean,
                       QgsProcessingParameterEnum, QgsProcessingParameterFeatureSource,
                       QgsProcessingParameterFileDestination, QgsProcessingParameterMultipleLayers,
                       QgsProcessingParameterNumber, QgsProcessingParameterRasterDestination,
                       QgsProcessingParameterRasterLayer, QgsProcessingParameterString)

from ..core import carbon, change, mcda, params, raster_io, reporting, zonal
from .base import CarbonAlgorithm, parse_numbers, vector_file_source

CLASS_METHODS = ["quantile", "jenks", "equal", "fixed"]
CLASS_LABELS = ["Quantiles (effectifs égaux)", "Seuils naturels (Jenks)", "Intervalles égaux", "Seuils fixes"]


def _levels(alg, parameters, context, arr, feedback):
    method = CLASS_METHODS[alg.parameterAsEnum(parameters, "CLASS_METHOD", context)]
    th = parse_numbers(alg.parameterAsString(parameters, "THRESHOLDS", context)) if method == "fixed" else None
    breaks = mcda.class_breaks(arr, method, 5, th)
    feedback.pushInfo("Seuils des 5 niveaux ({}) : {}".format(method, ", ".join("{:.4g}".format(b) for b in breaks)))
    return mcda.classify(arr, breaks), breaks


def _add_class_params(alg, default=0):
    alg.addParameter(QgsProcessingParameterEnum("CLASS_METHOD", "Classification en 5 niveaux", CLASS_LABELS, defaultValue=default))
    alg.addParameter(QgsProcessingParameterString("THRESHOLDS", "Seuils fixes (4 valeurs, si méthode fixe)", optional=True, defaultValue=""))


class ClassifyLevels(CarbonAlgorithm):
    ALG_ID = "classer_niveaux"
    ALG_NAME = "Classer un raster en 5 niveaux de potentiel"
    ALG_GROUP = "mapping"
    ALG_HELP = "Classe un raster continu (stock, potentiel, score) en 5 niveaux : très faible à très élevé. Méthodes : quantiles, Jenks, intervalles égaux ou seuils fixes."

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterRasterLayer("INPUT", "Raster continu"))
        _add_class_params(self)
        self.addParameter(QgsProcessingParameterBoolean("RISK", "Palette de risque (jaune -> rouge)", False))
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT", "Niveaux"))

    def processAlgorithm(self, parameters, context, feedback):
        p = self.raster_path(parameters, "INPUT", context)
        g = raster_io.read_band(p)
        lv, breaks = _levels(self, parameters, context, g.data, feedback)
        out = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        self.write_raster(g.like(lv), out, feedback, gdal.GDT_Byte, 255)
        from .styles import save_qml
        save_qml(out, "risk" if self.parameterAsBool(parameters, "RISK", context) else "levels")
        self.log_provenance(parameters, [p], [out], feedback, ["Seuils : {}".format(breaks)])
        return {"OUTPUT": out, "BREAKS": breaks}


class StockChange(CarbonAlgorithm):
    ALG_ID = "variation_stock"
    ALG_NAME = "Variation de stock entre deux dates (séquestration / émission)"
    ALG_GROUP = "mapping"
    ALG_HELP = ("Méthode de différence des stocks : (C date 2 - C date 1) / années, en t C/ha/an et en t CO2e/ha/an. "
                "Valeurs positives : séquestration nette ; négatives : émission nette. Les deux cartes doivent avoir été "
                "produites avec la même méthode, sinon la différence mesure surtout l'écart de méthode.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterRasterLayer("C1", "Carbone date 1 (t C/ha)"))
        self.addParameter(QgsProcessingParameterRasterLayer("C2", "Carbone date 2 (t C/ha)"))
        self.addParameter(QgsProcessingParameterNumber("YEARS", "Durée de la période (années)", QgsProcessingParameterNumber.Double, 5, minValue=0.1))
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT", "Variation annuelle (t CO2e/ha/an)"))

    def processAlgorithm(self, parameters, context, feedback):
        p1 = self.raster_path(parameters, "C1", context)
        p2 = self.raster_path(parameters, "C2", context)
        a = raster_io.read_band(p1)
        b = raster_io.align([p2], a)[0]
        yrs = self.parameterAsDouble(parameters, "YEARS", context)
        d = carbon.stock_difference(a.data, b.data, yrs)
        co2 = carbon.carbon_to_co2e(d)
        out = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        self.write_raster(a.like(co2), out, feedback)
        from .styles import save_qml
        save_qml(out, "diff", symmetric=True)
        area = a.area_ha_array()
        gain = float(np.nansum(np.where(co2 > 0, co2, 0) * area))
        loss = float(np.nansum(np.where(co2 < 0, co2, 0) * area))
        feedback.pushInfo("Séquestration brute : {:,.0f} t CO2e/an ; émissions brutes : {:,.0f} t CO2e/an ; net : {:,.0f} t CO2e/an".format(gain, -loss, gain + loss))
        self.log_provenance(parameters, [p1, p2], [out], feedback)
        return {"OUTPUT": out, "GAIN_TCO2E_YR": gain, "LOSS_TCO2E_YR": -loss, "NET_TCO2E_YR": gain + loss}


class DeforestationEmissions(CarbonAlgorithm):
    ALG_ID = "emissions_deforestation"
    ALG_NAME = "Carte des émissions liées à la déforestation et à la dégradation"
    ALG_GROUP = "mapping"
    ALG_HELP = ("Émissions (t CO2e par pixel et par hectare) = (C avant - C après) x 44/12 sur les pixels de "
                "déforestation (code 2) et, en option, de dégradation (code 3) de la carte des changements. "
                "C avant : carte de carbone de la date 1. C après : carte de la date 2 si fournie, sinon une valeur "
                "résiduelle constante (ex. carbone d'une jachère ou d'une culture).")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterRasterLayer("CHANGE", "Carte des changements forestiers"))
        self.addParameter(QgsProcessingParameterRasterLayer("C1", "Carbone date 1 (t C/ha)"))
        self.addParameter(QgsProcessingParameterRasterLayer("C2", "Carbone date 2 (t C/ha, optionnel)", optional=True))
        self.addParameter(QgsProcessingParameterNumber("C_AFTER", "Carbone résiduel après déforestation (t C/ha)", QgsProcessingParameterNumber.Double, 0.0, minValue=0))
        self.addParameter(QgsProcessingParameterBoolean("DEGRADATION", "Inclure la dégradation (code 3, nécessite C date 2)", True))
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT", "Émissions (t CO2e/ha)"))

    def processAlgorithm(self, parameters, context, feedback):
        pc = self.raster_path(parameters, "CHANGE", context)
        p1 = self.raster_path(parameters, "C1", context)
        p2 = self.raster_path(parameters, "C2", context, False)
        ch = raster_io.read_band(pc)
        c1 = raster_io.align([p1], ch)[0].data
        c2 = raster_io.align([p2], ch)[0].data if p2 else None
        after = self.parameterAsDouble(parameters, "C_AFTER", context)
        em = np.zeros(ch.shape)
        defo = ch.data == 2
        em[defo] = (c1[defo] - (c2[defo] if c2 is not None else after))
        if self.parameterAsBool(parameters, "DEGRADATION", context):
            if c2 is None:
                feedback.pushWarning("Dégradation ignorée : la carte de carbone de la date 2 est nécessaire.")
            else:
                deg = ch.data == 3
                em[deg] = c1[deg] - c2[deg]
        em = carbon.carbon_to_co2e(np.clip(em, 0, None))
        em[np.isnan(ch.data)] = np.nan
        out = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        self.write_raster(ch.like(em), out, feedback)
        from .styles import save_qml
        save_qml(out, "emission")
        area = ch.area_ha_array()
        tot = float(np.nansum(em * area))
        a_defo = float(np.sum(np.where(defo, area, 0)))
        feedback.pushInfo("Émissions totales : {:,.0f} t CO2e sur {:,.1f} ha déforestés".format(tot, a_defo))
        self.log_provenance(parameters, [pc, p1, p2], [out], feedback)
        return {"OUTPUT": out, "TOTAL_TCO2E": tot, "DEFORESTED_HA": a_defo}


class SequestrationPotential(CarbonAlgorithm):
    ALG_ID = "potentiel_sequestration"
    ALG_NAME = "Potentiel de séquestration et zones de restauration"
    ALG_GROUP = "mapping"
    ALG_HELP = ("Potentiel = carbone de référence - carbone actuel (t C/ha, ramené à 0 si négatif), converti en "
                "CO2e, et rythme annuel si une durée de maturité est donnée. Le carbone de référence est celui d'une "
                "végétation mature locale (valeur constante ou raster, ex. forêt de référence voisine). Les classes "
                "d'occupation du sol exclues (bâti, eau, cultures à conserver...) reçoivent un potentiel nul. "
                "Sorties : potentiel (t CO2e/ha) et carte en 5 niveaux (zones prioritaires de restauration).")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterRasterLayer("CURRENT", "Carbone actuel (t C/ha)"))
        self.addParameter(QgsProcessingParameterRasterLayer("REFERENCE", "Carbone de référence (raster, optionnel)", optional=True))
        self.addParameter(QgsProcessingParameterNumber("REF_VALUE", "Carbone de référence constant (t C/ha)", QgsProcessingParameterNumber.Double, 60.0, minValue=0))
        self.addParameter(QgsProcessingParameterNumber("MATURITY", "Durée pour atteindre la référence (ans, 0 = non calculé)", QgsProcessingParameterNumber.Double, 20, minValue=0))
        self.addParameter(QgsProcessingParameterRasterLayer("LANDCOVER", "Occupation du sol (exclusions, optionnel)", optional=True))
        self.addParameter(QgsProcessingParameterString("EXCLUDE", "Codes exclus", "50;80", optional=True))
        _add_class_params(self)
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT", "Potentiel (t CO2e/ha)"))
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT_RATE", "Rythme annuel (t CO2e/ha/an)", optional=True))
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT_LEVELS", "Niveaux de potentiel"))

    def processAlgorithm(self, parameters, context, feedback):
        pc = self.raster_path(parameters, "CURRENT", context)
        cur = raster_io.read_band(pc)
        pr = self.raster_path(parameters, "REFERENCE", context, False)
        ref = raster_io.align([pr], cur)[0].data if pr else np.full(cur.shape, self.parameterAsDouble(parameters, "REF_VALUE", context))
        mat = self.parameterAsDouble(parameters, "MATURITY", context)
        gap, rate = carbon.sequestration_potential(cur.data, ref, mat or None)
        pl = self.raster_path(parameters, "LANDCOVER", context, False)
        if pl:
            lc = raster_io.align([pl], cur, "near")[0].data
            codes = [int(c) for c in parse_numbers(self.parameterAsString(parameters, "EXCLUDE", context))]
            ex = np.isin(lc, codes)
            gap = np.where(ex & np.isfinite(gap), 0.0, gap)
            if rate is not None:
                rate = np.where(ex & np.isfinite(rate), 0.0, rate)
            feedback.pushInfo("Pixels exclus : {}".format(int(ex.sum())))
        pot = carbon.carbon_to_co2e(gap)
        out = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        self.write_raster(cur.like(pot), out, feedback)
        from .styles import save_qml
        save_qml(out, "carbon")
        res = {"OUTPUT": out}
        out_rate = self.parameterAsOutputLayer(parameters, "OUTPUT_RATE", context)
        if out_rate and rate is not None:
            self.write_raster(cur.like(carbon.carbon_to_co2e(rate)), out_rate, feedback)
            save_qml(out_rate, "carbon")
            res["OUTPUT_RATE"] = out_rate
        pos = np.where(pot > 0, pot, np.nan)
        lv, breaks = _levels(self, parameters, context, pos, feedback)
        lv = np.where((pot == 0), 0, lv)
        lv[np.isnan(pot)] = np.nan
        out_lv = self.parameterAsOutputLayer(parameters, "OUTPUT_LEVELS", context)
        self.write_raster(cur.like(lv), out_lv, feedback, gdal.GDT_Byte, 255)
        from .styles import apply_style  # noqa: F401
        save_qml(out_lv, "levels", labels={0: "Aucun potentiel / exclu"})
        res["OUTPUT_LEVELS"] = out_lv
        tot = float(np.nansum(pot * cur.area_ha_array()))
        feedback.pushInfo("Potentiel total : {:,.0f} t CO2e (écart à la référence, non annualisé)".format(tot))
        self.log_provenance(parameters, [pc, pr, pl], [out, out_rate, out_lv], feedback)
        res["TOTAL_TCO2E"] = tot
        return res


class PriorityMCDA(CarbonAlgorithm):
    ALG_ID = "zones_prioritaires_amc"
    ALG_NAME = "Zones prioritaires (analyse multicritère pondérée, AHP)"
    ALG_GROUP = "mapping"
    ALG_HELP = ("Combine plusieurs critères raster normalisés (0-1) par somme pondérée. Pour chaque critère, dans "
                "l'ordre des couches : poids et sens (« + » = plus la valeur est forte, plus la zone est prioritaire ; "
                "« - » = l'inverse, ex. distance, pente). Poids directs (ex. « 3,2,1 ») ou matrice AHP de comparaison "
                "par paires écrite ligne par ligne (« 1,3,5; 1/3,1,2; 1/5,1/2,1 ») : le ratio de cohérence est vérifié "
                "(< 0,10). Masque d'exclusion optionnel (1 = exclu). Sorties : score 0-1 et 5 niveaux de priorité.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterMultipleLayers("CRITERIA", "Critères (rasters)", QgsProcessing.TypeRaster))
        self.addParameter(QgsProcessingParameterString("DIRECTIONS", "Sens des critères (+ ou -, séparés par des virgules)", "+"))
        self.addParameter(QgsProcessingParameterEnum("WEIGHT_MODE", "Pondération", ["Poids directs", "Matrice AHP"], defaultValue=0))
        self.addParameter(QgsProcessingParameterString("WEIGHTS", "Poids ou matrice AHP", "1"))
        self.addParameter(QgsProcessingParameterRasterLayer("EXCLUSION", "Masque d'exclusion (1 = exclu, optionnel)", optional=True))
        _add_class_params(self)
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT", "Score de priorité (0-1)"))
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT_LEVELS", "Niveaux de priorité"))

    def processAlgorithm(self, parameters, context, feedback):
        paths = self.raster_paths(parameters, "CRITERIA", context)
        if not paths:
            raise QgsProcessingException("Aucun critère.")
        dirs = [d.strip() for d in self.parameterAsString(parameters, "DIRECTIONS", context).split(",") if d.strip()]
        if len(dirs) == 1 and len(paths) > 1:
            dirs = dirs * len(paths)
        if len(dirs) != len(paths):
            raise QgsProcessingException("{} critères mais {} sens indiqués.".format(len(paths), len(dirs)))
        txt = self.parameterAsString(parameters, "WEIGHTS", context)
        if self.parameterAsEnum(parameters, "WEIGHT_MODE", context) == 1:
            rows = [[_frac(x) for x in r.split(",") if x.strip()] for r in txt.split(";") if r.strip()]
            try:
                w, cons = mcda.ahp_weights(rows)
            except ValueError as exc:
                raise QgsProcessingException(str(exc))
            feedback.pushInfo("Poids AHP : {} ; RC = {:.3f} ({})".format(", ".join("{:.3f}".format(x) for x in w), cons["cr"],
                                                                        "cohérent" if cons["consistent"] else "INCOHÉRENT"))
            if not cons["consistent"]:
                feedback.pushWarning("Ratio de cohérence >= 0,10 : revoir les comparaisons par paires.")
        else:
            w = parse_numbers(txt)
            if len(w) == 1 and len(paths) > 1:
                w = w * len(paths)
        if len(w) != len(paths):
            raise QgsProcessingException("{} critères mais {} poids.".format(len(paths), len(w)))
        ref = raster_io.read_band(paths[0])
        grids = [ref] + raster_io.align(paths[1:], ref)
        crit = [mcda.normalize(g.data, "cost" if d == "-" else "benefit") for g, d in zip(grids, dirs)]
        pe = self.raster_path(parameters, "EXCLUSION", context, False)
        ex = raster_io.align([pe], ref, "near")[0].data if pe else None
        score = mcda.weighted_overlay(crit, w, ex)
        out = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        self.write_raster(ref.like(score), out, feedback)
        from .styles import save_qml
        save_qml(out, "score")
        lv, breaks = _levels(self, parameters, context, score, feedback)
        out_lv = self.parameterAsOutputLayer(parameters, "OUTPUT_LEVELS", context)
        self.write_raster(ref.like(lv), out_lv, feedback, gdal.GDT_Byte, 255)
        save_qml(out_lv, "levels")
        self.log_provenance(parameters, paths + [pe], [out, out_lv], feedback, ["Poids normalisés : {}".format(w)])
        return {"OUTPUT": out, "OUTPUT_LEVELS": out_lv, "WEIGHTS": list(np.asarray(w) / np.sum(w))}


class CarbonLossRisk(CarbonAlgorithm):
    ALG_ID = "risque_perte_carbone"
    ALG_NAME = "Zones à risque de perte de carbone"
    ALG_GROUP = "mapping"
    ALG_HELP = ("Indice de risque 0-1 sur les pixels forestiers = moyenne pondérée de : (a) proximité de la "
                "déforestation récente (décroissance exponentielle, demi-distance réglable), (b) proximité des "
                "routes/pistes et (c) des villages (couches vecteur optionnelles), multipliée par le stock de carbone "
                "normalisé quand il est fourni (ce qui est menacé). Sorties : indice et 5 niveaux de risque. "
                "Il s'agit d'un indicateur relatif de priorité de surveillance, pas d'une probabilité.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterRasterLayer("CHANGE", "Carte des changements forestiers"))
        self.addParameter(QgsProcessingParameterRasterLayer("CARBON", "Carbone (t C/ha, optionnel)", optional=True))
        self.addParameter(QgsProcessingParameterFeatureSource("ROADS", "Routes et pistes (optionnel)", [QgsProcessing.TypeVectorLine], optional=True))
        self.addParameter(QgsProcessingParameterFeatureSource("VILLAGES", "Villages / localités (optionnel)", [QgsProcessing.TypeVectorPoint, QgsProcessing.TypeVectorPolygon], optional=True))
        self.addParameter(QgsProcessingParameterNumber("HALF_DEFO", "Demi-distance déforestation (m)", QgsProcessingParameterNumber.Double, 1000, minValue=1))
        self.addParameter(QgsProcessingParameterNumber("HALF_ROAD", "Demi-distance routes (m)", QgsProcessingParameterNumber.Double, 2000, minValue=1))
        self.addParameter(QgsProcessingParameterNumber("HALF_VILLAGE", "Demi-distance villages (m)", QgsProcessingParameterNumber.Double, 3000, minValue=1))
        self.addParameter(QgsProcessingParameterString("WEIGHTS", "Poids déforestation, routes, villages", "0.5,0.25,0.25"))
        _add_class_params(self)
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT", "Indice de risque (0-1)"))
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT_LEVELS", "Niveaux de risque"))

    def processAlgorithm(self, parameters, context, feedback):
        pc = self.raster_path(parameters, "CHANGE", context)
        ch = raster_io.read_band(pc)
        if ch.is_geographic():
            raise QgsProcessingException("Utiliser un SCR projeté (mètres) pour les distances.")
        forest = np.isin(ch.data, [1, 3, 5])
        defo = ch.like(np.where(ch.data == 2, 1.0, 0.0))
        w = parse_numbers(self.parameterAsString(parameters, "WEIGHTS", context))
        if len(w) != 3:
            raise QgsProcessingException("Trois poids attendus.")
        comps, ws = [], []
        feedback.pushInfo("Distance à la déforestation...")
        d = zonal.proximity(defo).data
        if np.all(np.isnan(d)):
            feedback.pushWarning("Aucun pixel de déforestation : composante ignorée.")
        else:
            comps.append(mcda.proximity_decay(d, self.parameterAsDouble(parameters, "HALF_DEFO", context)))
            ws.append(w[0])
        for key, half, wi in (("ROADS", "HALF_ROAD", w[1]), ("VILLAGES", "HALF_VILLAGE", w[2])):
            lyr = self.parameterAsVectorLayer(parameters, key, context)
            if lyr is None:
                continue
            feedback.pushInfo("Distance : {}...".format(lyr.name()))
            dist = zonal.vector_proximity(vector_file_source(lyr, context), ch).data
            comps.append(mcda.proximity_decay(dist, self.parameterAsDouble(parameters, half, context)))
            ws.append(wi)
        if not comps:
            raise QgsProcessingException("Aucune composante de pression disponible.")
        pressure = mcda.weighted_overlay(comps, ws)
        pcar = self.raster_path(parameters, "CARBON", context, False)
        if pcar:
            c = raster_io.align([pcar], ch)[0].data
            pressure = pressure * mcda.normalize(c, "benefit")
        risk = np.where(forest, pressure, np.nan)
        out = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        self.write_raster(ch.like(risk), out, feedback)
        from .styles import save_qml
        save_qml(out, "emission")
        lv, breaks = _levels(self, parameters, context, risk, feedback)
        out_lv = self.parameterAsOutputLayer(parameters, "OUTPUT_LEVELS", context)
        self.write_raster(ch.like(lv), out_lv, feedback, gdal.GDT_Byte, 255)
        save_qml(out_lv, "risk")
        self.log_provenance(parameters, [pc, pcar], [out, out_lv], feedback)
        return {"OUTPUT": out, "OUTPUT_LEVELS": out_lv}


def _frac(x):
    x = x.strip()
    if "/" in x:
        a, b = x.split("/", 1)
        return float(a) / float(b)
    return float(x.replace(",", "."))
