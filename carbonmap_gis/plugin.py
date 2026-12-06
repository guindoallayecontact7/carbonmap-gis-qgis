# -*- coding: utf-8 -*-
"""CARBONMAP GIS QGIS plugin: panel, menu, toolbar and Processing provider."""

import os

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction, QMenu, QMessageBox

from .processing_provider import CarbonMapProvider

PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
ICON = os.path.join(PLUGIN_DIR, "resources", "icon.svg")

MENU_MODULES = [
    (0, "Tableau de bord"), (1, "1 - Données"), (2, "2 - Suivi forestier"), (3, "3 - Stocks de carbone"),
    (4, "4 - Potentiel carbone"), (5, "5 - Projets carbone"), (6, "6 - MRV"), (7, "7 - GeoAI"),
    (8, "8 - Rapports"), (9, "Paramètres"), (10, "Journal"),
]


class CarbonMapPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.provider = None
        self.dock = None
        self.menu = None
        self.action = None
        self.actions = []

    def initProcessing(self):
        self.provider = CarbonMapProvider()
        QgsApplication.processingRegistry().addProvider(self.provider)

    def initGui(self):
        self.initProcessing()
        self.action = QAction(QIcon(ICON), "CARBONMAP GIS", self.iface.mainWindow())
        self.action.setCheckable(True)
        self.action.setToolTip("CARBONMAP GIS : cartographie, quantification et suivi du carbone")
        self.action.triggered.connect(self.toggle)
        self.iface.addToolBarIcon(self.action)
        self.menu = QMenu("CARBONMAP GIS", self.iface.mainWindow())
        self.menu.setIcon(QIcon(ICON))
        self.menu.addAction(self.action)
        self.menu.addSeparator()
        for row, label in MENU_MODULES:
            a = QAction(label, self.iface.mainWindow())
            a.triggered.connect(lambda _=False, r=row: self.show_module(r))
            self.menu.addAction(a)
            self.actions.append(a)
        self.menu.addSeparator()
        guide = QAction("Guide utilisateur", self.iface.mainWindow())
        guide.triggered.connect(self.open_guide)
        about = QAction("À propos", self.iface.mainWindow())
        about.triggered.connect(self.about)
        self.menu.addAction(guide)
        self.menu.addAction(about)
        self.actions += [guide, about]
        self.iface.pluginMenu().addMenu(self.menu)

    def unload(self):
        if self.provider is not None:
            QgsApplication.processingRegistry().removeProvider(self.provider)
            self.provider = None
        if self.dock is not None:
            self.iface.removeDockWidget(self.dock)
            self.dock.deleteLater()
            self.dock = None
        if self.action is not None:
            self.iface.removeToolBarIcon(self.action)
        if self.menu is not None:
            self.iface.pluginMenu().removeAction(self.menu.menuAction())
            self.menu.deleteLater()
        self.actions = []

    def ensure_dock(self):
        if self.dock is None:
            from .gui.dock import CarbonMapDock

            self.dock = CarbonMapDock(self.iface, self.iface.mainWindow())
            self.iface.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock)
            self.dock.visibilityChanged.connect(self.action.setChecked)
        return self.dock

    def toggle(self, checked):
        if checked:
            self.ensure_dock().show()
        elif self.dock is not None:
            self.dock.hide()

    def show_module(self, row):
        self.ensure_dock().show_module(row)

    def open_guide(self):
        from qgis.PyQt.QtCore import QUrl
        from qgis.PyQt.QtGui import QDesktopServices

        for name in ("GUIDE_UTILISATEUR.html", "GUIDE_UTILISATEUR.md"):
            p = os.path.join(PLUGIN_DIR, "docs", name)
            if os.path.isfile(p):
                QDesktopServices.openUrl(QUrl.fromLocalFile(p))
                return
        QMessageBox.information(self.iface.mainWindow(), "CARBONMAP GIS", "Guide introuvable dans le dossier docs du plugin.")

    def about(self):
        from .core.mrv import DISCLAIMER
        from .core.provenance import plugin_version

        QMessageBox.about(self.iface.mainWindow(), "CARBONMAP GIS",
                          "<b>CARBONMAP GIS {}</b><br>Cartographie, estimation et suivi du carbone forestier et des "
                          "projets de restauration pour QGIS.<br><br>Auteur : Allaye GUINDO<br><br><i>{}</i>".format(plugin_version(), DISCLAIMER))
