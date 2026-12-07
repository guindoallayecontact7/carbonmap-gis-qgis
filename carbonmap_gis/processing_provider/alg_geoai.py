# -*- coding: utf-8 -*-
"""Module 7 - GeoAI algorithms (classification, biomass modelling)."""


import numpy as np
from osgeo import gdal
from qgis.core import (QgsProcessing, QgsProcessingException, QgsProcessingParameterEnum,
                       QgsProcessingParameterFeatureSource, QgsProcessingParameterField,
                       QgsProcessingParameterFileDestination, QgsProcessingParameterMultipleLayers,
                       QgsProcessingParameterNumber, QgsProcessingParameterRasterDestination,
                       QgsProcessingParameterVectorLayer, QgsCoordinateTransform)

from ..core import biomass_model, classification, raster_io, reporting, zonal
from .base import CarbonAlgorithm, vector_file_source


def _load_stack(paths, feedback):
    """Every band of every raster, aligned on the grid of the first one."""
    ref = raster_io.read_band(paths[0])
    arrays = []
    for p in paths:
        for b in range(1, raster_io.band_count(p) + 1):
            g = raster_io.read_band(p, b)
            if not raster_io.same_grid(g, ref):
                g = raster_io.warp_to_reference(p, ref, band=b)
            arrays.append(g.data)
    feedback.pushInfo("{} variables explicatives sur une grille de {} x {} pixels".format(len(arrays), ref.cols, ref.rows))
    return ref, arrays


class UnsupervisedClassification(CarbonAlgorithm):
    ALG_ID = "classification_non_supervisee"
    ALG_NAME = "Classification non supervisée (k-moyennes)"
    ALG_GROUP = "geoai"
    ALG_HELP = ("Regroupe les pixels en k classes spectrales (k-moyennes, scikit-learn si disponible). Les classes "
                "n'ont pas de nom : elles doivent être interprétées (forêt dense, savane, culture...) puis validées. "
                "Toutes les bandes des rasters fournis sont utilisées comme variables.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterMultipleLayers("INPUTS", "Rasters (bandes ou indices)", QgsProcessing.SourceType.TypeRaster))
        self.addParameter(QgsProcessingParameterNumber("K", "Nombre de classes", QgsProcessingParameterNumber.Type.Integer, 6, minValue=2, maxValue=30))
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT", "Classes"))

    def processAlgorithm(self, parameters, context, feedback):
        paths = self.raster_paths(parameters, "INPUTS", context)
        if not paths:
            raise QgsProcessingException("Aucun raster.")
        ref, arrays = _load_stack(paths, feedback)
        X, valid = classification.stack_features(arrays)
        sd = X.std(axis=0)
        sd[sd == 0] = 1
        Xs = (X - X.mean(axis=0)) / sd
        k = self.parameterAsInt(parameters, "K", context)
        lab, _ = classification.kmeans(Xs, k)
        out_arr = np.full(valid.shape, np.nan)
        out_arr[valid] = lab + 1
        out = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        self.write_raster(ref.like(out_arr), out, feedback, gdal.GDT_Byte, 255)
        from .styles import save_qml
        save_qml(out, "classes", labels={i: "Classe {}".format(i) for i in range(1, k + 1)})
        self.log_provenance(parameters, paths, [out], feedback)
        return {"OUTPUT": out}


class SupervisedClassification(CarbonAlgorithm):
    ALG_ID = "classification_supervisee"
    ALG_NAME = "Classification supervisée des formations végétales (forêt aléatoire) avec validation"
    ALG_GROUP = "geoai"
    ALG_HELP = ("Entraîne une forêt aléatoire (ou une distance minimale si scikit-learn manque) sur des polygones "
                "d'apprentissage portant un code de classe entier. Une partie des polygones (entiers, pour limiter "
                "l'autocorrélation spatiale) est réservée à la validation : matrice de confusion, précision globale, "
                "kappa, précisions utilisateur/producteur, puis surfaces ajustées et leurs intervalles de confiance "
                "selon Olofsson et al. (2014). Une validation sur un échantillon probabiliste indépendant reste "
                "recommandée pour un rapport MRV.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterMultipleLayers("INPUTS", "Rasters (bandes ou indices)", QgsProcessing.SourceType.TypeRaster))
        self.addParameter(QgsProcessingParameterVectorLayer("TRAINING", "Polygones d'apprentissage", [QgsProcessing.SourceType.TypeVectorPolygon]))
        self.addParameter(QgsProcessingParameterField("CLASS_FIELD", "Champ code de classe", parentLayerParameterName="TRAINING", type=QgsProcessingParameterField.DataType.Numeric))
        self.addParameter(QgsProcessingParameterField("NAME_FIELD", "Champ nom de classe (optionnel)", parentLayerParameterName="TRAINING", optional=True))
        self.addParameter(QgsProcessingParameterEnum("METHOD", "Méthode", ["Forêt aléatoire (scikit-learn)", "Distance minimale"], defaultValue=0))
        self.addParameter(QgsProcessingParameterNumber("TEST", "Part des polygones réservée à la validation", QgsProcessingParameterNumber.Type.Double, 0.3, minValue=0, maxValue=0.9))
        self.addParameter(QgsProcessingParameterNumber("TREES", "Nombre d'arbres", QgsProcessingParameterNumber.Type.Integer, 200, minValue=10))
        self.addParameter(QgsProcessingParameterNumber("MAX_SAMPLES", "Pixels d'apprentissage maximum par classe", QgsProcessingParameterNumber.Type.Integer, 5000, minValue=50))
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT", "Carte des formations végétales"))
        self.addParameter(QgsProcessingParameterFileDestination("REPORT", "Rapport de validation (HTML)", "HTML (*.html)", optional=True))

    def processAlgorithm(self, parameters, context, feedback):
        paths = self.raster_paths(parameters, "INPUTS", context)
        if not paths:
            raise QgsProcessingException("Aucun raster.")
        ref, arrays = _load_stack(paths, feedback)
        lyr = self.parameterAsVectorLayer(parameters, "TRAINING", context)
        cfield = self.parameterAsString(parameters, "CLASS_FIELD", context)
        nfield = self.parameterAsString(parameters, "NAME_FIELD", context)
        idx, attrs = zonal.zone_index_grid(vector_file_source(lyr, context), ref)
        poly_class = np.array([a.get(cfield) if a.get(cfield) is not None else -1 for a in attrs], dtype=float)
        names = {}
        if nfield:
            for a in attrs:
                if a.get(cfield) is not None:
                    names[int(a[cfield])] = str(a.get(nfield))
        X_all, valid = classification.stack_features(arrays)
        flat_idx = idx[valid]
        lab_mask = flat_idx >= 0
        Xl = X_all[lab_mask]
        groups = flat_idx[lab_mask]
        y = poly_class[groups]
        keep = y >= 0
        Xl, y, groups = Xl[keep], y[keep].astype(int), groups[keep]
        if np.unique(y).size < 2:
            raise QgsProcessingException("Au moins deux classes d'apprentissage sont nécessaires.")
        rng = np.random.default_rng(0)
        maxs = self.parameterAsInt(parameters, "MAX_SAMPLES", context)
        tf = self.parameterAsDouble(parameters, "TEST", context)
        train, test = classification.split_train_test(y, tf, 0, groups) if tf > 0 else (np.ones(y.size, bool), np.zeros(y.size, bool))
        sel = []
        for c in np.unique(y):
            ids = np.where(train & (y == c))[0]
            if ids.size > maxs:
                ids = rng.choice(ids, maxs, replace=False)
            sel.extend(ids.tolist())
        sel = np.array(sel)
        method = "rf" if self.parameterAsEnum(parameters, "METHOD", context) == 0 else "md"
        if method == "rf" and not classification.has_sklearn():
            feedback.pushWarning("scikit-learn absent : distance minimale utilisée.")
            method = "md"
        feedback.pushInfo("Apprentissage sur {} pixels ({} classes)".format(sel.size, np.unique(y).size))
        clf = classification.train_classifier(Xl[sel], y[sel], method, self.parameterAsInt(parameters, "TREES", context))
        feedback.setProgress(40)
        pred = np.empty(X_all.shape[0])
        step = 500000
        for s in range(0, X_all.shape[0], step):
            if feedback.isCanceled():
                break
            pred[s:s + step] = clf.predict(X_all[s:s + step])
            feedback.setProgress(40 + 50 * min(1, (s + step) / X_all.shape[0]))
        out_arr = np.full(valid.shape, np.nan)
        out_arr[valid] = pred
        out = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        self.write_raster(ref.like(out_arr), out, feedback, gdal.GDT_Byte, 255)
        classes = sorted(np.unique(y).tolist())
        from .styles import save_qml
        save_qml(out, "classes", labels={c: names.get(c, "Classe {}".format(c)) for c in classes})
        res = {"OUTPUT": out}
        sections = []
        if test.any():
            ref_y = y[test]
            pr = clf.predict(Xl[test])
            cls, m = classification.confusion_matrix(ref_y, pr, classes)
            met = classification.accuracy_metrics(m)
            feedback.pushInfo("Précision globale {:.3f}, kappa {:.3f} (n = {} pixels de validation)".format(met["overall_accuracy"], met["kappa"], met["n"]))
            area = ref.area_ha_array()[valid]
            mapped = [float(area[pred == c].sum()) for c in cls]
            olof = classification.olofsson_area_estimate(m, mapped)
            rows = []
            for i, c in enumerate(cls):
                rows.append({"classe": c, "nom": names.get(c, ""), "surface_cartographiee_ha": mapped[i],
                             "surface_ajustee_ha": olof["area_ha"][i], "IC95_ha": olof["ci95_ha"][i],
                             "precision_utilisateur": met["users_accuracy"][i], "precision_producteur": met["producers_accuracy"][i],
                             "F1": met["f1"][i]})
            cm_rows = [dict({"carte \\ référence": c}, **{str(cj): int(m[i, j]) for j, cj in enumerate(cls)}) for i, c in enumerate(cls)]
            sections = [
                ("Matrice de confusion (pixels de validation)", reporting.html_table(cm_rows)),
                ("Précisions et surfaces ajustées (Olofsson et al. 2014)", reporting.html_table(rows)),
                ("Limites", "<p>Les pixels de validation proviennent de polygones d'apprentissage mis de côté : ils ne forment "
                            "pas un échantillon probabiliste. Les surfaces ajustées sont indicatives ; pour un rapport MRV, "
                            "valider sur un échantillon aléatoire stratifié indépendant.</p>"),
            ]
            res.update({"OVERALL_ACCURACY": met["overall_accuracy"], "KAPPA": met["kappa"]})
        else:
            feedback.pushWarning("Aucune validation (part de validation nulle).")
        if method == "rf" and hasattr(clf, "oob_score_"):
            feedback.pushInfo("Score hors sac (OOB) : {:.3f}".format(clf.oob_score_))
            imp = getattr(clf, "feature_importances_", None)
            if imp is not None:
                sections.append(("Importance des variables", reporting.html_table(
                    [{"variable": i + 1, "importance": float(v)} for i, v in enumerate(imp)])))
        rpt = self.parameterAsFileOutput(parameters, "REPORT", context)
        if rpt:
            self.write_html_report(rpt, "Classification supervisée : validation", sections,
                                   {"Méthode": method, "Pixels d'apprentissage": int(sel.size), "Rasters": ", ".join(paths)})
            res["REPORT"] = rpt
        self.log_provenance(parameters, paths, [out, rpt], feedback)
        return res


class BiomassModel(CarbonAlgorithm):
    ALG_ID = "modele_biomasse"
    ALG_NAME = "Carte de biomasse calibrée sur placettes (régression, forêt aléatoire)"
    ALG_GROUP = "geoai"
    ALG_HELP = ("Extrait la valeur des prédicteurs (indices, bandes, hauteur LiDAR, rétrodiffusion radar...) sous "
                "chaque placette, compare par validation croisée k-blocs les modèles linéaire, exponentiel, puissance, "
                "multiple et forêt aléatoire, puis applique le modèle choisi (ou le meilleur RMSE). Sorties : AGB "
                "(t/ha), écart-type des arbres pour la forêt aléatoire, masque d'extrapolation (pixels hors de la plage "
                "des placettes) et rapport de validation. Il faut assez de placettes couvrant toute la gamme de "
                "biomasse (en pratique plusieurs dizaines). Les indices optiques saturent dans les forêts denses.")
    MODELS = ["auto"] + biomass_model.MODELS

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFeatureSource("PLOTS", "Placettes (points ou polygones)", [QgsProcessing.SourceType.TypeVectorPoint, QgsProcessing.SourceType.TypeVectorPolygon]))
        self.addParameter(QgsProcessingParameterField("AGB_FIELD", "Champ AGB mesurée (t/ha)", parentLayerParameterName="PLOTS", type=QgsProcessingParameterField.DataType.Numeric, defaultValue="agb_t_ha"))
        self.addParameter(QgsProcessingParameterMultipleLayers("PREDICTORS", "Prédicteurs (rasters)", QgsProcessing.SourceType.TypeRaster))
        self.addParameter(QgsProcessingParameterEnum("MODEL", "Modèle", ["Automatique (meilleur RMSE en validation croisée)"] +
                                                     [biomass_model.MODEL_LABELS[m] for m in biomass_model.MODELS], defaultValue=0))
        self.addParameter(QgsProcessingParameterNumber("FOLDS", "Nombre de blocs de validation croisée", QgsProcessingParameterNumber.Type.Integer, 5, minValue=2))
        self.addParameter(QgsProcessingParameterNumber("MAX_AGB", "AGB maximale admise (t/ha)", QgsProcessingParameterNumber.Type.Double, 600, minValue=1))
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT", "Biomasse aérienne estimée (t/ha)"))
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT_SD", "Incertitude (écart-type, forêt aléatoire)", optional=True))
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT_EXTRAP", "Masque d'extrapolation", optional=True))
        self.addParameter(QgsProcessingParameterFileDestination("REPORT", "Rapport de validation (HTML)", "HTML (*.html)", optional=True))

    def processAlgorithm(self, parameters, context, feedback):
        src = self.parameterAsSource(parameters, "PLOTS", context)
        fld = self.parameterAsString(parameters, "AGB_FIELD", context)
        paths = self.raster_paths(parameters, "PREDICTORS", context)
        if not paths:
            raise QgsProcessingException("Aucun prédicteur.")
        ref = raster_io.read_band(paths[0])
        grids = [ref] + raster_io.align(paths[1:], ref)
        from qgis.core import QgsCoordinateReferenceSystem
        rcrs = QgsCoordinateReferenceSystem.fromWkt(ref.wkt)
        tr = QgsCoordinateTransform(src.sourceCrs(), rcrs, context.transformContext())
        gt = ref.geotransform
        X, y = [], []
        for f in src.getFeatures():
            v = f[fld]
            if v is None:
                continue
            geom = f.geometry()
            geom.transform(tr)
            pt = geom.centroid().asPoint()
            c = int((pt.x() - gt[0]) / gt[1])
            r = int((pt.y() - gt[3]) / gt[5])
            if not (0 <= r < ref.rows and 0 <= c < ref.cols):
                continue
            # mean of a 3x3 window to reduce geolocation error
            row = []
            for g in grids:
                win = g.data[max(0, r - 1):r + 2, max(0, c - 1):c + 2]
                row.append(float(np.nanmean(win)) if np.isfinite(win).any() else np.nan)
            if all(np.isfinite(row)):
                X.append(row)
                y.append(float(v))
        X, y = np.array(X), np.array(y)
        feedback.pushInfo("{} placettes utilisables".format(len(y)))
        if len(y) < 10:
            raise QgsProcessingException("Trop peu de placettes ({}) : au moins 10, et bien davantage en pratique.".format(len(y)))
        k = self.parameterAsInt(parameters, "FOLDS", context)
        comp = biomass_model.compare_models(X, y, k=k)
        for r in comp:
            feedback.pushInfo("{:<12} R² {:.3f}  RMSE {:.1f} t/ha ({:.1f} %)  biais {:.1f}".format(r["model"], r["r2"], r["rmse"], r["rmse_percent"], r["bias"]))
        choice = self.MODELS[self.parameterAsEnum(parameters, "MODEL", context)]
        if choice == "auto":
            choice = comp[0]["model"]
        if choice in ("linear", "exponential", "power") and X.shape[1] > 1:
            feedback.pushWarning("Modèle à un prédicteur : seul le premier raster est utilisé.")
            Xfit, gfit = X[:, :1], grids[:1]
        else:
            Xfit, gfit = X, grids
        if choice == "multiple" and X.shape[1] < 2:
            raise QgsProcessingException("La régression multiple nécessite au moins deux prédicteurs.")
        model = biomass_model.fit(choice, Xfit, y)
        feedback.pushInfo("Modèle retenu : {} — {}".format(choice, model.describe()))
        agb, sd = biomass_model.predict_rasters(model, [g.data for g in gfit], 0, self.parameterAsDouble(parameters, "MAX_AGB", context))
        out = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        self.write_raster(ref.like(agb), out, feedback, band_names=["agb_t_ha_estimee"])
        from .styles import save_qml
        save_qml(out, "biomass")
        res = {"OUTPUT": out, "MODEL": choice}
        out_sd = self.parameterAsOutputLayer(parameters, "OUTPUT_SD", context)
        if out_sd and sd is not None:
            self.write_raster(ref.like(sd), out_sd, feedback)
            save_qml(out_sd, "uncertainty")
            res["OUTPUT_SD"] = out_sd
        out_ex = self.parameterAsOutputLayer(parameters, "OUTPUT_EXTRAP", context)
        if out_ex:
            ex = biomass_model.extrapolation_mask([g.data for g in gfit], Xfit)
            self.write_raster(ref.like(ex), out_ex, feedback, gdal.GDT_Byte, 255)
            save_qml(out_ex, "mask")
            res["OUTPUT_EXTRAP"] = out_ex
            feedback.pushInfo("Pixels en extrapolation : {:.1f} %".format(float(np.nanmean(ex)) * 100))
        best = [r for r in comp if r["model"] == choice]
        rpt = self.parameterAsFileOutput(parameters, "REPORT", context)
        if rpt:
            self.write_html_report(rpt, "Modèle de biomasse calibré sur placettes", [
                ("Comparaison des modèles (validation croisée {} blocs)".format(k), reporting.html_table(comp)),
                ("Modèle retenu", "<p>{} : {}</p>".format(biomass_model.MODEL_LABELS[choice], model.describe())),
                ("Nature du résultat",
                 "<p>Estimation satellitaire calibrée sur {} placettes de terrain. Le RMSE de validation "
                 "croisée mesure l'erreur attendue à l'échelle du pixel ; l'erreur sur une moyenne de "
                 "zone est plus faible mais doit être estimée par un plan d'échantillonnage adapté.</p>".format(len(y))),
            ], {"Prédicteurs": ", ".join(paths), "Placettes": len(y)})
            res["REPORT"] = rpt
        if best:
            res.update({"R2_CV": best[0]["r2"], "RMSE_CV": best[0]["rmse"]})
        self.log_provenance(parameters, paths, [out, out_sd, out_ex, rpt], feedback, ["Modèle : {}".format(model.describe())])
        return res
