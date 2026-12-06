# -*- coding: utf-8 -*-
"""Carbon project records stored as JSON files (one file per project).

A project folder holds ``projet.json`` and, optionally, the perimeter
layer and outputs. JSON keeps the record readable, diff-able and easy to
archive with the MRV evidence.
"""

import datetime
import json
import os
import re
import uuid

PROJECT_TYPES = [
    "REDD+ (déforestation évitée)",
    "Boisement / reboisement (ARR)",
    "Restauration des paysages",
    "Agroforesterie",
    "Gestion forestière améliorée (IFM)",
    "Conservation de la biodiversité",
    "Agriculture durable / carbone des sols",
    "Mangroves / carbone bleu",
    "Autre",
]

METHODOLOGIES = [
    "Lignes directrices GIEC 2006 (raffinement 2019)",
    "Verra VM0047 (ARR)",
    "Verra VM0048 (REDD)",
    "Verra VM0042 (agriculture)",
    "Gold Standard A/R",
    "Plan Vivo",
    "Article 6.4 (Accord de Paris)",
    "Méthode interne / suivi non certifié",
    "Autre",
]

INTERVENTION_TYPES = ["plantation", "reboisement", "restauration", "agroforesterie", "mise en défens",
                      "lutte contre les feux", "sensibilisation", "inventaire", "autre"]

STATUSES = ["Identification", "Conception", "Mise en œuvre", "Suivi", "Vérification", "Clôturé"]


def new_project(name, **kw):
    now = datetime.datetime.now().isoformat(timespec="seconds")
    p = {
        "id": uuid.uuid4().hex[:12],
        "name": name,
        "organization": "",
        "country": "",
        "region": "",
        "perimeter_path": "",
        "project_type": PROJECT_TYPES[0],
        "area_ha": None,
        "start_year": datetime.date.today().year,
        "crediting_years": None,
        "methodology": METHODOLOGIES[0],
        "status": STATUSES[0],
        "target_tco2e": None,
        "target_area_ha": None,
        "indicators": [],
        "baseline": {},
        "interventions": [],
        "monitoring": [],
        "notes": "",
        "created": now,
        "modified": now,
    }
    p.update(kw)
    return p


def slug(name):
    s = re.sub(r"[^A-Za-z0-9_-]+", "_", name.strip())[:50].strip("_")
    return s or "projet"


def project_dir(root, project):
    return os.path.join(root, "{}_{}".format(slug(project["name"]), project["id"]))


def save_project(root, project):
    folder = project_dir(root, project)
    os.makedirs(folder, exist_ok=True)
    project["modified"] = datetime.datetime.now().isoformat(timespec="seconds")
    path = os.path.join(folder, "projet.json")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(project, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    return path


def save_in_place(path, project):
    """Rewrite an existing projet.json atomically."""
    project["modified"] = datetime.datetime.now().isoformat(timespec="seconds")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(project, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    return path


def load_project(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def list_projects(root):
    out = []
    if not root or not os.path.isdir(root):
        return out
    for d in sorted(os.listdir(root)):
        p = os.path.join(root, d, "projet.json")
        if os.path.isfile(p):
            try:
                out.append((p, load_project(p)))
            except (ValueError, OSError):
                continue
    return out


def add_intervention(project, date, kind, area_ha=None, description="", species="", trees_planted=None,
                     survival_rate=None):
    project.setdefault("interventions", []).append({
        "date": date,
        "type": kind,
        "area_ha": area_ha,
        "description": description,
        "species": species,
        "trees_planted": trees_planted,
        "survival_rate": survival_rate,
    })
    return project


def add_monitoring_record(project, record):
    """Add or replace the monitoring record of a given year/label."""
    recs = project.setdefault("monitoring", [])
    key = (record.get("year"), record.get("label", ""))
    recs[:] = [r for r in recs if (r.get("year"), r.get("label", "")) != key]
    record.setdefault("recorded", datetime.datetime.now().isoformat(timespec="seconds"))
    recs.append(record)
    recs.sort(key=lambda r: r.get("year", 0))
    return project


def validate_project(project):
    errors = []
    if not project.get("name"):
        errors.append("Nom du projet obligatoire.")
    sy = project.get("start_year")
    if sy and not (1950 <= int(sy) <= 2100):
        errors.append("Année de démarrage hors plage.")
    for k in ("area_ha", "target_tco2e", "target_area_ha"):
        v = project.get(k)
        if v not in (None, "") and float(v) < 0:
            errors.append("{} ne peut pas être négatif.".format(k))
    pp = project.get("perimeter_path")
    if pp and not os.path.exists(pp.split("|")[0]):
        errors.append("Fichier du périmètre introuvable : {}".format(pp))
    return errors
