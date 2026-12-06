# -*- coding: utf-8 -*-
"""Processing provider registering every CARBONMAP GIS algorithm."""

from qgis.core import QgsProcessingProvider
from qgis.PyQt.QtGui import QIcon

from .alg_carbon import BiomassTier1, CarbonStock, InventoryPlots
from .alg_data import AlignRaster, DownloadHansen, DownloadStac, DownloadWorldCover, QualityCheck
from .alg_forest import ForestChange, ForestCover, IndexDifference, TemporalTrend, VegetationIndices
from .alg_geoai import BiomassModel, SupervisedClassification, UnsupervisedClassification
from .alg_mapping import (CarbonLossRisk, ClassifyLevels, DeforestationEmissions, PriorityMCDA,
                          SequestrationPotential, StockChange)
from .alg_mrv import EmissionReductions, MonitoringRecord, ZonalCarbon
from .alg_report import MapReport, ProjectReport
from .base import ICON

ALGORITHMS = [
    QualityCheck, DownloadStac, DownloadWorldCover, DownloadHansen, AlignRaster,
    VegetationIndices, ForestCover, ForestChange, IndexDifference, TemporalTrend,
    InventoryPlots, BiomassTier1, CarbonStock,
    StockChange, DeforestationEmissions, SequestrationPotential, PriorityMCDA, CarbonLossRisk, ClassifyLevels,
    ZonalCarbon, MonitoringRecord, EmissionReductions,
    UnsupervisedClassification, SupervisedClassification, BiomassModel,
    MapReport, ProjectReport,
]


class CarbonMapProvider(QgsProcessingProvider):
    def id(self):
        return "carbonmap"

    def name(self):
        return "CARBONMAP GIS"

    def longName(self):
        return "CARBONMAP GIS : cartographie, quantification et suivi du carbone"

    def icon(self):
        return QIcon(ICON)

    def loadAlgorithms(self):
        for cls in ALGORITHMS:
            self.addAlgorithm(cls())
