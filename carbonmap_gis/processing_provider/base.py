# -*- coding: utf-8 -*-
"""Shared base class and helpers for CARBONMAP GIS Processing algorithms."""

import os

from qgis.core import (QgsProcessing, QgsProcessingAlgorithm, QgsProcessingException,
                       QgsProcessingParameterFileDestination,
                       QgsRasterLayer, QgsVectorLayer)
from qgis.PyQt.QtCore import QCoreApplication
from qgis.PyQt.QtGui import QIcon

from ..core import params, provenance, raster_io, reporting
from . import styles

ICON = os.path.join(os.path.dirname(os.path.dirname(__file__)), "resources", "icon.svg")

GROUPS = {
    "data": ("1 - Données (Carbon Data Manager)", "donnees"),
    "forest": ("2 - Suivi forestier (Forest Monitoring)", "suivi_forestier"),
    "carbon": ("3 - Stocks de carbone (Carbon Stock)", "stocks_carbone"),
    "mapping": ("4 - Cartographie du potentiel (Carbon Potential)", "potentiel_carbone"),
    "mrv": ("6 - MRV et statistiques", "mrv"),
    "geoai": ("7 - GeoAI", "geoai"),
    "report": ("8 - Rapports cartographiques", "rapports"),
}


class CarbonAlgorithm(QgsProcessingAlgorithm):
    """Base class: naming, group, help, raster access, provenance."""

    ALG_ID = ""
    ALG_NAME = ""
    ALG_GROUP = "data"
    ALG_HELP = ""

    def tr(self, s):
        return QCoreApplication.translate("CarbonMap", s)

    def createInstance(self):
        return self.__class__()

    def name(self):
        return self.ALG_ID

    def displayName(self):
        return self.ALG_NAME

    def group(self):
        return GROUPS[self.ALG_GROUP][0]

    def groupId(self):
        return GROUPS[self.ALG_GROUP][1]

    def shortHelpString(self):
        return self.ALG_HELP

    def icon(self):
        return QIcon(ICON)

    # ------------------------------------------------------------ helpers
    def raster_path(self, parameters, name, context, required=True):
        lyr = self.parameterAsRasterLayer(parameters, name, context)
        if lyr is None:
            if required:
                raise QgsProcessingException("Raster « {} » manquant.".format(name))
            return None
        return file_source(lyr)

    def raster_paths(self, parameters, name, context):
        lyrs = self.parameterAsLayerList(parameters, name, context)
        return [file_source(lyr) for lyr in lyrs if isinstance(lyr, QgsRasterLayer)]

    def vector_path(self, parameters, name, context, required=True):
        lyr = self.parameterAsVectorLayer(parameters, name, context)
        if lyr is None:
            if required:
                raise QgsProcessingException("Couche « {} » manquante.".format(name))
            return None
        return vector_file_source(lyr, context)

    def log_provenance(self, parameters, inputs, outputs, feedback, notes=None):
        folder = None
        for o in outputs:
            if o and isinstance(o, str) and not o.startswith("memory:"):
                folder = os.path.dirname(os.path.abspath(o.split("|")[0]))
                break
        if not folder:
            return
        try:
            rec = provenance.record(self.id(), {k: v for k, v in parameters.items()}, inputs, outputs, notes)
            path = provenance.append(rec, folder)
            feedback.pushInfo("Traçabilité enregistrée : {}".format(path))
        except Exception as exc:  # noqa: BLE001 - provenance must never break a run
            feedback.pushWarning("Traçabilité non enregistrée : {}".format(exc))

    def write_raster(self, grid, path, feedback, dtype=None, nodata=-9999.0, band_names=None):
        from osgeo import gdal

        raster_io.write_grid(grid, path, dtype or gdal.GDT_Float32, nodata, band_names=band_names)
        feedback.pushInfo("Écrit : {}".format(path))
        return path

    def style_on_load(self, context, path, style_key, **kw):
        styles.register_style(context, path, style_key, **kw)

    def write_html_report(self, path, title, sections, meta=None):
        if not path:
            return None
        html = reporting.html_report(title, sections, meta)
        with open(path, "w", encoding="utf-8") as f:
            f.write(html)
        return path


def user_params_path():
    from qgis.core import QgsApplication

    return os.path.join(QgsApplication.qgisSettingsDirPath(), "carbonmap_parametres.json")


def user_params():
    """Scientific defaults merged with the user's overrides (Paramètres page)."""
    return params.load_params(user_params_path())


def file_source(layer):
    """File path of a GDAL raster layer (error for non-file providers)."""
    if layer.providerType() != "gdal":
        raise QgsProcessingException(
            "La couche « {} » n'est pas un fichier raster (fournisseur {}). Exportez-la d'abord en GeoTIFF.".format(
                layer.name(), layer.providerType()))
    src = layer.source()
    return src


def vector_file_source(layer, context):
    """Path readable by OGR; non-OGR layers are saved to a temporary GeoPackage."""
    if isinstance(layer, QgsVectorLayer) and layer.providerType() == "ogr":
        src = layer.source()
        parts = src.split("|")
        path = parts[0]
        lname = None
        for p in parts[1:]:
            if p.startswith("layername="):
                lname = p.split("=", 1)[1]
        if lname:
            return "{}|{}".format(path, lname)
        return path
    import tempfile

    from qgis.core import QgsVectorFileWriter

    tmp = os.path.join(tempfile.mkdtemp(prefix="carbonmap_"), "couche.gpkg")
    opts = QgsVectorFileWriter.SaveVectorOptions()
    opts.driverName = "GPKG"
    res = QgsVectorFileWriter.writeAsVectorFormatV3(layer, tmp, context.transformContext(), opts)
    if res[0] != QgsVectorFileWriter.WriterError.NoError:
        raise QgsProcessingException("Export temporaire impossible : {}".format(res[1]))
    return tmp


def split_layer_path(path):
    """'file.gpkg|layer' -> ('file.gpkg', 'layer')."""
    if "|" in path:
        p, layer_name = path.split("|", 1)
        return p, layer_name
    return path, None


def report_param(alg, name="REPORT", label="Rapport HTML", optional=True):
    p = QgsProcessingParameterFileDestination(name, label, "HTML (*.html)", optional=optional)
    alg.addParameter(p)
    return p


def parse_mapping(text, value_type=float):
    """'10:120; 20:70' -> {10: 120.0, 20: 70.0}."""
    out = {}
    for part in (text or "").replace("\n", ";").split(";"):
        part = part.strip()
        if not part:
            continue
        if ":" not in part:
            raise QgsProcessingException("Correspondance invalide « {} » (format attendu code:valeur).".format(part))
        k, v = part.split(":", 1)
        out[int(float(k.strip()))] = value_type(v.strip().replace(",", "."))
    return out


def parse_numbers(text):
    vals = []
    for p in (text or "").replace(";", ",").split(","):
        p = p.strip()
        if p:
            vals.append(float(p))
    return vals


SOURCE_TYPES_POLY = [QgsProcessing.SourceType.TypeVectorPolygon]
SOURCE_TYPES_POINT = [QgsProcessing.SourceType.TypeVectorPoint]
