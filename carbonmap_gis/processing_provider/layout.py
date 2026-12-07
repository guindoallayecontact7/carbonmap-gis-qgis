# -*- coding: utf-8 -*-
"""Print layouts (PDF/PNG maps) and HTML -> PDF conversion."""

import datetime
import os

from qgis.core import (Qgis, QgsMessageLog, QgsLayoutExporter, QgsLayoutItemLabel, QgsLayoutItemLegend, QgsLayoutItemMap,
                       QgsLayoutItemPicture, QgsLayoutItemScaleBar, QgsLayoutPoint, QgsLayoutSize,
                       QgsPrintLayout, QgsProject, QgsRectangle, QgsUnitTypes, QgsApplication,
                       QgsLayerTree)
from qgis.PyQt.QtCore import QSizeF
from qgis.PyQt.QtGui import QColor, QFont, QPageSize, QPdfWriter, QTextDocument

from ..core.mrv import DISCLAIMER


def _label(layout, text, x, y, w, h, size=10, bold=False, color="#222222"):
    lab = QgsLayoutItemLabel(layout)
    lab.setText(text)
    f = QFont("Arial")
    f.setPointSizeF(float(size))
    f.setBold(bold)
    try:
        from qgis.core import QgsTextFormat

        fmt = QgsTextFormat()
        fmt.setFont(f)
        fmt.setSize(size)
        fmt.setColor(QColor(color))
        lab.setTextFormat(fmt)
    except Exception:  # noqa: BLE001 - older API
        lab.setFont(f)
        lab.setFontColor(QColor(color))
    layout.addLayoutItem(lab)
    lab.attemptMove(QgsLayoutPoint(x, y, QgsUnitTypes.LayoutUnit.LayoutMillimeters))
    lab.attemptResize(QgsLayoutSize(w, h, QgsUnitTypes.LayoutUnit.LayoutMillimeters))
    return lab


def outline_copies(layers):
    """Copies of polygon layers drawn as outlines (the project styles stay untouched)."""
    from qgis.core import QgsFillSymbol, QgsSingleSymbolRenderer, QgsVectorLayer, QgsWkbTypes

    out = []
    for lyr in layers:
        if isinstance(lyr, QgsVectorLayer) and lyr.geometryType() == QgsWkbTypes.GeometryType.PolygonGeometry:
            c = lyr.clone()
            sym = QgsFillSymbol.createSimple({"color": "0,0,0,0", "outline_color": "35,35,35,255", "outline_width": "0.5"})
            c.setRenderer(QgsSingleSymbolRenderer(sym))
            c.setName(lyr.name())
            out.append(c)
        else:
            out.append(lyr)
    return out


def build_map_layout(layers, title, subtitle="", extent=None, project=None, source_text="", landscape=True, outline_polygons=False):
    """A4 map: title, map, legend, scale bar, north arrow, sources and disclaimer."""
    project = project or QgsProject.instance()
    if outline_polygons:
        layers = outline_copies(layers)
    layout = QgsPrintLayout(project)
    layout.initializeDefaults()
    page = layout.pageCollection().page(0)
    if not landscape:
        page.setPageSize("A4", page.Portrait)
    pw = page.pageSize().width()
    ph = page.pageSize().height()
    _label(layout, title, 10, 6, pw - 20, 10, 16, True, "#1b7837")
    if subtitle:
        _label(layout, subtitle, 10, 16, pw - 20, 6, 9, False, "#444444")
    legend_w = 62
    mp = QgsLayoutItemMap(layout)
    mp.setFrameEnabled(True)
    mp.setLayers(layers)
    layout.addLayoutItem(mp)
    mp.attemptMove(QgsLayoutPoint(10, 24, QgsUnitTypes.LayoutUnit.LayoutMillimeters))
    mp.attemptResize(QgsLayoutSize(pw - 25 - legend_w, ph - 46, QgsUnitTypes.LayoutUnit.LayoutMillimeters))
    ext = extent
    if ext is None:
        ext = QgsRectangle()
        for lyr in layers:
            e = lyr.extent()
            if lyr.crs() != project.crs() and project.crs().isValid():
                from qgis.core import QgsCoordinateTransform

                e = QgsCoordinateTransform(lyr.crs(), project.crs(), project).transformBoundingBox(e)
            if ext.isEmpty():
                ext = QgsRectangle(e)
            else:
                ext.combineExtentWith(e)
    if not project.crs().isValid() and layers:
        mp.setCrs(layers[0].crs())
    ext.scale(1.05)
    mp.zoomToExtent(ext)
    leg = QgsLayoutItemLegend(layout)
    leg.setTitle("Légende")
    leg.setLinkedMap(mp)
    leg.setAutoUpdateModel(False)
    root = QgsLayerTree()
    for lyr in layers:
        root.addLayer(lyr)
    leg.model().setRootGroup(root)
    layout._cm_legend_root = root  # the legend model does not own the tree: keep it alive
    layout._cm_layers = layers  # keep temporary layer copies alive until export
    leg.setColumnCount(1)
    leg.setSymbolWidth(6)
    leg.setSymbolHeight(4)
    leg.setWrapString("|")
    layout.addLayoutItem(leg)
    leg.attemptMove(QgsLayoutPoint(pw - 10 - legend_w, 24, QgsUnitTypes.LayoutUnit.LayoutMillimeters))
    leg.adjustBoxSize()
    sb = QgsLayoutItemScaleBar(layout)
    sb.setStyle("Single Box")
    sb.setLinkedMap(mp)
    sb.applyDefaultSize()
    sb.setNumberOfSegments(3)
    sb.setNumberOfSegmentsLeft(0)
    layout.addLayoutItem(sb)
    sb.attemptMove(QgsLayoutPoint(14, ph - 32, QgsUnitTypes.LayoutUnit.LayoutMillimeters))
    north = os.path.join(QgsApplication.svgPaths()[0] if QgsApplication.svgPaths() else "", "arrows", "NorthArrow_02.svg")
    if os.path.isfile(north):
        pic = QgsLayoutItemPicture(layout)
        pic.setPicturePath(north)
        layout.addLayoutItem(pic)
        pic.attemptMove(QgsLayoutPoint(pw - 25 - legend_w - 4, 28, QgsUnitTypes.LayoutUnit.LayoutMillimeters))
        pic.attemptResize(QgsLayoutSize(10, 14, QgsUnitTypes.LayoutUnit.LayoutMillimeters))
    foot = "{}  |  SCR : {}  |  Produit avec CARBONMAP GIS le {}".format(
        source_text or "Sources : voir le rapport", mp.crs().authid(), datetime.date.today().strftime("%d/%m/%Y"))
    _label(layout, foot, 10, ph - 19, pw - 20, 5, 7, False, "#555555")
    _label(layout, DISCLAIMER, 10, ph - 14, pw - 20, 9, 6.5, False, "#8a6d00")
    return layout


def export_layout(layout, path, dpi=200):
    exp = QgsLayoutExporter(layout)
    if path.lower().endswith(".png"):
        s = QgsLayoutExporter.ImageExportSettings()
        s.dpi = dpi
        res = exp.exportToImage(path, s)
    else:
        s = QgsLayoutExporter.PdfExportSettings()
        s.dpi = dpi
        s.rasterizeWholeImage = False
        res = exp.exportToPdf(path, s)
    if res != QgsLayoutExporter.ExportResult.Success:
        raise RuntimeError("Export de la mise en page impossible (code {}).".format(res))
    return path


def html_to_pdf(html, path):
    """Render an HTML report to an A4 PDF with Qt (no browser needed)."""
    doc = QTextDocument()
    doc.setHtml(html)
    writer = QPdfWriter(path)
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setResolution(150)
    try:
        from qgis.PyQt.QtCore import QMarginsF
        from qgis.PyQt.QtGui import QPageLayout

        writer.setPageMargins(QMarginsF(15, 15, 15, 15), QPageLayout.Unit.Millimeter)
    except Exception as exc:  # noqa: BLE001 - marges par défaut de Qt si l'API diffère
        QgsMessageLog.logMessage("Marges PDF non appliquées : {}".format(exc), "CARBONMAP GIS", Qgis.MessageLevel.Warning)
    doc.setPageSize(QSizeF(writer.width(), writer.height()))
    doc.print_(writer)
    return path
