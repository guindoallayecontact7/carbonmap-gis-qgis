# -*- coding: utf-8 -*-
"""Zonal statistics and proximity (GDAL/OGR only).

Zonal stocks integrate a density raster (unit/ha) over polygons:
stock = sum(density x pixel area). Polygon geometries are reprojected to
the raster CRS before rasterisation (pixel-centre rule).
"""

import numpy as np
from osgeo import gdal, ogr, osr

from .raster_io import Grid

gdal.UseExceptions()
ogr.UseExceptions()


def zone_index_grid(vector_path, ref_grid, layer_name=None, all_touched=False, id_field=None):
    """Rasterise polygons to a grid of zone indices (0..n-1, -1 outside).

    Returns (index array, list of attribute dicts per zone).
    """
    if "|" in vector_path and not layer_name:
        vector_path, layer_name = vector_path.split("|", 1)
        if layer_name.startswith("layername="):
            layer_name = layer_name.split("=", 1)[1]
    src = ogr.Open(vector_path)
    if src is None:
        raise IOError("Impossible d'ouvrir {}".format(vector_path))
    lyr = src.GetLayerByName(layer_name) if layer_name else src.GetLayer(0)
    dst_srs = osr.SpatialReference()
    dst_srs.ImportFromWkt(ref_grid.wkt)
    dst_srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    src_srs = lyr.GetSpatialRef()
    tr = None
    if src_srs is not None:
        src_srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        if not src_srs.IsSame(dst_srs):
            tr = osr.CoordinateTransformation(src_srs, dst_srs)
    mem_drv = ogr.GetDriverByName("MEM") or ogr.GetDriverByName("Memory")
    mem = mem_drv.CreateDataSource("zones")
    mlyr = mem.CreateLayer("z", dst_srs, ogr.wkbUnknown)
    mlyr.CreateField(ogr.FieldDefn("zid", ogr.OFTInteger))
    defn = lyr.GetLayerDefn()
    names = [defn.GetFieldDefn(i).GetName() for i in range(defn.GetFieldCount())]
    attrs = []
    lyr.ResetReading()
    for i, feat in enumerate(lyr):
        geom = feat.GetGeometryRef()
        a = {n: feat.GetField(n) for n in names}
        a["_fid"] = feat.GetFID()
        attrs.append(a)
        if geom is None:
            continue
        g = geom.Clone()
        if tr is not None:
            g.Transform(tr)
        f = ogr.Feature(mlyr.GetLayerDefn())
        f.SetField("zid", i)
        f.SetGeometry(g)
        mlyr.CreateFeature(f)
    ds = gdal.GetDriverByName("MEM").Create("", ref_grid.cols, ref_grid.rows, 1, gdal.GDT_Int32)
    ds.SetGeoTransform(ref_grid.geotransform)
    ds.SetProjection(ref_grid.wkt)
    b = ds.GetRasterBand(1)
    b.Fill(-1)
    opts = ["ATTRIBUTE=zid"] + (["ALL_TOUCHED=TRUE"] if all_touched else [])
    gdal.RasterizeLayer(ds, [1], mlyr, options=opts)
    return b.ReadAsArray(), attrs


def zonal_stats(value_grid, zone_idx, n_zones, area_ha=None, density=True):
    """Statistics of ``value_grid`` per zone index.

    When ``density`` is True, ``total`` = sum(value x pixel area) (a stock
    from a per-ha density); otherwise ``total`` = plain sum of values.
    """
    v = value_grid.data
    area = np.broadcast_to(value_grid.pixel_area_ha() if area_ha is None else area_ha, v.shape)
    inside = zone_idx >= 0
    valid = inside & np.isfinite(v)
    z = zone_idx[valid]
    vals = v[valid]
    ar = area[valid]
    count = np.bincount(z, minlength=n_zones)
    s = np.bincount(z, weights=vals, minlength=n_zones)
    s2 = np.bincount(z, weights=vals * vals, minlength=n_zones)
    a = np.bincount(z, weights=ar, minlength=n_zones)
    tot = np.bincount(z, weights=vals * ar, minlength=n_zones)
    zall = zone_idx[inside]
    area_all = np.bincount(zall, weights=area[inside], minlength=n_zones)
    rows = []
    for i in range(n_zones):
        n = int(count[i])
        mean = s[i] / n if n else None
        sd = float(np.sqrt(max(0.0, s2[i] / n - mean * mean))) if n else None
        rows.append({
            "pixels": n,
            "area_ha": float(area_all[i]),
            "valid_area_ha": float(a[i]),
            "mean": float(mean) if mean is not None else None,
            "sd": sd,
            "min": float(vals[z == i].min()) if n else None,
            "max": float(vals[z == i].max()) if n else None,
            "total": float(tot[i]) if density else float(s[i]),
            "coverage_percent": float(a[i] / area_all[i] * 100.0) if area_all[i] else 0.0,
        })
    return rows


def zonal_class_areas(class_grid, zone_idx, n_zones, codes):
    """Area (ha) of each class code per zone: list of dicts code->ha."""
    c = class_grid.data
    area = class_grid.area_ha_array()
    out = []
    for i in range(n_zones):
        sel = zone_idx == i
        d = {}
        for code in codes:
            d[code] = float(area[sel & (c == code)].sum())
        out.append(d)
    return out


def proximity(mask_grid, max_distance=None):
    """Distance (CRS units, metres for projected CRS) to the nearest
    pixel where mask == 1 (GDAL ComputeProximity)."""
    drv = gdal.GetDriverByName("MEM")
    src = drv.Create("", mask_grid.cols, mask_grid.rows, 1, gdal.GDT_Byte)
    src.SetGeoTransform(mask_grid.geotransform)
    src.SetProjection(mask_grid.wkt)
    src.GetRasterBand(1).WriteArray(np.where(mask_grid.data == 1, 1, 0).astype("uint8"))
    dst = drv.Create("", mask_grid.cols, mask_grid.rows, 1, gdal.GDT_Float32)
    dst.SetGeoTransform(mask_grid.geotransform)
    dst.SetProjection(mask_grid.wkt)
    opts = ["VALUES=1", "DISTUNITS=GEO"]
    if max_distance:
        opts += ["MAXDIST={}".format(max_distance), "NODATA=-1"]
    gdal.ComputeProximity(src.GetRasterBand(1), dst.GetRasterBand(1), opts)
    arr = dst.GetRasterBand(1).ReadAsArray().astype("float64")
    if max_distance:
        arr[arr < 0] = float(max_distance)
    if not np.any(mask_grid.data == 1):
        arr[:] = np.nan
    return Grid(arr, mask_grid.geotransform, mask_grid.wkt)


def vector_proximity(vector_path, ref_grid, max_distance=None):
    """Distance to features of a vector layer (roads, villages...)."""
    idx, _ = zone_index_grid(vector_path, ref_grid, all_touched=True)
    mask = ref_grid.like(np.where(idx >= 0, 1.0, 0.0))
    return proximity(mask, max_distance)
