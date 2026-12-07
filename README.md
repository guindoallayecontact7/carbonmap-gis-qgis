# CARBONMAP GIS

Extension QGIS pour cartographier, estimer et suivre le carbone forestier des projets de foresterie, de restauration, d'agroforesterie et de protection des forêts. Elle s'adresse aux ONG, bureaux d'études et institutions qui travaillent sur ces projets, en Afrique en particulier.

Version 0.1.2, expérimentale. Interface en français.

> Les résultats de CARBONMAP GIS sont des estimations. Ils ne constituent pas des crédits carbone certifiés. Une certification exige une méthodologie approuvée (Verra VCS, Gold Standard, Plan Vivo, Article 6, etc.), un audit par un organisme accrédité et l'enregistrement dans un registre.

## Ce que fait l'extension

Le panneau CARBONMAP (bouton de la barre d'outils ou menu Extensions > CARBONMAP GIS) regroupe un tableau de bord, huit modules, les paramètres et un journal. Les calculs passent par 27 algorithmes Processing, rangés dans la boîte à outils sous « CARBONMAP GIS ». On peut donc aussi les lancer depuis le modeleur graphique ou en script.

| Module | Algorithmes |
|---|---|
| 1. Données | Contrôle qualité des données ; téléchargement Sentinel-2 / Landsat (STAC) ; téléchargement ESA WorldCover 10 m ; téléchargement Global Forest Change (Hansen) ; alignement d'un raster sur une grille de référence |
| 2. Suivi forestier | Indices de végétation (NDVI, EVI, EVI2, SAVI, MSAVI, GNDVI, NDMI, NBR, NDWI, BSI) ; carte forêt / non-forêt ; détection des changements (déforestation, dégradation, reboisement) ; différence d'indice entre deux dates ; tendance multitemporelle (pente de Sen, tau de Kendall) |
| 3. Stocks de carbone | Biomasse et carbone des placettes d'inventaire ; biomasse par classe d'occupation du sol (facteurs par défaut ou locaux) ; stock de carbone (AGB, BGB, sol, bois mort, litière) et CO2e |
| 4. Potentiel carbone | Classement en 5 niveaux ; variation de stock entre deux dates ; émissions liées à la déforestation et à la dégradation ; potentiel de séquestration et zones de restauration ; zones prioritaires (multicritère pondérée, AHP) ; zones à risque de perte de carbone |
| 5. Projets | Fiche projet (type, méthodologie, statut, périmètre, superficie ellipsoïdale, interventions), enregistrée en JSON |
| 6. MRV | Statistiques par zone (commune, région, projet) ; enregistrement d'une mesure de suivi ; réductions d'émissions et absorptions estimées. Le panneau compare les périodes et calcule les indicateurs de suivi |
| 7. GeoAI | Classification non supervisée (k-moyennes) ; classification supervisée (forêt aléatoire) avec matrice de confusion, kappa et surfaces ajustées (Olofsson et al. 2014) ; carte de biomasse calibrée sur placettes (régressions, forêt aléatoire, validation croisée) |
| 8. Rapports | Carte en PDF ou PNG (mise en page QGIS) ; rapport de suivi du projet (HTML, PDF, Excel) |

Chaque traitement écrit ses sorties (GeoTIFF, GeoPackage, CSV, XLSX, HTML ou PDF) et ajoute une ligne au journal de traçabilité `carbonmap_trace.jsonl` du dossier de sortie : algorithme, paramètres, empreinte SHA-256 des fichiers d'entrée, sorties, date.

## Installation

QGIS 3.34 ou plus récent (testé sous QGIS 3.44.15, Windows).

1. Dans QGIS : Extensions > Installer/Gérer les extensions > Installer depuis un ZIP.
2. Choisir `dist/carbonmap_gis-0.1.2.zip`, puis Installer.
3. Activer « CARBONMAP GIS » si ce n'est pas fait. Le bouton CO2 apparaît dans la barre d'outils.

Installation manuelle : copier le dossier `carbonmap_gis` dans le dossier `python/plugins` du profil QGIS (Paramètres > Profils utilisateurs > Ouvrir le dossier du profil actif), puis redémarrer QGIS.

### Dépendances

| Bibliothèque | Rôle | Fournie avec QGIS | Si elle manque |
|---|---|---|---|
| numpy, GDAL/OGR | Tous les calculs raster et vecteur | oui | indispensable |
| scikit-learn | Forêt aléatoire, k-moyennes | oui sous Windows (OSGeo4W) | la classification supervisée bascule sur la distance minimale ; k-moyennes et régressions de biomasse passent par numpy ; la forêt aléatoire de biomasse n'est plus proposée |
| scipy | Quantile de Student pour les intervalles de confiance d'inventaire | souvent | une table de valeurs prend le relais |
| matplotlib | Graphique du tableau de bord | oui | le graphique n'est pas affiché |
| openpyxl | Export Excel | oui | les tableaux restent en CSV |

Aucune bibliothèque n'est installée par l'extension. Pour ajouter scikit-learn sous Windows : OSGeo4W Shell, puis `python -m pip install scikit-learn`.

## Données d'exemple

Le dossier `carbonmap_gis/donnees_exemple` contient un jeu synthétique de 300 × 300 pixels à 20 m, en EPSG:32630 : deux images de type Sentinel-2 (2018 et 2024), cinq NDVI de 2016 à 2024, une occupation du sol de type WorldCover, une pente, 45 placettes d'inventaire avec leurs arbres, un périmètre de projet, des communes, des routes, des villages et des points d'apprentissage. Le module Données propose un bouton pour les charger.

Ces données sont fabriquées. Trois blocs y sont forcés pour vérifier les traitements : une déforestation, une dégradation et un reboisement. Elles servent à apprendre l'outil et à le tester, pas à produire un chiffre réel.

## Sources de données

| Source | Accès dans l'extension |
|---|---|
| Sentinel-2 L2A, Landsat 8/9 C2 L2 | Téléchargement par Earth Search (STAC, AWS), découpé sur l'emprise ; ou fichiers locaux |
| ESA WorldCover 2020/2021 | Téléchargement (AWS), découpé sur l'emprise |
| Hansen Global Forest Change (GFW) | Téléchargement (Google Cloud Storage), découpé sur l'emprise |
| Sentinel-1, GEDI, MODIS, LiDAR, données sol et climat | Téléchargement manuel ; le module Données liste où les obtenir. Les fichiers s'utilisent ensuite comme rasters ou couches ordinaires |
| Inventaires de terrain | CSV (séparateur `;` ou `,`) ou couche de points |

Les connecteurs ne servent qu'en ligne et restent facultatifs. Tous les autres traitements fonctionnent hors connexion sur des fichiers locaux.

Point d'attention : les produits Sentinel-2 L2A distribués par Earth Search ont déjà le décalage BOA retiré. Choisir le capteur « Sentinel-2 L2A sans décalage » pour ces images, et « Sentinel-2 L2A (baseline 04.00 et après) » pour des images téléchargées depuis Copernicus après janvier 2022.

## Démarche conseillée

Le tableau de bord la rappelle avec des boutons.

1. Créer le projet (module 5) et tracer ou charger son périmètre.
2. Contrôler les données (module 1), puis les aligner sur une même grille.
3. Calculer les indices et la carte forêt / non-forêt, puis les changements (module 2).
4. Traiter l'inventaire de terrain, puis produire la carte de biomasse calibrée (module 7) ou appliquer des facteurs par classe (module 3).
5. Calculer les stocks de carbone et le CO2e, avec leur incertitude (module 3).
6. Cartographier le potentiel, les émissions, les priorités et les risques (module 4).
7. Enregistrer les mesures de suivi et estimer les réductions d'émissions (module 6).
8. Produire les cartes et le rapport (module 8).

Le guide utilisateur détaille chaque étape : `docs/GUIDE_UTILISATEUR.md`, ouvert aussi depuis le menu Extensions > CARBONMAP GIS > Guide.

## Paramètres et facteurs par défaut

Les facteurs par défaut (fraction de carbone, ratios racines/tiges, AGB par zone écologique, carbone organique du sol de référence, densité du bois) viennent des lignes directrices du GIEC 2006 et de Mokany et al. 2006. Ils sont dans `carbonmap_gis/data/defaults.json`, chacun avec sa source. La plupart portent le statut « a_verifier » : contrôlez-les dans la source avant tout usage officiel, et préférez des facteurs nationaux ou mesurés.

La page Paramètres permet de modifier la fraction de carbone, la densité du bois et les ratios racines/tiges. Les valeurs modifiées sont enregistrées dans `carbonmap_parametres.json`, dans le dossier du profil QGIS, avec le statut « modifie_utilisateur ».

## Architecture

```
carbonmap_gis/
  __init__.py, plugin.py         point d'entrée, menu, barre d'outils
  metadata.txt
  core/                           calculs purs (numpy, GDAL), sans interface
    raster_io.py   indices.py   allometry.py   params.py   carbon.py
    inventory.py   change.py    classification.py   biomass_model.py
    mcda.py        zonal.py     mrv.py   project.py   provenance.py
    quality.py     connectors.py   reporting.py
  processing_provider/            27 algorithmes Processing, styles, mises en page
  gui/                            panneau : tableau de bord, modules, projets, MRV, paramètres, journal
  data/defaults.json              facteurs par défaut et leurs sources
  resources/icon.svg
  docs/                           guide utilisateur
  donnees_exemple/                jeu synthétique (régénéré par tests/generer_donnees_exemple.py)
tests/
  test_core.py                    tests scientifiques du cœur (hors QGIS)
  test_qgis.py                    exécution de bout en bout des 27 algorithmes
  test_interface.py               panneau et chargement de l'extension
  generer_donnees_exemple.py
```

Le dossier `core` ne dépend pas de l'interface : on peut l'appeler depuis la console Python de QGIS ou un script.

## Tests

Avec l'interpréteur Python de QGIS (`python-qgis-ltr.bat` sous Windows), depuis la racine du dépôt :

```
python-qgis-ltr tests/test_core.py
python-qgis-ltr tests/test_qgis.py
python-qgis-ltr tests/test_interface.py
```

`test_qgis.py --en-ligne` teste aussi les trois connecteurs. Résultats au 6 décembre 2026 : 34 tests scientifiques réussis, 37 exécutions de bout en bout sans échec (connecteurs compris), panneau et chargement de l'extension vérifiés.

## Limites

- Les facteurs par défaut sont de niveau 1 (Tier 1) ; leur incertitude est forte.
- Une carte de biomasse calibrée ne vaut que dans le domaine couvert par les placettes. Le masque d'extrapolation signale les pixels hors de ce domaine.
- Les comparaisons multitemporelles supposent des images corrigées de la même façon et sans nuages sur la zone.
- Les modules GeoAI complètent les méthodes classiques et l'expertise de terrain ; leurs résultats doivent être validés sur des points indépendants.
- La réduction d'émissions calculée suit la logique ligne de base, fuites, déduction d'incertitude et tampon de non-permanence, mais ne remplace pas une méthodologie approuvée.

## Licence et auteur

Allaye GUINDO. Licence GNU GPL version 2 ou ultérieure (fichier `LICENSE`).

Dépôt : https://github.com/guindoallayecontact7/carbonmap-gis-qgis. Signaler un problème : https://github.com/guindoallayecontact7/carbonmap-gis-qgis/issues
