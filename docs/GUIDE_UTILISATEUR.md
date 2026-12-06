# CARBONMAP GIS : guide utilisateur

Version 0.1.1 (décembre 2026)

## 1. Avant de commencer

CARBONMAP GIS produit des estimations géospatiales de biomasse, de carbone et de CO2e. Ces estimations aident à concevoir un projet, à le suivre et à préparer un dossier. Elles ne sont pas des crédits carbone : un crédit n'existe qu'après validation, vérification par un organisme accrédité et émission par un registre, selon une méthodologie approuvée. Les rapports produits par l'extension le rappellent.

Trois règles évitent la plupart des erreurs :

- travailler dans un système de coordonnées projeté en mètres (UTM de la zone) ; l'extension calcule les surfaces correctement en coordonnées géographiques, mais les distances et les unités minimales de cartographie sont plus simples à régler en mètres ;
- aligner tous les rasters d'une analyse sur la même grille (module 1, « Aligner un raster ») ;
- garder séparées les mesures de terrain et les estimations satellitaires : les premières servent à calibrer et à valider les secondes.

### Ouvrir le panneau

Bouton CO2 de la barre d'outils, ou Extensions > CARBONMAP GIS. Le panneau s'ouvre à droite avec une liste de pages : Tableau de bord, modules 1 à 8, Paramètres, Journal. Chaque module présente ses outils sous forme de fiches ; le bouton « Ouvrir » d'une fiche lance la fenêtre Processing de l'outil. Les mêmes outils sont dans la boîte à outils Processing, groupe « CARBONMAP GIS ».

### Charger les données d'exemple

Module 1 > « Charger les données d'exemple ». Le jeu est synthétique (300 × 300 pixels de 20 m, EPSG:32630). Il contient trois zones de changement fabriquées : une déforestation, une dégradation et un reboisement entre 2018 et 2024. On peut refaire toute la démarche ci-dessous avec ces fichiers.

## 2. Démarche type

| Étape | Module | Outil | Sortie principale |
|---|---|---|---|
| 1 | 5 Projets | Nouveau projet, périmètre | fiche projet JSON |
| 2 | 1 Données | Contrôle qualité, puis alignement | rapport HTML, rasters alignés |
| 3 | 2 Suivi forestier | Indices de végétation | NDVI, EVI, SAVI… |
| 4 | 2 Suivi forestier | Carte forêt / non-forêt, puis détection des changements | carte des changements, tableau des surfaces |
| 5 | 3 Stocks | Biomasse des placettes d'inventaire | biomasse et carbone par placette |
| 6 | 7 GeoAI ou 3 Stocks | Carte de biomasse calibrée, ou biomasse par classe | carte AGB (t/ha) |
| 7 | 3 Stocks | Stock de carbone et CO2e | cartes C et CO2e, incertitude |
| 8 | 4 Potentiel | Variation de stock, émissions, potentiel, priorités, risques | cartes en 5 niveaux |
| 9 | 6 MRV | Statistiques par zone, mesure de suivi, réductions d'émissions | tableaux, indicateurs |
| 10 | 8 Rapports | Carte professionnelle, rapport de suivi | PDF, PNG, HTML, XLSX |

Le tableau de bord rappelle cette démarche avec un bouton par étape.

## 3. Module 1 : données

**Contrôle qualité.** Vérifie pour chaque couche le système de coordonnées, la taille, le type, la valeur nodata et la part de pixels vides (alerte au-delà de 30 % par défaut). On peut indiquer une plage attendue (par exemple `-1,1` pour un NDVI) : les valeurs hors plage sont signalées. Les anomalies sont listées dans un tableau CSV.

**Téléchargements (en ligne).** Trois connecteurs découpent la donnée sur l'emprise choisie :

- Sentinel-2 L2A ou Landsat 8/9 C2 L2 par le catalogue STAC Earth Search ; l'outil choisit la scène la moins nuageuse dans la période demandée et indique dans le journal le capteur à sélectionner ensuite ;
- ESA WorldCover 10 m, années 2020 et 2021 ;
- Hansen Global Forest Change : couvert arboré 2000, année de perte, gain ou masque de données.

Pour Sentinel-1, GEDI, MODIS, le LiDAR et les données sol ou climat, le module liste les sites de téléchargement. Une fois téléchargés, ces fichiers s'utilisent comme n'importe quel raster.

**Aligner un raster.** Reprojette et rééchantillonne un raster sur la grille d'un raster de référence (même système, même résolution, même emprise). Choisir « plus proche voisin » pour une carte de classes et « bilinéaire » ou « moyenne » pour une variable continue.

## 4. Module 2 : suivi forestier

**Indices de végétation.** Choisir le capteur qui correspond à l'image, car il fixe l'ordre des bandes, le facteur d'échelle et le décalage :

| Image | Capteur à choisir |
|---|---|
| Sentinel-2 L2A téléchargée sur Copernicus depuis 2022 | Sentinel-2 L2A (baseline ≥ 04.00) |
| Sentinel-2 L2A antérieure à 2022, ou téléchargée par CARBONMAP via Earth Search | Sentinel-2 L2A sans décalage |
| Landsat 8/9 Collection 2 niveau 2 | Landsat 8/9 C2 L2 |
| Réflectances déjà entre 0 et 1 | Réflectance déjà en 0-1 |

Un ordre de bandes différent se force avec le champ « Ordre des bandes » (ex. `blue=1;red=3;nir=4`). Si les réflectances calculées sortent de la plage attendue, l'outil l'écrit dans le journal : c'est presque toujours un mauvais choix de capteur.

**Carte forêt / non-forêt.** Deux méthodes : un seuil sur un indice (seuil automatique d'Otsu si l'on laisse −1) ou une liste de codes de classes d'une carte d'occupation du sol (10 pour le couvert arboré de WorldCover). Les taches plus petites que l'unité minimale de cartographie (0,5 ha par défaut) sont fusionnées avec leur voisinage. Le seuil d'Otsu dépend de la scène : pour un suivi dans le temps, fixer un seuil unique.

**Détection des changements.** À partir de deux cartes forêt / non-forêt et de deux indices, l'outil code chaque pixel :

| Code | Classe |
|---|---|
| 0 | Non-forêt stable |
| 1 | Forêt stable |
| 2 | Déforestation (forêt devenue non-forêt) |
| 3 | Dégradation (forêt restée forêt, indice en baisse d'au moins 0,10 par défaut) |
| 4 | Reboisement (non-forêt devenue forêt) |
| 5 | Amélioration (forêt restée forêt, indice en hausse d'au moins 0,10) |

Le tableau joint donne les surfaces par classe et le taux annuel de variation forestière (formule de Puyravaud 2003). Les deux images doivent être de la même saison : une forêt sèche en saison sèche ressemble à une dégradation.

**Tendance multitemporelle.** Sur une série de rasters d'indice rangés dans l'ordre chronologique, avec leurs années, calcule par pixel la pente de Sen (variation par an) et le tau de Kendall. Une pente négative avec un tau proche de −1 signale une baisse régulière, qu'une comparaison de deux dates peut manquer.

## 5. Module 3 : stocks de carbone

**Biomasse des placettes d'inventaire.** Entrée : une table des arbres (CSV ou couche), une ligne par arbre. Champs : identifiant de placette, diamètre à 1,30 m (cm), et selon l'équation la hauteur (m) et la densité du bois (g/cm³). La surface des placettes se saisit (une valeur commune) ou se lit dans un champ de la couche des placettes, qui sert aussi à rattacher les résultats à leur géométrie. Les arbres sous le diamètre minimal inventorié sont écartés. Équations proposées :

| Équation | Variables | Usage |
|---|---|---|
| Chave et al. 2014, éq. 4 | D, H, ρ | référence pantropicale quand la hauteur est mesurée |
| Chave et al. 2014, éq. 7 | D, ρ, E | sans hauteur ; E dépend du climat du site |
| Chave et al. 2005, sèche / humide / très humide | D, ρ (avec ou sans H) | selon la zone climatique |
| Équation personnalisée | D, H, ρ | équation locale saisie en texte, ex. `0.0673*(rho*D**2*H)**0.976` |

Sans hauteurs mesurées pour tous les arbres, l'outil ajuste un modèle hauteur-diamètre log-log sur les arbres mesurés (avec la correction de Baskerville). Sans densité, il prend la valeur par défaut des paramètres. Les résultats par placette donnent AGB, BGB, carbone et CO2e par hectare, puis la moyenne, l'intervalle de confiance à 95 % et le nombre de placettes nécessaire pour une précision visée.

**Biomasse par classe.** Applique une biomasse par hectare à chaque classe d'une carte d'occupation du sol, selon une correspondance saisie (`10:180; 20:45`). Les valeurs peuvent venir de mesures locales ou du tableau de niveau 1 rappelé au chapitre 13. C'est l'approche de niveau 1, à utiliser faute d'inventaire.

**Stock de carbone et CO2e.** Combine les réservoirs :

- AGB : carte de biomasse aérienne (t matière sèche/ha) ;
- BGB : ratio racines/tiges du GIEC par zone, ou équation de Mokany et al. 2006 ;
- carbone = biomasse × fraction de carbone (0,47 par défaut) ;
- sol (COS, 0 à 30 cm) : raster fourni, ou COSref × FLU × FMG × FI selon la méthode du GIEC ;
- bois mort et litière : en fraction de l'AGB, avec une incertitude fixée à 50 % et signalée dans le rapport ;
- CO2e = carbone × 44/12.

On saisit l'incertitude de l'AGB, du ratio BGB, de la fraction de carbone et du COS ; l'incertitude totale se calcule par propagation d'erreur (approche 1 du GIEC). Le rapport donne aussi la borne basse conservatrice de l'intervalle à 95 %. Une fonction Monte-Carlo existe dans `core/carbon.py` pour les cas où les erreurs sont grandes, utilisable depuis la console Python.

## 6. Module 4 : potentiel carbone

- **Classer en 5 niveaux** : très faible à très fort, par seuils naturels de Jenks, quantiles, intervalles égaux ou seuils fixés.
- **Variation de stock** : différence entre deux cartes de stock, en t C/ha et t CO2e/ha, avec totaux de séquestration et d'émission.
- **Émissions de déforestation et de dégradation** : croise la carte des changements et la carte de carbone initiale. Pour la déforestation, l'émission est l'écart avec un carbone résiduel saisi ; pour la dégradation (option), l'écart avec la carte de carbone de la date 2.
- **Potentiel de séquestration** : écart entre un carbone de référence (raster ou valeur constante) et le carbone actuel, en t CO2e/ha, avec un rythme annuel si l'on donne la durée nécessaire pour atteindre la référence. Les classes à exclure (bâti, eau, cultures…) se retirent par leurs codes. Les zones à fort écart sont les candidates à la restauration.
- **Zones prioritaires** : analyse multicritère pondérée. Chaque critère est normalisé entre 0 et 1 (sens croissant ou décroissant) ; les poids sont saisis ou calculés par la méthode AHP à partir d'une matrice de comparaisons par paires. Un ratio de cohérence supérieur à 0,10 doit faire revoir la matrice.
- **Risque de perte de carbone** : combine la proximité de la déforestation passée, des routes et des villages, chacune avec une décroissance exponentielle réglée par une demi-distance, et pondère le résultat par le carbone présent si on le fournit.

## 7. Module 5 : projets

La fiche projet enregistre le nom, l'organisation, le pays, la région, le type de projet, la méthodologie visée, le statut, l'année de début, la durée de comptabilisation, le périmètre et les objectifs (surface, t CO2e). La surface du périmètre est calculée sur l'ellipsoïde. Les interventions (plantations, mises en défens…) se saisissent dans un tableau avec surface, nombre de plants et taux de survie.

Les fiches sont des fichiers JSON rangés dans le dossier des projets (par défaut `Documents/CARBONMAP_projets`, modifiable dans Paramètres). Avant chaque enregistrement, l'extension vérifie la cohérence de la fiche et signale les champs manquants.

## 8. Module 6 : MRV

**Statistiques par zone.** Totaux et moyennes d'un raster par commune, région ou périmètre, et surfaces par classe pour une carte de classes. Sortie CSV et Excel.

**Mesure de suivi.** Ajoute au projet une mesure datée (année et libellé) calculée sur le périmètre : surface forestière à partir du masque forestier, biomasse et carbone à partir de la carte d'AGB, surfaces de changement, incertitude du stock et méthode employée. Le panneau MRV compare ensuite les mesures successives et calcule les indicateurs (surface plantée et taux de survie viennent des interventions du projet) :

- variation de la surface forestière (ha) et taux annuel (%/an) ;
- variation du stock de carbone (t C) et en t CO2e ;
- séquestration nette annuelle (t CO2e/an) ;
- avancement des objectifs carbone et surface (%) ;
- taux de survie moyen pondéré par la surface (%).

**Réductions d'émissions et absorptions estimées.** Le calcul suit les étapes suivantes, sur une période :

1. émissions évitées = ligne de base − émissions du projet ;
2. brut = émissions évitées + absorptions ;
3. fuites = taux de fuite × émissions évitées (si elles sont positives) ;
4. net = brut − fuites ;
5. déduction d'incertitude : net × (1 − U/100), sauf si U reste sous le seuil de tolérance de la méthodologie ;
6. tampon de non-permanence = taux de tampon × valeur ajustée ;
7. estimation nette = valeur ajustée − tampon.

Le résultat porte la mention « estimation non certifiée ». La ligne de base se saisit en t CO2e. On peut la tirer de la carte des émissions de déforestation (module 4) sur une période de référence, ou de la fonction `mrv.historical_baseline` (surface déboisée moyenne par an × écart de carbone × 44/12) depuis la console Python.

## 9. Module 7 : GeoAI

Les méthodes d'apprentissage complètent l'inventaire et l'expertise ; leurs cartes se valident sur des données indépendantes.

**Classification non supervisée.** k-moyennes sur une ou plusieurs images. Les classes obtenues n'ont pas de nom : il faut les interpréter.

**Classification supervisée.** Forêt aléatoire (ou distance minimale, utilisée d'office sans scikit-learn) à partir de polygones d'apprentissage portant un code de classe. Une part des polygones (et non des pixels, pour éviter des pixels voisins dans les deux jeux) est réservée à la validation. Le rapport donne la matrice de confusion, la précision globale, le kappa et les surfaces ajustées avec leur intervalle de confiance (Olofsson et al. 2014). Ces surfaces ajustées sont celles à reporter, pas le simple comptage de pixels.

**Carte de biomasse calibrée.** Relie la biomasse des placettes aux valeurs des images (moyenne d'une fenêtre 3 × 3 autour de chaque placette). Modèles : linéaire, exponentiel, puissance, régression multiple, forêt aléatoire. La validation croisée en k blocs donne R², RMSE et biais. Deux couches accompagnent la carte : l'écart-type entre arbres pour la forêt aléatoire, et un masque des pixels dont les valeurs sortent de la plage des placettes. Il faut au moins une trentaine de placettes bien réparties pour un modèle utile ; avec moins, préférer la biomasse par classe.

## 10. Module 8 : rapports

**Carte professionnelle.** Mise en page QGIS avec titre, carte, légende, échelle, flèche du nord, source et date, exportée en PDF ou PNG. L'option « contours » dessine les polygones en traits pour ne pas masquer le raster.

**Rapport de suivi du projet.** Rassemble la fiche projet, les mesures, les indicateurs, les réductions d'émissions estimées, les méthodes et facteurs employés et l'avertissement de non-certification. Formats HTML et PDF.

## 11. Paramètres et journal

La page Paramètres règle le dossier des projets, la fraction de carbone, la densité du bois par défaut et les ratios racines/tiges. Les valeurs modifiées s'enregistrent dans `carbonmap_parametres.json` (dossier du profil QGIS) avec le statut « modifie_utilisateur » ; le bouton « Revenir aux valeurs d'origine » rétablit les valeurs par défaut.

La page Journal affiche les messages de la session et le journal de traçabilité `carbonmap_trace.jsonl` d'un dossier de sortie. Chaque ligne y décrit un traitement : outil, paramètres, empreinte SHA-256 des entrées, fichiers produits, date. Ce journal permet de refaire un calcul et de prouver d'où vient un chiffre.

## 12. Notes scientifiques

**Stock et séquestration.** Un stock (t C/ha) est une quantité présente à une date. La séquestration est une variation de stock sur une période (t CO2e/an). Une forêt ancienne peut avoir un stock élevé et une séquestration proche de zéro.

**CO2e estimé et crédit certifié.** Un CO2e calculé par l'extension mesure un ordre de grandeur. Un crédit suppose en plus une méthodologie approuvée, une ligne de base validée, la démonstration de l'additionnalité, la gestion de la permanence et des fuites, une vérification indépendante et l'inscription dans un registre.

**Ligne de base.** Ce qui se serait passé sans le projet. L'extension propose une ligne de base historique (taux de déforestation moyen d'une période de référence) ; les standards imposent souvent une méthode précise, parfois une ligne de base juridictionnelle.

**Additionnalité.** Le projet doit produire des réductions qui n'auraient pas eu lieu sans lui. L'extension ne la démontre pas : c'est une analyse financière, réglementaire et de pratiques courantes à mener à part.

**Permanence.** Le carbone stocké peut repartir (feu, coupe). Le tampon de non-permanence met de côté une part des réductions ; son taux vient de l'outil d'évaluation des risques du standard choisi.

**Fuites.** Le projet peut déplacer la déforestation hors de son périmètre. Le taux de fuite saisi doit s'appuyer sur une analyse de la zone de fuite.

**Incertitude.** Combinaison des incertitudes en quadrature : pour un produit, U = √(U₁² + U₂² + …) ; pour une somme, U = √(Σ(xᵢUᵢ)²) / Σxᵢ (approche 1 du GIEC). La simulation de Monte-Carlo (fonction de `core/carbon.py`) convient mieux quand les erreurs sont grandes ou les variables liées.

## 13. Rappel des valeurs par défaut

Ces valeurs viennent du fichier `data/defaults.json`. Celles marquées « à vérifier » doivent être contrôlées dans la source avant un usage officiel ; des facteurs nationaux ou mesurés sont toujours préférables.

**Fraction de carbone** : 0,47 (plage 0,44 à 0,49), GIEC 2006, vol. 4, tableau 4.3.

**Ratios racines/tiges** (GIEC 2006, vol. 4, tableau 4.4, à vérifier) :

| Zone | Ratio |
|---|---|
| Forêt tropicale humide | 0,37 |
| Forêt tropicale humide décidue, AGB < 125 t/ha | 0,20 |
| Forêt tropicale humide décidue, AGB > 125 t/ha | 0,24 |
| Forêt tropicale sèche, AGB < 20 t/ha | 0,56 |
| Forêt tropicale sèche, AGB > 20 t/ha | 0,28 |
| Brousse / savane arbustive tropicale | 0,40 |
| Systèmes montagneux tropicaux | 0,27 |

Option : BGB = 0,489 × AGB^0,890 (Mokany et al. 2006, à vérifier).

**Biomasse aérienne de niveau 1 en Afrique** (t matière sèche/ha, GIEC 2006, vol. 4, tableau 4.7, à vérifier) :

| Zone | AGB | Plage |
|---|---|---|
| Forêt tropicale humide | 310 | 130 à 510 |
| Forêt tropicale humide décidue | 260 | 160 à 430 |
| Forêt tropicale sèche | 120 | 120 à 130 |
| Brousse tropicale | 70 | 20 à 200 |
| Systèmes montagneux tropicaux | 115 (milieu de la plage) | 40 à 190 |

**Carbone organique du sol de référence** (t C/ha sur 0 à 30 cm, GIEC 2006, vol. 4, tableau 2.3, révisé en 2019, à vérifier) :

| Climat | HAC | LAC | Sableux | Volcanique | Zone humide |
|---|---|---|---|---|---|
| Tropical sec | 21 | 19 | 9 | 50 | 22 |
| Tropical humide | 40 | 38 | 27 | 70 | 68 |
| Tropical très humide | 60 | 47 | 39 | 130 | 86 |

**Densité du bois par défaut** : 0,58 g/cm³ (moyenne des essences tropicales d'Afrique, à vérifier). Utiliser la densité de l'espèce dès qu'elle est connue.

## 14. Problèmes fréquents

| Symptôme | Cause probable | Remède |
|---|---|---|
| NDVI négatif sur une forêt | Mauvais capteur ou mauvais ordre de bandes | Changer le capteur ou forcer l'ordre des bandes |
| « Les rasters n'ont pas la même grille » | Résolutions ou emprises différentes | Module 1, « Aligner un raster » |
| Beaucoup de faux changements | Images de saisons différentes, nuages | Choisir des dates de même saison, masquer les nuages |
| Carte de biomasse irréaliste par endroits | Pixels hors du domaine des placettes | Consulter le masque d'extrapolation, ajouter des placettes |
| Forêt aléatoire absente de la liste | scikit-learn non installé | OSGeo4W Shell : `python -m pip install scikit-learn` |
| Téléchargement impossible | Pas de connexion ou service indisponible | Télécharger à la main et utiliser le fichier local |
