# -*- coding: utf-8 -*-
"""Module 8 - Cartographic reporting algorithms."""

import os

from qgis.core import (QgsProcessing, QgsProcessingAlgorithm, QgsProcessingException,
                       QgsProcessingParameterBoolean, QgsProcessingParameterFile,
                       QgsProcessingParameterFileDestination, QgsProcessingParameterMultipleLayers,
                       QgsProcessingParameterNumber, QgsProcessingParameterString)

from ..core import mrv, project as proj, provenance, reporting
from . import layout as lay
from .base import CarbonAlgorithm

LABELS = {
    "forest_area_ha": "Surface forestière (ha)", "carbon_stock_tc": "Stock de carbone (t C)",
    "co2e_stock_t": "Stock en CO2e (t)", "carbon_mean_tc_ha": "Carbone moyen (t C/ha)", "agb_t": "Biomasse aérienne (t)",
    "deforested_area_ha": "Déforestation (ha)", "degraded_area_ha": "Dégradation (ha)", "planted_area_ha": "Reboisement / regain (ha)",
    "perimeter_area_ha": "Surface du périmètre (ha)", "uncertainty_percent": "Incertitude (%)",
}


class MapReport(CarbonAlgorithm):
    ALG_ID = "carte_pdf"
    ALG_NAME = "Carte professionnelle (PDF ou PNG)"
    ALG_GROUP = "report"
    ALG_HELP = ("Met en page une carte A4 (titre, carte, légende, échelle, nord, sources, avertissement) à partir des "
                "couches choisies (la première est dessinée au-dessus) et l'exporte en PDF ou PNG. Pour un rendu "
                "personnalisé, ouvrir ensuite le gestionnaire de mises en page de QGIS.")

    def flags(self):
        return super().flags() | QgsProcessingAlgorithm.Flag.FlagNoThreading

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterMultipleLayers("LAYERS", "Couches (ordre d'affichage)", QgsProcessing.SourceType.TypeMapLayer))
        self.addParameter(QgsProcessingParameterString("TITLE", "Titre", "Carte du stock de carbone"))
        self.addParameter(QgsProcessingParameterString("SUBTITLE", "Sous-titre", "", optional=True))
        self.addParameter(QgsProcessingParameterString("SOURCES", "Sources des données", "Sources : Sentinel-2 (ESA/Copernicus), inventaire de terrain", optional=True))
        self.addParameter(QgsProcessingParameterBoolean("LANDSCAPE", "Format paysage", True))
        self.addParameter(QgsProcessingParameterBoolean("OUTLINE", "Polygones en contour seulement (style du projet inchangé)", True))
        self.addParameter(QgsProcessingParameterNumber("DPI", "Résolution (dpi)", QgsProcessingParameterNumber.Type.Integer, 200, minValue=72, maxValue=600))
        self.addParameter(QgsProcessingParameterFileDestination("OUTPUT", "Fichier de sortie", "PDF (*.pdf);;PNG (*.png)"))

    def processAlgorithm(self, parameters, context, feedback):
        layers = self.parameterAsLayerList(parameters, "LAYERS", context)
        if not layers:
            raise QgsProcessingException("Aucune couche.")
        out = self.parameterAsFileOutput(parameters, "OUTPUT", context)
        layout = lay.build_map_layout(layers, self.parameterAsString(parameters, "TITLE", context),
                                      self.parameterAsString(parameters, "SUBTITLE", context),
                                      project=context.project(),
                                      source_text=self.parameterAsString(parameters, "SOURCES", context),
                                      landscape=self.parameterAsBool(parameters, "LANDSCAPE", context),
                                      outline_polygons=self.parameterAsBool(parameters, "OUTLINE", context))
        lay.export_layout(layout, out, self.parameterAsInt(parameters, "DPI", context))
        feedback.pushInfo("Carte exportée : {}".format(out))
        return {"OUTPUT": out}


class ProjectReport(CarbonAlgorithm):
    ALG_ID = "rapport_projet"
    ALG_NAME = "Rapport de suivi du projet carbone (HTML, PDF, Excel)"
    ALG_GROUP = "report"
    ALG_HELP = ("Assemble la fiche du projet, l'historique des interventions, les mesures de suivi, la comparaison "
                "entre périodes, les indicateurs de performance, la dernière estimation des réductions d'émissions et "
                "le journal de traçabilité des traitements. Export HTML, PDF et Excel. Le rapport rappelle que les "
                "valeurs sont des estimations non certifiées.")

    def flags(self):
        return super().flags() | QgsProcessingAlgorithm.Flag.FlagNoThreading

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFile("PROJECT", "Fichier projet (projet.json)", extension="json"))
        self.addParameter(QgsProcessingParameterFile("TRACE", "Dossier des sorties (journal de traçabilité, optionnel)", behavior=QgsProcessingParameterFile.Behavior.Folder, optional=True))
        self.addParameter(QgsProcessingParameterFileDestination("HTML", "Rapport HTML", "HTML (*.html)"))
        self.addParameter(QgsProcessingParameterFileDestination("PDF", "Rapport PDF", "PDF (*.pdf)", optional=True))
        self.addParameter(QgsProcessingParameterFileDestination("XLSX", "Classeur Excel", "Excel (*.xlsx)", optional=True))

    def processAlgorithm(self, parameters, context, feedback):
        p = proj.load_project(self.parameterAsFile(parameters, "PROJECT", context))
        html, sheets = build_project_report(p, self.parameterAsFile(parameters, "TRACE", context))
        out = self.parameterAsFileOutput(parameters, "HTML", context)
        with open(out, "w", encoding="utf-8") as f:
            f.write(html)
        res = {"HTML": out}
        pdf = self.parameterAsFileOutput(parameters, "PDF", context)
        if pdf:
            lay.html_to_pdf(html, pdf)
            res["PDF"] = pdf
        xlsx = self.parameterAsFileOutput(parameters, "XLSX", context)
        if xlsx:
            reporting.write_xlsx(sheets, xlsx)
            res["XLSX"] = xlsx
        return res


def build_project_report(p, trace_folder=None):
    meta = {
        "Projet": p.get("name"), "Organisation": p.get("organization"), "Pays / région": "{} / {}".format(p.get("country", ""), p.get("region", "")),
        "Type": p.get("project_type"), "Méthodologie": p.get("methodology"), "Statut": p.get("status"),
        "Superficie (ha)": p.get("area_ha"), "Année de démarrage": p.get("start_year"),
        "Durée de comptabilisation (ans)": p.get("crediting_years"),
        "Objectif (t CO2e)": p.get("target_tco2e"), "Objectif de surface (ha)": p.get("target_area_ha"),
    }
    sections = []
    recs = p.get("monitoring", [])
    if recs:
        keys = [k for k in LABELS if any(r.get(k) is not None for r in recs)]
        rows = [dict({"Année": r.get("year"), "Libellé": r.get("label", "")}, **{LABELS[k]: r.get(k) for k in keys}) for r in recs]
        sections.append(("Mesures de suivi", reporting.html_table(rows)))
        cmp_rows = mrv.compare_periods(recs)
        if cmp_rows:
            for c in cmp_rows:
                c["indicator"] = LABELS.get(c["indicator"], c["indicator"])
            sections.append(("Comparaison entre périodes", reporting.html_table(cmp_rows, labels={
                "indicator": "Indicateur", "year_from": "De", "year_to": "À", "value_from": "Valeur initiale", "value_to": "Valeur finale",
                "delta": "Variation", "annual_delta": "Variation annuelle", "percent": "Variation (%)"})))
    else:
        cmp_rows = []
    ind = mrv.performance_indicators(p, recs)
    if ind:
        sections.append(("Indicateurs de performance", reporting.html_table([{"Indicateur": mrv.IND_LABELS.get(k, k), "Valeur": v} for k, v in ind.items()])))
    if p.get("interventions"):
        sections.append(("Historique des interventions", reporting.html_table(p["interventions"])))
    est = (p.get("baseline") or {}).get("last_estimate")
    if est:
        sections.append(("Dernière estimation des réductions d'émissions (non certifiée)",
                         reporting.html_table([{"Poste": k, "Valeur": v} for k, v in est.items() if k != "avertissement"])))
    sections.append(("Méthodes et sources", "<ul>" + "".join("<li>{} {} : {}</li>".format(r.get("year"), r.get("label", ""), r.get("method") or ", ".join(
        "{} = {}".format(k, os.path.basename(v)) for k, v in (r.get("sources") or {}).items())) for r in recs) + "</ul>"
        if recs else "<p>Aucune mesure enregistrée.</p>"))
    log = provenance.read_log(trace_folder) if trace_folder else []
    if log:
        sections.append(("Traçabilité des traitements", reporting.html_table([
            {"Date": e["date"], "Algorithme": e["algorithm"], "Version": e["version"],
             "Entrées": ", ".join(os.path.basename(i["path"]) for i in e.get("inputs", [])),
             "Sorties": ", ".join(os.path.basename(o) for o in e.get("outputs", []))} for e in log])))
    html = reporting.html_report("Rapport de suivi : {}".format(p.get("name")), sections, meta)
    sheets = [("Projet", [{"Élément": k, "Valeur": v} for k, v in meta.items()], None),
              ("Suivi", recs and [{k: v for k, v in r.items() if k != "sources"} for r in recs] or [], None),
              ("Comparaison", cmp_rows, None),
              ("Indicateurs", [{"Indicateur": k, "Valeur": v} for k, v in ind.items()], None),
              ("Interventions", p.get("interventions", []), None)]
    if log:
        sheets.append(("Traçabilité", [{"date": e["date"], "algorithme": e["algorithm"], "parametres": str(e["parameters"])} for e in log], None))
    return html, sheets
