# -*- coding: utf-8 -*-
"""
scripts/extract_corridor_full_9step.py

Approved Full 9-Step Polygon-First Whole-Corridor River Extraction Engine.

Unifies the gold-standard Ganga 2022 intermediate-layer architecture
(`scripts/export_intermediate_layers.py`) with declarative multi-river configs
(`rivers/<river_id>/config.yaml`) so BOTH GEE and No-GEE (Copernicus + USGS)
tile stacks run through the EXACT same approved parameters and export EVERY
auditable intermediate & difference layer to a separate ArcGIS Pro File GDB:

  - Tile_Footprints_and_Otsu_Stats
  - Step1_Raw_Water_Polygons
  - Diff1_Discarded_OffChannel_Ponds
  - Step2_Reach_Span_Filtered
  - Diff2_Filled_Islands_and_Sandbars
  - Step3_HoleFilled_Channel_Polygons
  - Step4b_Topographic_Barrier
  - Step4_Unified_Corridor_Envelope
  - Diff3_Corridor_Bridge_Connectors
  - Step4c_Identified_Canals_Tributaries
  - Step5_Pruned_Channel_Envelope
  - Diff4_Pruned_Lateral_Stubs
  - Step6_Raw_Left_Bank / Step6_Raw_Right_Bank / Step6_Raw_Centerline
  - Diff8_Severed_Confluence_Loops_LB / _RB
  - Diff6_Snipped_Hairpin_Macro_Loops_LB / _RB
  - Step8_Pruned_Left_Bank / Step8_Pruned_Right_Bank
  - Step9_Final_Smoothed_LB / Step9_Final_Smoothed_RB / Step9_Final_Smoothed_Centerline

NEVER writes to protected production GDBs (`Ganga.gdb`, `Ganga_Current_Banklines.gdb`).
"""

from __future__ import annotations

import argparse
import csv
import datetime
import glob
import json
import math
import os
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import arcpy
import numpy as np
import pyproj
import shapely
from osgeo import gdal, ogr, osr
from scipy import ndimage
from shapely import wkb as shp_wkb
from shapely.geometry import (
    GeometryCollection,
    LineString,
    MultiLineString,
    MultiPolygon,
    Point,
    Polygon,
    box,
    shape,
)
from shapely.ops import linemerge, substring, transform as shp_transform, unary_union
from shapely.prepared import prep
from shapely.strtree import STRtree

gdal.UseExceptions()
ogr.UseExceptions()

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)
SCRIPTS_DIR = os.path.join(REPO_ROOT, "scripts")
ENGINES_DIR = os.path.join(SCRIPTS_DIR, "arcpy_engines")
for _p in (ENGINES_DIR, SCRIPTS_DIR):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)
SRC_DIR = os.path.join(REPO_ROOT, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

import scripts.pipelines.join_full_corridor_banklines as join_mod
import scripts.arcpy_engines.RiverBodyExtractor as rbe
from river_analysis._terrain import (
    build_topographic_barrier_polygon,
    detect_valley_confinement,
)
from river_analysis.crs import (
    DynamicUTMTransformer,
    compute_polygon_utm_area_m2,
    resolve_corridor_metric_crs,
)
from scripts.arcpy_engines.utils_config import RiverConfig, load_river_config


def _arcpy_sr_from_crs(crs_obj: Any) -> arcpy.SpatialReference:
    if crs_obj is None:
        return SR_WM
    try:
        epsg = crs_obj.to_epsg() if hasattr(crs_obj, "to_epsg") else None
        if epsg:
            return arcpy.SpatialReference(int(epsg))
        sr = arcpy.SpatialReference()
        wkt = crs_obj.to_wkt("WKT1_ESRI") if hasattr(crs_obj, "to_wkt") else str(crs_obj)
        sr.loadFromString(wkt)
        return sr
    except Exception:
        return SR_WM


SR_WM = arcpy.SpatialReference(3857)
TF_4326_TO_3857 = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform
TF_3857_TO_4326 = pyproj.Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True).transform


def log_msg(msg: str, level: str = "INFO") -> None:
    ts = datetime.datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] [{level}] [Full9Step] {msg}", flush=True)


def _iter_polygons(geom: Any) -> List[Polygon]:
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom]
    if isinstance(geom, (MultiPolygon, GeometryCollection)):
        out: List[Polygon] = []
        for g in geom.geoms:
            out.extend(_iter_polygons(g))
        return out
    return []


def _ensure_single_polygon(geom: Any, guide: Optional[LineString] = None) -> Polygon:
    polys = [p for p in _iter_polygons(geom) if not p.is_empty and p.area > 0]
    if not polys:
        raise ValueError(f"Expected Polygon, got {type(geom).__name__} with no valid area")
    if guide is not None and len(polys) > 1:
        return max(polys, key=lambda p: (p.intersection(guide).length, p.area))
    return max(polys, key=lambda p: p.area)


def _ensure_single_linestring(geom: Any) -> LineString:
    if isinstance(geom, LineString):
        return geom
    if isinstance(geom, MultiLineString):
        merged = linemerge(geom)
        if isinstance(merged, LineString):
            return merged
        return max(merged.geoms, key=lambda g: g.length)
    if isinstance(geom, GeometryCollection):
        lines = [g for g in geom.geoms if isinstance(g, (LineString, MultiLineString))]
        if lines:
            return _ensure_single_linestring(linemerge(lines))
    raise ValueError(f"Expected LineString, got {type(geom).__name__}")


def _recreate_fc(
    gdb_path: str,
    fc_name: str,
    geom_type: str,
    fields: Sequence[Tuple[str, str]],
    sr: Optional[arcpy.SpatialReference] = None,
) -> str:
    join_mod.assert_safe_output_gdb(gdb_path)
    fc_path = os.path.join(gdb_path, fc_name)
    if arcpy.Exists(fc_path):
        arcpy.management.Delete(fc_path)
    arcpy.management.CreateFeatureclass(gdb_path, fc_name, geom_type, spatial_reference=(sr or SR_WM))
    for fname, ftype in fields:
        if ftype.upper() == "TEXT":
            arcpy.management.AddField(fc_path, fname, "TEXT", field_length=255)
        else:
            arcpy.management.AddField(fc_path, fname, ftype)
    return fc_path


def _write_polygons_fc(
    gdb_path: str,
    fc_name: str,
    rows: Sequence[Tuple[Polygon, Dict[str, Any]]],
    fields: Sequence[Tuple[str, str]],
    sr: Optional[arcpy.SpatialReference] = None,
) -> str:
    use_sr = sr or SR_WM
    fc_path = _recreate_fc(gdb_path, fc_name, "POLYGON", fields, sr=use_sr)
    fnames = [f[0] for f in fields]
    if not rows:
        return fc_path
    with arcpy.da.InsertCursor(fc_path, ["SHAPE@"] + fnames) as cur:
        for geom, attrs in rows:
            if geom is None or geom.is_empty:
                continue
            cur.insertRow([arcpy.FromWKB(geom.wkb, use_sr)] + [attrs.get(k) for k in fnames])
    return fc_path


def _write_polylines_fc(
    gdb_path: str,
    fc_name: str,
    rows: Sequence[Tuple[LineString, Dict[str, Any]]],
    fields: Sequence[Tuple[str, str]],
    sr: Optional[arcpy.SpatialReference] = None,
) -> str:
    use_sr = sr or SR_WM
    fc_path = _recreate_fc(gdb_path, fc_name, "POLYLINE", fields, sr=use_sr)
    fnames = [f[0] for f in fields]
    if not rows:
        return fc_path
    with arcpy.da.InsertCursor(fc_path, ["SHAPE@"] + fnames) as cur:
        for geom, attrs in rows:
            if geom is None or geom.is_empty:
                continue
            cur.insertRow([arcpy.FromWKB(geom.wkb, use_sr)] + [attrs.get(k) for k in fnames])
    return fc_path


def load_centerline_3857(cfg: RiverConfig) -> Tuple[LineString, LineString]:
    cl_path = cfg.resolve_path(cfg.datum.centerline_geojson)
    with open(cl_path, "r", encoding="utf-8") as f:
        gj = json.load(f)
    geom = shape(gj["features"][0]["geometry"])
    if isinstance(geom, MultiLineString):
        geom = _ensure_single_linestring(geom)
    line_wgs84 = LineString([(float(c[0]), float(c[1])) for c in geom.coords])
    line_3857 = shp_transform(TF_4326_TO_3857, line_wgs84)
    return line_wgs84, line_3857


def load_negative_control_polygons(cfg: RiverConfig) -> List[Dict[str, Any]]:
    rel_path = getattr(cfg.spatial_filters, "negative_control_masks_geojson", None)
    if not rel_path:
        return []
    full_path = cfg.resolve_path(rel_path)
    if not os.path.exists(full_path):
        return []
    with open(full_path, "r", encoding="utf-8") as f:
        gj = json.load(f)
    out: List[Dict[str, Any]] = []
    for feat in gj.get("features", []):
        props = feat.get("properties") or {}
        if props.get("exclude_water", True) is False:
            continue
        g_wgs = shape(feat["geometry"])
        if not g_wgs.is_valid:
            g_wgs = g_wgs.buffer(0)
        g_3857 = shp_transform(TF_4326_TO_3857, g_wgs)
        out.append(
            {
                "name": str(props.get("name", props.get("id", "exclusion_zone"))),
                "geom_wgs84": g_wgs,
                "geom_3857": g_3857,
            }
        )
    return out


def find_dem_vrt(cfg: RiverConfig, year: int) -> Optional[str]:
    cand_vrt = cfg.resolve_path(cfg.datum.dem_mosaic_vrt)
    if os.path.exists(cand_vrt):
        return cand_vrt
    dem_dir = os.path.join(REPO_ROOT, "data", cfg.river.id, str(year), "dem")
    if os.path.isdir(dem_dir):
        for fn in sorted(os.listdir(dem_dir)):
            if fn.lower().endswith(".vrt"):
                return os.path.join(dem_dir, fn)
    return None


def _read_water_band_idx_gdal(ds: gdal.Dataset) -> int:
    for b_i in range(1, ds.RasterCount + 1):
        desc = str(ds.GetRasterBand(b_i).GetDescription() or "").strip().lower()
        if desc == "water":
            return b_i
    return 4 if ds.RasterCount >= 4 else 1


def _load_tile_config_meta(tif_path: str) -> Dict[str, Any]:
    """Reads companion config JSON or CSV metadata for a tile raster if present."""
    tile_dir = os.path.dirname(tif_path)
    base = os.path.basename(tif_path)
    prefix = (
        base.replace("_s2_masks.tif", "")
        .replace("_ls_masks.tif", "")
        .replace("_nogee_masks.tif", "")
        .replace("_masks.tif", "")
    )
    # Try JSON first, then CSV
    for pat in (f"{prefix}*config.json", f"{prefix}*config.csv"):
        matches = sorted(glob.glob(os.path.join(tile_dir, pat)))
        if matches:
            p = matches[0]
            try:
                if p.endswith(".json"):
                    with open(p, "r", encoding="utf-8") as f:
                        return json.load(f)
                with open(p, "r", encoding="utf-8") as f:
                    rows = list(csv.DictReader(f))
                    if rows:
                        return dict(rows[0])
            except Exception:
                pass
    return {}


def _vectorize_tile_mask_to_3857(
    tif_path: str,
    neg_controls: Sequence[Dict[str, Any]],
    kernel_radius: int = 2,
    min_area_m2: float = 15_000.0,
) -> Tuple[List[Polygon], Polygon, float]:
    """
    Vectorizes binary `water` band from a GeoTIFF into EPSG:3857 polygons after
    raster-level negative-control masking and Tier 1 morphological opening.
    Also returns the tile footprint polygon in EPSG:3857 and pixel resolution (m).
    """
    ds = gdal.Open(tif_path, gdal.GA_ReadOnly)
    if ds is None:
        raise RuntimeError(f"Failed to open raster: {tif_path}")
    try:
        w_idx = _read_water_band_idx_gdal(ds)
        arr = ds.GetRasterBand(w_idx).ReadAsArray()
        water = (arr > 0).astype(np.uint8)
        gt = ds.GetGeoTransform()
        proj_wkt = ds.GetProjection()
        srs = osr.SpatialReference()
        srs.ImportFromWkt(proj_wkt)
        try:
            epsg_code = pyproj.CRS.from_wkt(proj_wkt).to_epsg() if proj_wkt else None
        except Exception:
            epsg_code = None
        if epsg_code is None and proj_wkt:
            try:
                srs.AutoIdentifyEPSG()
                epsg_code = srs.GetAuthorityCode(None)
            except Exception:
                epsg_code = None
        src_crs = f"EPSG:{epsg_code}" if epsg_code else pyproj.CRS.from_wkt(proj_wkt)
        res_m = float(abs(gt[1])) if abs(gt[1]) > 0.1 else 10.0
        eff_radius = (
            int(rbe.compute_sensor_scaled_params(res_m)["kernel_radius"])
            if kernel_radius is None
            else int(kernel_radius)
        )
        rows, cols = water.shape
        xmin = gt[0]
        ymax = gt[3]
        xmax = xmin + cols * gt[1]
        ymin = ymax + rows * gt[5]
        tile_box_src = box(min(xmin, xmax), min(ymin, ymax), max(xmin, xmax), max(ymin, ymax))

        target_crs = getattr(_vectorize_tile_mask_to_3857, "_target_crs", "EPSG:3857")
        tf_src_to_3857 = pyproj.Transformer.from_crs(src_crs, target_crs, always_xy=True).transform
        tile_fp_3857 = shp_transform(tf_src_to_3857, tile_box_src)

        if neg_controls:
            tf_wgs_to_src = pyproj.Transformer.from_crs("EPSG:4326", src_crs, always_xy=True).transform
            excl_geoms = []
            for nc in neg_controls:
                g_src = shp_transform(tf_wgs_to_src, nc["geom_wgs84"])
                if g_src.intersects(tile_box_src):
                    excl_geoms.append(g_src)
            if excl_geoms:
                mem_ogr = (ogr.GetDriverByName("Memory") or ogr.GetDriverByName("MEM")).CreateDataSource("excl")
                lyr_e = mem_ogr.CreateLayer("excl", srs=srs, geom_type=ogr.wkbPolygon)
                for g_e in excl_geoms:
                    feat = ogr.Feature(lyr_e.GetLayerDefn())
                    feat.SetGeometry(ogr.CreateGeometryFromWkb(g_e.wkb))
                    lyr_e.CreateFeature(feat)
                excl_ds = gdal.GetDriverByName("MEM").Create("", cols, rows, 1, gdal.GDT_Byte)
                excl_ds.SetGeoTransform(gt)
                excl_ds.SetProjection(proj_wkt)
                excl_ds.GetRasterBand(1).Fill(0)
                gdal.RasterizeLayer(excl_ds, [1], lyr_e, burn_values=[1])
                excl_arr = excl_ds.GetRasterBand(1).ReadAsArray()
                water[excl_arr > 0] = 0
                excl_ds = None
                mem_ogr = None

        if eff_radius > 0:
            y_g, x_g = np.ogrid[-eff_radius : eff_radius + 1, -eff_radius : eff_radius + 1]
            struct = (x_g * x_g + y_g * y_g) <= (eff_radius * eff_radius)
            opened = ndimage.binary_opening(water > 0, structure=struct).astype(np.uint8)
        else:
            opened = water

        mem_ras = gdal.GetDriverByName("MEM").Create("", cols, rows, 1, gdal.GDT_Byte)
        mem_ras.SetGeoTransform(gt)
        mem_ras.SetProjection(proj_wkt)
        mem_ras.GetRasterBand(1).WriteArray(opened)

        vec_ds = (ogr.GetDriverByName("Memory") or ogr.GetDriverByName("MEM")).CreateDataSource("poly")
        vec_lyr = vec_ds.CreateLayer("poly", srs=srs, geom_type=ogr.wkbPolygon)
        vec_lyr.CreateField(ogr.FieldDefn("val", ogr.OFTInteger))
        gdal.Polygonize(mem_ras.GetRasterBand(1), mem_ras.GetRasterBand(1), vec_lyr, 0, [], callback=None)

        polys_3857: List[Polygon] = []
        for feat in vec_lyr:
            if feat.GetField("val") != 1:
                continue
            ogr_g = feat.GetGeometryRef()
            if ogr_g is None:
                continue
            g_utm = shp_wkb.loads(bytes(ogr_g.ExportToWkb()))
            if not g_utm.is_valid:
                g_utm = g_utm.buffer(0)
            for pg in _iter_polygons(g_utm):
                if pg.area < min_area_m2:
                    continue
                pg_3857 = shp_transform(tf_src_to_3857, pg)
                if not pg_3857.is_valid:
                    pg_3857 = pg_3857.buffer(0)
                polys_3857.extend(_iter_polygons(pg_3857))
        mem_ras = None
        vec_ds = None
    finally:
        ds = None

    return polys_3857, tile_fp_3857, res_m


def _dissolve_overlapping_polygons(polys: List[Polygon]) -> List[Polygon]:
    """
    Seamlessly dissolves overlapping tile water polygons into connected single-pass
    Step 1 river water polygons using connected components + STRtree so water channels
    crossing tile boundaries merge cleanly without duplicating features.
    """
    if len(polys) <= 1:
        return polys
    tree = STRtree(polys)
    parent = list(range(len(polys)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for i, pg in enumerate(polys):
        for j in tree.query(pg):
            j_idx = int(j)
            if j_idx <= i:
                continue
            if pg.intersects(polys[j_idx]):
                union(i, j_idx)

    groups: Dict[int, List[Polygon]] = {}
    for i, pg in enumerate(polys):
        groups.setdefault(find(i), []).append(pg)

    dissolved: List[Polygon] = []
    for grp in groups.values():
        if len(grp) == 1:
            dissolved.append(grp[0])
        else:
            u = unary_union(grp)
            if not u.is_valid:
                u = u.buffer(0)
            dissolved.extend(_iter_polygons(u))
    return dissolved


def _compute_water_edge_alignment(
    bankline: LineString,
    water_polys: Sequence[Polygon],
    sample_step_m: float = 250.0,
) -> Dict[str, float]:
    """
    Measures how tightly final Step 9 banklines hug the outer wet boundary of
    Step 2 active river water polygons (P50, P90, Mean, % within 50 m, % within 100 m).
    """
    if not water_polys or bankline.length <= 0:
        return {
            "p50_m": float("nan"),
            "p90_m": float("nan"),
            "mean_m": float("nan"),
            "pct_within_50m": 0.0,
            "pct_within_100m": 0.0,
        }
    exteriors = [LineString(p.exterior.coords) for p in water_polys if p.exterior is not None]
    tree = STRtree(exteriors)
    n_pts = max(10, int(bankline.length / sample_step_m))
    dists: List[float] = []
    for i in range(n_pts + 1):
        pt = bankline.interpolate(bankline.length * i / n_pts)
        # Search within 2000 m first, fallback to nearest
        cands = tree.query(pt.buffer(1500.0))
        if len(cands) > 0:
            d = min(float(pt.distance(exteriors[int(idx)])) for idx in cands)
        else:
            idx_near = int(tree.nearest(pt))
            d = float(pt.distance(exteriors[idx_near]))
        dists.append(d)
    arr = np.asarray(dists, dtype=float)
    return {
        "p50_m": round(float(np.percentile(arr, 50)), 2),
        "p90_m": round(float(np.percentile(arr, 90)), 2),
        "mean_m": round(float(np.mean(arr)), 2),
        "pct_within_50m": round(100.0 * float(np.mean(arr <= 50.0)), 2),
        "pct_within_100m": round(100.0 * float(np.mean(arr <= 100.0)), 2),
    }


def _clip_bankline_to_guide_span(
    line: LineString,
    guide: LineString,
    start_margin_m: float = 500.0,
    end_margin_m: float = 1500.0,
) -> LineString:
    """
    Clips off terminal wrap-around portions of a Jordan-split bankline that extend
    upstream of `start_margin_m` or downstream past `guide.length - end_margin_m`
    (prevents LB and RB from sharing the polygon's downstream confluence edge),
    and enforces strict head/tail longitudinal monotonicity so terminal J-hooks
    never remain at upstream/downstream corridor boundaries.
    """
    coords = list(line.coords)
    if len(coords) < 4:
        return line
    s_vals = [float(guide.project(Point(c))) for c in coords]
    # Orient upstream -> downstream first
    if s_vals[0] > s_vals[-1]:
        coords = coords[::-1]
        s_vals = s_vals[::-1]
    s_min_target = float(start_margin_m)
    s_max_target = max(s_min_target + 1000.0, float(guide.length) - float(end_margin_m))
    # Find first index >= s_min_target and first index >= s_max_target
    i_start = 0
    for idx, sv in enumerate(s_vals):
        if sv >= s_min_target:
            i_start = idx
            break
    i_end = len(coords) - 1
    for idx in range(i_start + 1, len(coords)):
        if s_vals[idx] >= s_max_target:
            i_end = idx
            break
    if i_end - i_start >= 2:
        coords = coords[i_start : i_end + 1]
        s_vals = s_vals[i_start : i_end + 1]

    # Strip any upstream head J-hook (where station starts higher and curls upstream before advancing)
    n = len(coords)
    k_win = min(max(25, int(0.03 * n)), n // 3)
    if k_win >= 3:
        i_min_head = min(range(k_win), key=lambda k: s_vals[k])
        if s_vals[0] - s_vals[i_min_head] > 40.0 and (n - i_min_head) >= 4:
            coords = coords[i_min_head:]
            s_vals = s_vals[i_min_head:]
            n = len(coords)
            k_win = min(max(25, int(0.03 * n)), n // 3)

    # Strip any downstream tail J-hook (where station peaks and curls backward around confluence shoal)
    if k_win >= 3:
        tail_start = max(0, n - k_win)
        i_max_tail = max(range(tail_start, n), key=lambda k: s_vals[k])
        if s_vals[i_max_tail] - s_vals[-1] > 40.0 and i_max_tail >= 3:
            coords = coords[: i_max_tail + 1]
            s_vals = s_vals[: i_max_tail + 1]
            n = len(coords)
            k_win = min(max(25, int(0.03 * n)), n // 3)

    # Enforce strict non-reversing monotonicity inside the terminal 3% head and tail windows
    if len(coords) >= 8 and k_win >= 2:
        # Head monotonic filter
        head_clean = [coords[0]]
        s_prev = s_vals[0]
        for idx in range(1, k_win):
            if s_vals[idx] >= s_prev - 15.0:
                head_clean.append(coords[idx])
                s_prev = max(s_prev, s_vals[idx])
        # Tail monotonic filter
        tail_start = max(k_win, len(coords) - k_win)
        mid_clean = coords[k_win:tail_start]
        s_prev_t = float(guide.project(Point(mid_clean[-1]))) if mid_clean else s_prev
        tail_clean: List[Tuple[float, float]] = []
        for idx in range(tail_start, len(coords)):
            if s_vals[idx] >= s_prev_t - 15.0:
                tail_clean.append(coords[idx])
                s_prev_t = max(s_prev_t, s_vals[idx])
        merged_c = join_mod.dedup_coords(head_clean + mid_clean + tail_clean)
        if len(merged_c) >= 4:
            coords = merged_c

    return LineString(coords) if len(coords) >= 2 else line


def _tighten_mid_corridor_dry_bulges(
    bankline: LineString,
    guide: LineString,
    water_polys: Sequence[Polygon],
    opposite_bank: Optional[LineString] = None,
    excl_union: Optional[Any] = None,
    wet_anchor_tol_m: float = 200.0,
    min_bulge_dist_m: float = 750.0,
    max_chord_m: float = 15000.0,
    max_water_density: float = 0.08,
) -> Tuple[LineString, int]:
    """
    Identifies mid-corridor dry-terrace off-shoots where the bankline detaches from
    active Step2 water (> `min_bulge_dist_m` from any active water polygon) between two
    wet-anchored roots (`<= wet_anchor_tol_m` from water) over a span `<= max_chord_m`,
    and replaces the dry excursion with a clean shoreline-connecting chord whenever the
    enclosed bulge pocket has `< max_water_density` active water and the chord does not
    slice through active water, opposite bank, or negative-control masks.
    """
    if not water_polys or bankline.length <= 0:
        return bankline, 0
    coords = list(bankline.coords)
    n = len(coords)
    if n < 12:
        return bankline, 0

    tree = STRtree(water_polys)
    dists = np.zeros(n, dtype=float)
    for i, c in enumerate(coords):
        pt = Point(c)
        cands = tree.query(pt.buffer(1500.0))
        if len(cands) > 0:
            dists[i] = min(float(pt.distance(water_polys[int(idx)])) for idx in cands)
        else:
            idx_near = int(tree.nearest(pt))
            dists[i] = float(pt.distance(water_polys[idx_near]))

    # Find contiguous dry runs (dists > wet_anchor_tol_m) whose peak exceeds min_bulge_dist_m
    runs: List[Tuple[int, int]] = []
    i = int(0.03 * n)
    i_limit = int(0.97 * n)
    while i < i_limit:
        if dists[i] > wet_anchor_tol_m:
            r0 = max(0, i - 1)
            j = i
            peak_d = dists[i]
            while j < i_limit and dists[j] > wet_anchor_tol_m:
                if dists[j] > peak_d:
                    peak_d = dists[j]
                j += 1
            r1 = min(n - 1, j)
            if peak_d >= min_bulge_dist_m and r1 > r0 + 2:
                runs.append((r0, r1))
            i = j + 1
        else:
            i += 1

    if not runs:
        return bankline, 0

    n_tightened = 0
    out_coords: List[Tuple[float, float]] = []
    cur_idx = 0
    for r0, r1 in runs:
        p0, p1 = coords[r0], coords[r1]
        chord_len = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
        if chord_len < 600.0 or chord_len > max_chord_m:
            continue
        sub_coords = coords[r0 : r1 + 1]
        sub_line = LineString(sub_coords)
        if sub_line.length < 1.25 * chord_len:
            continue
        chord = LineString([p0, p1])
        if opposite_bank is not None and (chord.intersects(opposite_bank) or chord.distance(opposite_bank) < 50.0):
            continue
        if excl_union is not None and chord.intersects(excl_union):
            continue
        # Ensure chord does not slice through > 250 m of active water
        wet_cut = 0.0
        for idx in tree.query(chord):
            wp = water_polys[int(idx)]
            if chord.intersects(wp):
                wet_cut += float(chord.intersection(wp).length)
        if wet_cut > min(350.0, 0.15 * chord_len):
            continue
        # Evaluate water density inside enclosed bulge polygon
        try:
            b_poly = Polygon(sub_coords + [p0])
            if not b_poly.is_valid:
                b_poly = shapely.make_valid(b_poly)
            b_area = float(b_poly.area)
        except Exception:
            continue
        if b_area <= 10_000.0:
            continue
        w_area = 0.0
        for idx in tree.query(b_poly):
            wp = water_polys[int(idx)]
            if b_poly.intersects(wp):
                w_area += float(b_poly.intersection(wp).area)
        if (w_area / b_area) >= max_water_density:
            continue

        # Replace dry off-shoot with densified chord
        out_coords.extend(coords[cur_idx : r0 + 1])
        n_sub = max(2, int(math.ceil(chord_len / 100.0)))
        for k_s in range(1, n_sub):
            tf_s = k_s / n_sub
            out_coords.append((p0[0] + tf_s * (p1[0] - p0[0]), p0[1] + tf_s * (p1[1] - p0[1])))
        cur_idx = r1
        n_tightened += 1

    if n_tightened == 0:
        return bankline, 0
    out_coords.extend(coords[cur_idx:])
    res = LineString(join_mod.dedup_coords(out_coords))
    if not res.is_simple:
        res = rbe.untangle_bankline_self_intersections(res)
    return res, n_tightened


def _push_interior_water_vertices_to_outer_shore(
    bankline: LineString,
    guide: LineString,
    water_polys: Sequence[Polygon],
    bank_side: str,
    excl_union: Optional[Any] = None,
    max_push_m: float = 12000.0,
) -> Tuple[LineString, int]:
    """
    If a macro-resection chord placed vertices inside the active braided river channel
    (e.g., across a wide 90-deg braidplain bend such as Dhubri Bend), builds a solid
    hole-filled wetted water hull (mid-channel sandbar holes filled + 150 m micro-split close,
    respecting negative-control exclusions) and casts a transverse outward ray from
    every interior vertex to the outermost shoreline of the containing wetted channel
    hull so the bankline hugs the true outer water edge with zero interior plunges.
    """
    if not water_polys or bankline.length <= 0:
        return bankline, 0

    # Build hole-filled wetted channel hulls (fill mid-channel sandbar holes so a chord
    # over a braided channel never drops back onto sandbars to form sawtooths!)
    filled_parts: List[Polygon] = []
    for p in water_polys:
        if p is None or p.is_empty or p.exterior is None:
            continue
        fp = Polygon(p.exterior)
        if not fp.is_valid:
            fp = fp.buffer(0)
        filled_parts.extend(_iter_polygons(fp))
    if not filled_parts:
        return bankline, 0

    solid_u = unary_union(filled_parts)
    # Close narrow dry sandbar cracks (<= 300 m) between parallel active braid channels
    solid_u = solid_u.buffer(150.0).buffer(-150.0)
    if excl_union is not None:
        solid_u = solid_u.difference(excl_union)
    if not solid_u.is_valid:
        solid_u = solid_u.buffer(0)
    solid_polys = [p for p in _iter_polygons(solid_u) if p.area >= 50_000.0]
    if not solid_polys:
        return bankline, 0

    # Erode by 25 m for interior test so vertices already on/near the outer shoreline stay untouched
    eroded_pairs: List[Tuple[Polygon, Polygon]] = []
    for sp in solid_polys:
        er = sp.buffer(-25.0)
        if not er.is_empty:
            for ep in _iter_polygons(er):
                eroded_pairs.append((ep, sp))
    if not eroded_pairs:
        return bankline, 0

    eroded_geoms = [ep for ep, _ in eroded_pairs]
    tree = STRtree(eroded_geoms)

    # Densify long chord segments (> 120 m) so resection chords across wide bends are cleanly resolved
    raw_c = list(bankline.coords)
    dense_c: List[Tuple[float, float]] = [raw_c[0]]
    for k in range(len(raw_c) - 1):
        p0, p1 = raw_c[k], raw_c[k + 1]
        seg_len = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
        if seg_len > 120.0:
            n_sub = int(math.ceil(seg_len / 75.0))
            for j in range(1, n_sub):
                t = j / n_sub
                dense_c.append((p0[0] + t * (p1[0] - p0[0]), p0[1] + t * (p1[1] - p0[1])))
        dense_c.append(p1)

    sign = 1.0 if bank_side.lower().startswith("l") else -1.0
    out_c: List[Tuple[float, float]] = []
    n_pushed = 0
    g_len = guide.length

    for x, y in dense_c:
        pt = Point(x, y)
        hit_solid = None
        for idx in tree.query(pt):
            ep, sp = eroded_pairs[int(idx)]
            if ep.contains(pt):
                hit_solid = sp
                break
        if hit_solid is None:
            out_c.append((x, y))
            continue

        # Smooth local outward normal from guide centerline (500 m tangent window avoids bend kinks)
        s = float(guide.project(pt))
        s0 = max(0.0, s - 500.0)
        s1 = min(g_len, s + 500.0)
        p_a = guide.interpolate(s0)
        p_b = guide.interpolate(s1)
        dx, dy = p_b.x - p_a.x, p_b.y - p_a.y
        norm = math.hypot(dx, dy)
        if norm < 1e-6:
            out_c.append((x, y))
            continue
        # Left normal = (-dy/norm, dx/norm); Right normal = (dy/norm, -dx/norm)
        nx, ny = sign * (-dy / norm), sign * (dx / norm)
        ray = LineString([(x, y), (x + nx * max_push_m, y + ny * max_push_m)])
        inter = ray.intersection(hit_solid.exterior)
        if inter.is_empty:
            out_c.append((x, y))
            continue
        cand_pts: List[Point] = []
        if isinstance(inter, Point):
            cand_pts.append(inter)
        elif hasattr(inter, "geoms"):
            for g in inter.geoms:
                if isinstance(g, Point):
                    cand_pts.append(g)
                elif isinstance(g, LineString):
                    cand_pts.append(Point(g.coords[-1]))
        if cand_pts:
            # Pick outermost shore exit point of the wetted channel hull along the outward ray
            best = max(cand_pts, key=lambda q: (q.x - x) * nx + (q.y - y) * ny)
            out_c.append((float(best.x), float(best.y)))
            n_pushed += 1
        else:
            out_c.append((x, y))

    if n_pushed == 0:
        return bankline, 0
    res = LineString(join_mod.dedup_coords(out_c))
    if not res.is_simple:
        res = rbe.untangle_bankline_self_intersections(res)
    return res, n_pushed


def _route_outside_neg_controls(
    line: LineString,
    neg_controls: Sequence[Dict[str, Any]],
) -> LineString:
    """Safely routes any edge-grazing segment outside negative-control exclusion rings."""
    for nc in neg_controls:
        g_core = nc.get("geom_metric") or nc["geom_3857"]
        g_pad = g_core.buffer(25.0)
        if not line.intersects(g_pad):
            continue
        ring = g_pad.exterior
        ring_len = ring.length
        coords = list(line.coords)
        out_pts: List[Tuple[float, float]] = []
        i = 0
        n = len(coords)
        while i < n:
            pt = Point(coords[i])
            seg_hits = i > 0 and LineString([coords[i - 1], coords[i]]).intersects(g_pad)
            if g_pad.contains(pt) or g_pad.intersects(pt) or seg_hits:
                p_entry = Point(out_pts[-1]) if out_pts else pt
                j = i
                while j < n and (g_pad.contains(Point(coords[j])) or g_pad.intersects(Point(coords[j]))):
                    j += 1
                p_exit = Point(coords[j]) if j < n else Point(coords[-1])
                s_a = ring.project(p_entry)
                s_b = ring.project(p_exit)
                d_fwd = (s_b - s_a) % ring_len
                d_bwd = (s_a - s_b) % ring_len
                step_m = 40.0
                if d_fwd <= d_bwd:
                    n_st = max(2, int(math.ceil(d_fwd / step_m)))
                    for k in range(n_st + 1):
                        q = ring.interpolate((s_a + d_fwd * k / n_st) % ring_len)
                        out_pts.append((float(q.x), float(q.y)))
                else:
                    n_st = max(2, int(math.ceil(d_bwd / step_m)))
                    for k in range(n_st + 1):
                        q = ring.interpolate((s_a - d_bwd * k / n_st) % ring_len)
                        out_pts.append((float(q.x), float(q.y)))
                if j == i:
                    out_pts.append((float(coords[i][0]), float(coords[i][1])))
                    i += 1
                else:
                    i = j
            else:
                out_pts.append((float(coords[i][0]), float(coords[i][1])))
                i += 1
        line = LineString(join_mod.dedup_coords(out_pts))
        if not line.is_simple:
            line = rbe.untangle_bankline_self_intersections(line)
            line = LineString(join_mod.dedup_coords(list(line.coords)))
    return line


def _load_polygons_from_gdb(gdb_path: str, fc_name: str) -> List[Polygon]:
    fc_path = os.path.join(gdb_path, fc_name)
    if not arcpy.Exists(fc_path):
        return []
    out: List[Polygon] = []
    with arcpy.da.SearchCursor(fc_path, ["SHAPE@WKB"]) as cur:
        for (raw_wkb,) in cur:
            if not raw_wkb:
                continue
            out.extend(_iter_polygons(shp_wkb.loads(bytes(raw_wkb))))
    return out


def run_full_9step_corridor(
    cfg: RiverConfig,
    year: int,
    source_tag: str,
    tiles_dir: str,
    out_gdb: str,
    out_tables_dir: str,
    min_area_m2: float = 15_000.0,
    kernel_radius: Optional[int] = None,
    resume_from_step6: bool = False,
    metric_crs_mode: str = "dynamic_utm",
    trim_km: float = 2.0,
    voronoi_step_m: Optional[float] = None,
    snap_search_dist_m: Optional[float] = None,
    relief_mode: str = "hand",
) -> Dict[str, Any]:
    """
    Executes the complete approved 9-step Polygon-First Whole-Corridor pipeline
    from a directory of 10-band mask GeoTIFF tiles into an auditable File GDB
    in true dynamic metric corridor coordinates (``metric_crs_mode="dynamic_utm"``).
    """
    t0 = time.perf_counter()
    rbe.set_active_river_config(cfg)
    out_gdb = join_mod.ensure_output_gdb(out_gdb)
    out_tables_dir = join_mod.assert_safe_tables_dir(out_tables_dir)
    os.makedirs(out_tables_dir, exist_ok=True)

    guide_wgs84, guide_3857 = load_centerline_3857(cfg)
    metric_spec = resolve_corridor_metric_crs(guide_wgs84, metric_crs_mode=metric_crs_mode)
    work_crs = metric_spec.crs_str
    sr_work = _arcpy_sr_from_crs(metric_spec.crs)
    tf_wgs_to_work = pyproj.Transformer.from_crs("EPSG:4326", metric_spec.crs, always_xy=True).transform
    active_guide = _ensure_single_linestring(shp_transform(tf_wgs_to_work, guide_wgs84))

    total_work_km = max(0.001, active_guide.length / 1000.0)
    total_ground_km = float(cfg.datum.reference_ground_length_km)
    scale_ground = total_ground_km / total_work_km

    neg_controls = load_negative_control_polygons(cfg)
    for nc in neg_controls:
        nc["geom_metric"] = shp_transform(tf_wgs_to_work, nc["geom_wgs84"])
    excl_union = unary_union([nc["geom_metric"] for nc in neg_controls]) if neg_controls else None
    dem_vrt_path = find_dem_vrt(cfg, year)

    # Discover mask GeoTIFFs
    tifs = sorted(
        p
        for p in glob.glob(os.path.join(tiles_dir, "*.tif"))
        if any(p.lower().endswith(sfx) for sfx in ("_s2_masks.tif", "_ls_masks.tif", "_nogee_masks.tif", "_masks.tif"))
    )
    if not tifs:
        raise FileNotFoundError(f"No mask GeoTIFF tiles found in {tiles_dir}")

    log_msg("=" * 84)
    log_msg(
        f"APPROVED FULL 9-STEP EXTRACTION: {cfg.river.name} ({cfg.river.id}) | "
        f"Year={year} | Track={source_tag} | Tiles={len(tifs)} | NegControls={len(neg_controls)}"
    )
    log_msg(f"  Tiles dir : {tiles_dir}")
    log_msg(f"  Output GDB: {out_gdb}")
    log_msg("=" * 84)

    # ------------------------------------------------------------------
    # STEPS 1..6 (or resume directly from already-written GDB layers!)
    # ------------------------------------------------------------------
    if resume_from_step6 and arcpy.Exists(os.path.join(out_gdb, "Step6_Raw_Left_Bank")):
        log_msg("Resuming from Step 6 using cached Step1..Step6 layers in GDB...")
        step1_polys = _load_polygons_from_gdb(out_gdb, "Step1_Raw_Water_Polygons")
        s2_polys = _load_polygons_from_gdb(out_gdb, "Step2_Reach_Span_Filtered")
        s4_polys = _load_polygons_from_gdb(out_gdb, "Step4_Unified_Corridor_Envelope")
        s5_polys = _load_polygons_from_gdb(out_gdb, "Step5_Pruned_Channel_Envelope")
        b_polys = _load_polygons_from_gdb(out_gdb, "Step4b_Topographic_Barrier")
        solid_main = _ensure_single_polygon(unary_union(s4_polys), guide=active_guide)
        clean_poly = _ensure_single_polygon(unary_union(s5_polys), guide=active_guide)
        mountain_barrier = unary_union(b_polys) if b_polys else None
        is_mountain_gorge = False
        regime_name = "Alluvial_Plain"
        cell_size_m = 10.0
        lb_raw = join_mod.load_single_line(os.path.join(out_gdb, "Step6_Raw_Left_Bank"))
        rb_raw = join_mod.load_single_line(os.path.join(out_gdb, "Step6_Raw_Right_Bank"))
        c_raw = join_mod.load_single_line(os.path.join(out_gdb, "Step6_Raw_Centerline"))
        log_msg(
            f"Loaded Step1={len(step1_polys)}, Step2={len(s2_polys)}, Step6 LB={lb_raw.length/1000:.1f}km, RB={rb_raw.length/1000:.1f}km"
        )
    else:
        # STEP 1: Vectorize all tiles, export Tile Footprints + Step 1 Raw Water
        tile_fp_rows: List[Tuple[Polygon, Dict[str, Any]]] = []
        all_raw_polys: List[Polygon] = []
        cell_size_m = 10.0

        _vectorize_tile_mask_to_3857._target_crs = metric_spec.crs
        global SR_WM
        SR_WM = sr_work
        for idx, tif in enumerate(tifs, start=1):
            bname = os.path.basename(tif)
            meta = _load_tile_config_meta(tif)
            t_polys, fp_3857, res_m = _vectorize_tile_mask_to_3857(
                tif_path=tif,
                neg_controls=neg_controls,
                kernel_radius=kernel_radius,
                min_area_m2=min_area_m2,
            )
            cell_size_m = res_m
            all_raw_polys.extend(t_polys)
            tile_fp_rows.append(
                (
                    fp_3857,
                    {
                        "Tile_Idx": idx,
                        "Tile_Name": bname,
                        "Source": source_tag,
                        "Year": int(year),
                        "N_Scenes": int(float(meta.get("n_scenes", 0) or 0)),
                        "MNDWI_Raw": float(meta.get("mndwi_threshold_raw", 0.0) or 0.0),
                        "MNDWI_Used": float(meta.get("mndwi_threshold_used", 0.0) or 0.0),
                        "NDVI_Used": float(meta.get("ndvi_threshold_used", 0.0) or 0.0),
                        "Missing_Pct": float(meta.get("missing_pct", 0.0) or 0.0),
                        "Raw_Water_Polys": len(t_polys),
                    },
                )
            )
            log_msg(
                f"  Tile {idx:02d}/{len(tifs):02d} ({bname}): {len(t_polys)} raw water polys | "
                f"MNDWI={tile_fp_rows[-1][1]['MNDWI_Used']:.4f} | scenes={tile_fp_rows[-1][1]['N_Scenes']}"
            )

        _write_polygons_fc(
            out_gdb,
            "Tile_Footprints_and_Otsu_Stats",
            tile_fp_rows,
            [
                ("Tile_Idx", "LONG"),
                ("Tile_Name", "TEXT"),
                ("Source", "TEXT"),
                ("Year", "LONG"),
                ("N_Scenes", "LONG"),
                ("MNDWI_Raw", "DOUBLE"),
                ("MNDWI_Used", "DOUBLE"),
                ("NDVI_Used", "DOUBLE"),
                ("Missing_Pct", "DOUBLE"),
                ("Raw_Water_Polys", "LONG"),
            ],
        )

        log_msg(f"Dissolving {len(all_raw_polys)} raw tile water polygons across tile overlaps...")
        step1_polys = _dissolve_overlapping_polygons(all_raw_polys)
        if excl_union is not None:
            cleaned_s1: List[Polygon] = []
            for p in step1_polys:
                if p.intersects(excl_union):
                    d = p.difference(excl_union)
                    cleaned_s1.extend([g for g in _iter_polygons(d) if g.area >= min_area_m2])
                else:
                    cleaned_s1.append(p)
            step1_polys = cleaned_s1

        log_msg(
            f"Step 1 Raw Water Polygons: {len(step1_polys)} seamless polygons, "
            f"Total Area = {sum(p.area for p in step1_polys) / 1e6:.2f} km^2"
        )
        _write_polygons_fc(
            out_gdb,
            "Step1_Raw_Water_Polygons",
            [
                (p, {"Source": source_tag, "Year": int(year), "Area_km2": round(p.area / 1e6, 4), "Description": "Seamless Tier-1 vectorized water pixels"})
                for p in step1_polys
            ],
            [("Source", "TEXT"), ("Year", "LONG"), ("Area_km2", "DOUBLE"), ("Description", "TEXT")],
        )

        # ------------------------------------------------------------------
        # STEP 2 & DIFF 1: Adaptive Corridor + Reach-Span Filter
        # ------------------------------------------------------------------
        adaptive_corridor_poly = rbe.build_adaptive_corridor_polygon(active_guide, config=cfg)
        if excl_union is not None:
            adaptive_corridor_poly = adaptive_corridor_poly.difference(excl_union)
        prep_corr = prep(adaptive_corridor_poly)

        s2_polys: List[Polygon] = []
        s2_rows: List[Tuple[Polygon, Dict[str, Any]]] = []
        d1_rows: List[Tuple[Polygon, Dict[str, Any]]] = []

        for p in step1_polys:
            if not prep_corr.intersects(p):
                d1_rows.append(
                    (p, {"Source": source_tag, "Area_km2": round(p.area / 1e6, 4), "Reason": "Outside adaptive geomorphic corridor"})
                )
                continue
            p_clip = p.intersection(adaptive_corridor_poly) if not prep_corr.contains(p) else p
            for part in _iter_polygons(p_clip):
                if part.area < min_area_m2:
                    continue
                coords = list(part.exterior.coords)
                step_c = max(1, len(coords) // 40)
                st_vals = [float(active_guide.project(Point(c))) for c in coords[::step_c]]
                span_m = (max(st_vals) - min(st_vals)) if st_vals else 0.0
                if span_m >= 300.0 or part.area >= 250_000.0:
                    s2_polys.append(part)
                    s2_rows.append(
                        (
                            part,
                            {
                                "Source": source_tag,
                                "Area_km2": round(part.area / 1e6, 4),
                                "Span_m": round(span_m, 1),
                                "Description": "Active river channel water polygon (holes preserved)",
                            },
                        )
                    )
                else:
                    d1_rows.append(
                        (part, {"Source": source_tag, "Area_km2": round(part.area / 1e6, 4), "Reason": f"Off-channel pond/oxbow (span={span_m:.0f}m < 300m)"})
                    )

        if not s2_polys:
            raise RuntimeError(f"Step 2 produced 0 wetted channel polygons for {cfg.river.id} {year} ({source_tag})")

        log_msg(
            f"Step 2 Active Water: {len(s2_polys)} polygons ({sum(p.area for p in s2_polys)/1e6:.2f} km^2) | "
            f"Diff 1 Discarded Ponds: {len(d1_rows)} polygons"
        )
        _write_polygons_fc(
            out_gdb,
            "Step2_Reach_Span_Filtered",
            s2_rows,
            [("Source", "TEXT"), ("Area_km2", "DOUBLE"), ("Span_m", "DOUBLE"), ("Description", "TEXT")],
        )
        _write_polygons_fc(
            out_gdb,
            "Diff1_Discarded_OffChannel_Ponds",
            d1_rows,
            [("Source", "TEXT"), ("Area_km2", "DOUBLE"), ("Reason", "TEXT")],
        )

        # ------------------------------------------------------------------
        # STEP 3 & DIFF 2: Interior Island & Sandbar Hole Eradication
        # ------------------------------------------------------------------
        s3_polys: List[Polygon] = []
        s3_rows: List[Tuple[Polygon, Dict[str, Any]]] = []
        d2_rows: List[Tuple[Polygon, Dict[str, Any]]] = []

        for p in s2_polys:
            stn_wm = float(active_guide.project(p.centroid))
            reg = cfg.get_regime_at_station(stn_wm * scale_ground)
            p_solid = rbe.tier3_eradicate_holes(p, guide_line=active_guide, config=cfg, scale_ground=scale_ground)
            s3_polys.append(p_solid)
            s3_rows.append(
                (p_solid, {"Source": source_tag, "Area_km2": round(compute_polygon_utm_area_m2(p_solid, from_crs=work_crs) / 1e6, 4), "Description": "Hole-filled wetted channel polygon"})
            )
            for ring in p.interiors:
                h_poly = Polygon(ring)
                s_h = float(active_guide.project(h_poly.centroid)) * scale_ground
                reg_h = cfg.get_regime_at_station(s_h)
                if h_poly.is_valid and 5_000.0 <= h_poly.area <= float(reg_h.max_island_area_m2):
                    d2_rows.append(
                        (h_poly, {"Source": source_tag, "Area_km2": round(compute_polygon_utm_area_m2(h_poly, from_crs=work_crs) / 1e6, 4), "Description": "Filled mid-channel island/sandbar"})
                    )

        log_msg(
            f"Step 3 Hole-Filled Channel: {len(s3_polys)} polygons ({sum(p.area for p in s3_polys)/1e6:.2f} km^2) | "
            f"Diff 2 Filled Sandbars: {len(d2_rows)}"
        )
        _write_polygons_fc(
            out_gdb,
            "Step3_HoleFilled_Channel_Polygons",
            s3_rows,
            [("Source", "TEXT"), ("Area_km2", "DOUBLE"), ("Description", "TEXT")],
        )
        _write_polygons_fc(
            out_gdb,
            "Diff2_Filled_Islands_and_Sandbars",
            d2_rows,
            [("Source", "TEXT"), ("Area_km2", "DOUBLE"), ("Description", "TEXT")],
        )

        # ------------------------------------------------------------------
        # STEP 4b: Topographic Barrier (Copernicus GLO-30 DEM 30 m)
        # ------------------------------------------------------------------
        mountain_barrier = None
        is_mountain_gorge = False
        regime_name = "Alluvial_Plain"
        if dem_vrt_path and os.path.exists(dem_vrt_path):
            try:
                est_w_dem = max(50.0, sum(g.area for g in s2_polys) / max(1.0, active_guide.length))
                regime_info = detect_valley_confinement(
                    active_guide, dem_vrt_path, proj_crs=metric_spec.crs, channel_width_m=est_w_dem, config=cfg
                )
                regime_name = str(regime_info.get("regime", "Alluvial_Plain"))
                is_mountain_gorge = bool(regime_info.get("is_mountain_gorge", False))
                max_hw_dem = max(float(r.corridor_half_width_m) for r in cfg.geomorphic_regimes)
                raw_barrier = build_topographic_barrier_polygon(
                    guide_line=active_guide,
                    dem_path=dem_vrt_path,
                    proj_crs=metric_spec.crs,
                    barrier_relief_m=30.0,
                    relief_mode=relief_mode,
                    corridor_half_width_m=max_hw_dem,
                    water_polys=s2_polys,
                )
                if raw_barrier is not None and not raw_barrier.is_empty:
                    # Carve out satellite-observed active water (+30 m buffer) so bedrock gorges
                    # like Guwahati Narrows are NEVER pinched in half by 30 m DEM discretization!
                    s2_water_mask = unary_union(s2_polys).buffer(30.0)
                    mountain_barrier = raw_barrier.difference(s2_water_mask)
                    if not mountain_barrier.is_valid:
                        mountain_barrier = mountain_barrier.buffer(0)
                    b_parts = _iter_polygons(mountain_barrier)
                    log_msg(
                        f"Step 4b Topographic Barrier: {len(b_parts)} parts, "
                        f"Area = {sum(bp.area for bp in b_parts)/1e6:.2f} km^2 (carved around active water)"
                    )
                    _write_polygons_fc(
                        out_gdb,
                        "Step4b_Topographic_Barrier",
                        [
                            (bp, {"Name": f"Topographic_Barrier_{i}", "Area_km2": round(bp.area / 1e6, 4), "Description": "DEM hard valley barrier (Delta Z >= 30m, water-carved)"})
                            for i, bp in enumerate(b_parts, start=1)
                        ],
                        [("Name", "TEXT"), ("Area_km2", "DOUBLE"), ("Description", "TEXT")],
                    )
            except Exception as exc:
                log_msg(f"DEM barrier warning: {exc}", "WARNING")

        # ------------------------------------------------------------------
        # STEP 4 & DIFF 3: Whole-Corridor Fusion & Localized Gap Bridging
        # ------------------------------------------------------------------
        s2_water_tree = STRtree(s2_polys)

        # Braid-aware distributary mouth slicing ONLY on non-braided reaches
        clean_s3_polys: List[Polygon] = []
        for g in s3_polys:
            stn_g_m = float(active_guide.project(g.centroid)) * scale_ground
            reg = cfg.get_regime_at_station(stn_g_m)
            is_braid = (reg.confinement_type == "braided") or (reg.corridor_half_width_m >= 8000.0)
            if g.area >= 500_000.0 and not is_braid:
                g_sl = rbe.slice_distributary_mouths(
                    g,
                    active_guide,
                    primary_water=s2_water_tree,
                    max_mouth_width_m=280.0,
                    min_divergence_angle_deg=30.0,
                    reconvergence_lookahead_km=15.0,
                    min_branch_water_area_sqkm=1.0,
                    preserve_holes=True,
                )
                clean_s3_polys.extend(_iter_polygons(g_sl))
            else:
                clean_s3_polys.append(g)

        def _bridge_w_fn(stn_wm: float) -> float:
            return float(cfg.get_regime_at_station(stn_wm * scale_ground).bridge_width_m) * 0.25

        def _braid_gap_fn(stn_wm: float) -> float:
            return float(cfg.get_regime_at_station(stn_wm * scale_ground).max_braid_gap_m)

        def _braid_dist_fn(stn_wm: float) -> float:
            return float(cfg.get_regime_at_station(stn_wm * scale_ground).max_braid_dist_from_guide_m)

        max_island_global = max(float(r.max_island_area_m2) for r in cfg.geomorphic_regimes)
        log_msg(f"Step 4: Fusing {len(clean_s3_polys)} polygons across ENTIRE corridor (Polygon-First Whole-Corridor Fusion)...")
        solid_channel, gap_connectors, connector_records = rbe.bridge_channel_gaps(
            channel_polygons=clean_s3_polys,
            guide_line=active_guide,
            bridge_width_m=_bridge_w_fn,
            welding_buffer_m=max(15.0, 1.5 * cell_size_m),
            max_bridge_gap_m=35_000.0,
            max_island_area_m2=max_island_global,
            max_braid_gap_m=_braid_gap_fn,
            min_braid_area_m2=30_000.0,
            min_braid_char_width_m=25.0,
            max_braid_dist_from_guide_m=_braid_dist_fn,
            return_records=True,
            mountain_barrier=mountain_barrier,
            is_mountain_gorge=is_mountain_gorge,
        )
        if excl_union is not None:
            solid_channel = solid_channel.difference(excl_union)
        if not solid_channel.is_valid:
            solid_channel = solid_channel.buffer(0)
        solid_main = _ensure_single_polygon(solid_channel, guide=active_guide)

        log_msg(
            f"Step 4 Unified Corridor Envelope: Area = {solid_main.area/1e6:.2f} km^2 "
            f"({len(connector_records)} bridge connectors)"
        )
        _write_polygons_fc(
            out_gdb,
            "Step4_Unified_Corridor_Envelope",
            [(solid_main, {"Name": f"{cfg.river.id}_{year}_{source_tag}_Unified_Envelope", "Area_km2": round(solid_main.area / 1e6, 3), "Description": "Whole-corridor polygon-first unified envelope"})],
            [("Name", "TEXT"), ("Area_km2", "DOUBLE"), ("Description", "TEXT")],
        )
        _write_polygons_fc(
            out_gdb,
            "Diff3_Corridor_Bridge_Connectors",
            [
                (
                    cr["geom"],
                    {
                        "Name": f"Bridge_Connector_{i}",
                        "Area_km2": round(float(cr.get("area_m2", cr["geom"].area)) / 1e6, 4),
                        "Is_Synthetic": int(cr.get("is_synthetic", 1)),
                        "Connector_Type": str(cr.get("connector_type", "bridge")),
                        "Gap_Length_m": round(float(cr.get("gap_length_m", 0.0)), 1),
                    },
                )
                for i, cr in enumerate(connector_records, start=1)
            ],
            [("Name", "TEXT"), ("Area_km2", "DOUBLE"), ("Is_Synthetic", "LONG"), ("Connector_Type", "TEXT"), ("Gap_Length_m", "DOUBLE")],
        )

        # ------------------------------------------------------------------
        # STEP 5 & DIFF 4: Adaptive Channel Belt Closing & Lateral Pruning
        # ------------------------------------------------------------------
        log_msg("Step 5: Adaptive Channel Belt Closing & Lateral Stub Pruning...")
        all_braided = all((r.confinement_type == "braided" or r.corridor_half_width_m >= 8000.0) for r in cfg.geomorphic_regimes)
        clean_poly = rbe.close_channel_belt_envelope(
            poly=solid_main,
            guide_line=active_guide,
            closing_radius_m="adaptive",
            max_corridor_width_m=adaptive_corridor_poly,
            simplify_tol=15.0,
            mountain_barrier=mountain_barrier,
            primary_water=s2_water_tree,
            config=cfg,
            scale_ground=scale_ground,
            slice_mouths=(not all_braided),
            preserve_large_islands=True,
        )
        if excl_union is not None:
            clean_poly = clean_poly.difference(excl_union)
        if not clean_poly.is_valid:
            clean_poly = clean_poly.buffer(0)
        clean_poly = _ensure_single_polygon(clean_poly, guide=active_guide)
        split_poly = Polygon(clean_poly.exterior) if clean_poly.exterior is not None else clean_poly
        if excl_union is not None and split_poly.intersects(excl_union):
            split_poly = _ensure_single_polygon(split_poly.difference(excl_union), guide=active_guide)
        if not clean_poly.is_valid:
            clean_poly = clean_poly.buffer(0)
            clean_poly = _ensure_single_polygon(clean_poly, guide=active_guide)

        log_msg(f"Step 5 Pruned Channel Envelope: Area = {compute_polygon_utm_area_m2(clean_poly, from_crs=work_crs)/1e6:.2f} km^2")
        _write_polygons_fc(
            out_gdb,
            "Step5_Pruned_Channel_Envelope",
            [(clean_poly, {"Name": f"{cfg.river.id}_{year}_{source_tag}_Pruned_Envelope", "Area_km2": round(compute_polygon_utm_area_m2(clean_poly, from_crs=work_crs) / 1e6, 3), "Description": "Adaptive-closed outer channel belt polygon"})],
            [("Name", "TEXT"), ("Area_km2", "DOUBLE"), ("Description", "TEXT")],
        )

        # Diff 4: Pruned lateral stubs (Step 4 - Step 5)
        diff4_raw = shapely.make_valid(solid_main).difference(shapely.make_valid(clean_poly))
        diff4_polys = [g for g in _iter_polygons(diff4_raw) if g.area >= 500.0]
        _write_polygons_fc(
            out_gdb,
            "Diff4_Pruned_Lateral_Stubs",
            [(p, {"Name": f"Pruned_Stub_{i}", "Area_km2": round(p.area / 1e6, 4), "Description": "Pruned lateral ditch / spur"}) for i, p in enumerate(diff4_polys, start=1)],
            [("Name", "TEXT"), ("Area_km2", "DOUBLE"), ("Description", "TEXT")],
        )

        # ------------------------------------------------------------------
        # STEP 6: Whole-Corridor Medial Axis & Transverse Bankline Splitting
        # ------------------------------------------------------------------
        max_hw_global = max(float(r.corridor_half_width_m) for r in cfg.geomorphic_regimes)
        log_msg(f"Step 6: Deriving continuous whole-corridor Left/Right banklines (corridor_width={2*max_hw_global+4000:.0f}m)...")
        lb_raw, rb_raw, c_raw = rbe.derive_banklines_transverse_cross_sections(
            river_poly=split_poly,
            guide_line=active_guide,
            step_m=voronoi_step_m,
            corridor_width_m=max_hw_global * 2.0 + 4000.0,
            solidify_envelope=False,
            mountain_barrier=mountain_barrier,
            cell_size_m=cell_size_m,
            config=cfg,
        )
        lb_raw = _ensure_single_linestring(lb_raw)
        rb_raw = _ensure_single_linestring(rb_raw)
        c_raw = _ensure_single_linestring(c_raw)

        for fc_n, geom, lbl in [
            ("Step6_Raw_Left_Bank", lb_raw, "Raw_Left_Bank"),
            ("Step6_Raw_Right_Bank", rb_raw, "Raw_Right_Bank"),
            ("Step6_Raw_Centerline", c_raw, "Raw_Centerline"),
        ]:
            _write_polylines_fc(
                out_gdb,
                fc_n,
                [(geom, {"Name": lbl, "Length_km": round(geom.length / 1000.0, 3)})],
                [("Name", "TEXT"), ("Length_km", "DOUBLE")],
            )

        # ------------------------------------------------------------------
    # STEP 7 & 8: Confluence, Macro-Paleochannel, Hairpin, Streamline & Spike Pruning
    # ------------------------------------------------------------------
    # Trim terminal wrap-around past upstream/downstream guide endpoints (prevents LB & RB
    # from sharing the downstream Padma/confluence boundary edge at Goalondo Ghat).
    eff_end_margin = min(max(100.0, float(trim_km) * 1000.0), max(100.0, 0.25 * active_guide.length))
    eff_start_margin = min(500.0, 0.5 * eff_end_margin, max(50.0, 0.1 * active_guide.length))
    lb_trim = _clip_bankline_to_guide_span(lb_raw, active_guide, start_margin_m=eff_start_margin, end_margin_m=eff_end_margin)
    rb_trim = _clip_bankline_to_guide_span(rb_raw, active_guide, start_margin_m=eff_start_margin, end_margin_m=eff_end_margin)
    c_trim = _clip_bankline_to_guide_span(c_raw, active_guide, start_margin_m=eff_start_margin, end_margin_m=eff_end_margin)
    lb_trim, _ = join_mod.trim_terminal_cross_channel_cap(lb_trim, active_guide)
    rb_trim, _ = join_mod.trim_terminal_cross_channel_cap(rb_trim, active_guide)

    log_msg("Step 8a: Scale-Invariant Dimensionless Confluence Loop Pruning...")
    lb_stem, lb_conf_loops = rbe.prune_dimensionless_confluence_loops(
        bankline=lb_trim,
        guide_line=active_guide,
        opposite_bank=rb_trim,
        mountain_barrier=mountain_barrier,
        is_mountain_gorge=is_mountain_gorge,
        regime=regime_name,
        max_mouth_width_m=1500.0,
        step1_water=s2_polys,
    )
    rb_stem, rb_conf_loops = rbe.prune_dimensionless_confluence_loops(
        bankline=rb_trim,
        guide_line=active_guide,
        opposite_bank=lb_stem,
        mountain_barrier=mountain_barrier,
        is_mountain_gorge=is_mountain_gorge,
        regime=regime_name,
        max_mouth_width_m=1500.0,
        step1_water=s2_polys,
    )

    for fc_d8, loops, bank_lbl in [
        ("Diff8_Severed_Confluence_Loops_LB", lb_conf_loops, "Left"),
        ("Diff8_Severed_Confluence_Loops_RB", rb_conf_loops, "Right"),
    ]:
        _write_polylines_fc(
            out_gdb,
            fc_d8,
            [
                (item["geom"], {"Bank": bank_lbl, "Length_km": round(item["length_m"] / 1000.0, 3), "Mouth_m": round(item["mouth_m"], 1), "Xi": round(item["xi"], 3), "Eta": round(item["eta"], 3)})
                for item in loops
                if item.get("geom") is not None
            ],
            [("Bank", "TEXT"), ("Length_km", "DOUBLE"), ("Mouth_m", "DOUBLE"), ("Xi", "DOUBLE"), ("Eta", "DOUBLE")],
        )

    s4c_rows = []
    for bank_lbl, loops in [("Left", lb_conf_loops), ("Right", rb_conf_loops)]:
        for item in loops:
            pg = item.get("poly")
            if pg is not None and not pg.is_empty and pg.is_valid:
                for part in _iter_polygons(pg):
                    s4c_rows.append((part, {"Bank": bank_lbl, "Area_km2": round(part.area / 1e6, 4), "Xi": round(item["xi"], 3)}))
    _write_polygons_fc(
        out_gdb,
        "Step4c_Identified_Canals_Tributaries",
        s4c_rows,
        [("Bank", "TEXT"), ("Area_km2", "DOUBLE"), ("Xi", "DOUBLE")],
    )

    log_msg("Step 8b: Macro-Paleochannel Resection (Adaptive Regime Ceiling + Water Density Invariant)...")
    water_rho = float(cfg.spatial_filters.water_density_threshold)
    lb_macro, lb_macro_loops = rbe.prune_macro_paleochannel_loops(
        bankline=lb_stem,
        guide_line=active_guide,
        opposite_bank=rb_stem,
        step1_water=s2_polys,
        max_departure_m="adaptive",
        min_water_density=water_rho,
        clearance_m=150.0,
        bank_side="left",
        config=cfg,
    )
    rb_macro, rb_macro_loops = rbe.prune_macro_paleochannel_loops(
        bankline=rb_stem,
        guide_line=active_guide,
        opposite_bank=lb_macro,
        step1_water=s2_polys,
        max_departure_m="adaptive",
        min_water_density=water_rho,
        clearance_m=150.0,
        bank_side="right",
        config=cfg,
    )

    log_msg("Step 8c: Hairpin Pruning, Streamline Momentum & Dry Tentacle Spike Pruning...")
    lb_pruned = rbe.prune_hairpin_loops(
        lb_macro, max_neck_width=250.0, min_loop_length=400.0, max_loop_length=5000.0,
        opposite_bank=rb_macro, guide_line=active_guide,
    )
    rb_pruned = rbe.prune_hairpin_loops(
        rb_macro, max_neck_width=250.0, min_loop_length=400.0, max_loop_length=5000.0,
        opposite_bank=lb_pruned, guide_line=active_guide,
    )
    lb_pruned, lb_mom_cuts = rbe.enforce_streamline_momentum_bankline(
        lb_pruned, active_guide, opposite_bank=rb_pruned, max_throat_width_m=800.0, step1_water=s2_polys
    )
    rb_pruned, rb_mom_cuts = rbe.enforce_streamline_momentum_bankline(
        rb_pruned, active_guide, opposite_bank=lb_pruned, max_throat_width_m=800.0, step1_water=s2_polys
    )
    lb_pruned = rbe.untangle_bankline_self_intersections(lb_pruned)
    rb_pruned = rbe.untangle_bankline_self_intersections(rb_pruned)

    lb_pruned, lb_spikes = rbe.prune_dry_tentacle_spikes(lb_pruned, s2_polys, opposite_bank=rb_pruned)
    rb_pruned, rb_spikes = rbe.prune_dry_tentacle_spikes(rb_pruned, s2_polys, opposite_bank=lb_pruned)

    # Tighten mid-corridor dry-terrace off-shoots (< 8% enclosed water density) back to active water edge
    lb_pruned, n_bulge_l = _tighten_mid_corridor_dry_bulges(
        lb_pruned, active_guide, s2_polys, opposite_bank=rb_pruned, excl_union=excl_union
    )
    rb_pruned, n_bulge_r = _tighten_mid_corridor_dry_bulges(
        rb_pruned, active_guide, s2_polys, opposite_bank=lb_pruned, excl_union=excl_union
    )
    if n_bulge_l or n_bulge_r:
        log_msg(f"  Tightened mid-corridor dry-terrace bulges: LB={n_bulge_l}, RB={n_bulge_r}")

    for fc_d6, m_loops, mom_cuts, bank_lbl in [
        ("Diff6_Snipped_Hairpin_Macro_Loops_LB", lb_macro_loops, lb_mom_cuts, "Left"),
        ("Diff6_Snipped_Hairpin_Macro_Loops_RB", rb_macro_loops, rb_mom_cuts, "Right"),
    ]:
        rows_d6 = [
            (m["geom"], {"Bank": bank_lbl, "Length_m": round(m["length_m"], 1), "Type": "Macro_Paleochannel"})
            for m in m_loops
            if m.get("geom") is not None
        ] + [
            (s["geom"], {"Bank": bank_lbl, "Length_m": round(s["length_m"], 1), "Type": "Streamline_Hook"})
            for s in mom_cuts
            if s.get("geom") is not None
        ]
        _write_polylines_fc(out_gdb, fc_d6, rows_d6, [("Bank", "TEXT"), ("Length_m", "DOUBLE"), ("Type", "TEXT")])

    for fc_s8, geom, lbl in [
        ("Step8_Pruned_Left_Bank", lb_pruned, "Pruned_Left_Bank"),
        ("Step8_Pruned_Right_Bank", rb_pruned, "Pruned_Right_Bank"),
    ]:
        _write_polylines_fc(
            out_gdb, fc_s8, [(geom, {"Name": lbl, "Length_km": round(geom.length / 1000.0, 3)})], [("Name", "TEXT"), ("Length_km", "DOUBLE")]
        )

    # ------------------------------------------------------------------
    # STEP 9: Two-Step Smoothing + Outer Wet Boundary Water-Pixel Snapping + QA Gate
    # ------------------------------------------------------------------
    log_msg("Step 9: Two-Step Smoothing + Outer Wet Boundary Water-Pixel Snapping...")
    lb_final = rbe.smooth_bankline_two_step(
        lb_pruned,
        cell_size=cell_size_m,
        prune_hairpins=False,
        prune_confluence_loops=False,
        is_mountain_gorge=is_mountain_gorge,
        regime=regime_name,
        opposite_bank=rb_pruned,
        mountain_barrier=mountain_barrier,
    )
    rb_final = rbe.smooth_bankline_two_step(
        rb_pruned,
        cell_size=cell_size_m,
        prune_hairpins=False,
        prune_confluence_loops=False,
        is_mountain_gorge=is_mountain_gorge,
        regime=regime_name,
        opposite_bank=lb_pruned,
        mountain_barrier=mountain_barrier,
    )
    c_final = rbe.smooth_bankline_two_step(
        c_trim,
        cell_size=cell_size_m,
        prune_hairpins=False,
        prune_confluence_loops=False,
        is_mountain_gorge=is_mountain_gorge,
        regime=regime_name,
    )

    min_req_clear = float(cfg.spatial_filters.min_channel_clearance_m)
    lb_final = rbe.untangle_bankline_self_intersections(lb_final)
    rb_final = rbe.untangle_bankline_self_intersections(rb_final)
    lb_final, rb_final = rbe.enforce_non_crossing_banks(
        lb_final, rb_final, lb_pruned, rb_pruned, guide_line=active_guide, min_clearance_m=min_req_clear
    )

    # Local wet-boundary snapping onto outer boundary of Step 2 active water pixels.
    # (Macro-paleochannel resection now respects regime corridor half-widths & active-water
    # non-cutting invariant directly in RiverBodyExtractor.prune_macro_paleochannel_loops.)
    lb_final, _ = rbe.prune_dry_tentacle_spikes(lb_final, s2_polys, opposite_bank=rb_final)
    rb_final, _ = rbe.prune_dry_tentacle_spikes(rb_final, s2_polys, opposite_bank=lb_final)
    pre_snap_lb = lb_final
    pre_snap_rb = rb_final
    max_hw_snap = max(float(r.corridor_half_width_m) for r in cfg.geomorphic_regimes)
    snap_search_m = (
        float(snap_search_dist_m)
        if snap_search_dist_m is not None
        else min(2500.0, max(120.0, 0.15 * max_hw_snap))
    )
    lb_final, lb_snap_stats = rbe.snap_bankline_to_outer_wet_boundary(
        lb_final, s2_polys, active_guide, opposite_bank=pre_snap_rb,
        bank_side="left", tolerance_m=max(20.0, 2.0 * cell_size_m), max_search_dist_m=snap_search_m, densify_step_m=max(25.0, 2.5 * cell_size_m),
        min_opposite_clearance_m=min_req_clear,
    )
    rb_final, rb_snap_stats = rbe.snap_bankline_to_outer_wet_boundary(
        rb_final, s2_polys, active_guide, opposite_bank=pre_snap_lb,
        bank_side="right", tolerance_m=max(20.0, 2.0 * cell_size_m), max_search_dist_m=snap_search_m, densify_step_m=max(25.0, 2.5 * cell_size_m),
        min_opposite_clearance_m=min_req_clear,
    )
    log_msg(f"  Water-pixel snapping stats: LB={lb_snap_stats} | RB={rb_snap_stats}")

    # Clean up any micro-foldbacks introduced by wet-boundary snapping without losing snapped vertices
    lb_final = rbe.prune_hairpin_loops(lb_final, max_neck_width=250.0, min_loop_length=350.0, max_loop_length=4000.0, opposite_bank=rb_final, guide_line=active_guide)
    rb_final = rbe.prune_hairpin_loops(rb_final, max_neck_width=250.0, min_loop_length=350.0, max_loop_length=4000.0, opposite_bank=lb_final, guide_line=active_guide)
    lb_final, _ = join_mod.trim_terminal_cross_channel_cap(lb_final, active_guide)
    rb_final, _ = join_mod.trim_terminal_cross_channel_cap(rb_final, active_guide)
    lb_final = _clip_bankline_to_guide_span(lb_final, active_guide, start_margin_m=eff_start_margin, end_margin_m=eff_end_margin)
    rb_final = _clip_bankline_to_guide_span(rb_final, active_guide, start_margin_m=eff_start_margin, end_margin_m=eff_end_margin)

    # Enforce negative-control exclusion (e.g., Majuli Island core)
    if neg_controls:
        lb_final = _route_outside_neg_controls(lb_final, neg_controls)
        rb_final = _route_outside_neg_controls(rb_final, neg_controls)

    # Final non-crossing, simplicity, orientation, and UTM tentacle check
    lb_final = rbe.untangle_bankline_self_intersections(lb_final)
    rb_final = rbe.untangle_bankline_self_intersections(rb_final)
    lb_final, rb_final = rbe.enforce_non_crossing_banks(
        lb_final, rb_final, lb_pruned, rb_pruned, guide_line=active_guide, min_clearance_m=min_req_clear
    )
    if active_guide.project(Point(lb_final.coords[0])) > active_guide.project(Point(lb_final.coords[-1])):
        lb_final = LineString(list(lb_final.coords)[::-1])
    if active_guide.project(Point(rb_final.coords[0])) > active_guide.project(Point(rb_final.coords[-1])):
        rb_final = LineString(list(rb_final.coords)[::-1])

    utm_3857 = DynamicUTMTransformer(work_crs)
    _, qa_l = join_mod.count_utm_tentacles(lb_final, active_guide, utm_transformer=utm_3857)
    _, qa_r = join_mod.count_utm_tentacles(rb_final, active_guide, utm_transformer=utm_3857)

    # Excise any tiny residual UTM tentacles ONLY if chord mouth < 3500 m (never create long chords!)
    for side in ("L", "R"):
        cur_line = lb_final if side == "L" else rb_final
        for _tp in range(3):
            _, qa_cur = join_mod.count_utm_tentacles(cur_line, active_guide, utm_transformer=utm_3857)
            if qa_cur["n_tentacles"] == 0:
                break
            coords = list(cur_line.coords)
            spans = sorted([(int(t[2]), int(t[3])) for t in qa_cur["tentacles_detail"]], reverse=True)
            changed_t = False
            for i0, i1 in spans:
                if 0 <= i0 < i1 < len(coords) - 1:
                    if Point(coords[i0]).distance(Point(coords[i1])) < 3500.0:
                        coords = coords[: i0 + 1] + coords[i1:]
                        changed_t = True
            if not changed_t:
                break
            cur_line = rbe.untangle_bankline_self_intersections(LineString(join_mod.dedup_coords(coords)))
            if neg_controls:
                cur_line = _route_outside_neg_controls(cur_line, neg_controls)
        if side == "L":
            lb_final = cur_line
        else:
            rb_final = cur_line

    lb_final, rb_final = rbe.enforce_non_crossing_banks(
        lb_final, rb_final, lb_pruned, rb_pruned, guide_line=active_guide, min_clearance_m=min_req_clear
    )
    _, qa_l = join_mod.count_utm_tentacles(lb_final, active_guide, utm_transformer=utm_3857)
    _, qa_r = join_mod.count_utm_tentacles(rb_final, active_guide, utm_transformer=utm_3857)
    align_l = _compute_water_edge_alignment(lb_final, s2_polys)
    align_r = _compute_water_edge_alignment(rb_final, s2_polys)
    actual_clear = float(lb_final.distance(rb_final))
    n_cross = 1 if lb_final.intersects(rb_final) else 0
    neg_ctrl_violations = sum(
        1 for nc in neg_controls
        if lb_final.intersects(nc.get("geom_metric") or nc["geom_3857"])
        or rb_final.intersects(nc.get("geom_metric") or nc["geom_3857"])
    )

    for fc_s9, geom, lbl, qa_m, al_m in [
        ("Step9_Final_Smoothed_LB", lb_final, f"{cfg.river.id}_{year}_{source_tag}_Left_Bank", qa_l, align_l),
        ("Step9_Final_Smoothed_RB", rb_final, f"{cfg.river.id}_{year}_{source_tag}_Right_Bank", qa_r, align_r),
    ]:
        _write_polylines_fc(
            out_gdb,
            fc_s9,
            [
                (
                    geom,
                    {
                        "Name": lbl,
                        "Source": source_tag,
                        "Year": int(year),
                        "Length_UTM_km": qa_m["utm_len_km"],
                        "Is_Simple": 1 if qa_m["is_simple"] else 0,
                        "N_Tentacles": int(qa_m["n_tentacles"]),
                        "Max_Seg_m": round(float(qa_m["max_seg_len_m"]), 1),
                        "WaterEdge_P50_m": al_m["p50_m"],
                        "WaterEdge_P90_m": al_m["p90_m"],
                    },
                )
            ],
            [
                ("Name", "TEXT"),
                ("Source", "TEXT"),
                ("Year", "LONG"),
                ("Length_UTM_km", "DOUBLE"),
                ("Is_Simple", "LONG"),
                ("N_Tentacles", "LONG"),
                ("Max_Seg_m", "DOUBLE"),
                ("WaterEdge_P50_m", "DOUBLE"),
                ("WaterEdge_P90_m", "DOUBLE"),
            ],
        )

    _write_polylines_fc(
        out_gdb,
        "Step9_Final_Smoothed_Centerline",
        [(c_final, {"Name": f"{cfg.river.id}_{year}_{source_tag}_Centerline", "Length_km": round(c_final.length / 1000.0, 3)})],
        [("Name", "TEXT"), ("Length_km", "DOUBLE")],
    )

    elapsed_s = round(time.perf_counter() - t0, 2)
    report = {
        "river_id": cfg.river.id,
        "year": int(year),
        "source_tag": source_tag,
        "tiles_dir": tiles_dir,
        "n_tiles": len(tifs),
        "out_gdb": out_gdb,
        "elapsed_seconds": elapsed_s,
        "step1_water_polys": len(step1_polys),
        "step1_water_area_km2": round(sum(p.area for p in step1_polys) / 1e6, 2),
        "step2_active_polys": len(s2_polys),
        "step2_active_area_km2": round(sum(p.area for p in s2_polys) / 1e6, 2),
        "step4_envelope_area_km2": round(solid_main.area / 1e6, 2),
        "step5_envelope_area_km2": round(clean_poly.area / 1e6, 2),
        "qa_left": qa_l,
        "qa_right": qa_r,
        "water_alignment_left": align_l,
        "water_alignment_right": align_r,
        "min_clearance_m": round(actual_clear, 2),
        "cross_bank_intersections": n_cross,
        "neg_control_violations": neg_ctrl_violations,
    }
    report_path = os.path.join(out_tables_dir, f"{source_tag.lower()}_9step_qa_report.json")
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, default=str)

    log_msg("=" * 84)
    log_msg(
        f"DONE {cfg.river.id} {year} [{source_tag}] in {elapsed_s:.1f}s:\n"
        f"  LB: {qa_l['utm_len_km']:.2f} km | simple={qa_l['is_simple']} | tentacles={qa_l['n_tentacles']} | "
        f"max_seg={qa_l['max_seg_len_m']:.1f} m | water_edge P50={align_l['p50_m']:.1f} m, P90={align_l['p90_m']:.1f} m ({align_l['pct_within_50m']:.1f}% <=50m)\n"
        f"  RB: {qa_r['utm_len_km']:.2f} km | simple={qa_r['is_simple']} | tentacles={qa_r['n_tentacles']} | "
        f"max_seg={qa_r['max_seg_len_m']:.1f} m | water_edge P50={align_r['p50_m']:.1f} m, P90={align_r['p90_m']:.1f} m ({align_r['pct_within_50m']:.1f}% <=50m)\n"
        f"  Clearance={actual_clear:.1f} m | Crossings={n_cross} | MajuliViolations={neg_ctrl_violations}"
    )
    log_msg("=" * 84)
    return report


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Approved Full 9-Step Polygon-First Whole-Corridor Extractor")
    p.add_argument("--river", type=str, required=True)
    p.add_argument("--year", type=int, required=True)
    p.add_argument("--source-tag", type=str, required=True, choices=["GEE", "NoGEE"])
    p.add_argument("--tiles-dir", type=str, required=True)
    p.add_argument("--out-gdb", type=str, required=True)
    p.add_argument("--out-tables-dir", type=str, required=True)
    p.add_argument("--min-area-m2", type=float, default=15_000.0)
    p.add_argument("--kernel-radius", type=int, default=None)
    p.add_argument("--metric-crs-mode", type=str, default="dynamic_utm")
    p.add_argument("--trim-km", type=float, default=2.0)
    p.add_argument("--voronoi-step-m", type=float, default=None)
    p.add_argument("--snap-search-dist-m", type=float, default=None)
    p.add_argument("--relief-mode", type=str, default="hand")
    p.add_argument("--resume-from-step6", action="store_true")
    return p.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    cfg = load_river_config(os.path.join(REPO_ROOT, "rivers", args.river, "config.yaml"))
    run_full_9step_corridor(
        cfg=cfg,
        year=args.year,
        source_tag=args.source_tag,
        tiles_dir=args.tiles_dir,
        out_gdb=args.out_gdb,
        out_tables_dir=args.out_tables_dir,
        min_area_m2=args.min_area_m2,
        kernel_radius=args.kernel_radius,
        resume_from_step6=args.resume_from_step6,
        metric_crs_mode=args.metric_crs_mode,
        trim_km=args.trim_km,
        voronoi_step_m=args.voronoi_step_m,
        snap_search_dist_m=args.snap_search_dist_m,
        relief_mode=args.relief_mode,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
