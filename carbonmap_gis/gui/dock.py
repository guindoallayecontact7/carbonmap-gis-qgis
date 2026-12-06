# -*- coding: utf-8 -*-
"""Main CARBONMAP GIS panel: module navigation and pages."""

from qgis.PyQt.QtCore import QSize, Qt
from qgis.PyQt.QtWidgets import (QDockWidget, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QStackedWidget,
                                 QVBoxLayout, QWidget)
from qgis.core import QgsApplication

from .common import ACCENT, icon, log
from .page_mrv import DashboardPage, MrvPage
from .page_projects import ProjectsPage
from .page_settings import JournalPage, SettingsPage
from .page_tools import ToolsPage

NAV = [
    ("Tableau de bord", "/mActionShowAllLayers.svg"),
    ("1  Données", "/mActionAddRasterLayer.svg"),
    ("2  Suivi forestier", "/mIconRaster.svg"),
    ("3  Stocks de carbone", "/mActionCalculateField.svg"),
    ("4  Potentiel carbone", "/mActionShowRasterCalculator.svg"),
    ("5  Projets", "/mActionFileNew.svg"),
    ("6  MRV", "/mActionOpenTable.svg"),
    ("7  GeoAI", "/processingAlgorithm.svg"),
    ("8  Rapports", "/mActionNewLayout.svg"),
    ("Paramètres", "/mActionOptions.svg"),
    ("Journal", "/mMessageLog.svg"),
]


class CarbonMapDock(QDockWidget):
    def __init__(self, iface=None, parent=None):
        super().__init__("CARBONMAP GIS", parent)
        self.setObjectName("CarbonMapDock")
        self.iface = iface
        root = QWidget()
        outer = QVBoxLayout(root)
        outer.setContentsMargins(4, 4, 4, 4)
        head = QLabel("<span style='font-size:14pt;font-weight:bold;color:{0}'>CARBONMAP GIS</span>"
                      "&nbsp;&nbsp;<span style='color:gray'>cartographie, quantification et suivi du carbone</span>".format(ACCENT))
        outer.addWidget(head)
        body = QHBoxLayout()
        self.nav = QListWidget()
        self.nav.setIconSize(QSize(18, 18))
        self.nav.setFixedWidth(170)
        self.nav.setStyleSheet("QListWidget::item{padding:5px;} QListWidget::item:selected{background:" + ACCENT + ";color:white;}")
        for text, ic in NAV:
            self.nav.addItem(QListWidgetItem(QgsApplication.getThemeIcon(ic), text))
        self.stack = QStackedWidget()
        self.dashboard = DashboardPage()
        self.projects = ProjectsPage(iface)
        self.mrv = MrvPage()
        self.settings = SettingsPage(self.refresh_projects)
        self.pages = [
            self.dashboard,
            ToolsPage({"donnees"}, "donnees", iface),
            ToolsPage({"suivi_forestier"}, "suivi_forestier", iface),
            ToolsPage({"stocks_carbone"}, "stocks_carbone", iface),
            ToolsPage({"potentiel_carbone"}, "potentiel_carbone", iface),
            self.projects,
            self.mrv,
            ToolsPage({"geoai"}, "geoai", iface),
            ToolsPage({"rapports", "mrv"}, "rapports", iface),
            self.settings,
            JournalPage(),
        ]
        for p in self.pages:
            self.stack.addWidget(p)
        body.addWidget(self.nav)
        body.addWidget(self.stack, 1)
        outer.addLayout(body, 1)
        self.setWidget(root)
        self.nav.currentRowChanged.connect(self.on_nav)
        self.dashboard.goto.connect(self.nav.setCurrentRow)
        self.projects.project_saved.connect(self.on_project_changed)
        self.mrv.changed.connect(self.on_project_changed)
        self.nav.setCurrentRow(0)
        self.setMinimumWidth(560)
        log("Panneau CARBONMAP GIS ouvert")

    def on_nav(self, row):
        self.stack.setCurrentIndex(row)
        if self.pages[row] is self.dashboard:
            self.dashboard.update_view()

    def on_project_changed(self, path):
        for combo in (self.dashboard.combo, self.mrv.combo):
            if combo.findData(path) < 0:
                combo.add_external(path)
            else:
                combo.refresh(path)
        self.dashboard.update_view()

    def refresh_projects(self):
        self.projects.refresh_list()
        self.dashboard.combo.refresh()
        self.mrv.combo.refresh()

    def show_module(self, row):
        self.nav.setCurrentRow(row)
        self.show()
        self.raise_()
