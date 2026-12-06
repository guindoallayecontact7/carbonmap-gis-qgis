# -*- coding: utf-8 -*-
"""Settings (folders, scientific parameters) and journal pages."""

import os

from qgis.PyQt.QtCore import QUrl, Qt
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QHeaderView,
                                 QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QTableWidget,
                                 QTableWidgetItem, QVBoxLayout, QWidget)

from ..core import params, provenance
from .common import JOURNAL, info_label, log, projects_root, set_setting, title_label, user_params_path


class SettingsPage(QWidget):
    def __init__(self, on_root_changed=None, parent=None):
        super().__init__(parent)
        self.on_root_changed = on_root_changed
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.addWidget(title_label("Paramètres"))
        gb = QGroupBox("Dossiers")
        f = QFormLayout(gb)
        h = QHBoxLayout()
        self.e_root = QLineEdit(projects_root())
        b = QPushButton("…")
        b.clicked.connect(self.pick_root)
        h.addWidget(self.e_root, 1)
        h.addWidget(b)
        f.addRow("Dossier des projets", h)
        lay.addWidget(gb)

        gb2 = QGroupBox("Paramètres scientifiques par défaut")
        v = QVBoxLayout(gb2)
        v.addWidget(info_label("Ces valeurs pré-remplissent les outils. Elles sont enregistrées dans votre profil QGIS "
                               "(carbonmap_parametres.json) ; les valeurs d'origine restent dans data/defaults.json du plugin."))
        p = params.load_params(user_params_path())
        f2 = QFormLayout()
        self.sp_cf = _spin(p["carbon_fraction"]["value"], 0.3, 0.6, 3)
        self.sp_rho = _spin(p["wood_density_default"]["value"], 0.1, 1.5, 3)
        f2.addRow("Fraction de carbone de la biomasse", self.sp_cf)
        f2.addRow("Densité du bois par défaut (g/cm3)", self.sp_rho)
        v.addLayout(f2)
        self.tbl = QTableWidget(len(p["root_shoot"]), 4)
        self.tbl.setHorizontalHeaderLabels(["Zone", "Ratio racines/tiges", "Source", "Statut"])
        for i, e in enumerate(p["root_shoot"]):
            for j, val in enumerate((e["label"], str(e["ratio"]), e["source"], e.get("statut", ""))):
                it = QTableWidgetItem(val)
                if j != 1:
                    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.tbl.setItem(i, j, it)
        self.tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.tbl.horizontalHeader().setStretchLastSection(True)
        self.tbl.setMinimumHeight(200)
        v.addWidget(self.tbl)
        hb = QHBoxLayout()
        bs = QPushButton("Enregistrer")
        bs.clicked.connect(self.save)
        br = QPushButton("Revenir aux valeurs d'origine")
        br.clicked.connect(self.reset)
        bo = QPushButton("Ouvrir defaults.json")
        bo.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(params.DEFAULTS_PATH)))
        for b in (bs, br, bo):
            hb.addWidget(b)
        hb.addStretch(1)
        v.addLayout(hb)
        lay.addWidget(gb2)
        lay.addStretch(1)

    def pick_root(self):
        d = QFileDialog.getExistingDirectory(self, "Dossier des projets", self.e_root.text())
        if d:
            self.e_root.setText(d)
            set_setting("projects_root", d)
            log("Dossier des projets : {}".format(d))
            if self.on_root_changed:
                self.on_root_changed()

    def save(self):
        p = params.load_params(user_params_path())
        p["carbon_fraction"]["value"] = self.sp_cf.value()
        p["wood_density_default"]["value"] = self.sp_rho.value()
        for i, e in enumerate(p["root_shoot"]):
            try:
                e["ratio"] = float(self.tbl.item(i, 1).text().replace(",", "."))
            except ValueError:
                QMessageBox.warning(self, "CARBONMAP GIS", "Ratio invalide ligne {}.".format(i + 1))
                return
        user = {k: p[k] for k in ("carbon_fraction", "wood_density_default", "root_shoot")}
        user["carbon_fraction"]["statut"] = "modifie_utilisateur"
        user["wood_density_default"]["statut"] = "modifie_utilisateur"
        params.save_user_params(user, user_params_path())
        set_setting("projects_root", self.e_root.text())
        log("Paramètres enregistrés : {}".format(user_params_path()), "succes")

    def reset(self):
        if os.path.isfile(user_params_path()):
            os.remove(user_params_path())
        d = params.load_defaults()
        self.sp_cf.setValue(d["carbon_fraction"]["value"])
        self.sp_rho.setValue(d["wood_density_default"]["value"])
        for i, e in enumerate(d["root_shoot"]):
            self.tbl.item(i, 1).setText(str(e["ratio"]))
        log("Paramètres scientifiques remis aux valeurs d'origine")


class JournalPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.addWidget(title_label("Journal"))
        lay.addWidget(info_label("Messages de la session (aussi dans le panneau Journal des messages de QGIS, onglet "
                                 "« CARBONMAP GIS »). Chaque traitement écrit en outre un journal de traçabilité "
                                 "carbonmap_tracabilite.jsonl à côté de ses sorties."))
        self.list = QListWidget()
        lay.addWidget(self.list, 2)
        for e in JOURNAL.entries:
            self.add(*e)
        JOURNAL.entry_added.connect(self.add)
        h = QHBoxLayout()
        b = QPushButton("Lire un journal de traçabilité…")
        b.clicked.connect(self.open_trace)
        h.addWidget(b)
        h.addStretch(1)
        lay.addLayout(h)
        self.trace = QTableWidget(0, 5)
        self.trace.setHorizontalHeaderLabels(["Date", "Algorithme", "Version", "Entrées (SHA-256 abrégé)", "Sorties"])
        self.trace.horizontalHeader().setStretchLastSection(True)
        lay.addWidget(self.trace, 2)

    def add(self, t, level, msg):
        it = QListWidgetItem("{}  {}".format(t, msg))
        color = {"erreur": "#c62828", "attention": "#b26a00", "succes": "#1b7837"}.get(level)
        if color:
            from qgis.PyQt.QtGui import QColor

            it.setForeground(QColor(color))
        self.list.addItem(it)
        self.list.scrollToBottom()

    def open_trace(self):
        path, _ = QFileDialog.getOpenFileName(self, "Journal de traçabilité", projects_root(), "Traçabilité (*.jsonl)")
        if not path:
            return
        self.load_trace(path)

    def load_trace(self, path):
        entries = provenance.read_log(path)
        self.trace.setRowCount(len(entries))
        for i, e in enumerate(entries):
            ins = ", ".join("{} [{}]".format(os.path.basename(x["path"]), (x.get("sha256") or "")[:10]) for x in e.get("inputs", []))
            outs = ", ".join(os.path.basename(o) for o in e.get("outputs", []))
            for j, v in enumerate((e["date"], e["algorithm"], e.get("version", ""), ins, outs)):
                self.trace.setItem(i, j, QTableWidgetItem(v))
        self.trace.resizeColumnsToContents()


def _spin(v, lo, hi, dec):
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(dec)
    s.setSingleStep(0.01)
    s.setValue(float(v))
    return s
