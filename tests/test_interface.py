# -*- coding: utf-8 -*-
"""Test de l'interface hors écran : construit le panneau, parcourt les pages,
crée et enregistre un projet, calcule les réductions d'émissions et
enregistre une capture PNG de chaque page.

python-qgis-ltr tests/test_interface.py   (après tests/test_qgis.py, qui crée le projet de démonstration)
"""

import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

from qgis.core import QgsApplication, QgsSettings  # noqa: E402

QGIS_ROOT = os.environ.get("QGIS_PREFIX_PATH") or r"C:\Program Files\QGIS 3.44.15\apps\qgis-ltr"
QgsApplication.setPrefixPath(QGIS_ROOT, True)
app = QgsApplication([], True)
app.initQgis()
sys.path.append(os.path.join(QGIS_ROOT, "python", "plugins"))
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
from carbonmap_gis.processing_provider import CarbonMapProvider  # noqa: E402

PROVIDER = CarbonMapProvider()  # garder une référence Python au fournisseur
QgsApplication.processingRegistry().addProvider(PROVIDER)
from carbonmap_gis.core import project as proj  # noqa: E402
from carbonmap_gis.gui import common  # noqa: E402
from carbonmap_gis.gui.dock import CarbonMapDock, NAV  # noqa: E402


def main():
    out = os.path.join(HERE, "..", "essais", "interface")
    os.makedirs(out, exist_ok=True)
    root = tempfile.mkdtemp(prefix="cm_projets_")
    demo = os.path.join(HERE, "..", "essais", "test_qgis", "projets")
    if os.path.isdir(demo):
        for d in os.listdir(demo):
            shutil.copytree(os.path.join(demo, d), os.path.join(root, d))
    old_root = common.setting("projects_root")
    common.set_setting("projects_root", root)
    errors = []
    try:
        dock = CarbonMapDock(None)
        dock.resize(1000, 900)
        dock.show()
        app.processEvents()
        assert dock.nav.count() == len(NAV) == dock.stack.count()
        n_cards = sum(len(getattr(p, "cards", [])) for p in dock.pages)
        print("Cartes d'outils :", n_cards)
        assert n_cards == 27, n_cards
        # tableau de bord sur le projet de démonstration
        if dock.dashboard.combo.count() > 1:
            dock.dashboard.combo.setCurrentIndex(1)
            app.processEvents()
            print("KPI stock :", dock.dashboard.kpis["stock"].v.text(), "| variation :", dock.dashboard.kpis["delta"].v.text())
            assert dock.dashboard.kpis["stock"].v.text() != "—"
        # nouveau projet
        dock.nav.setCurrentRow(5)
        pp = dock.projects
        pp.new_project()
        pp.e_name.setText("Projet test interface")
        pp.e_org.setText("Organisation test")
        pp.sp_target.setValue(1000)
        pp.add_row({"date": "2025-07-01", "type": "plantation", "area_ha": 12, "survival_rate": 80})
        path = pp.save()
        assert path and os.path.isfile(path), path
        p = proj.load_project(path)
        assert p["interventions"][0]["area_ha"] == 12.0 and p["target_tco2e"] == 1000
        assert dock.mrv.combo.findData(path) >= 0
        # MRV : projet de démonstration
        dock.nav.setCurrentRow(6)
        if dock.mrv.combo.count() > 2:
            i = [k for k in range(dock.mrv.combo.count()) if dock.mrv.combo.itemData(k) and "fictif" in dock.mrv.combo.itemText(k)]
            dock.mrv.combo.setCurrentIndex(i[0])
            app.processEvents()
            dock.mrv.sp["baseline"].setValue(30000)
            dock.mrv.prefill()
            r = dock.mrv.compute()
            print("Réductions estimées :", round(r["estimated_net_tco2e"]), "t CO2e (non certifiées)")
            dock.mrv.save_estimate()
            assert proj.load_project(dock.mrv.path)["baseline"]["last_estimate"]["statut"] == "estimation non certifiée"
        # validation : nom vide refusé
        pp.new_project()
        from qgis.PyQt.QtWidgets import QMessageBox
        QMessageBox.warning = staticmethod(lambda *a, **k: errors.append(a[2]))
        assert pp.save() is None and errors
        # captures
        for i, (name, _) in enumerate(NAV):
            dock.nav.setCurrentRow(i)
            app.processEvents()
            fn = os.path.join(out, "{:02d}_{}.png".format(i, "".join(c if c.isalnum() else "_" for c in name.strip())))
            dock.grab().save(fn)
        print("Captures :", out)
        # chargement / déchargement du plugin avec une interface QGIS simulée
        from qgis.testing.mocked import get_iface
        import carbonmap_gis
        iface = get_iface()
        plugin = carbonmap_gis.classFactory(iface)
        QgsApplication.processingRegistry().removeProvider(PROVIDER)
        plugin.initGui()
        assert QgsApplication.processingRegistry().providerById("carbonmap") is not None
        plugin.show_module(3)
        assert plugin.dock is not None and plugin.dock.stack.currentIndex() == 3
        plugin.unload()
        assert QgsApplication.processingRegistry().providerById("carbonmap") is None
        print("Plugin : initGui / unload OK")
    finally:
        if old_root:
            common.set_setting("projects_root", old_root)
        else:
            QgsSettings().remove("carbonmap/projects_root")
    print("Interface : OK")
    return 0


if __name__ == "__main__":
    rc = main()
    # get_iface() lance qgis.testing.start_app, qui enregistre sa propre
    # fermeture : un second exitQgis fait planter QGIS après les tests.
    sys.stdout.flush()
    os._exit(rc)
