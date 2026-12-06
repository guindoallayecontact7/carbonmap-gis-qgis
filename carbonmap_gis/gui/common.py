# -*- coding: utf-8 -*-
"""Shared GUI helpers: settings, journal, tool cards, Processing launcher."""

import datetime
import os

from qgis.core import Qgis, QgsApplication, QgsMessageLog, QgsSettings
from qgis.PyQt.QtCore import QObject, Qt, pyqtSignal
from qgis.PyQt.QtGui import QFont, QIcon
from qgis.PyQt.QtWidgets import (QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton, QSizePolicy,
                                 QVBoxLayout)

TAG = "CARBONMAP GIS"
ACCENT = "#1b7837"
PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ICON = os.path.join(PLUGIN_DIR, "resources", "icon.svg")


def icon(name=None):
    if name:
        p = os.path.join(PLUGIN_DIR, "resources", name)
        if os.path.isfile(p):
            return QIcon(p)
        return QgsApplication.getThemeIcon(name)
    return QIcon(ICON)


# ---------------------------------------------------------------- settings
def setting(key, default=None):
    return QgsSettings().value("carbonmap/" + key, default)


def set_setting(key, value):
    QgsSettings().setValue("carbonmap/" + key, value)


def projects_root():
    default = os.path.join(os.path.expanduser("~"), "Documents", "CARBONMAP_projets")
    return setting("projects_root", default) or default


def user_params_path():
    return os.path.join(QgsApplication.qgisSettingsDirPath(), "carbonmap_parametres.json")


# ----------------------------------------------------------------- journal
class Journal(QObject):
    """In-memory journal mirrored in the QGIS message log."""

    entry_added = pyqtSignal(str, str, str)  # time, level, message

    def __init__(self):
        super().__init__()
        self.entries = []

    def log(self, message, level="info"):
        t = datetime.datetime.now().strftime("%H:%M:%S")
        self.entries.append((t, level, message))
        qlevel = {"info": Qgis.MessageLevel.Info, "succes": Qgis.MessageLevel.Success, "attention": Qgis.MessageLevel.Warning, "erreur": Qgis.MessageLevel.Critical}.get(level, Qgis.MessageLevel.Info)
        QgsMessageLog.logMessage(message, TAG, qlevel)
        self.entry_added.emit(t, level, message)


JOURNAL = Journal()


def log(message, level="info"):
    JOURNAL.log(message, level)


# ------------------------------------------------------------- processing
def run_algorithm_dialog(alg_id, params=None, parent=None):
    """Open the standard Processing dialog (parameters, progress bar, log,
    background execution). Returns the results dict or None."""
    import processing

    full = alg_id if ":" in alg_id else "carbonmap:" + alg_id
    alg = QgsApplication.processingRegistry().algorithmById(full)
    if alg is None:
        QMessageBox.critical(parent, TAG, "Algorithme introuvable : {}".format(full))
        return None
    log("Ouverture : {}".format(alg.displayName()))
    try:
        res = processing.execAlgorithmDialog(full, params or {})
    except Exception as exc:  # noqa: BLE001
        log("Erreur {} : {}".format(alg.displayName(), exc), "erreur")
        QMessageBox.critical(parent, TAG, "Erreur : {}".format(exc))
        return None
    if res:
        log("Terminé : {} -> {}".format(alg.displayName(), ", ".join(
            "{}={}".format(k, os.path.basename(str(v)) if isinstance(v, str) else (round(v, 2) if isinstance(v, float) else v))
            for k, v in res.items() if v not in (None, ""))), "succes")
    return res


def short_help(alg, limit=230):
    """First sentence of the help, or the text cut at a word boundary."""
    txt = alg.shortHelpString() or ""
    cut = txt.find(". ")
    if 0 < cut < limit:
        return txt[: cut + 1]
    if len(txt) <= limit:
        return txt
    return txt[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "…"


# ------------------------------------------------------------------ widgets
def title_label(text, size=13):
    lab = QLabel(text)
    f = QFont()
    f.setPointSize(size)
    f.setBold(True)
    lab.setFont(f)
    lab.setStyleSheet("color: {};".format(ACCENT))
    return lab


def info_label(text, warning=False):
    lab = QLabel(text)
    lab.setWordWrap(True)
    lab.setTextFormat(Qt.TextFormat.RichText)
    lab.setOpenExternalLinks(True)
    if warning:
        lab.setStyleSheet("background:#fff3cd;color:#5c4400;border-left:4px solid #e0a800;padding:6px;")
    else:
        lab.setStyleSheet("color: palette(mid); padding: 2px;")
    return lab


class ToolCard(QFrame):
    """A Processing algorithm presented as a card with an 'Ouvrir' button."""

    def __init__(self, alg, on_open, parent=None):
        super().__init__(parent)
        self.alg = alg
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setObjectName("toolcard")
        self.setStyleSheet("QFrame#toolcard{border:1px solid palette(mid);border-radius:6px;}"
                           "QFrame#toolcard:hover{border:1px solid " + ACCENT + ";}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        txt = QVBoxLayout()
        name = QLabel("<b>{}</b>".format(alg.displayName()))
        name.setWordWrap(True)
        desc = QLabel(short_help(alg))
        desc.setWordWrap(True)
        desc.setStyleSheet("color: palette(dark);")
        txt.addWidget(name)
        txt.addWidget(desc)
        lay.addLayout(txt, 1)
        btn = QPushButton("Ouvrir")
        btn.setIcon(QgsApplication.getThemeIcon("/processingAlgorithm.svg"))
        btn.setToolTip(alg.shortHelpString())
        btn.clicked.connect(lambda: on_open(alg.id()))
        btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        lay.addWidget(btn, 0, Qt.AlignmentFlag.AlignVCenter)
        self.button = btn


class KpiCard(QFrame):
    def __init__(self, title, value="—", unit="", parent=None):
        super().__init__(parent)
        self.setObjectName("kpi")
        self.setStyleSheet("QFrame#kpi{border:1px solid palette(mid);border-left:4px solid " + ACCENT + ";border-radius:4px;}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 4)
        self.t = QLabel(title)
        self.t.setStyleSheet("color: palette(dark); font-size: 8pt;")
        self.t.setWordWrap(True)
        self.v = QLabel(value)
        f = QFont()
        f.setPointSize(13)
        f.setBold(True)
        self.v.setFont(f)
        self.u = QLabel(unit)
        self.u.setStyleSheet("font-size: 8pt;")
        lay.addWidget(self.t)
        lay.addWidget(self.v)
        lay.addWidget(self.u)

    def set_value(self, value, unit=None):
        self.v.setText(value)
        if unit is not None:
            self.u.setText(unit)


def fmt(v, dec=0):
    if v is None:
        return "—"
    try:
        s = "{:,.{d}f}".format(float(v), d=dec)
    except (TypeError, ValueError):
        return str(v)
    return s.replace(",", " ").replace(".", ",")
