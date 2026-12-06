# -*- coding: utf-8 -*-
"""Optional connectors to open data services.

The plugin never depends on them: every processing tool works on local
files. Connectors only help fetch inputs when the machine is online.
All downloads are clipped to the area of interest with GDAL (/vsicurl/),
so only the needed pixels are transferred (Cloud Optimized GeoTIFF).

Services (no account needed):
* Earth Search STAC (Element 84) - Sentinel-2 L2A COGs and Landsat C2 L2.
* ESA WorldCover 10 m (2020 v100, 2021 v200) - AWS open data bucket.
* Hansen / UMD Global Forest Change - Google Cloud Storage tiles.

Services needing an account or manual download (use local import):
GEDI L4A/L4B (NASA Earthdata), Sentinel-1 GRD (Copernicus Data Space),
MODIS (NASA LP DAAC), SoilGrids (ISRIC WCS, usable via /vsicurl when
online), ESA CCI Biomass (CEDA).
"""

import json
import math
import urllib.error
import urllib.request

from osgeo import gdal

gdal.UseExceptions()

STAC_URL = "https://earth-search.aws.element84.com/v1/search"
WORLDCOVER_URL = {
    2020: "https://esa-worldcover.s3.eu-central-1.amazonaws.com/v100/2020/map/ESA_WorldCover_10m_2020_v100_{tile}_Map.tif",
    2021: "https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_{tile}_Map.tif",
}
HANSEN_BASE = "https://storage.googleapis.com/earthenginepartners-hansen/{version}/Hansen_{version}_{layer}_{tile}.tif"
HANSEN_DEFAULT_VERSION = "GFC-2023-v1.11"
HANSEN_LAYERS = ["treecover2000", "lossyear", "gain", "datamask"]

STAC_COLLECTIONS = {
    "sentinel-2-l2a": {"assets": {"blue": "blue", "green": "green", "red": "red", "nir": "nir", "swir1": "swir16", "swir2": "swir22"},
                       "cloud": "eo:cloud_cover"},
    "landsat-c2-l2": {"assets": {"blue": "blue", "green": "green", "red": "red", "nir": "nir08", "swir1": "swir16", "swir2": "swir22"},
                      "cloud": "eo:cloud_cover"},
}

USER_AGENT = "CARBONMAP-GIS-QGIS-plugin"


class ConnectorError(RuntimeError):
    pass


def _configure_gdal():
    gdal.SetConfigOption("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
    gdal.SetConfigOption("CPL_VSIL_CURL_ALLOWED_EXTENSIONS", ".tif,.TIF,.tiff")
    gdal.SetConfigOption("GDAL_HTTP_MAX_RETRY", "3")
    gdal.SetConfigOption("GDAL_HTTP_RETRY_DELAY", "2")
    gdal.SetConfigOption("AWS_NO_SIGN_REQUEST", "YES")


def _urlopen(req, timeout):
    """Open an HTTPS request only (no file:// or custom schemes)."""
    url = req.full_url if isinstance(req, urllib.request.Request) else str(req)
    if not url.lower().startswith("https://"):
        raise ConnectorError("Seules les adresses https:// sont autorisées : {}".format(url))
    # Schéma https vérifié ci-dessus.
    return urllib.request.urlopen(req, timeout=timeout)  # nosec B310


def is_online(timeout=5):
    try:
        req = urllib.request.Request("https://earth-search.aws.element84.com/v1/", headers={"User-Agent": USER_AGENT})
        _urlopen(req, timeout).read(64)
        return True
    except Exception:
        return False


def stac_search(bbox_wgs84, date_from, date_to, collection="sentinel-2-l2a", max_cloud=20, limit=50, timeout=60):
    """Search scenes. ``bbox_wgs84`` = (xmin, ymin, xmax, ymax) in degrees.
    Dates 'YYYY-MM-DD'. Returns a list of items sorted by cloud cover."""
    if collection not in STAC_COLLECTIONS:
        raise ConnectorError("Collection non gérée : {}".format(collection))
    body = {
        "collections": [collection],
        "bbox": list(bbox_wgs84),
        "datetime": "{}T00:00:00Z/{}T23:59:59Z".format(date_from, date_to),
        "limit": int(limit),
        "query": {STAC_COLLECTIONS[collection]["cloud"]: {"lte": float(max_cloud)}},
    }
    if collection == "landsat-c2-l2":
        body["query"]["platform"] = {"in": ["landsat-8", "landsat-9"]}
    req = urllib.request.Request(STAC_URL, data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json", "User-Agent": USER_AGENT})
    try:
        with _urlopen(req, timeout) as r:
            res = json.loads(r.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        raise ConnectorError("Recherche STAC impossible (connexion ?) : {}".format(exc))
    items = []
    for f in res.get("features", []):
        props = f.get("properties", {})
        items.append({
            "id": f.get("id"),
            "datetime": props.get("datetime"),
            "cloud": props.get("eo:cloud_cover"),
            "platform": props.get("platform"),
            "assets": {k: v.get("href") for k, v in f.get("assets", {}).items()},
            "properties": props,
        })
    items.sort(key=lambda i: (i["cloud"] if i["cloud"] is not None else 101))
    return items


def s2_offset(item):
    """Reflectance offset to apply to a downloaded Sentinel-2 item.

    The L2A products of processing baseline >= 04.00 carry a BOA offset of
    -1000. Earth Search removes it before publishing (property
    ``earthsearch:boa_offset_applied`` = true) although its ``raster:bands``
    metadata still list offset -0.1: in that case no offset is applied.
    """
    props = item.get("properties", {})
    if props.get("earthsearch:boa_offset_applied") is True:
        return 0.0
    pb = props.get("s2:processing_baseline")
    try:
        return -0.1 if float(pb) >= 4.0 else 0.0
    except (TypeError, ValueError):
        dt = item.get("datetime") or ""
        return -0.1 if dt >= "2022-01-25" else 0.0


def download_stack(item, collection, bbox, bbox_srs, out_path, resolution=None, dst_srs=None, feedback=None):
    """Download the six bands (B, G, R, NIR, SWIR1, SWIR2) of one STAC item,
    clipped to ``bbox`` (in ``bbox_srs``), into a stacked GeoTIFF of
    raw digital numbers. Returns the output path."""
    _configure_gdal()
    assets = STAC_COLLECTIONS[collection]["assets"]
    tmp_files = []
    try:
        for i, role in enumerate(["blue", "green", "red", "nir", "swir1", "swir2"]):
            href = item["assets"].get(assets[role])
            if not href:
                raise ConnectorError("Bande {} absente de la scène {}.".format(role, item["id"]))
            src = "/vsicurl/" + href if href.startswith("http") else href
            tmp = "/vsimem/cm_dl_{}_{}.tif".format(item["id"], role)
            opts = gdal.WarpOptions(outputBounds=bbox, outputBoundsSRS=bbox_srs, dstSRS=dst_srs or bbox_srs,
                                    xRes=resolution, yRes=resolution, resampleAlg="bilinear" if role in ("swir1", "swir2") else "near",
                                    format="GTiff", targetAlignedPixels=bool(resolution))
            gdal.Warp(tmp, src, options=opts)
            tmp_files.append(tmp)
            if feedback:
                feedback(int((i + 1) / 6.0 * 100), "Bande {} téléchargée".format(role))
        vrt = gdal.BuildVRT("/vsimem/cm_stack.vrt", tmp_files, separate=True)
        gdal.Translate(out_path, vrt, creationOptions=["COMPRESS=DEFLATE", "TILED=YES"])
        vrt = None
    finally:
        for t in tmp_files:
            gdal.Unlink(t)
        gdal.Unlink("/vsimem/cm_stack.vrt")
    return out_path


def worldcover_tiles(bbox_wgs84):
    """3x3 degree WorldCover tile names (lower-left corner) covering bbox."""
    xmin, ymin, xmax, ymax = bbox_wgs84
    tiles = []
    lat = int(math.floor(ymin / 3.0) * 3)
    while lat < ymax:
        lon = int(math.floor(xmin / 3.0) * 3)
        while lon < xmax:
            tiles.append("{}{:02d}{}{:03d}".format("N" if lat >= 0 else "S", abs(lat), "E" if lon >= 0 else "W", abs(lon)))
            lon += 3
        lat += 3
    return tiles


def hansen_tiles(bbox_wgs84):
    """10x10 degree Hansen tile names (upper-left corner) covering bbox."""
    xmin, ymin, xmax, ymax = bbox_wgs84
    tiles = []
    top = int(math.ceil(ymax / 10.0) * 10)
    while top > ymin:
        left = int(math.floor(xmin / 10.0) * 10)
        while left < xmax:
            tiles.append("{:02d}{}_{:03d}{}".format(abs(top), "N" if top >= 0 else "S", abs(left), "E" if left >= 0 else "W"))
            left += 10
        top -= 10
    return tiles


def _clip_mosaic(urls, bbox, bbox_srs, out_path, resolution=None, dst_srs=None, resampling="near"):
    _configure_gdal()
    srcs = ["/vsicurl/" + u for u in urls]
    opts = gdal.WarpOptions(outputBounds=bbox, outputBoundsSRS=bbox_srs, dstSRS=dst_srs or bbox_srs,
                            xRes=resolution, yRes=resolution, resampleAlg=resampling, format="GTiff",
                            creationOptions=["COMPRESS=DEFLATE", "TILED=YES"])
    try:
        gdal.Warp(out_path, srcs, options=opts)
    except RuntimeError as exc:
        raise ConnectorError("Téléchargement impossible : {}".format(exc))
    return out_path


def download_worldcover(bbox_wgs84, out_path, year=2021, dst_srs="EPSG:4326", resolution=None):
    if year not in WORLDCOVER_URL:
        raise ConnectorError("Années WorldCover disponibles : 2020, 2021.")
    urls = [WORLDCOVER_URL[year].format(tile=t) for t in worldcover_tiles(bbox_wgs84)]
    return _clip_mosaic(urls, bbox_wgs84, "EPSG:4326", out_path, resolution, dst_srs, "near")


def download_hansen(bbox_wgs84, out_path, layer="lossyear", version=HANSEN_DEFAULT_VERSION, dst_srs="EPSG:4326", resolution=None):
    if layer not in HANSEN_LAYERS:
        raise ConnectorError("Couche Hansen inconnue : {}".format(layer))
    urls = [HANSEN_BASE.format(version=version, layer=layer, tile=t) for t in hansen_tiles(bbox_wgs84)]
    return _clip_mosaic(urls, bbox_wgs84, "EPSG:4326", out_path, resolution, dst_srs,
                        "near" if layer != "treecover2000" else "bilinear")


def manual_sources():
    """Sources requiring an account or manual download, with the import path."""
    return [
        ("GEDI L4B (biomasse 1 km)", "NASA Earthdata (ORNL DAAC), compte requis", "Importer le GeoTIFF comme raster de biomasse (Mg/ha)."),
        ("GEDI L4A (empreintes)", "NASA Earthdata, compte requis", "Convertir les empreintes en points puis les utiliser comme placettes d'entraînement."),
        ("Sentinel-1 GRD", "Copernicus Data Space Ecosystem, compte requis", "Prétraiter (SNAP ou autre), puis importer VV/VH comme prédicteurs."),
        ("MODIS (MOD13Q1 NDVI)", "NASA LP DAAC, compte requis", "Importer la série NDVI pour l'analyse de tendance."),
        ("SoilGrids (COS, densité apparente)", "ISRIC, accès libre", "Importer ocs 0-30 cm (t/ha) comme raster de carbone du sol."),
        ("ESA CCI Biomass", "CEDA Archive, accès libre", "Importer l'AGB (Mg/ha) et son écart-type comme carte de biomasse."),
        ("LiDAR (MNH)", "Levés locaux", "Importer le modèle de hauteur de canopée comme prédicteur."),
    ]
