# -*- coding: utf-8 -*-
"""Dashboard (overview) and Module 6 - MRV pages."""

import os

from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (QComboBox, QDoubleSpinBox, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout,
                                 QHeaderView, QLabel, QMessageBox, QPushButton, QScrollArea, QTableWidget,
                                 QTableWidgetItem, QVBoxLayout, QWidget)

from ..core import carbon, mrv, project as proj
from ..processing_provider.alg_report import LABELS
from .common import KpiCard, fmt, info_label, log, projects_root, run_algorithm_dialog, title_label


class ProjectCombo(QComboBox):
    """Combo listing the projects of the projects folder."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.extra_projects = {}
        self.refresh()

    def refresh(self, select=None):
        cur = select or self.currentData()
        self.blockSignals(True)
        self.clear()
        self.addItem("— choisir un projet —", None)
        for path, p in proj.list_projects(projects_root()):
            self.addItem(p.get("name") or os.path.basename(os.path.dirname(path)), path)
        for path, name in self.extra_projects.items():
            if self.findData(path) < 0:
                self.addItem(name, path)
        self.blockSignals(False)
        i = self.findData(cur) if cur else -1
        self.setCurrentIndex(i if i >= 0 else 0)
        if i >= 0:
            self.currentIndexChanged.emit(i)

    def add_external(self, path):
        try:
            name = proj.load_project(path).get("name")
        except (OSError, ValueError):
            return
        self.extra_projects[path] = name
        self.refresh(path)


def _table(rows, cols, labels=None, height=140):
    t = QTableWidget(len(rows), len(cols))
    t.setHorizontalHeaderLabels([(labels or {}).get(c, c) for c in cols])
    for i, r in enumerate(rows):
        for j, c in enumerate(cols):
            v = r.get(c)
            txt = fmt(v, 2) if isinstance(v, float) else ("" if v is None else str(v))
            it = QTableWidgetItem(txt)
            it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
            if isinstance(v, (int, float)):
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            t.setItem(i, j, it)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    t.horizontalHeader().setStretchLastSection(True)
    t.setMinimumHeight(height)
    return t


class DashboardPage(QWidget):
    goto = pyqtSignal(int)

    STEPS = [
        (1, "Contrôler et préparer les données (images, limites, inventaires)"),
        (2, "Cartographier la forêt et ses changements"),
        (3, "Calculer la biomasse des placettes puis les stocks de carbone"),
        (8, "Calibrer une carte de biomasse (GeoAI) si des placettes existent"),
        (4, "Produire les cartes de potentiel, de priorités et de risque"),
        (5, "Décrire le projet carbone"),
        (6, "Enregistrer les mesures de suivi et estimer les réductions"),
        (9, "Éditer cartes, statistiques et rapports"),
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.addWidget(title_label("Tableau de bord"))
        h = QHBoxLayout()
        h.addWidget(QLabel("Projet :"))
        self.combo = ProjectCombo()
        self.combo.currentIndexChanged.connect(self.update_view)
        h.addWidget(self.combo, 1)
        outer.addLayout(h)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        lay = QVBoxLayout(inner)
        grid = QGridLayout()
        self.kpis = {
            "area": KpiCard("Surface du périmètre", unit="ha"),
            "forest": KpiCard("Surface forestière (dernière mesure)", unit="ha"),
            "stock": KpiCard("Stock de carbone estimé", unit="t CO2e"),
            "delta": KpiCard("Variation de stock depuis la référence", unit="t CO2e"),
            "defo": KpiCard("Déforestation mesurée", unit="ha"),
            "progress": KpiCard("Avancement de l'objectif", unit="%"),
        }
        for i, k in enumerate(self.kpis.values()):
            grid.addWidget(k, i // 3, i % 3)
        lay.addLayout(grid)
        self.chart_box = QVBoxLayout()
        lay.addLayout(self.chart_box)
        self.canvas = None
        self.lbl_info = info_label("")
        lay.addWidget(self.lbl_info)
        gb = QGroupBox("Démarche conseillée")
        v = QVBoxLayout(gb)
        for page, text in self.STEPS:
            b = QPushButton(text)
            b.setStyleSheet("text-align:left;padding:4px;")
            b.clicked.connect(lambda _=False, p=page: self.goto.emit(p))
            v.addWidget(b)
        lay.addWidget(gb)
        lay.addWidget(info_label(mrv.DISCLAIMER, warning=True))
        lay.addStretch(1)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)
        self.update_view()

    def update_view(self, *_):
        path = self.combo.currentData()
        for k in self.kpis.values():
            k.set_value("—")
        if not path:
            self.lbl_info.setText("Aucun projet sélectionné. Créer un projet dans le module 5 ou charger le jeu d'exemple (module 1).")
            self._chart([])
            return
        try:
            p = proj.load_project(path)
        except (OSError, ValueError):
            return
        recs = sorted(p.get("monitoring", []), key=lambda r: r["year"])
        last = recs[-1] if recs else {}
        self.kpis["area"].set_value(fmt(p.get("area_ha") or last.get("perimeter_area_ha"), 0))
        self.kpis["forest"].set_value(fmt(last.get("forest_area_ha"), 0), "ha ({})".format(last.get("year")) if last else "ha")
        if last.get("carbon_stock_tc") is not None:
            self.kpis["stock"].set_value(fmt(float(carbon.carbon_to_co2e(last["carbon_stock_tc"])), 0),
                                         "t CO2e ({}{})".format(last.get("year"), ", ±{:.0f} %".format(last["uncertainty_percent"]) if last.get("uncertainty_percent") else ""))
        ind = mrv.performance_indicators(p, recs)
        if ind.get("variation_stock_co2e_t") is not None:
            self.kpis["delta"].set_value(fmt(ind["variation_stock_co2e_t"], 0), "t CO2e ({})".format(ind.get("periode")))
        defo = sum(r.get("deforested_area_ha") or 0 for r in recs)
        if any(r.get("deforested_area_ha") is not None for r in recs):
            self.kpis["defo"].set_value(fmt(defo, 1))
        if ind.get("avancement_objectif_pct") is not None:
            self.kpis["progress"].set_value(fmt(ind["avancement_objectif_pct"], 1), "% de {} t CO2e".format(fmt(p.get("target_tco2e"))))
        self.lbl_info.setText("{} — {} — {} mesure(s) de suivi, {} intervention(s). Méthodologie : {}.".format(
            p.get("name"), p.get("status"), len(recs), len(p.get("interventions", [])), p.get("methodology")))
        self._chart(recs)

    def _chart(self, recs):
        if self.canvas is not None:
            self.chart_box.removeWidget(self.canvas)
            self.canvas.hide()
            self.canvas.setParent(None)
            self.canvas.deleteLater()
            self.canvas = None
        pts = [r for r in recs if r.get("forest_area_ha") is not None or r.get("carbon_stock_tc") is not None]
        if not pts:
            return
        try:
            from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg
            from matplotlib.figure import Figure
        except Exception:  # noqa: BLE001 - matplotlib optional
            self.canvas = info_label("Graphique indisponible (matplotlib absent).")
            self.chart_box.addWidget(self.canvas)
            return
        fig = Figure(figsize=(5, 2.4), dpi=90)
        ax = fig.add_subplot(111)
        years = [r["year"] for r in pts]
        if any(r.get("carbon_stock_tc") is not None for r in pts):
            ys = [float(carbon.carbon_to_co2e(r["carbon_stock_tc"])) / 1000 if r.get("carbon_stock_tc") is not None else None for r in pts]
            ax.plot(years, ys, "o-", color="#1b7837", label="Stock (kt CO2e)")
            errs = [y * (r.get("uncertainty_percent") or 0) / 100 if y is not None else 0 for y, r in zip(ys, pts)]
            if any(errs):
                ax.errorbar(years, ys, yerr=errs, fmt="none", ecolor="#1b7837", alpha=0.5, capsize=3)
            ax.set_ylabel("kt CO2e")
        if any(r.get("forest_area_ha") is not None for r in pts):
            ax2 = ax.twinx()
            ax2.plot(years, [r.get("forest_area_ha") for r in pts], "s--", color="#8c510a", label="Forêt (ha)")
            ax2.set_ylabel("ha de forêt")
        ax.set_xticks(years)
        ax.grid(alpha=0.3)
        ax.set_title("Suivi du projet (estimations)", fontsize=9)
        fig.tight_layout()
        self.canvas = FigureCanvasQTAgg(fig)
        self.canvas.setMinimumHeight(220)
        self.chart_box.addWidget(self.canvas)


class MrvPage(QWidget):
    changed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.p = None
        self.path = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.addWidget(title_label("Module 6 — Système MRV (mesure, notification, vérification)"))
        h = QHBoxLayout()
        h.addWidget(QLabel("Projet :"))
        self.combo = ProjectCombo()
        self.combo.currentIndexChanged.connect(self.load)
        h.addWidget(self.combo, 1)
        outer.addLayout(h)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        self.lay = QVBoxLayout(inner)
        row = QHBoxLayout()
        b_add = QPushButton("Ajouter une mesure de suivi…")
        b_add.clicked.connect(self.add_record)
        b_zonal = QPushButton("Statistiques par zone…")
        b_zonal.clicked.connect(lambda: run_algorithm_dialog("statistiques_zonales", {}, self))
        b_rep = QPushButton("Rapport de suivi…")
        b_rep.clicked.connect(self.report)
        for b in (b_add, b_zonal, b_rep):
            row.addWidget(b)
        row.addStretch(1)
        self.lay.addLayout(row)
        self.box_records = QVBoxLayout()
        self.lay.addWidget(title_label("Mesures de suivi", 10))
        self.lay.addLayout(self.box_records)
        self.lay.addWidget(title_label("Comparaison entre périodes", 10))
        self.box_cmp = QVBoxLayout()
        self.lay.addLayout(self.box_cmp)
        self.lay.addWidget(title_label("Indicateurs de performance", 10))
        self.box_ind = QVBoxLayout()
        self.lay.addLayout(self.box_ind)

        gb = QGroupBox("Réductions d'émissions et absorptions estimées (non certifiées)")
        form = QFormLayout(gb)
        self.sp = {}
        for key, label, mx, dec, val in (("baseline", "Émissions du scénario de référence (t CO2e)", 1e12, 0, 0),
                                         ("project", "Émissions du projet (t CO2e)", 1e12, 0, 0),
                                         ("removals", "Absorptions du projet (t CO2e)", 1e12, 0, 0),
                                         ("leakage", "Taux de fuite", 0.99, 3, 0.1),
                                         ("buffer", "Taux de réserve tampon (non-permanence)", 0.99, 3, 0.2),
                                         ("u", "Incertitude (% IC 95 %)", 500, 1, 15),
                                         ("tol", "Incertitude tolérée sans déduction (%)", 100, 1, 0)):
            s = QDoubleSpinBox()
            s.setRange(-1e12 if key in ("removals",) else 0, mx)
            s.setDecimals(dec)
            s.setGroupSeparatorShown(True)
            s.setValue(val)
            self.sp[key] = s
            form.addRow(label, s)
        hb = QHBoxLayout()
        b_pre = QPushButton("Pré-remplir depuis les mesures")
        b_pre.setToolTip("Absorptions = hausse du stock entre la première et la dernière mesure ; émissions du projet = baisse éventuelle.")
        b_pre.clicked.connect(self.prefill)
        b_calc = QPushButton("Calculer")
        b_calc.clicked.connect(self.compute)
        b_save = QPushButton("Enregistrer dans le projet")
        b_save.clicked.connect(self.save_estimate)
        for b in (b_pre, b_calc, b_save):
            hb.addWidget(b)
        form.addRow(hb)
        self.box_er = QVBoxLayout()
        form.addRow(self.box_er)
        form.addRow(info_label("Notions à documenter dans le dossier du projet : scénario de référence (baseline), "
                               "additionnalité (le projet produit-il un effet qui n'aurait pas eu lieu sans lui ?), "
                               "permanence (risque d'inversion, couvert par la réserve tampon) et fuites (déplacement des "
                               "émissions hors du périmètre). Les taux appliqués doivent venir de la méthodologie retenue."))
        form.addRow(info_label(mrv.DISCLAIMER, warning=True))
        self.lay.addWidget(gb)
        self.lay.addStretch(1)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)
        self.last = None

    def _clear(self, box):
        while box.count():
            w = box.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def load(self, *_):
        self.path = self.combo.currentData()
        for b in (self.box_records, self.box_cmp, self.box_ind):
            self._clear(b)
        if not self.path:
            self.p = None
            self.box_records.addWidget(info_label("Choisir un projet (créé dans le module 5)."))
            return
        self.p = proj.load_project(self.path)
        recs = sorted(self.p.get("monitoring", []), key=lambda r: r["year"])
        if recs:
            keys = [k for k in LABELS if any(r.get(k) is not None for r in recs)]
            self.box_records.addWidget(_table(recs, ["year", "label"] + keys + ["method"],
                                              dict(LABELS, year="Année", label="Libellé", method="Méthode")))
        else:
            self.box_records.addWidget(info_label("Aucune mesure. Utiliser « Ajouter une mesure de suivi » avec les cartes "
                                                  "de forêt, de carbone et de changements de chaque date."))
        cmp_rows = mrv.compare_periods(recs)
        for c in cmp_rows:
            c["indicator"] = LABELS.get(c["indicator"], c["indicator"])
        if cmp_rows:
            self.box_cmp.addWidget(_table(cmp_rows, ["indicator", "year_from", "year_to", "value_from", "value_to", "delta", "annual_delta", "percent"],
                                          {"indicator": "Indicateur", "year_from": "De", "year_to": "À", "value_from": "Initial",
                                           "value_to": "Final", "delta": "Variation", "annual_delta": "Par an", "percent": "%"}))
        else:
            self.box_cmp.addWidget(info_label("Deux mesures au moins sont nécessaires."))
        ind = mrv.performance_indicators(self.p, recs)
        if ind:
            self.box_ind.addWidget(_table([{"Indicateur": mrv.IND_LABELS.get(k, k.replace("_", " ")), "Valeur": v} for k, v in ind.items()],
                                          ["Indicateur", "Valeur"], height=120))
        est = (self.p.get("baseline") or {}).get("last_estimate")
        if est:
            for key, k2 in (("baseline", "baseline_tco2e"), ("project", "project_emissions_tco2e"), ("removals", "removals_tco2e"),
                            ("u", "uncertainty_percent")):
                self.sp[key].setValue(float(est.get(k2) or 0))
            self.compute()

    def add_record(self):
        if not self.path:
            QMessageBox.information(self, "CARBONMAP GIS", "Choisir d'abord un projet.")
            return
        res = run_algorithm_dialog("enregistrement_suivi_mrv", {"PROJECT": self.path}, self)
        if res:
            self.load()
            self.changed.emit(self.path)

    def report(self):
        if not self.path:
            QMessageBox.information(self, "CARBONMAP GIS", "Choisir d'abord un projet.")
            return
        folder = os.path.dirname(self.path)
        run_algorithm_dialog("rapport_projet", {"PROJECT": self.path, "TRACE": folder,
                                                "HTML": os.path.join(folder, "rapport_suivi.html"),
                                                "PDF": os.path.join(folder, "rapport_suivi.pdf"),
                                                "XLSX": os.path.join(folder, "rapport_suivi.xlsx")}, self)

    def prefill(self):
        if not self.p:
            return
        recs = [r for r in sorted(self.p.get("monitoring", []), key=lambda r: r["year"]) if r.get("carbon_stock_tc") is not None]
        if len(recs) < 2:
            QMessageBox.information(self, "CARBONMAP GIS", "Il faut deux mesures de stock de carbone.")
            return
        d = float(carbon.carbon_to_co2e(recs[-1]["carbon_stock_tc"] - recs[0]["carbon_stock_tc"]))
        self.sp["removals"].setValue(max(0.0, d))
        self.sp["project"].setValue(max(0.0, -d))
        u = recs[-1].get("uncertainty_percent")
        if u:
            self.sp["u"].setValue(float(u))
        log("Pré-remplissage : variation de stock {:+,.0f} t CO2e entre {} et {}".format(d, recs[0]["year"], recs[-1]["year"]))

    def compute(self):
        try:
            r = mrv.emission_reductions(self.sp["baseline"].value(), self.sp["project"].value(), self.sp["removals"].value(),
                                        self.sp["leakage"].value(), self.sp["buffer"].value(), self.sp["u"].value(), self.sp["tol"].value())
        except ValueError as exc:
            QMessageBox.warning(self, "CARBONMAP GIS", str(exc))
            return None
        self.last = r
        self._clear(self.box_er)
        lab = {"baseline_tco2e": "Référence", "project_emissions_tco2e": "Émissions du projet", "removals_tco2e": "Absorptions",
               "avoided_emissions_tco2e": "Émissions évitées", "gross_tco2e": "Brut", "leakage_tco2e": "Fuites",
               "net_tco2e": "Net avant incertitude", "uncertainty_deduction_tco2e": "Déduction d'incertitude",
               "buffer_tco2e": "Réserve tampon", "estimated_net_tco2e": "Net estimé (non certifié)"}
        rows = [{"Poste": lab.get(k, k), "t CO2e": v} for k, v in r.items() if k in lab]
        self.box_er.addWidget(_table(rows, ["Poste", "t CO2e"], height=200))
        return r

    def save_estimate(self):
        r = self.compute()
        if r is None or not self.path:
            return
        self.p.setdefault("baseline", {})["last_estimate"] = r
        proj.save_in_place(self.path, self.p)
        log("Estimation des réductions enregistrée dans {}".format(self.path), "succes")
        self.changed.emit(self.path)
