# -*- coding: utf-8 -*-
"""Module pages listing their Processing tools, with module-specific extras."""

import os

from qgis.core import QgsApplication, QgsProject, QgsRasterLayer, QgsVectorLayer
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (QHBoxLayout, QHeaderView, QMessageBox, QPushButton, QScrollArea, QTableWidget,
                                 QTableWidgetItem, QVBoxLayout, QWidget)

from ..core import connectors, params
from .common import ToolCard, info_label, log, run_algorithm_dialog, title_label, user_params_path

PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

MODULE_TEXT = {
    "donnees": ("Module 1 — Gestion des données",
                "Contrôler les données avant de calculer, aligner les rasters de sources différentes sur une même grille "
                "et, si la machine est connectée, télécharger Sentinel-2, Landsat, ESA WorldCover ou Global Forest Change. "
                "Aucun outil ne dépend d'Internet : tout fonctionne avec des fichiers locaux."),
    "suivi_forestier": ("Module 2 — Suivi forestier",
                        "Indices de végétation, carte forêt / non-forêt, changements entre deux dates (déforestation, "
                        "dégradation, reboisement) et tendances sur une série d'images."),
    "stocks_carbone": ("Module 3 — Estimation des stocks de carbone",
                       "Des mesures de terrain (inventaire, équations allométriques) aux cartes de carbone : biomasse "
                       "aérienne, souterraine, carbone du sol, carbone total et CO2e. Les mesures de terrain et les "
                       "estimations satellitaires restent distinctes dans les sorties."),
    "potentiel_carbone": ("Module 4 — Cartographie du potentiel carbone",
                          "Séquestration ou émission entre deux dates, émissions de la déforestation, potentiel de "
                          "restauration, zones prioritaires (multicritère, AHP), risque de perte de carbone et "
                          "classement automatique en cinq niveaux."),
    "geoai": ("Module 7 — GeoAI",
              "Classification des formations végétales (non supervisée ou forêt aléatoire avec validation), carte de "
              "biomasse calibrée sur placettes avec validation croisée et masque d'extrapolation. Ces outils complètent "
              "les méthodes classiques : leurs résultats doivent être validés avant tout usage MRV."),
    "rapports": ("Module 8 — Rapports cartographiques",
                 "Cartes PDF ou PNG prêtes à diffuser, statistiques par commune, région ou projet (Excel), rapport de "
                 "suivi du projet (HTML, PDF, Excel)."),
}


class ToolsPage(QWidget):
    def __init__(self, group_ids, key, iface=None, parent=None):
        super().__init__(parent)
        self.iface = iface
        title, text = MODULE_TEXT[key]
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.addWidget(title_label(title))
        outer.addWidget(info_label(text))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        self.lay = QVBoxLayout(inner)
        self.lay.setContentsMargins(0, 0, 0, 0)
        prov = QgsApplication.processingRegistry().providerById("carbonmap")
        self.cards = []
        if prov is not None:
            for alg in prov.algorithms():
                if alg.groupId() in group_ids:
                    card = ToolCard(alg, self.open_tool)
                    self.cards.append(card)
                    self.lay.addWidget(card)
        self.add_extras(key)
        self.lay.addStretch(1)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)

    def open_tool(self, alg_id, params=None):
        p = dict(params or {})
        if self.iface is not None:
            lyr = self.iface.activeLayer()
            alg = QgsApplication.processingRegistry().algorithmById(alg_id)
            if lyr is not None and alg is not None:
                for d in alg.parameterDefinitions():
                    if d.name() in ("INPUT", "AGB", "CURRENT", "CHANGE") and d.type() == "raster" and isinstance(lyr, QgsRasterLayer):
                        p.setdefault(d.name(), lyr.id())
                        break
        return run_algorithm_dialog(alg_id, p, self)

    # -------------------------------------------------------------- extras
    def add_extras(self, key):
        if key == "donnees":
            self.lay.addWidget(title_label("Sources nécessitant un compte ou un téléchargement manuel", 10))
            t = QTableWidget(0, 3)
            t.setHorizontalHeaderLabels(["Source", "Accès", "Utilisation dans CARBONMAP"])
            for row in connectors.manual_sources():
                r = t.rowCount()
                t.insertRow(r)
                for c, v in enumerate(row):
                    it = QTableWidgetItem(v)
                    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    t.setItem(r, c, it)
            t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
            t.horizontalHeader().setStretchLastSection(True)
            t.setMinimumHeight(200)
            self.lay.addWidget(t)
            row = QHBoxLayout()
            b = QPushButton("Charger le jeu de données d'exemple (synthétique)")
            b.clicked.connect(self.load_sample)
            row.addWidget(b)
            row.addStretch(1)
            self.lay.addLayout(row)
        elif key == "stocks_carbone":
            self.lay.addWidget(title_label("Facteurs par défaut utilisés (modifiables dans Paramètres)", 10))
            d = params.load_params(user_params_path())
            rows = [("Fraction de carbone", d["carbon_fraction"]["value"], d["carbon_fraction"]["source"]),
                    ("CO2 / C", round(d["co2_per_c"]["value"], 4), d["co2_per_c"]["source"]),
                    ("Densité du bois par défaut (g/cm3)", d["wood_density_default"]["value"], d["wood_density_default"]["source"])]
            rows += [("Ratio racines/tiges : " + e["label"], e["ratio"], e["source"]) for e in d["root_shoot"]]
            t = QTableWidget(len(rows), 3)
            t.setHorizontalHeaderLabels(["Facteur", "Valeur", "Source"])
            for i, r in enumerate(rows):
                for c, v in enumerate(r):
                    it = QTableWidgetItem(str(v))
                    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    t.setItem(i, c, it)
            t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
            t.horizontalHeader().setStretchLastSection(True)
            t.setMinimumHeight(260)
            self.lay.addWidget(t)
            self.lay.addWidget(info_label("Valeurs de niveau 1 du GIEC à vérifier dans la source avant usage officiel ; "
                                          "préférer des facteurs nationaux ou mesurés.", warning=True))
        elif key == "geoai":
            self.lay.addWidget(info_label(
                "Bonnes pratiques : au moins plusieurs dizaines de placettes couvrant toute la gamme de biomasse ; "
                "validation sur des placettes non utilisées pour l'apprentissage ; examiner le masque d'extrapolation ; "
                "les indices optiques saturent au-delà d'environ 150 à 200 t/ha, préférer alors des prédicteurs radar ou LiDAR "
                "quand ils existent.", warning=True))

    def load_sample(self):
        folder = os.path.join(os.path.dirname(PLUGIN_DIR), "donnees_exemple")
        if not os.path.isdir(folder):
            folder = os.path.join(PLUGIN_DIR, "donnees_exemple")
        if not os.path.isdir(folder):
            QMessageBox.information(self, "CARBONMAP GIS", "Jeu d'exemple introuvable. Il est livré dans le dossier "
                                    "donnees_exemple du dépôt ; il peut être régénéré avec tests/generer_donnees_exemple.py.")
            return
        n = 0
        root = QgsProject.instance().layerTreeRoot()
        grp = root.insertGroup(0, "CARBONMAP - exemple synthétique")
        for f in sorted(os.listdir(folder)):
            p = os.path.join(folder, f)
            if f.endswith(".tif"):
                lyr = QgsRasterLayer(p, os.path.splitext(f)[0])
            elif f.endswith(".gpkg"):
                lyr = QgsVectorLayer(p, os.path.splitext(f)[0], "ogr")
            elif f.endswith(".csv"):
                uri = "file:///{}?delimiter=;&detectTypes=yes".format(p.replace("\\", "/"))
                lyr = QgsVectorLayer(uri, os.path.splitext(f)[0], "delimitedtext")
            else:
                continue
            if lyr.isValid():
                QgsProject.instance().addMapLayer(lyr, False)
                grp.addLayer(lyr)
                n += 1
        log("Jeu d'exemple chargé : {} couches (données synthétiques)".format(n), "succes")
