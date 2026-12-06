# -*- coding: utf-8 -*-
"""Module 5 - Carbon project management page."""

import os

from qgis.core import (QgsDistanceArea, QgsMapLayerProxyModel, QgsProject, QgsUnitTypes, QgsVectorLayer)
from qgis.gui import QgsMapLayerComboBox
from qgis.PyQt.QtCore import pyqtSignal
from qgis.PyQt.QtWidgets import (QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
                                 QHeaderView, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea,
                                 QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..core import project as proj
from .common import fmt, info_label, log, projects_root, title_label

INTERV_COLS = [("date", "Date"), ("type", "Type"), ("area_ha", "Surface (ha)"), ("species", "Espèces"),
               ("trees_planted", "Plants"), ("survival_rate", "Survie (%)"), ("description", "Description")]


class ProjectsPage(QWidget):
    project_saved = pyqtSignal(str)

    def __init__(self, iface=None, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.current = None
        self.current_path = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.addWidget(title_label("Module 5 — Projets carbone"))
        outer.addWidget(info_label("Chaque projet est un fichier projet.json dans son dossier (sous le dossier des projets "
                                   "défini dans Paramètres). Les mesures de suivi MRV s'y ajoutent au fil des années."))
        top = QHBoxLayout()
        self.cb_projects = QComboBox()
        self.cb_projects.currentIndexChanged.connect(self.on_select)
        top.addWidget(self.cb_projects, 1)
        b_new = QPushButton("Nouveau")
        b_new.clicked.connect(self.new_project)
        b_open = QPushButton("Ouvrir un fichier…")
        b_open.clicked.connect(self.open_file)
        top.addWidget(b_new)
        top.addWidget(b_open)
        outer.addLayout(top)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        lay = QVBoxLayout(inner)
        gb = QGroupBox("Fiche du projet")
        form = QFormLayout(gb)
        self.e_name = QLineEdit()
        self.e_org = QLineEdit()
        self.e_country = QLineEdit()
        self.e_region = QLineEdit()
        self.cb_type = QComboBox()
        self.cb_type.addItems(proj.PROJECT_TYPES)
        self.cb_type.setEditable(True)
        self.cb_method = QComboBox()
        self.cb_method.addItems(proj.METHODOLOGIES)
        self.cb_method.setEditable(True)
        self.cb_status = QComboBox()
        self.cb_status.addItems(proj.STATUSES)
        self.sp_start = QSpinBox()
        self.sp_start.setRange(1950, 2100)
        self.sp_years = QSpinBox()
        self.sp_years.setRange(0, 100)
        self.sp_years.setSpecialValueText("—")
        self.sp_area = _dspin(0, 1e9, 2, " ha")
        self.sp_target = _dspin(0, 1e12, 0, " t CO2e")
        self.sp_target_area = _dspin(0, 1e9, 1, " ha")
        perim = QHBoxLayout()
        self.cb_perim = QgsMapLayerComboBox()
        self.cb_perim.setFilters(QgsMapLayerProxyModel.Filter.PolygonLayer)
        self.cb_perim.setAllowEmptyLayer(True)
        b_area = QPushButton("Calculer la surface")
        b_area.clicked.connect(self.compute_area)
        perim.addWidget(self.cb_perim, 1)
        perim.addWidget(b_area)
        self.e_perim_path = QLineEdit()
        self.e_perim_path.setPlaceholderText("Chemin du fichier du périmètre (renseigné depuis la couche choisie)")
        self.e_indicators = QPlainTextEdit()
        self.e_indicators.setPlaceholderText("Un indicateur de suivi par ligne")
        self.e_indicators.setMaximumHeight(70)
        self.e_notes = QPlainTextEdit()
        self.e_notes.setMaximumHeight(70)
        for label, w in (("Nom *", self.e_name), ("Organisation responsable", self.e_org), ("Pays", self.e_country),
                         ("Région / zone d'intervention", self.e_region), ("Périmètre (couche)", perim),
                         ("Fichier du périmètre", self.e_perim_path), ("Type de projet", self.cb_type),
                         ("Superficie", self.sp_area), ("Année de démarrage", self.sp_start),
                         ("Durée de comptabilisation (ans)", self.sp_years), ("Méthodologie", self.cb_method),
                         ("Statut", self.cb_status), ("Objectif de réduction / séquestration", self.sp_target),
                         ("Objectif de surface restaurée", self.sp_target_area), ("Indicateurs de suivi", self.e_indicators),
                         ("Notes", self.e_notes)):
            form.addRow(label, w)
        self.cb_perim.layerChanged.connect(self.on_perim_layer)
        lay.addWidget(gb)

        gb2 = QGroupBox("Historique des interventions")
        v2 = QVBoxLayout(gb2)
        self.tbl = QTableWidget(0, len(INTERV_COLS))
        self.tbl.setHorizontalHeaderLabels([c[1] for c in INTERV_COLS])
        self.tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.tbl.horizontalHeader().setStretchLastSection(True)
        self.tbl.setMinimumHeight(150)
        v2.addWidget(self.tbl)
        h = QHBoxLayout()
        b_add = QPushButton("Ajouter une intervention")
        b_add.clicked.connect(self.add_row)
        b_del = QPushButton("Retirer la ligne sélectionnée")
        b_del.clicked.connect(lambda: self.tbl.removeRow(self.tbl.currentRow()) if self.tbl.currentRow() >= 0 else None)
        h.addWidget(b_add)
        h.addWidget(b_del)
        h.addStretch(1)
        v2.addLayout(h)
        v2.addWidget(info_label("Types : " + ", ".join(proj.INTERVENTION_TYPES) + ". Date au format AAAA-MM-JJ."))
        lay.addWidget(gb2)
        lay.addStretch(1)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)
        bot = QHBoxLayout()
        self.lbl_path = info_label("")
        bot.addWidget(self.lbl_path, 1)
        b_save = QPushButton("Enregistrer le projet")
        b_save.setDefault(True)
        b_save.clicked.connect(self.save)
        bot.addWidget(b_save)
        outer.addLayout(bot)
        self.refresh_list()

    # ------------------------------------------------------------ list
    def refresh_list(self, select_path=None):
        self.cb_projects.blockSignals(True)
        self.cb_projects.clear()
        self.cb_projects.addItem("— choisir un projet —", None)
        for path, p in proj.list_projects(projects_root()):
            self.cb_projects.addItem("{} ({})".format(p.get("name"), p.get("organization") or "sans organisation"), path)
        if self.current_path and self.cb_projects.findData(self.current_path) < 0:
            self.cb_projects.addItem("{} (fichier externe)".format(self.current.get("name")), self.current_path)
        self.cb_projects.blockSignals(False)
        target = select_path or self.current_path
        if target:
            i = self.cb_projects.findData(target)
            if i >= 0:
                self.cb_projects.setCurrentIndex(i)

    def on_select(self, i):
        path = self.cb_projects.itemData(i)
        if path:
            self.load(path)

    def open_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Ouvrir un projet", projects_root(), "Projet CARBONMAP (projet.json *.json)")
        if path:
            self.load(path)
            self.refresh_list(path)

    def new_project(self):
        self.current = proj.new_project("")
        self.current_path = None
        self.fill(self.current)
        self.cb_projects.setCurrentIndex(0)
        self.e_name.setFocus()

    def load(self, path):
        try:
            self.current = proj.load_project(path)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "CARBONMAP GIS", "Projet illisible : {}".format(exc))
            return
        self.current_path = path
        self.fill(self.current)
        log("Projet ouvert : {}".format(self.current.get("name")))

    # ------------------------------------------------------------ form
    def fill(self, p):
        self.e_name.setText(p.get("name") or "")
        self.e_org.setText(p.get("organization") or "")
        self.e_country.setText(p.get("country") or "")
        self.e_region.setText(p.get("region") or "")
        self.e_perim_path.setText(p.get("perimeter_path") or "")
        _set_combo(self.cb_type, p.get("project_type"))
        _set_combo(self.cb_method, p.get("methodology"))
        _set_combo(self.cb_status, p.get("status"))
        self.sp_start.setValue(int(p.get("start_year") or 2024))
        self.sp_years.setValue(int(p.get("crediting_years") or 0))
        self.sp_area.setValue(float(p.get("area_ha") or 0))
        self.sp_target.setValue(float(p.get("target_tco2e") or 0))
        self.sp_target_area.setValue(float(p.get("target_area_ha") or 0))
        self.e_indicators.setPlainText("\n".join(p.get("indicators") or []))
        self.e_notes.setPlainText(p.get("notes") or "")
        self.tbl.setRowCount(0)
        for it in p.get("interventions", []):
            self.add_row(it)
        self.lbl_path.setText(self.current_path or "Projet non enregistré")

    def add_row(self, data=None):
        r = self.tbl.rowCount()
        self.tbl.insertRow(r)
        data = data if isinstance(data, dict) else {"type": "plantation"}
        for c, (k, _) in enumerate(INTERV_COLS):
            v = data.get(k)
            self.tbl.setItem(r, c, QTableWidgetItem("" if v is None else str(v)))

    def on_perim_layer(self, lyr):
        if isinstance(lyr, QgsVectorLayer) and lyr.providerType() == "ogr":
            self.e_perim_path.setText(lyr.source())

    def compute_area(self):
        lyr = self.cb_perim.currentLayer()
        if not isinstance(lyr, QgsVectorLayer):
            QMessageBox.information(self, "CARBONMAP GIS", "Choisir d'abord la couche du périmètre.")
            return
        da = QgsDistanceArea()
        da.setSourceCrs(lyr.crs(), QgsProject.instance().transformContext())
        da.setEllipsoid(lyr.crs().ellipsoidAcronym() or "EPSG:7030")
        tot = sum(da.measureArea(f.geometry()) for f in lyr.getFeatures())
        ha = da.convertAreaMeasurement(tot, QgsUnitTypes.AreaUnit.AreaHectares)
        self.sp_area.setValue(ha)
        log("Surface du périmètre (ellipsoïdale) : {} ha".format(fmt(ha, 1)))

    def collect(self):
        p = dict(self.current or proj.new_project(""))
        p.update({
            "name": self.e_name.text().strip(),
            "organization": self.e_org.text().strip(),
            "country": self.e_country.text().strip(),
            "region": self.e_region.text().strip(),
            "perimeter_path": self.e_perim_path.text().strip(),
            "project_type": self.cb_type.currentText(),
            "methodology": self.cb_method.currentText(),
            "status": self.cb_status.currentText(),
            "start_year": self.sp_start.value(),
            "crediting_years": self.sp_years.value() or None,
            "area_ha": self.sp_area.value() or None,
            "target_tco2e": self.sp_target.value() or None,
            "target_area_ha": self.sp_target_area.value() or None,
            "indicators": [ligne.strip() for ligne in self.e_indicators.toPlainText().splitlines() if ligne.strip()],
            "notes": self.e_notes.toPlainText(),
        })
        interv = []
        for r in range(self.tbl.rowCount()):
            row = {}
            for c, (k, _) in enumerate(INTERV_COLS):
                it = self.tbl.item(r, c)
                v = it.text().strip() if it else ""
                if k in ("area_ha", "survival_rate", "trees_planted") and v:
                    try:
                        v = float(v.replace(",", "."))
                    except ValueError:
                        raise ValueError("Ligne {} : « {} » n'est pas un nombre ({}).".format(r + 1, v, k))
                row[k] = v if v != "" else None
            if any(v not in (None, "") for v in row.values()):
                interv.append(row)
        p["interventions"] = interv
        return p

    def save(self):
        try:
            p = self.collect()
        except ValueError as exc:
            QMessageBox.warning(self, "CARBONMAP GIS", str(exc))
            return None
        errors = proj.validate_project(p)
        if errors:
            QMessageBox.warning(self, "CARBONMAP GIS", "\n".join(errors))
            return None
        if self.current_path:
            path = proj.save_in_place(self.current_path, p)
        else:
            os.makedirs(projects_root(), exist_ok=True)
            path = proj.save_project(projects_root(), p)
        self.current, self.current_path = p, path
        self.lbl_path.setText(path)
        log("Projet enregistré : {}".format(path), "succes")
        self.refresh_list(path)
        self.project_saved.emit(path)
        return path


def _dspin(lo, hi, dec, suffix):
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(dec)
    s.setSuffix(suffix)
    s.setSpecialValueText("—")
    s.setGroupSeparatorShown(True)
    return s


def _set_combo(cb, text):
    if not text:
        cb.setCurrentIndex(0)
        return
    i = cb.findText(text)
    if i >= 0:
        cb.setCurrentIndex(i)
    elif cb.isEditable():
        cb.setEditText(text)
