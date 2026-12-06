# -*- coding: utf-8 -*-
"""Layer styles applied when Processing outputs are loaded in QGIS."""

import os

from qgis.core import (QgsColorRampShader, QgsPalettedRasterRenderer, QgsProcessingLayerPostProcessorInterface,
                       QgsProcessingUtils, QgsRasterBandStats, QgsRasterLayer, QgsRasterShader,
                       QgsSingleBandPseudoColorRenderer)
from qgis.PyQt.QtGui import QColor

from ..core import change, mcda

# Continuous ramps: list of (relative position 0-1, colour)
RAMPS = {
    "ndvi": ["#a50026", "#f46d43", "#fee08b", "#d9ef8b", "#66bd63", "#006837"],
    "biomass": ["#ffffe5", "#d9f0a3", "#78c679", "#238443", "#004529"],
    "carbon": ["#fff7ec", "#c7e9c0", "#41ab5d", "#006d2c", "#00441b"],
    "diff": ["#b2182b", "#ef8a62", "#f7f7f7", "#67a9cf", "#2166ac"],
    "emission": ["#fff5f0", "#fcbba1", "#fb6a4a", "#cb181d", "#67000d"],
    "uncertainty": ["#f7fbff", "#9ecae1", "#4292c6", "#08519c", "#08306b"],
    "score": ["#f7fcb9", "#addd8e", "#41ab5d", "#006837"],
    "distance": ["#081d58", "#225ea8", "#41b6c4", "#c7e9b4", "#ffffd9"],
}

CATEGORIES = {
    "change": (change.CHANGE_CODES, change.CHANGE_COLORS),
    "forest": ({0: "Non-forêt", 1: "Forêt"}, {0: "#f0ead2", 1: "#1b7837"}),
    "levels": (mcda.LEVEL_LABELS, mcda.LEVEL_COLORS),
    "risk": ({1: "Risque très faible", 2: "Risque faible", 3: "Risque moyen", 4: "Risque élevé", 5: "Risque très élevé"},
             mcda.RISK_COLORS),
    "mask": ({0: "Non", 1: "Oui (hors domaine d'apprentissage)"}, {0: "#ffffff00", 1: "#e31a1c"}),
}

_KEEP = []  # post-processors must stay alive until QGIS runs them


class _Styler(QgsProcessingLayerPostProcessorInterface):
    def __init__(self, key, labels=None, symmetric=False):
        super().__init__()
        self.key = key
        self.labels = labels
        self.symmetric = symmetric

    def postProcessLayer(self, layer, context, feedback):
        if isinstance(layer, QgsRasterLayer):
            apply_style(layer, self.key, self.labels, self.symmetric)


def register_style(context, path, key, labels=None, symmetric=False, name=None):
    if not context.willLoadLayerOnCompletion(path):
        return
    details = context.layerToLoadOnCompletionDetails(path)
    if name:
        details.name = name
    s = _Styler(key, labels, symmetric)
    _KEEP.append(s)
    details.setPostProcessor(s)


def apply_style(layer, key, labels=None, symmetric=False):
    if key in CATEGORIES or labels:
        lab, col = CATEGORIES.get(key, ({}, {}))
        lab = dict(lab)
        if labels:
            lab.update(labels)
        classes = []
        palette = ["#1b9e77", "#d95f02", "#7570b3", "#e7298a", "#66a61e", "#e6ab02", "#a6761d", "#666666",
                   "#1f78b4", "#b2df8a", "#fb9a99", "#cab2d6"]
        for i, (code, text) in enumerate(sorted(lab.items())):
            c = QColor(col.get(code, palette[i % len(palette)]))
            classes.append(QgsPalettedRasterRenderer.Class(int(code), c, str(text)))
        r = QgsPalettedRasterRenderer(layer.dataProvider(), 1, classes)
        layer.setRenderer(r)
    else:
        colors = RAMPS.get(key, RAMPS["carbon"])
        stats = layer.dataProvider().bandStatistics(1, QgsRasterBandStats.Min | QgsRasterBandStats.Max |
                                                    QgsRasterBandStats.Mean | QgsRasterBandStats.StdDev)
        lo = stats.mean - 2 * stats.stdDev
        hi = stats.mean + 2 * stats.stdDev
        lo = max(lo, stats.minimumValue)
        hi = min(hi, stats.maximumValue)
        if symmetric:
            m = max(abs(lo), abs(hi))
            lo, hi = -m, m
        if hi <= lo:
            hi = lo + 1
        items = []
        n = len(colors)
        for i, c in enumerate(colors):
            v = lo + (hi - lo) * i / (n - 1)
            items.append(QgsColorRampShader.ColorRampItem(v, QColor(c), "{:.3g}".format(v)))
        fn = QgsColorRampShader(lo, hi)
        fn.setColorRampType(QgsColorRampShader.Interpolated)
        fn.setColorRampItemList(items)
        sh = QgsRasterShader()
        sh.setRasterShaderFunction(fn)
        r = QgsSingleBandPseudoColorRenderer(layer.dataProvider(), 1, sh)
        r.setClassificationMin(lo)
        r.setClassificationMax(hi)
        layer.setRenderer(r)
    layer.triggerRepaint()


def save_qml(path, key, labels=None, symmetric=False):
    """Write a .qml next to a raster so the style follows the file."""
    lyr = QgsRasterLayer(path, os.path.basename(path))
    if not lyr.isValid():
        return None
    apply_style(lyr, key, labels, symmetric)
    qml = os.path.splitext(path)[0] + ".qml"
    lyr.saveNamedStyle(qml)
    return qml
