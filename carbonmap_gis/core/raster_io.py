# -*- coding: utf-8 -*-
"""Raster input/output with GDAL (no QGIS dependency).

All scientific modules work on ``Grid`` objects: a NumPy array plus the
georeferencing needed to write it back and to compute pixel areas.
NoData is always represented as NaN in float arrays.
"""

import math
import os

import numpy as np
from osgeo import gdal, osr

gdal.UseExceptions()

# WGS84 authalic sphere radius (m), used for areas in geographic CRS.
AUTHALIC_RADIUS = 6371007.181


class Grid(object):
    """Georeferenced 2-D array.

    ``data`` is a float64 array where NoData is NaN.
    ``geotransform`` follows GDAL convention, ``wkt`` is the CRS definition.
    """

    def __init__(self, data, geotransform, wkt):
        self.data = data
        self.geotransform = tuple(geotransform)
        self.wkt = wkt or ""

    @property
    def shape(self):
        return self.data.shape

    @property
    def rows(self):
        return self.data.shape[0]

    @property
    def cols(self):
        return self.data.shape[1]

    def like(self, data):
        """New grid with the same georeferencing."""
        return Grid(data, self.geotransform, self.wkt)

    def is_geographic(self):
        srs = osr.SpatialReference()
        if not self.wkt:
            return False
        srs.ImportFromWkt(self.wkt)
        return bool(srs.IsGeographic())

    def linear_unit_m(self):
        """Metres per CRS linear unit (1 for metres, 0.3048 for feet...)."""
        srs = osr.SpatialReference()
        if not self.wkt:
            return 1.0
        srs.ImportFromWkt(self.wkt)
        if srs.IsGeographic():
            return None
        return float(srs.GetLinearUnits() or 1.0)

    def pixel_area_ha(self):
        """Area of each pixel in hectares.

        Returns a scalar for projected CRS and a column vector (rows x 1)
        for geographic CRS (area depends on latitude; computed on the
        authalic sphere, error below 0.3 % at any latitude).
        """
        gt = self.geotransform
        if self.is_geographic():
            lat_top = gt[3] + np.arange(self.rows) * gt[5]
            lat_bot = lat_top + gt[5]
            dlon = math.radians(abs(gt[1]))
            band = np.abs(np.sin(np.radians(lat_top)) - np.sin(np.radians(lat_bot)))
            area_m2 = AUTHALIC_RADIUS ** 2 * dlon * band
            return (area_m2 / 10000.0).reshape(-1, 1)
        unit = self.linear_unit_m() or 1.0
        return abs(gt[1] * gt[5] - gt[2] * gt[4]) * unit * unit / 10000.0

    def area_ha_array(self):
        """Pixel areas broadcast to the full grid shape."""
        return np.broadcast_to(self.pixel_area_ha(), self.shape)

    def extent(self):
        gt = self.geotransform
        x0, y0 = gt[0], gt[3]
        x1 = x0 + gt[1] * self.cols
        y1 = y0 + gt[5] * self.rows
        return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)

    def resolution(self):
        return abs(self.geotransform[1]), abs(self.geotransform[5])


def open_dataset(path):
    ds = gdal.Open(path, gdal.GA_ReadOnly)
    if ds is None:
        raise IOError("Impossible d'ouvrir le raster : {}".format(path))
    return ds


def band_count(path):
    return open_dataset(path).RasterCount


def read_band(path, band=1, scale=1.0, offset=0.0):
    """Read one band as float64 with NoData -> NaN, optional scale/offset."""
    ds = open_dataset(path)
    if band < 1 or band > ds.RasterCount:
        raise ValueError("Bande {} absente de {} ({} bandes)".format(band, os.path.basename(path), ds.RasterCount))
    b = ds.GetRasterBand(band)
    arr = b.ReadAsArray().astype("float64")
    nd = b.GetNoDataValue()
    if nd is not None:
        if isinstance(nd, float) and math.isnan(nd):
            pass
        else:
            arr[arr == nd] = np.nan
    if scale != 1.0 or offset != 0.0:
        arr = arr * scale + offset
    return Grid(arr, ds.GetGeoTransform(), ds.GetProjection())


def read_bands(path, bands, scale=1.0, offset=0.0):
    """Read several bands; returns dict {band_number: Grid}."""
    return {b: read_band(path, b, scale, offset) for b in bands}


def write_grid(grid, path, dtype=gdal.GDT_Float32, nodata=-9999.0, options=None, band_names=None):
    """Write a Grid (or a list of Grids sharing georeferencing) to GeoTIFF.

    NaN values are written as ``nodata``.
    """
    grids = grid if isinstance(grid, (list, tuple)) else [grid]
    ref = grids[0]
    folder = os.path.dirname(os.path.abspath(path))
    if folder and not os.path.isdir(folder):
        os.makedirs(folder)
    opts = options or ["COMPRESS=DEFLATE", "TILED=YES", "BIGTIFF=IF_SAFER"]
    drv = gdal.GetDriverByName("GTiff")
    ds = drv.Create(path, ref.cols, ref.rows, len(grids), dtype, opts)
    ds.SetGeoTransform(ref.geotransform)
    if ref.wkt:
        ds.SetProjection(ref.wkt)
    for i, g in enumerate(grids, start=1):
        arr = np.array(g.data, dtype="float64", copy=True)
        if dtype in (gdal.GDT_Byte, gdal.GDT_UInt16, gdal.GDT_Int16, gdal.GDT_Int32, gdal.GDT_UInt32):
            arr = np.where(np.isnan(arr), nodata, np.round(arr))
        else:
            arr = np.where(np.isnan(arr), nodata, arr)
        b = ds.GetRasterBand(i)
        b.WriteArray(arr)
        b.SetNoDataValue(nodata)
        if band_names and i <= len(band_names):
            b.SetDescription(band_names[i - 1])
    ds.FlushCache()
    ds = None
    return path


def warp_to_reference(src_path, ref_grid, out_path=None, resampling="bilinear", band=None):
    """Reproject/resample a raster onto the grid of ``ref_grid``.

    Returns a Grid (band 1 or the given band) aligned on the reference.
    Uses an in-memory dataset unless ``out_path`` is given.
    """
    xmin, ymin, xmax, ymax = ref_grid.extent()
    xres, yres = ref_grid.resolution()
    dest = out_path or "/vsimem/cm_warp_{}.tif".format(abs(hash((src_path, xmin, ymin, xres))))
    opts = gdal.WarpOptions(
        format="GTiff",
        outputBounds=(xmin, ymin, xmax, ymax),
        xRes=xres,
        yRes=yres,
        dstSRS=ref_grid.wkt or None,
        resampleAlg=resampling,
        dstNodata=-9999.0,
        outputType=gdal.GDT_Float32,
        targetAlignedPixels=False,
    )
    gdal.Warp(dest, src_path, options=opts)
    g = read_band(dest, band or 1)
    if not out_path:
        gdal.Unlink(dest)
    # Guard against off-by-one size differences caused by rounding.
    if g.shape != ref_grid.shape:
        fixed = np.full(ref_grid.shape, np.nan)
        r = min(g.rows, ref_grid.rows)
        c = min(g.cols, ref_grid.cols)
        fixed[:r, :c] = g.data[:r, :c]
        g = ref_grid.like(fixed)
    return ref_grid.like(g.data)


def same_grid(a, b, tol=1e-6):
    """True if two grids share shape, geotransform and CRS."""
    if a.shape != b.shape:
        return False
    if any(abs(x - y) > tol * max(1.0, abs(x)) for x, y in zip(a.geotransform, b.geotransform)):
        return False
    if a.wkt and b.wkt:
        sa, sb = osr.SpatialReference(), osr.SpatialReference()
        sa.ImportFromWkt(a.wkt)
        sb.ImportFromWkt(b.wkt)
        return bool(sa.IsSame(sb))
    return True


def align(grids_or_paths, reference=None, resampling="bilinear"):
    """Align a list of rasters/grids on a reference grid (first one by default)."""
    loaded = []
    for item in grids_or_paths:
        loaded.append(item if isinstance(item, Grid) else read_band(item))
    ref = reference or loaded[0]
    out = []
    for item, g in zip(grids_or_paths, loaded):
        if same_grid(g, ref):
            out.append(g)
        else:
            if isinstance(item, Grid):
                tmp = "/vsimem/cm_align_src_{}.tif".format(id(item))
                write_grid(item, tmp)
                out.append(warp_to_reference(tmp, ref, resampling=resampling))
                gdal.Unlink(tmp)
            else:
                out.append(warp_to_reference(item, ref, resampling=resampling))
    return out


def sieve(class_grid, min_pixels, connectedness=8):
    """Remove patches smaller than ``min_pixels`` (GDAL sieve filter).

    Works on integer class grids; NaN pixels are left untouched.
    """
    if min_pixels <= 1:
        return class_grid
    data = class_grid.data
    valid = ~np.isnan(data)
    arr = np.where(valid, data, 0).astype("int32")
    drv = gdal.GetDriverByName("MEM")
    ds = drv.Create("", class_grid.cols, class_grid.rows, 1, gdal.GDT_Int32)
    ds.SetGeoTransform(class_grid.geotransform)
    b = ds.GetRasterBand(1)
    b.WriteArray(arr)
    mask_ds = drv.Create("", class_grid.cols, class_grid.rows, 1, gdal.GDT_Byte)
    mb = mask_ds.GetRasterBand(1)
    mb.WriteArray(valid.astype("uint8"))
    gdal.SieveFilter(b, mb, b, int(min_pixels), connectedness)
    res = b.ReadAsArray().astype("float64")
    res[~valid] = np.nan
    return class_grid.like(res)


def rasterize_vector(vector_path, ref_grid, attribute=None, burn=1, layer=None, all_touched=False, where=None):
    """Rasterize a vector file on the reference grid.

    Returns a Grid of the burned values (0 / NaN outside features when
    ``attribute`` is used, 0 otherwise).
    """
    src = gdal.OpenEx(vector_path, gdal.OF_VECTOR)
    if src is None:
        raise IOError("Impossible d'ouvrir la couche vecteur : {}".format(vector_path))
    lyr = src.GetLayerByName(layer) if layer else src.GetLayer(0)
    if where:
        lyr.SetAttributeFilter(where)
    drv = gdal.GetDriverByName("MEM")
    ds = drv.Create("", ref_grid.cols, ref_grid.rows, 1, gdal.GDT_Float64)
    ds.SetGeoTransform(ref_grid.geotransform)
    ds.SetProjection(ref_grid.wkt)
    b = ds.GetRasterBand(1)
    fill = np.nan if attribute else 0
    b.Fill(-1e30 if attribute else 0)
    opts = ["ALL_TOUCHED=TRUE"] if all_touched else []
    if attribute:
        opts.append("ATTRIBUTE={}".format(attribute))
        gdal.RasterizeLayer(ds, [1], lyr, options=opts)
    else:
        gdal.RasterizeLayer(ds, [1], lyr, burn_values=[burn], options=opts)
    arr = b.ReadAsArray().astype("float64")
    if attribute:
        arr[arr <= -1e29] = fill
    return ref_grid.like(arr)


def stack_stats(grid):
    """Basic statistics of a grid ignoring NaN."""
    v = grid.data[~np.isnan(grid.data)]
    if v.size == 0:
        return {"n": 0, "min": None, "max": None, "mean": None, "std": None, "sum": None}
    return {
        "n": int(v.size),
        "min": float(v.min()),
        "max": float(v.max()),
        "mean": float(v.mean()),
        "std": float(v.std()),
        "sum": float(v.sum()),
    }
