# -*- coding: utf-8 -*-
"""Module 3 - Carbon Stock Estimation algorithms."""


import numpy as np
from qgis.core import (QgsFeature, QgsFeatureSink, QgsField, QgsFields, QgsProcessing, QgsProcessingException,
                       QgsProcessingParameterBoolean, QgsProcessingParameterEnum, QgsProcessingParameterFeatureSink,
                       QgsProcessingParameterFeatureSource, QgsProcessingParameterField,
                       QgsProcessingParameterFileDestination, QgsProcessingParameterNumber,
                       QgsProcessingParameterRasterDestination, QgsProcessingParameterRasterLayer,
                       QgsProcessingParameterString, QgsWkbTypes)
from qgis.PyQt.QtCore import QVariant

from ..core import allometry, carbon, inventory, params, quality, raster_io, reporting
from .base import CarbonAlgorithm, parse_mapping, user_params

ZONES = params.root_shoot_zones()
ZONE_LABELS = {
    "tropical_rainforest": "Forêt tropicale humide (0,37)",
    "tropical_moist_deciduous": "Forêt tropicale humide décidue (0,20 / 0,24 selon AGB 125 t/ha)",
    "tropical_dry": "Forêt tropicale sèche (0,56 / 0,28 selon AGB 20 t/ha)",
    "tropical_shrubland": "Brousse tropicale (0,40)",
    "tropical_mountain": "Systèmes montagneux tropicaux (0,27)",
}


class InventoryPlots(CarbonAlgorithm):
    ALG_ID = "inventaire_placettes"
    ALG_NAME = "Biomasse et carbone des placettes d'inventaire"
    ALG_GROUP = "carbon"
    ALG_HELP = ("Calcule la biomasse aérienne de chaque arbre avec l'équation allométrique choisie (Chave 2014, "
                "Chave 2005 ou équation personnalisée en D, H, rho, E), puis la biomasse, le carbone et le CO2e par "
                "hectare de chaque placette, avec moyenne, intervalle de confiance à 95 % et nombre de placettes "
                "nécessaire pour une précision cible. Les hauteurs manquantes peuvent être estimées par un modèle "
                "hauteur-diamètre ajusté sur les arbres mesurés. Si une couche de placettes (points ou polygones) "
                "est fournie, la sortie reprend sa géométrie : elle sert ensuite à calibrer la carte de biomasse. "
                "Ces valeurs sont des mesures de terrain, distinctes des estimations satellitaires.")

    def initAlgorithm(self, config=None):
        up = user_params()
        self.addParameter(QgsProcessingParameterFeatureSource("TREES", "Table des arbres", [QgsProcessing.SourceType.TypeVector]))
        self.addParameter(QgsProcessingParameterField("PLOT_FIELD", "Champ identifiant de placette", parentLayerParameterName="TREES"))
        self.addParameter(QgsProcessingParameterField("DBH_FIELD", "Champ DHP (cm)", parentLayerParameterName="TREES",
                                                      type=QgsProcessingParameterField.DataType.Numeric))
        self.addParameter(QgsProcessingParameterField("H_FIELD", "Champ hauteur (m)", parentLayerParameterName="TREES",
                                                      type=QgsProcessingParameterField.DataType.Numeric, optional=True))
        self.addParameter(QgsProcessingParameterField("RHO_FIELD", "Champ densité du bois (g/cm3)", parentLayerParameterName="TREES",
                                                      type=QgsProcessingParameterField.DataType.Numeric, optional=True))
        self.addParameter(QgsProcessingParameterEnum("EQUATION", "Équation allométrique",
                                                     [allometry.EQUATIONS[k][2] for k in allometry.EQUATIONS] + ["Équation personnalisée"],
                                                     defaultValue=0))
        self.addParameter(QgsProcessingParameterString("CUSTOM", "Équation personnalisée (kg ; variables D, H, rho, E)", optional=True,
                                                       defaultValue="0.0673*(rho*D^2*H)^0.976"))
        self.addParameter(QgsProcessingParameterNumber("E", "Indice de stress E (Chave 2014 éq. 7)", QgsProcessingParameterNumber.Type.Double, 0.0))
        self.addParameter(QgsProcessingParameterNumber("RHO_DEFAULT", "Densité du bois par défaut (g/cm3)",
                                                       QgsProcessingParameterNumber.Type.Double, float(up["wood_density_default"]["value"]), minValue=0.1, maxValue=1.5))
        self.addParameter(QgsProcessingParameterNumber("MIN_DBH", "DHP minimal inventorié (cm)", QgsProcessingParameterNumber.Type.Double, 5.0, minValue=0))
        self.addParameter(QgsProcessingParameterBoolean("FIT_HD", "Estimer les hauteurs manquantes (modèle H-D)", True))
        self.addParameter(QgsProcessingParameterNumber("PLOT_AREA", "Surface d'une placette (ha)", QgsProcessingParameterNumber.Type.Double, 0.1, minValue=0.0001))
        self.addParameter(QgsProcessingParameterNumber("RS_RATIO", "Ratio racines/tiges", QgsProcessingParameterNumber.Type.Double, 0.24, minValue=0, maxValue=2))
        self.addParameter(QgsProcessingParameterNumber("CF", "Fraction de carbone", QgsProcessingParameterNumber.Type.Double, float(up["carbon_fraction"]["value"]), minValue=0.3, maxValue=0.6))
        self.addParameter(QgsProcessingParameterNumber("TARGET_U", "Précision cible (% de la moyenne, IC 95 %)", QgsProcessingParameterNumber.Type.Double, 10.0, minValue=1))
        self.addParameter(QgsProcessingParameterFeatureSource("PLOTS", "Couche des placettes (géométrie, optionnel)",
                                                              [QgsProcessing.SourceType.TypeVectorPoint, QgsProcessing.SourceType.TypeVectorPolygon], optional=True))
        self.addParameter(QgsProcessingParameterField("PLOTS_ID", "Champ identifiant dans la couche des placettes", parentLayerParameterName="PLOTS", optional=True))
        self.addParameter(QgsProcessingParameterField("PLOTS_AREA", "Champ surface (ha) dans la couche des placettes", parentLayerParameterName="PLOTS",
                                                      type=QgsProcessingParameterField.DataType.Numeric, optional=True))
        self.addParameter(QgsProcessingParameterFeatureSink("OUTPUT", "Résultats par placette"))
        self.addParameter(QgsProcessingParameterFileDestination("TREES_OUT", "Détail par arbre (CSV)", "CSV (*.csv)", optional=True, createByDefault=False))
        self.addParameter(QgsProcessingParameterFileDestination("REPORT", "Rapport HTML", "HTML (*.html)", optional=True))

    def processAlgorithm(self, parameters, context, feedback):
        src = self.parameterAsSource(parameters, "TREES", context)
        fplot = self.parameterAsString(parameters, "PLOT_FIELD", context)
        fdbh = self.parameterAsString(parameters, "DBH_FIELD", context)
        fh = self.parameterAsString(parameters, "H_FIELD", context)
        frho = self.parameterAsString(parameters, "RHO_FIELD", context)
        keys = list(allometry.EQUATIONS.keys()) + ["custom"]
        eq = keys[self.parameterAsEnum(parameters, "EQUATION", context)]
        custom = self.parameterAsString(parameters, "CUSTOM", context)
        if eq == "custom":
            try:
                allometry.validate_expression(custom)
            except allometry.EquationError as exc:
                raise QgsProcessingException("Équation personnalisée : {}".format(exc))
        trees = []
        for f in src.getFeatures():
            trees.append({"plot": _key(f[fplot]), "dbh": f[fdbh], "height": f[fh] if fh else None, "rho": f[frho] if frho else None})
        rep, issues = quality.check_inventory(trees)
        for lvl, msg in issues:
            feedback.pushWarning(msg)
        hd = None
        if self.parameterAsBool(parameters, "FIT_HD", context) and fh:
            D = [t["dbh"] for t in trees if t["height"] not in (None, "")]
            H = [t["height"] for t in trees if t["height"] not in (None, "")]
            try:
                hd = allometry.fit_height_diameter([inventory._f(x) for x in D], [inventory._f(x) for x in H])
                feedback.pushInfo("Modèle H-D : ln(H) = {:.3f} + {:.3f} ln(D), erreur résiduelle {:.3f} (n = {})".format(*hd))
                hd = hd[:3]
            except ValueError as exc:
                feedback.pushWarning(str(exc))
        E = self.parameterAsDouble(parameters, "E", context)
        rho0 = self.parameterAsDouble(parameters, "RHO_DEFAULT", context)
        trees, warns = inventory.compute_trees(trees, eq, rho0, E, custom, self.parameterAsDouble(parameters, "MIN_DBH", context), hd)
        for w in warns:
            feedback.pushInfo(w)
        # plot areas
        plots_src = self.parameterAsSource(parameters, "PLOTS", context)
        pid_field = self.parameterAsString(parameters, "PLOTS_ID", context)
        parea_field = self.parameterAsString(parameters, "PLOTS_AREA", context)
        geoms, areas = {}, {}
        if plots_src is not None:
            if not pid_field:
                raise QgsProcessingException("Indiquer le champ identifiant de la couche des placettes.")
            for f in plots_src.getFeatures():
                k = _key(f[pid_field])
                geoms[k] = f.geometry()
                if parea_field and f[parea_field] not in (None, ""):
                    areas[k] = float(f[parea_field])
        cf = self.parameterAsDouble(parameters, "CF", context)
        rs = self.parameterAsDouble(parameters, "RS_RATIO", context)
        plots = inventory.aggregate_plots(trees, self.parameterAsDouble(parameters, "PLOT_AREA", context), areas, rs, cf)
        for p in plots:
            p["co2e_t_ha"] = p["carbon_t_ha"] * params.co2_per_c()
            p["source"] = "inventaire de terrain"
        fields = QgsFields()
        fields.append(QgsField("plot", QVariant.String))
        for name in ("area_ha", "density_stems_ha", "agb_t_ha", "bgb_t_ha", "carbon_t_ha", "co2e_t_ha"):
            fields.append(QgsField(name, QVariant.Double))
        fields.append(QgsField("n_trees", QVariant.Int))
        fields.append(QgsField("source", QVariant.String))
        wkb = plots_src.wkbType() if plots_src is not None else QgsWkbTypes.Type.NoGeometry
        crs = plots_src.sourceCrs() if plots_src is not None else None
        sink, dest = self.parameterAsSink(parameters, "OUTPUT", context, fields, wkb, crs) if crs else \
            self.parameterAsSink(parameters, "OUTPUT", context, fields, wkb)
        missing_geom = 0
        for p in plots:
            f = QgsFeature(fields)
            for k in ("plot", "area_ha", "density_stems_ha", "agb_t_ha", "bgb_t_ha", "carbon_t_ha", "co2e_t_ha", "n_trees", "source"):
                f[k] = p[k] if k != "plot" else str(p[k])
            if plots_src is not None:
                g = geoms.get(p["plot"])
                if g is None:
                    missing_geom += 1
                else:
                    f.setGeometry(g)
            sink.addFeature(f, QgsFeatureSink.Flag.FastInsert)
        if missing_geom:
            feedback.pushWarning("{} placettes sans géométrie correspondante dans la couche des placettes.".format(missing_geom))
        stats = {k: inventory.sample_statistics([p[k] for p in plots]) for k in ("agb_t_ha", "carbon_t_ha", "co2e_t_ha")}
        s = stats["agb_t_ha"]
        if s.get("n", 0) >= 2:
            feedback.pushInfo("AGB moyenne {:.1f} t/ha, IC 95 % [{:.1f} ; {:.1f}], U = {:.1f} % (n = {})".format(
                s["mean"], s["ci95"][0], s["ci95"][1], s["u_percent"], s["n"]))
            n_req = inventory.required_plots(s["cv_percent"], self.parameterAsDouble(parameters, "TARGET_U", context))
            feedback.pushInfo("Placettes nécessaires pour ±{:.0f} % : {}".format(self.parameterAsDouble(parameters, "TARGET_U", context), n_req))
        else:
            n_req = None
        tout = self.parameterAsFileOutput(parameters, "TREES_OUT", context)
        if tout:
            reporting.write_csv(trees, tout)
        rpt = self.parameterAsFileOutput(parameters, "REPORT", context)
        if rpt:
            srows = []
            for k, st in stats.items():
                if st.get("n", 0) >= 2:
                    srows.append({"Variable": k, "n": st["n"], "Moyenne": st["mean"], "Écart-type": st["sd"],
                                  "IC95 bas": st["ci95"][0], "IC95 haut": st["ci95"][1], "U (%)": st["u_percent"]})
            eq_label = allometry.EQUATIONS[eq][2] + " — " + allometry.EQUATIONS[eq][3] if eq != "custom" else "Personnalisée : " + custom
            min_dbh = self.parameterAsDouble(parameters, "MIN_DBH", context)
            hd_text = "ln(H) = {:.3f} + {:.3f} ln(D)".format(hd[0], hd[1]) if hd else "non utilisé"
            self.write_html_report(rpt, "Inventaire forestier : biomasse et carbone des placettes", [
                ("Méthode", "<p>Équation : {}<br>Ratio racines/tiges : {} ; fraction de carbone : {} ; DHP minimal : {} cm.<br>"
                            "Modèle H-D : {}</p>".format(eq_label, rs, cf, min_dbh, hd_text)),
                ("Statistiques d'échantillonnage", reporting.html_table(srows) +
                 ("<p>Placettes nécessaires pour la précision cible : {}</p>".format(n_req) if n_req else "")),
                ("Résultats par placette", reporting.html_table(plots)),
                ("Avertissements", "<ul>" + "".join("<li>{}</li>".format(w) for w in warns + [m for _, m in issues]) + "</ul>"),
            ], {"Arbres": rep.get("arbres"), "Placettes": len(plots)})
        self.log_provenance(parameters, [], [tout, rpt], feedback)
        return {"OUTPUT": dest, "TREES_OUT": tout, "REPORT": rpt, "MEAN_AGB": s.get("mean"), "U_PERCENT": s.get("u_percent"),
                "N_PLOTS": len(plots), "REQUIRED_PLOTS": n_req}


class BiomassTier1(CarbonAlgorithm):
    ALG_ID = "biomasse_par_classe"
    ALG_NAME = "Biomasse par classe d'occupation du sol (facteurs par défaut ou locaux)"
    ALG_GROUP = "carbon"
    ALG_HELP = ("Attribue une biomasse aérienne (t ms/ha) à chaque classe d'une carte d'occupation du sol "
                "(approche de niveau 1 du GIEC, ou valeurs locales issues d'un inventaire). Correspondance au format "
                "« code:valeur », ex. pour WorldCover en zone sèche africaine : « 10:120; 20:70; 30:5; 40:5 ». "
                "Les valeurs par défaut du GIEC 2006 (tableau 4.7) sont rappelées dans le guide ; préférer des "
                "valeurs nationales ou mesurées. Les classes non listées restent vides.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterRasterLayer("INPUT", "Carte d'occupation du sol"))
        self.addParameter(QgsProcessingParameterString("MAPPING", "Correspondance code:AGB (t/ha)", "10:120; 20:70; 30:5; 40:5; 50:0; 60:0; 80:0; 90:10; 95:120"))
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT", "Biomasse aérienne (t/ha)"))

    def processAlgorithm(self, parameters, context, feedback):
        path = self.raster_path(parameters, "INPUT", context)
        table = parse_mapping(self.parameterAsString(parameters, "MAPPING", context))
        g = raster_io.read_band(path)
        agb = carbon.lookup_by_class(g.data, table)
        out = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        self.write_raster(g.like(agb), out, feedback)
        unmapped = sorted(set(np.unique(g.data[np.isfinite(g.data)]).astype(int)) - set(table))
        if unmapped:
            feedback.pushWarning("Classes sans valeur (laissées vides) : {}".format(unmapped))
        from .styles import save_qml
        save_qml(out, "biomass")
        self.log_provenance(parameters, [path], [out], feedback, ["Correspondance : {}".format(table)])
        return {"OUTPUT": out}


class CarbonStock(CarbonAlgorithm):
    ALG_ID = "stock_carbone"
    ALG_NAME = "Stock de carbone (AGB, BGB, sol, bois mort) et CO2e"
    ALG_GROUP = "carbon"
    ALG_HELP = ("À partir d'une carte de biomasse aérienne (t ms/ha), calcule la biomasse souterraine (ratio constant, "
                "ratios du GIEC par zone écologique avec seuils, ou Mokany 2006), le carbone organique du sol (raster "
                "ou niveau 1 : COSref x FLU x FMG x FI), le bois mort et la litière (fractions de l'AGB), puis la "
                "densité de carbone total (t C/ha) et le CO2e (t CO2e/ha). Le stock total sur l'emprise est donné avec "
                "son incertitude combinée (approche 1 du GIEC). Il s'agit d'un stock à une date, pas d'une séquestration.")
    BGB = ["Aucune", "Ratio constant", "Ratios GIEC par zone écologique", "Mokany et al. 2006"]
    SOC = ["Aucun", "Raster de COS (t C/ha)", "Niveau 1 GIEC (COSref x facteurs)"]

    def initAlgorithm(self, config=None):
        up = user_params()
        self.addParameter(QgsProcessingParameterRasterLayer("AGB", "Biomasse aérienne (t ms/ha)"))
        self.addParameter(QgsProcessingParameterEnum("BGB_METHOD", "Biomasse souterraine", self.BGB, defaultValue=2))
        self.addParameter(QgsProcessingParameterNumber("RS_RATIO", "Ratio racines/tiges (méthode constante)", QgsProcessingParameterNumber.Type.Double, 0.24, minValue=0, maxValue=2))
        self.addParameter(QgsProcessingParameterEnum("ZONE", "Zone écologique (ratios GIEC)", [ZONE_LABELS.get(z, z) for z in ZONES], defaultValue=ZONES.index("tropical_dry") if "tropical_dry" in ZONES else 0))
        self.addParameter(QgsProcessingParameterEnum("SOC_METHOD", "Carbone organique du sol", self.SOC, defaultValue=0))
        self.addParameter(QgsProcessingParameterRasterLayer("SOC_RASTER", "Raster de COS (t C/ha, 0-30 cm)", optional=True))
        self.addParameter(QgsProcessingParameterNumber("SOC_REF", "COSref (t C/ha)", QgsProcessingParameterNumber.Type.Double, 19.0, minValue=0))
        self.addParameter(QgsProcessingParameterNumber("F_LU", "Facteur d'usage FLU", QgsProcessingParameterNumber.Type.Double, 1.0, minValue=0))
        self.addParameter(QgsProcessingParameterNumber("F_MG", "Facteur de gestion FMG", QgsProcessingParameterNumber.Type.Double, 1.0, minValue=0))
        self.addParameter(QgsProcessingParameterNumber("F_I", "Facteur d'apports FI", QgsProcessingParameterNumber.Type.Double, 1.0, minValue=0))
        self.addParameter(QgsProcessingParameterNumber("DEADWOOD", "Bois mort (fraction de l'AGB)", QgsProcessingParameterNumber.Type.Double, 0.0, minValue=0, maxValue=1))
        self.addParameter(QgsProcessingParameterNumber("LITTER", "Litière (fraction de l'AGB)", QgsProcessingParameterNumber.Type.Double, 0.0, minValue=0, maxValue=1))
        self.addParameter(QgsProcessingParameterNumber("CF", "Fraction de carbone", QgsProcessingParameterNumber.Type.Double, float(up["carbon_fraction"]["value"]), minValue=0.3, maxValue=0.6))
        self.addParameter(QgsProcessingParameterNumber("U_AGB", "Incertitude AGB (%, IC 95 %)", QgsProcessingParameterNumber.Type.Double, 20.0, minValue=0))
        self.addParameter(QgsProcessingParameterNumber("U_BGB", "Incertitude ratio BGB (%)", QgsProcessingParameterNumber.Type.Double, 30.0, minValue=0))
        self.addParameter(QgsProcessingParameterNumber("U_CF", "Incertitude fraction de carbone (%)", QgsProcessingParameterNumber.Type.Double, 4.0, minValue=0))
        self.addParameter(QgsProcessingParameterNumber("U_SOC", "Incertitude COS (%)", QgsProcessingParameterNumber.Type.Double, 40.0, minValue=0))
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT", "Densité de carbone total (t C/ha)"))
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT_CO2", "CO2e (t CO2e/ha)", optional=True))
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT_POOLS", "Réservoirs détaillés (multibande)", optional=True, createByDefault=False))
        self.addParameter(QgsProcessingParameterFileDestination("REPORT", "Rapport HTML", "HTML (*.html)", optional=True))

    def processAlgorithm(self, parameters, context, feedback):
        agb_path = self.raster_path(parameters, "AGB", context)
        g = raster_io.read_band(agb_path)
        agb = np.where(g.data < 0, 0, g.data)
        bm = self.parameterAsEnum(parameters, "BGB_METHOD", context)
        bgb = None
        method_txt = self.BGB[bm]
        if bm == 1:
            bgb = carbon.bgb_ratio(agb, self.parameterAsDouble(parameters, "RS_RATIO", context))
        elif bm == 2:
            zone = ZONES[self.parameterAsEnum(parameters, "ZONE", context)]
            bgb = carbon.bgb_zone(agb, zone, user_params())
            method_txt += " : " + ZONE_LABELS.get(zone, zone)
        elif bm == 3:
            bgb = carbon.bgb_mokany(agb)
        sm = self.parameterAsEnum(parameters, "SOC_METHOD", context)
        soc = None
        soc_path = None
        if sm == 1:
            soc_path = self.raster_path(parameters, "SOC_RASTER", context, False)
            if not soc_path:
                raise QgsProcessingException("Raster de COS requis pour cette méthode.")
            soc = raster_io.align([soc_path], g)[0].data
        elif sm == 2:
            val = carbon.soc_tier1(self.parameterAsDouble(parameters, "SOC_REF", context),
                                   self.parameterAsDouble(parameters, "F_LU", context),
                                   self.parameterAsDouble(parameters, "F_MG", context),
                                   self.parameterAsDouble(parameters, "F_I", context))
            soc = np.where(np.isnan(agb), np.nan, float(val))
        dw = self.parameterAsDouble(parameters, "DEADWOOD", context)
        lt = self.parameterAsDouble(parameters, "LITTER", context)
        cf = self.parameterAsDouble(parameters, "CF", context)
        pools = carbon.total_carbon_density(agb, bgb, soc, agb * dw if dw else None, agb * lt if lt else None, cf)
        total = pools["total"]
        out = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        self.write_raster(g.like(total), out, feedback, band_names=["carbone_total_tC_ha"])
        from .styles import save_qml
        save_qml(out, "carbon")
        res = {"OUTPUT": out}
        out_co2 = self.parameterAsOutputLayer(parameters, "OUTPUT_CO2", context)
        if out_co2:
            self.write_raster(g.like(carbon.carbon_to_co2e(total)), out_co2, feedback, band_names=["co2e_t_ha"])
            save_qml(out_co2, "carbon")
            res["OUTPUT_CO2"] = out_co2
        out_pools = self.parameterAsOutputLayer(parameters, "OUTPUT_POOLS", context)
        names = [k for k in pools if k != "total"]
        if out_pools:
            self.write_raster([g.like(pools[k]) for k in names], out_pools, feedback, band_names=names)
            res["OUTPUT_POOLS"] = out_pools
        # totals and uncertainty
        area = g.area_ha_array()
        rows = []
        tot_values, tot_u = [], []
        u_agb = self.parameterAsDouble(parameters, "U_AGB", context)
        u_cf = self.parameterAsDouble(parameters, "U_CF", context)
        u_bgb = self.parameterAsDouble(parameters, "U_BGB", context)
        u_soc = self.parameterAsDouble(parameters, "U_SOC", context)
        u_map = {"agb_c": carbon.u_product(u_agb, u_cf), "bgb_c": carbon.u_product(u_agb, u_bgb, u_cf),
                 "deadwood_c": carbon.u_product(u_agb, u_cf, 50), "litter_c": carbon.u_product(u_agb, u_cf, 50), "soc_c": u_soc}
        for k in names:
            stock = float(np.nansum(pools[k] * area))
            rows.append({"reservoir": k, "stock_tC": stock, "stock_tCO2e": stock * params.co2_per_c(), "U_pct": u_map.get(k)})
            tot_values.append(stock)
            tot_u.append(u_map.get(k, 0))
        total_stock = float(np.nansum(total * area))
        u_tot = carbon.u_sum(tot_values, tot_u) if total_stock else float("nan")
        valid_area = float(np.sum(np.where(np.isfinite(total), area, 0)))
        rows.append({"reservoir": "total", "stock_tC": total_stock, "stock_tCO2e": total_stock * params.co2_per_c(), "U_pct": u_tot})
        for r in rows:
            feedback.pushInfo("{} : {:,.0f} t C ({:,.0f} t CO2e), U = {:.1f} %".format(r["reservoir"], r["stock_tC"], r["stock_tCO2e"], r["U_pct"] or 0))
        feedback.pushInfo("Surface couverte : {:,.1f} ha ; densité moyenne {:.1f} t C/ha".format(valid_area, total_stock / valid_area if valid_area else 0))
        rpt = self.parameterAsFileOutput(parameters, "REPORT", context)
        if rpt:
            self.write_html_report(rpt, "Stock de carbone", [
                ("Méthode", "<p>AGB : {}<br>BGB : {}<br>COS : {}<br>Fraction de carbone : {} ; bois mort {} ; litière {} (fractions de l'AGB)<br>"
                            "Incertitude combinée par propagation d'erreurs (GIEC 2006, vol. 1, chap. 3, approche 1) ; "
                            "le bois mort et la litière reçoivent une incertitude supplémentaire fixe de 50 %.</p>".format(
                                agb_path, method_txt, self.SOC[sm], cf, dw, lt)),
                ("Stocks par réservoir", reporting.html_table(rows)),
            ], {"Surface couverte (ha)": round(valid_area, 1), "Stock total (t C)": round(total_stock), "Stock total (t CO2e)": round(total_stock * params.co2_per_c()),
                "Nature": "Stock estimé à une date (pas une séquestration, pas un crédit)"})
            res["REPORT"] = rpt
        self.log_provenance(parameters, [agb_path, soc_path], [out, out_co2, out_pools, rpt], feedback)
        res.update({"TOTAL_TC": total_stock, "TOTAL_TCO2E": total_stock * params.co2_per_c(), "U_PERCENT": u_tot, "AREA_HA": valid_area})
        return res


def _key(v):
    if v is None:
        return None
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)
