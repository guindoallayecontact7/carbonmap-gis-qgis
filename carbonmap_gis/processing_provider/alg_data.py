# -*- coding: utf-8 -*-
"""Module 1 - Carbon Data Manager algorithms."""

import os

from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsProcessingException,
                       QgsProcessingParameterBoolean, QgsProcessingParameterCrs, QgsProcessingParameterEnum,
                       QgsProcessingParameterExtent, QgsProcessingParameterFileDestination,
                       QgsProcessingParameterMultipleLayers, QgsProcessingParameterNumber,
                       QgsProcessingParameterRasterDestination, QgsProcessingParameterRasterLayer,
                       QgsProcessingParameterString, QgsProcessing, QgsRasterLayer, QgsVectorLayer)

from ..core import connectors, indices, quality, raster_io, reporting
from .base import CarbonAlgorithm, file_source, vector_file_source


class QualityCheck(CarbonAlgorithm):
    ALG_ID = "controle_qualite"
    ALG_NAME = "Contrôle qualité des données"
    ALG_GROUP = "data"
    ALG_HELP = ("Vérifie les rasters et couches vecteur avant traitement : système de coordonnées, résolution, "
                "valeurs vides (nuages, bords), plage de valeurs, géométries invalides. Produit un rapport HTML "
                "et un tableau CSV. Aucune donnée n'est modifiée.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterMultipleLayers("LAYERS", "Couches à contrôler", QgsProcessing.TypeMapLayer))
        self.addParameter(QgsProcessingParameterString("RANGE", "Plage attendue des rasters (min,max), vide = aucune",
                                                       optional=True, defaultValue=""))
        self.addParameter(QgsProcessingParameterNumber("MAX_NODATA", "Seuil d'alerte de pixels vides (%)",
                                                       QgsProcessingParameterNumber.Double, 30.0, minValue=0, maxValue=100))
        self.addParameter(QgsProcessingParameterFileDestination("REPORT", "Rapport HTML", "HTML (*.html)"))
        self.addParameter(QgsProcessingParameterFileDestination("TABLE", "Tableau des anomalies (CSV)", "CSV (*.csv)",
                                                                optional=True, createByDefault=False))

    def processAlgorithm(self, parameters, context, feedback):
        layers = self.parameterAsLayerList(parameters, "LAYERS", context)
        rng_txt = self.parameterAsString(parameters, "RANGE", context).strip()
        rng = None
        if rng_txt:
            try:
                lo, hi = [float(x) for x in rng_txt.replace(";", ",").split(",")[:2]]
                rng = (lo, hi)
            except ValueError:
                raise QgsProcessingException("Plage invalide : utiliser « min,max ».")
        maxnd = self.parameterAsDouble(parameters, "MAX_NODATA", context)
        sections, rows = [], []
        n_err = 0
        for i, lyr in enumerate(layers):
            if feedback.isCanceled():
                break
            feedback.setProgress(100.0 * i / max(1, len(layers)))
            if isinstance(lyr, QgsRasterLayer):
                rep, issues = quality.check_raster(file_source(lyr), rng, maxnd)
            elif isinstance(lyr, QgsVectorLayer):
                rep, issues = quality.check_vector(vector_file_source(lyr, context))
            else:
                continue
            for lvl, msg in issues:
                rows.append({"couche": lyr.name(), "niveau": lvl, "message": msg})
                n_err += lvl == "erreur"
                (feedback.reportError if lvl == "erreur" else feedback.pushInfo)("{} : {}".format(lyr.name(), msg))
            flat = {k: v for k, v in rep.items() if k != "bandes_stats"}
            body = reporting.html_table([{"Élément": k, "Valeur": v} for k, v in flat.items()])
            if rep.get("bandes_stats"):
                body += reporting.html_table(rep["bandes_stats"])
            body += reporting.html_table([{"Niveau": l, "Message": m} for l, m in issues]) if issues else "<p>Aucune anomalie.</p>"
            sections.append((lyr.name(), body))
        out = self.parameterAsFileOutput(parameters, "REPORT", context)
        self.write_html_report(out, "Contrôle qualité des données", sections,
                               {"Couches contrôlées": len(layers), "Erreurs bloquantes": n_err})
        table = self.parameterAsFileOutput(parameters, "TABLE", context)
        if table:
            reporting.write_csv(rows, table, ["couche", "niveau", "message"])
        return {"REPORT": out, "TABLE": table, "ERRORS": n_err}


class _OnlineBase(CarbonAlgorithm):
    ALG_GROUP = "data"

    def bbox_wgs84(self, parameters, context):
        rect = self.parameterAsExtent(parameters, "EXTENT", context)
        crs = self.parameterAsExtentCrs(parameters, "EXTENT", context)
        wgs = QgsCoordinateReferenceSystem("EPSG:4326")
        if crs.isValid() and crs != wgs:
            rect = QgsCoordinateTransform(crs, wgs, context.transformContext()).transformBoundingBox(rect)
        if rect.isEmpty():
            raise QgsProcessingException("Emprise vide.")
        if rect.width() > 3 or rect.height() > 3:
            raise QgsProcessingException("Emprise trop grande (> 3°) pour un téléchargement en ligne ; la découper.")
        return (rect.xMinimum(), rect.yMinimum(), rect.xMaximum(), rect.yMaximum())

    def dst_crs(self, parameters, context, bbox):
        crs = self.parameterAsCrs(parameters, "CRS", context)
        if crs.isValid():
            return crs.authid() or crs.toWkt()
        lon = (bbox[0] + bbox[2]) / 2.0
        lat = (bbox[1] + bbox[3]) / 2.0
        zone = int((lon + 180) // 6) + 1
        return "EPSG:{}".format((32600 if lat >= 0 else 32700) + zone)


class DownloadStac(_OnlineBase):
    ALG_ID = "telecharger_sentinel_landsat"
    ALG_NAME = "Télécharger Sentinel-2 / Landsat (STAC, en ligne)"
    ALG_HELP = ("Recherche la scène la moins nuageuse sur la période dans le catalogue STAC Earth Search "
                "(Element 84, accès libre, sans compte) et télécharge les bandes bleu, vert, rouge, PIR, SWIR1, "
                "SWIR2 découpées sur l'emprise, dans un GeoTIFF empilé (valeurs numériques brutes). "
                "Utiliser ensuite le capteur « Sentinel-2 L2A » ou « Landsat 8/9 C2 L2 » dans les indices. "
                "Nécessite une connexion Internet. Sans connexion : importer une image locale.")
    COLL = ["sentinel-2-l2a", "landsat-c2-l2"]

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterExtent("EXTENT", "Emprise"))
        self.addParameter(QgsProcessingParameterEnum("COLLECTION", "Collection", ["Sentinel-2 L2A (10 m)", "Landsat 8/9 C2 L2 (30 m)"], defaultValue=0))
        self.addParameter(QgsProcessingParameterString("DATE_FROM", "Date de début (AAAA-MM-JJ)", "2024-01-01"))
        self.addParameter(QgsProcessingParameterString("DATE_TO", "Date de fin (AAAA-MM-JJ)", "2024-03-31"))
        self.addParameter(QgsProcessingParameterNumber("MAX_CLOUD", "Couverture nuageuse maximale (%)", QgsProcessingParameterNumber.Double, 20, minValue=0, maxValue=100))
        self.addParameter(QgsProcessingParameterCrs("CRS", "SCR de sortie (vide = UTM automatique)", optional=True))
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT", "Image empilée"))

    def processAlgorithm(self, parameters, context, feedback):
        bbox = self.bbox_wgs84(parameters, context)
        coll = self.COLL[self.parameterAsEnum(parameters, "COLLECTION", context)]
        d1 = self.parameterAsString(parameters, "DATE_FROM", context)
        d2 = self.parameterAsString(parameters, "DATE_TO", context)
        cloud = self.parameterAsDouble(parameters, "MAX_CLOUD", context)
        out = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        feedback.pushInfo("Recherche STAC {} du {} au {} (nuages <= {} %)".format(coll, d1, d2, cloud))
        try:
            items = connectors.stac_search(bbox, d1, d2, coll, cloud)
        except connectors.ConnectorError as exc:
            raise QgsProcessingException(str(exc))
        if not items:
            raise QgsProcessingException("Aucune scène trouvée : élargir la période ou le seuil de nuages.")
        for it in items[:5]:
            feedback.pushInfo("  {}  {}  nuages {:.1f} %".format(it["id"], it["datetime"], it["cloud"] or 0))
        item = items[0]
        feedback.pushInfo("Scène retenue : {}".format(item["id"]))
        dst = self.dst_crs(parameters, context, bbox)
        res = 10 if coll.startswith("sentinel") else 30
        try:
            connectors.download_stack(item, coll, bbox, "EPSG:4326", out, res, dst,
                                      lambda p, m: (feedback.setProgress(p), feedback.pushInfo(m)))
        except (connectors.ConnectorError, RuntimeError) as exc:
            raise QgsProcessingException("Téléchargement interrompu : {}".format(exc))
        if coll.startswith("sentinel"):
            off = connectors.s2_offset(item)
            sensor = "sentinel2_l2a" if off else "sentinel2_l2a_old"
            feedback.pushInfo("Capteur à choisir dans les indices : « {} » (décalage de réflectance {}).".format(
                indices.SENSORS[sensor]["label"], off))
        self.log_provenance(parameters, [], [out], feedback, ["Scène STAC : {}".format(item["id"])])
        return {"OUTPUT": out, "SCENE": item["id"], "DATE": item["datetime"], "CLOUD": item["cloud"],
                "SENSOR": (("sentinel2_l2a" if connectors.s2_offset(item) else "sentinel2_l2a_old")
                           if coll.startswith("sentinel") else "landsat_c2l2")}


class DownloadWorldCover(_OnlineBase):
    ALG_ID = "telecharger_worldcover"
    ALG_NAME = "Télécharger ESA WorldCover 10 m (en ligne)"
    ALG_HELP = ("Télécharge la carte d'occupation du sol ESA WorldCover (2020 v100 ou 2021 v200, licence CC-BY 4.0) "
                "découpée sur l'emprise. Classes : 10 arbres, 20 arbustes, 30 herbacées, 40 cultures, 50 bâti, "
                "60 sol nu, 80 eau, 90 zone humide, 95 mangroves. Nécessite une connexion Internet.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterExtent("EXTENT", "Emprise"))
        self.addParameter(QgsProcessingParameterEnum("YEAR", "Année", ["2020", "2021"], defaultValue=1))
        self.addParameter(QgsProcessingParameterCrs("CRS", "SCR de sortie (vide = UTM automatique)", optional=True))
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT", "WorldCover"))

    def processAlgorithm(self, parameters, context, feedback):
        bbox = self.bbox_wgs84(parameters, context)
        year = [2020, 2021][self.parameterAsEnum(parameters, "YEAR", context)]
        out = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        dst = self.dst_crs(parameters, context, bbox)
        feedback.pushInfo("Tuiles : {}".format(", ".join(connectors.worldcover_tiles(bbox))))
        try:
            connectors.download_worldcover(bbox, out, year, dst, 10 if dst != "EPSG:4326" else None)
        except connectors.ConnectorError as exc:
            raise QgsProcessingException(str(exc))
        self.log_provenance(parameters, [], [out], feedback, ["ESA WorldCover {}".format(year)])
        return {"OUTPUT": out}


class DownloadHansen(_OnlineBase):
    ALG_ID = "telecharger_hansen_gfw"
    ALG_NAME = "Télécharger Global Forest Change (Hansen / GFW, en ligne)"
    ALG_HELP = ("Télécharge une couche du jeu Global Forest Change (Hansen et al. 2013, Université du Maryland, "
                "utilisé par Global Forest Watch) découpée sur l'emprise : couvert arboré 2000 (%), année de perte "
                "(1 = 2001...), gain, masque de données. La version est modifiable (ex. GFC-2023-v1.11). "
                "Nécessite une connexion Internet.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterExtent("EXTENT", "Emprise"))
        self.addParameter(QgsProcessingParameterEnum("LAYER", "Couche", connectors.HANSEN_LAYERS, defaultValue=1))
        self.addParameter(QgsProcessingParameterString("VERSION", "Version du jeu", connectors.HANSEN_DEFAULT_VERSION))
        self.addParameter(QgsProcessingParameterCrs("CRS", "SCR de sortie (vide = UTM automatique)", optional=True))
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT", "Couche Hansen"))

    def processAlgorithm(self, parameters, context, feedback):
        bbox = self.bbox_wgs84(parameters, context)
        layer = connectors.HANSEN_LAYERS[self.parameterAsEnum(parameters, "LAYER", context)]
        version = self.parameterAsString(parameters, "VERSION", context).strip()
        out = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        dst = self.dst_crs(parameters, context, bbox)
        try:
            connectors.download_hansen(bbox, out, layer, version, dst, 30 if dst != "EPSG:4326" else None)
        except connectors.ConnectorError as exc:
            raise QgsProcessingException(str(exc))
        self.log_provenance(parameters, [], [out], feedback, ["Hansen {} {}".format(version, layer)])
        return {"OUTPUT": out}


class AlignRaster(CarbonAlgorithm):
    ALG_ID = "aligner_raster"
    ALG_NAME = "Aligner un raster sur une grille de référence"
    ALG_GROUP = "data"
    ALG_HELP = ("Reprojette et rééchantillonne un raster sur la grille exacte d'un raster de référence (même SCR, "
                "emprise, résolution). Indispensable avant de combiner des données de sources différentes "
                "(biomasse GEDI ou CCI, sols SoilGrids, WorldCover...). Choisir « plus proche voisin » pour les classes.")
    METHODS = ["near", "bilinear", "cubic", "average", "mode"]

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterRasterLayer("INPUT", "Raster à aligner"))
        self.addParameter(QgsProcessingParameterRasterLayer("REFERENCE", "Raster de référence"))
        self.addParameter(QgsProcessingParameterEnum("METHOD", "Rééchantillonnage",
                                                     ["Plus proche voisin (classes)", "Bilinéaire", "Cubique", "Moyenne", "Mode"],
                                                     defaultValue=1))
        self.addParameter(QgsProcessingParameterNumber("BAND", "Bande", QgsProcessingParameterNumber.Integer, 1, minValue=1))
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT", "Raster aligné"))

    def processAlgorithm(self, parameters, context, feedback):
        src = self.raster_path(parameters, "INPUT", context)
        ref = raster_io.read_band(self.raster_path(parameters, "REFERENCE", context))
        method = self.METHODS[self.parameterAsEnum(parameters, "METHOD", context)]
        band = self.parameterAsInt(parameters, "BAND", context)
        out = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        g = raster_io.warp_to_reference(src, ref, resampling=method, band=band)
        self.write_raster(g, out, feedback)
        self.log_provenance(parameters, [src], [out], feedback)
        return {"OUTPUT": out}
