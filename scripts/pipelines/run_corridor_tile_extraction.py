# -*- coding: utf-8 -*-
"""
scripts/run_corridor_tile_extraction.py

Generalized Multi-Year, Multi-River Corridor Tile Extraction, N-Tile Splicing,
Migration Kinematics, and Verification Plotting Engine (Phases 6 & 7).

Reads a river's declarative `rivers/<river_id>/config.yaml`, extracts cleaned
Left/Right banklines per corridor tile from GEE-exported 10-band mask rasters
(`data/<river_id>/<year>/tiles/<label>_s2_masks.tif`), enforces negative-control
exclusion masks (e.g., Majuli Island core), splices all N tiles continuously via
`join_full_corridor_banklines.py` (`n_tile` mode), computes 500 m orthogonal
multi-year migration kinematics (NSM, EPR, channel width change), and renders
publication-grade verification figures.

NEVER writes to protected baseline GDBs (`Ganga.gdb`, `Ganga_Current_Banklines.gdb`)
or root `outputs/tables/`.
"""

from __future__ import annotations

import argparse
import csv
import datetime
import json
import math
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import arcpy
import numpy as np
import pyproj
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
    mapping,
    shape,
)
from shapely.ops import linemerge, substring, transform as shp_transform, unary_union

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

import scripts.pipelines.join_full_corridor_banklines as join_mod
import scripts.arcpy_engines.RiverBodyExtractor as rbe
from scripts.arcpy_engines.utils_corridor import generate_corridor_tiles
from scripts.arcpy_engines.TopographicConstraint import (
    build_topographic_barrier_polygon,
    detect_valley_confinement,
)
from scripts.arcpy_engines.utils_config import RiverConfig, load_river_config
from scripts.arcpy_engines.utils_crs import DynamicUTMTransformer


SR_WM = arcpy.SpatialReference(3857)
TF_4326_TO_3857 = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform
TF_3857_TO_4326 = pyproj.Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True).transform


def log_msg(msg: str, level: str = "INFO") -> None:
    ts = datetime.datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] [{level}] [CorridorExtract] {msg}", flush=True)


def canonical_gdb_title(river_id: str) -> str:
    """Formats GDB title: ganga -> Ganga, brahmaputra_jamuna -> Brahmaputra_Jamuna."""
    return "_".join(part.capitalize() for part in (river_id or "river").strip().split("_") if part)


def load_centerline_3857(cfg: RiverConfig) -> Tuple[LineString, LineString]:
    """Loads oriented WGS84 centerline from config and projects to EPSG:3857."""
    cl_path = cfg.resolve_path(cfg.datum.centerline_geojson)
    with open(cl_path, "r", encoding="utf-8") as f:
        gj = json.load(f)
    geom = shape(gj["features"][0]["geometry"])
    if isinstance(geom, MultiLineString):
        merged = linemerge(geom)
        geom = merged if isinstance(merged, LineString) else max(merged.geoms, key=lambda g: g.length)
    line_wgs84 = LineString([(float(c[0]), float(c[1])) for c in geom.coords])
    line_3857 = shp_transform(TF_4326_TO_3857, line_wgs84)
    return line_wgs84, line_3857


def load_negative_control_polygons(cfg: RiverConfig) -> List[Dict[str, Any]]:
    """Loads negative-control exclusion polygons (`exclude_water: true`) in WGS84 and EPSG:3857."""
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


def find_local_dem_vrt(cfg: RiverConfig, year: int) -> Optional[str]:
    """Finds local Copernicus GLO-30 DEM VRT for `<river>/<year>/dem/` or `data/dem/`."""
    dem_dir = os.path.join(REPO_ROOT, "data", cfg.river.id, str(year), "dem")
    if os.path.isdir(dem_dir):
        for fn in sorted(os.listdir(dem_dir)):
            if fn.lower().endswith(".vrt"):
                return os.path.join(dem_dir, fn)
    fallback_dir = os.path.join(REPO_ROOT, "data", "dem")
    if os.path.isdir(fallback_dir):
        for fn in sorted(os.listdir(fallback_dir)):
            if fn.lower().endswith(".vrt"):
                return os.path.join(fallback_dir, fn)
    return None


def find_tile_mask_raster(cfg: RiverConfig, year: int, tile_label: str) -> Optional[str]:
    """Resolves tile mask GeoTIFF path under `data/<river_id>/<year>/tiles/`."""
    tiles_dir = os.path.join(REPO_ROOT, "data", cfg.river.id, str(year), "tiles")
    candidates = [
        os.path.join(tiles_dir, f"{tile_label}_s2_masks.tif"),
        os.path.join(tiles_dir, f"{tile_label}_ls_masks.tif"),
        os.path.join(tiles_dir, f"{tile_label}_{year}_masks.tif"),
    ]
    for c in candidates:
        if os.path.exists(c):
            return c
    return None


def _read_water_band_idx_gdal(ds: gdal.Dataset) -> int:
    """Returns 1-based band index for the binary `water` mask band."""
    for b_i in range(1, ds.RasterCount + 1):
        desc = str(ds.GetRasterBand(b_i).GetDescription() or "").strip().lower()
        if desc == "water":
            return b_i
    return 4 if ds.RasterCount >= 4 else 1


def _vectorize_tile_water_mask(
    tif_path: str,
    neg_controls: Sequence[Dict[str, Any]],
    kernel_radius: int,
    min_area_m2: float,
) -> Tuple[List[Polygon], float]:
    """
    Reads binary water band from a GEE tile GeoTIFF using GDAL, applies
    negative-control exclusion masks and morphological opening, and vectorizes
    via gdal.Polygonize to EPSG:3857 Polygons.
    """
    ds = gdal.Open(tif_path, gdal.GA_ReadOnly)
    if ds is None:
        raise RuntimeError(f"GDAL failed to open raster: {tif_path}")
    try:
        w_idx = _read_water_band_idx_gdal(ds)
        arr = ds.GetRasterBand(w_idx).ReadAsArray()
        water = (arr > 0).astype(np.uint8)
        gt = ds.GetGeoTransform()
        proj_wkt = ds.GetProjection()
        srs = osr.SpatialReference()
        srs.ImportFromWkt(proj_wkt)
        try:
            srs.AutoIdentifyEPSG()
            epsg_code = srs.GetAuthorityCode(None)
        except Exception:
            epsg_code = None
        if epsg_code:
            src_crs = f"EPSG:{epsg_code}"
        else:
            src_crs = pyproj.CRS.from_wkt(proj_wkt)
        res_m = float(abs(gt[1])) if abs(gt[1]) > 0.1 else 10.0
        rows, cols = water.shape
        xmin = gt[0]
        ymax = gt[3]
        xmax = xmin + cols * gt[1]
        ymin = ymax + rows * gt[5]
        tile_box = box(min(xmin, xmax), min(ymin, ymax), max(xmin, xmax), max(ymin, ymax))

        # Apply negative-control exclusion masks (e.g., Majuli Island core) before vectorization
        if neg_controls:
            tf_wgs_to_src = pyproj.Transformer.from_crs("EPSG:4326", src_crs, always_xy=True).transform
            excl_geoms = []
            for nc in neg_controls:
                g_src = shp_transform(tf_wgs_to_src, nc["geom_wgs84"])
                if g_src.intersects(tile_box):
                    excl_geoms.append(g_src)
            if excl_geoms:
                mem_ogr = ogr.GetDriverByName("Memory").CreateDataSource("excl")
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

        # Tier 1: Morphological opening (bottleneck pruning)
        if kernel_radius > 0:
            y_g, x_g = np.ogrid[-kernel_radius : kernel_radius + 1, -kernel_radius : kernel_radius + 1]
            struct = (x_g * x_g + y_g * y_g) <= (kernel_radius * kernel_radius)
            opened = ndimage.binary_opening(water > 0, structure=struct).astype(np.uint8)
        else:
            opened = water

        # Vectorize in native UTM CRS via gdal.Polygonize, then transform to EPSG:3857
        mem_ras = gdal.GetDriverByName("MEM").Create("", cols, rows, 1, gdal.GDT_Byte)
        mem_ras.SetGeoTransform(gt)
        mem_ras.SetProjection(proj_wkt)
        mem_ras.GetRasterBand(1).WriteArray(opened)

        vec_ds = ogr.GetDriverByName("Memory").CreateDataSource("poly")
        vec_lyr = vec_ds.CreateLayer("poly", srs=srs, geom_type=ogr.wkbPolygon)
        vec_lyr.CreateField(ogr.FieldDefn("val", ogr.OFTInteger))
        gdal.Polygonize(mem_ras.GetRasterBand(1), mem_ras.GetRasterBand(1), vec_lyr, 0, [], callback=None)

        tf_src_to_3857 = pyproj.Transformer.from_crs(src_crs, "EPSG:3857", always_xy=True).transform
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
            if g_utm.is_empty:
                continue
            geoms_iter = list(g_utm.geoms) if isinstance(g_utm, MultiPolygon) else [g_utm]
            for pg in geoms_iter:
                if pg.area < min_area_m2:
                    continue
                pg_3857 = shp_transform(tf_src_to_3857, pg)
                if not pg_3857.is_valid:
                    pg_3857 = pg_3857.buffer(0)
                if not pg_3857.is_empty:
                    if isinstance(pg_3857, Polygon):
                        polys_3857.append(pg_3857)
                    elif isinstance(pg_3857, MultiPolygon):
                        polys_3857.extend(list(pg_3857.geoms))
        mem_ras = None
        vec_ds = None
    finally:
        ds = None

    return polys_3857, res_m


def _ensure_single_polygon(geom: Any) -> Polygon:
    """Extracts the largest valid Polygon from a Polygon, MultiPolygon, or GeometryCollection."""
    if isinstance(geom, Polygon):
        return geom
    polys: List[Polygon] = []
    if isinstance(geom, (MultiPolygon, GeometryCollection)):
        for g in geom.geoms:
            if isinstance(g, Polygon) and not g.is_empty:
                polys.append(g)
            elif isinstance(g, MultiPolygon):
                polys.extend([p for p in g.geoms if not p.is_empty])
    if polys:
        return max(polys, key=lambda p: p.area)
    raise ValueError(f"Expected Polygon, got {type(geom).__name__} with no polygonal components")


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


def _write_tile_bankline_fc(gdb_path: str, fc_name: str, line_3857: LineString, year: int, tile_label: str) -> str:
    fc_path = os.path.join(gdb_path, fc_name)
    if arcpy.Exists(fc_path):
        arcpy.management.Delete(fc_path)
    arcpy.management.CreateFeatureclass(gdb_path, fc_name, "POLYLINE", spatial_reference=SR_WM)
    arcpy.management.AddField(fc_path, "Year", "LONG")
    arcpy.management.AddField(fc_path, "Tile_Label", "TEXT", field_length=64)
    arcpy.management.AddField(fc_path, "Length_km", "DOUBLE")

    pts = [arcpy.Point(float(x), float(y)) for x, y in line_3857.coords]
    poly = arcpy.Polyline(arcpy.Array(pts), SR_WM)
    with arcpy.da.InsertCursor(fc_path, ["SHAPE@", "Year", "Tile_Label", "Length_km"]) as cur:
        cur.insertRow([poly, int(year), str(tile_label), round(line_3857.length / 1000.0, 3)])
    return fc_path


def _extract_single_tile_banklines(
    cfg: RiverConfig,
    year: int,
    tile_idx: int,
    n_tiles: int,
    tile_info: Dict[str, Any],
    guide_3857: LineString,
    scale_ground: float,
    neg_controls: Sequence[Dict[str, Any]],
    dem_vrt_path: Optional[str],
) -> Tuple[LineString, LineString, Dict[str, Any]]:
    """Extracts cleaned Left and Right banklines in EPSG:3857 for one corridor tile."""
    label = tile_info["label"]
    tif_path = find_tile_mask_raster(cfg, year, label)
    if not tif_path:
        raise FileNotFoundError(
            f"Missing mask GeoTIFF for {cfg.river.id} {year} {label} under data/{cfg.river.id}/{year}/tiles/"
        )

    s0_ground_m = float(tile_info["station_start_km"]) * 1000.0
    s1_ground_m = float(tile_info["station_end_km"]) * 1000.0
    corridor_pts_wgs = tile_info.get("corridor_coords_wgs84")
    if corridor_pts_wgs and len(corridor_pts_wgs) >= 2:
        sub_guide = LineString([TF_4326_TO_3857(float(c[0]), float(c[1])) for c in corridor_pts_wgs])
    else:
        s0_wm_m = max(0.0, s0_ground_m / scale_ground)
        s1_wm_m = min(guide_3857.length, s1_ground_m / scale_ground)
        sub_guide = _ensure_single_linestring(substring(guide_3857, s0_wm_m, s1_wm_m))

    # Determine dominant geomorphic regime parameters across this tile
    overlapping_regimes = [
        r for r in cfg.geomorphic_regimes if r.station_end_m > s0_ground_m and r.station_start_m < s1_ground_m
    ]
    if not overlapping_regimes:
        overlapping_regimes = [cfg.get_regime_at_station(0.5 * (s0_ground_m + s1_ground_m))]

    is_gorge_tile = any(r.is_mountain_gorge for r in overlapping_regimes)
    max_hw_m = max(r.corridor_half_width_m for r in overlapping_regimes)
    max_braid_gap_m = max(r.max_braid_gap_m for r in overlapping_regimes)
    max_braid_dist_m = max(r.max_braid_dist_from_guide_m for r in overlapping_regimes)
    max_island_m2 = max(r.max_island_area_m2 for r in overlapping_regimes)
    bridge_w_m = max(70.0, min(r.bridge_width_m for r in overlapping_regimes) * 0.25)
    regime_name = overlapping_regimes[0].confinement_type
    min_clearance_m = float(cfg.spatial_filters.min_channel_clearance_m)

    kernel_radius = 1 if is_gorge_tile else 2
    min_area_m2 = 8_000.0 if is_gorge_tile else 20_000.0

    log_msg(
        f"[{cfg.river.id} {year}] Tile {tile_idx:02d}/{n_tiles:02d} ({label}): "
        f"vectorizing {os.path.basename(tif_path)} (hw={max_hw_m:.0f}m, gorge={is_gorge_tile})..."
    )
    raw_polys, cell_size_m = _vectorize_tile_water_mask(
        tif_path=tif_path,
        neg_controls=neg_controls,
        kernel_radius=kernel_radius,
        min_area_m2=min_area_m2,
    )
    if not raw_polys:
        raise RuntimeError(f"Zero water polygons extracted from {tif_path}")

    # Tier 2 & Tier 3: Keep polygons within corridor half-width + margin with longitudinal span >= 300 m
    corridor_zone = sub_guide.buffer(max_hw_m + 1500.0)
    if neg_controls:
        excl_union = unary_union([nc["geom_3857"] for nc in neg_controls])
        corridor_zone = corridor_zone.difference(excl_union)

    kept_polys: List[Polygon] = []
    for pg in raw_polys:
        if not pg.intersects(corridor_zone):
            continue
        if neg_controls:
            pg = pg.difference(excl_union)
            if pg.is_empty:
                continue
        parts = list(pg.geoms) if isinstance(pg, MultiPolygon) else [pg]
        for p_part in parts:
            if not isinstance(p_part, Polygon) or p_part.is_empty:
                continue
            coords = list(p_part.exterior.coords)
            step = max(1, len(coords) // 40)
            st = [sub_guide.project(Point(pt)) for pt in coords[::step]]
            if st and (max(st) - min(st)) >= 250.0:
                kept_polys.append(rbe.tier3_eradicate_holes(p_part, max_island_area_m2=max_island_m2))

    if not kept_polys:
        biggest = max(raw_polys, key=lambda p: p.area)
        kept_polys = [rbe.tier3_eradicate_holes(biggest, max_island_area_m2=max_island_m2)]

    # Topographic Constraint (DEM valley confinement & barrier)
    mountain_barrier = None
    is_mountain_gorge = is_gorge_tile
    if dem_vrt_path and os.path.exists(dem_vrt_path):
        try:
            regime_info = detect_valley_confinement(sub_guide, dem_vrt_path, proj_crs="EPSG:3857")
            if bool(regime_info.get("is_mountain_gorge", False)):
                is_mountain_gorge = True
            mountain_barrier = build_topographic_barrier_polygon(
                guide_line=sub_guide,
                dem_path=dem_vrt_path,
                proj_crs="EPSG:3857",
                barrier_relief_m=30.0,
            )
        except Exception as exc:
            log_msg(f"DEM barrier skipped on {label}: {exc}", "WARNING")

    # Fuse polygons & bridge local gaps
    solid_channel, _ = rbe.bridge_channel_gaps(
        channel_polygons=kept_polys,
        guide_line=sub_guide,
        bridge_width_m=bridge_w_m,
        welding_buffer_m=max(15.0, 1.5 * cell_size_m),
        max_bridge_gap_m=max(15000.0, max_braid_gap_m * 2.0),
        max_island_area_m2=max_island_m2,
        min_braid_char_width_m=75.0,
        max_braid_dist_from_guide_m=max_braid_dist_m,
    )
    if neg_controls:
        solid_channel = solid_channel.difference(excl_union)
    solid_channel = _ensure_single_polygon(solid_channel)

    # Solidify channel belt envelope
    closing_r = min(1500.0, max(350.0, max_braid_gap_m * 0.25))
    clean_poly = rbe.close_channel_belt_envelope(
        poly=solid_channel,
        guide_line=sub_guide,
        closing_radius_m=closing_r,
        max_corridor_width_m=max_hw_m + 1500.0,
        mountain_barrier=mountain_barrier,
    )
    if neg_controls:
        clean_poly = clean_poly.difference(excl_union)
    if not clean_poly.is_valid:
        clean_poly = clean_poly.buffer(0)
    # If DEM barrier or exclusion mask split clean_poly into multiple pieces along the reach,
    # reconnect them along sub_guide before taking a single polygon so tile overlap is never truncated.
    if isinstance(clean_poly, (MultiPolygon, GeometryCollection)):
        poly_parts = [
            g for g in clean_poly.geoms if isinstance(g, Polygon) and not g.is_empty and g.area >= 5000.0
        ]
        if len(poly_parts) > 1:
            rebridged, _ = rbe.bridge_channel_gaps(
                channel_polygons=poly_parts,
                guide_line=sub_guide,
                bridge_width_m=max(40.0, bridge_w_m * 0.5),
                welding_buffer_m=15.0,
                max_bridge_gap_m=max(15000.0, max_braid_gap_m * 2.0),
                max_island_area_m2=max_island_m2,
                min_braid_char_width_m=75.0,
                max_braid_dist_from_guide_m=max_braid_dist_m,
            )
            if neg_controls:
                rebridged = rebridged.difference(excl_union)
            if not rebridged.is_valid:
                rebridged = rebridged.buffer(0)
            clean_poly = rebridged
    clean_poly = _ensure_single_polygon(clean_poly)

    # Derive Left / Right banklines via transverse cross-sections
    lb_raw, rb_raw, _ = rbe.derive_banklines_transverse_cross_sections(
        river_poly=clean_poly,
        guide_line=sub_guide,
        step_m=100.0,
        corridor_width_m=max_hw_m * 2.0 + 3000.0,
        solidify_envelope=False,
    )
    lb_raw = _ensure_single_linestring(lb_raw)
    rb_raw = _ensure_single_linestring(rb_raw)

    # Light end-cap trim (only on interior splice boundaries so overlap stays generous)
    trim_start = 0.0 if tile_idx == 1 else 250.0
    trim_end = 0.0 if tile_idx == n_tiles else 250.0
    if trim_start > 0 or trim_end > 0:
        if lb_raw.length > (trim_start + trim_end + 1000.0):
            lb_raw = _ensure_single_linestring(substring(lb_raw, trim_start, lb_raw.length - trim_end))
        if rb_raw.length > (trim_start + trim_end + 1000.0):
            rb_raw = _ensure_single_linestring(substring(rb_raw, trim_start, rb_raw.length - trim_end))

    # Scale-invariant confluence & hairpin loop pruning
    max_mouth = min(4000.0, max(2000.0, max_hw_m * 0.25))
    lb_pruned, _ = rbe.prune_dimensionless_confluence_loops(
        bankline=lb_raw,
        guide_line=sub_guide,
        opposite_bank=rb_raw,
        mountain_barrier=mountain_barrier,
        is_mountain_gorge=is_mountain_gorge,
        regime=regime_name,
        max_mouth_width_m=max_mouth,
    )
    rb_pruned, _ = rbe.prune_dimensionless_confluence_loops(
        bankline=rb_raw,
        guide_line=sub_guide,
        opposite_bank=lb_pruned,
        mountain_barrier=mountain_barrier,
        is_mountain_gorge=is_mountain_gorge,
        regime=regime_name,
        max_mouth_width_m=max_mouth,
    )
    lb_pruned = rbe.prune_hairpin_loops(lb_pruned, guide_line=sub_guide)
    rb_pruned = rbe.prune_hairpin_loops(rb_pruned, guide_line=sub_guide)

    # Two-step smoothing + topological enforcement
    lb_clean = rbe.smooth_bankline_two_step(
        lb_pruned,
        cell_size=cell_size_m,
        prune_confluence_loops=False,
        is_mountain_gorge=is_mountain_gorge,
        regime=regime_name,
        opposite_bank=rb_pruned,
        mountain_barrier=mountain_barrier,
    )
    rb_clean = rbe.smooth_bankline_two_step(
        rb_pruned,
        cell_size=cell_size_m,
        prune_confluence_loops=False,
        is_mountain_gorge=is_mountain_gorge,
        regime=regime_name,
        opposite_bank=lb_pruned,
        mountain_barrier=mountain_barrier,
    )

    lb_clean = _ensure_single_linestring(lb_clean)
    rb_clean = _ensure_single_linestring(rb_clean)
    if not lb_clean.is_simple:
        lb_clean = rbe.untangle_bankline_self_intersections(lb_clean)
    if not rb_clean.is_simple:
        rb_clean = rbe.untangle_bankline_self_intersections(rb_clean)

    lb_clean, rb_clean = rbe.enforce_non_crossing_banks(
        lb_clean, rb_clean, guide_line=sub_guide, min_clearance_m=min_clearance_m
    )

    # Ensure strictly upstream -> downstream orientation matching sub_guide
    if sub_guide.project(Point(lb_clean.coords[0])) > sub_guide.project(Point(lb_clean.coords[-1])):
        lb_clean = LineString(list(lb_clean.coords)[::-1])
    if sub_guide.project(Point(rb_clean.coords[0])) > sub_guide.project(Point(rb_clean.coords[-1])):
        rb_clean = LineString(list(rb_clean.coords)[::-1])

    stats = {
        "tile_idx": tile_idx,
        "label": label,
        "n_raw_polys": len(raw_polys),
        "n_kept_polys": len(kept_polys),
        "lb_len_km": round(lb_clean.length / 1000.0, 2),
        "rb_len_km": round(rb_clean.length / 1000.0, 2),
        "lb_simple": bool(lb_clean.is_simple),
        "rb_simple": bool(rb_clean.is_simple),
        "cross_intersects": bool(lb_clean.intersects(rb_clean)),
        "min_clearance_m": round(float(lb_clean.distance(rb_clean)), 2),
    }
    log_msg(
        f"  -> {label} DONE: LB={stats['lb_len_km']:.1f} km (simple={stats['lb_simple']}), "
        f"RB={stats['rb_len_km']:.1f} km (simple={stats['rb_simple']}), "
        f"min_clear={stats['min_clearance_m']:.1f} m"
    )
    return lb_clean, rb_clean, stats


def run_river_year_extraction(
    cfg: RiverConfig,
    year: int,
    tile_length_km: float,
    overlap_km: float,
    force: bool = False,
) -> Dict[str, Any]:
    """Extracts all N corridor tiles for `(cfg, year)` and splices full-corridor banklines."""
    rbe.set_active_river_config(cfg)
    guide_wgs84, guide_3857 = load_centerline_3857(cfg)
    total_wm_km = guide_3857.length / 1000.0
    total_ground_km = float(cfg.datum.reference_ground_length_km)
    scale_ground = total_ground_km / total_wm_km

    neg_controls = load_negative_control_polygons(cfg)
    dem_vrt_path = find_local_dem_vrt(cfg, year)
    tiles = generate_corridor_tiles(cfg, tile_length_km=tile_length_km, overlap_km=overlap_km)

    gdb_title = canonical_gdb_title(cfg.river.id)
    join_title = join_mod.river_title_from_id(cfg.river.id)
    out_gdb = os.path.join(REPO_ROOT, "outputs", cfg.river.id, str(year), f"{gdb_title}_{year}_Banklines.gdb")
    out_tables_dir = os.path.join(REPO_ROOT, "outputs", cfg.river.id, str(year), "tables")
    out_gdb = join_mod.ensure_output_gdb(out_gdb)
    out_tables_dir = join_mod.assert_safe_tables_dir(out_tables_dir)
    os.makedirs(out_tables_dir, exist_ok=True)

    log_msg("=" * 80)
    log_msg(
        f"CORRIDOR EXTRACTION: {cfg.river.name} ({cfg.river.id}) | Year={year} | "
        f"Tiles={len(tiles)} | DEM={os.path.basename(dem_vrt_path) if dem_vrt_path else 'None'} | "
        f"NegControls={len(neg_controls)}"
    )
    log_msg("=" * 80)

    tile_fcs_left: List[str] = []
    tile_fcs_right: List[str] = []
    tile_stats: List[Dict[str, Any]] = []

    for idx, tinfo in enumerate(tiles, start=1):
        fc_l_name = f"{join_title}_{year}_Tile{idx:02d}_L"
        fc_r_name = f"{join_title}_{year}_Tile{idx:02d}_R"
        fc_l_path = os.path.join(out_gdb, fc_l_name)
        fc_r_path = os.path.join(out_gdb, fc_r_name)
        if (not force) and arcpy.Exists(fc_l_path) and arcpy.Exists(fc_r_path):
            lb_line = join_mod.load_single_line(fc_l_path)
            rb_line = join_mod.load_single_line(fc_r_path)
            st = {
                "tile_idx": idx,
                "label": tinfo["label"],
                "n_raw_polys": -1,
                "n_kept_polys": -1,
                "lb_len_km": round(lb_line.length / 1000.0, 2),
                "rb_len_km": round(rb_line.length / 1000.0, 2),
                "lb_simple": bool(lb_line.is_simple),
                "rb_simple": bool(rb_line.is_simple),
                "cross_intersects": bool(lb_line.intersects(rb_line)),
                "min_clearance_m": round(float(lb_line.distance(rb_line)), 2),
            }
            log_msg(f"  -> Reusing existing {fc_l_name} / {fc_r_name} (LB={st['lb_len_km']} km, RB={st['rb_len_km']} km)")
            tile_fcs_left.append(fc_l_path)
            tile_fcs_right.append(fc_r_path)
            tile_stats.append(st)
            continue

        lb_line, rb_line, st = _extract_single_tile_banklines(
            cfg=cfg,
            year=year,
            tile_idx=idx,
            n_tiles=len(tiles),
            tile_info=tinfo,
            guide_3857=guide_3857,
            scale_ground=scale_ground,
            neg_controls=neg_controls,
            dem_vrt_path=dem_vrt_path,
        )
        fc_l = _write_tile_bankline_fc(out_gdb, fc_l_name, lb_line, year, tinfo["label"])
        fc_r = _write_tile_bankline_fc(out_gdb, fc_r_name, rb_line, year, tinfo["label"])
        tile_fcs_left.append(fc_l)
        tile_fcs_right.append(fc_r)
        tile_stats.append(st)

    # Save per-tile extraction summary
    with open(os.path.join(out_tables_dir, "tile_extraction_summary.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(tile_stats[0].keys()))
        w.writeheader()
        w.writerows(tile_stats)

    # Splice all N tiles continuously into FullCorridor_Joined_L/_R and CurrentBest_L/_R_v0
    cl_path = cfg.resolve_path(cfg.datum.centerline_geojson)
    join_argv = [
        "--river", cfg.river.id,
        "--year", str(year),
        "--config", cfg.config_path or os.path.join(REPO_ROOT, "rivers", cfg.river.id, "config.yaml"),
        "--splicing-mode", "n_tile",
        "--guide-fc", cl_path,
        "--out-gdb", out_gdb,
        "--out-tables-dir", out_tables_dir,
        "--tile-fcs-left", *tile_fcs_left,
        "--tile-fcs-right", *tile_fcs_right,
    ]
    join_res = join_mod.main(join_argv)

    # Post-splice topological QA polish: eliminate any residual junction/confluence tentacles,
    # enforce river-specific min clearance, and re-verify count_utm_tentacles == 0
    j_fc_l = os.path.join(out_gdb, f"{join_title}_{year}_Banklines_FullCorridor_Joined_L")
    j_fc_r = os.path.join(out_gdb, f"{join_title}_{year}_Banklines_FullCorridor_Joined_R")
    jl = join_mod.load_single_line(j_fc_l)
    jr = join_mod.load_single_line(j_fc_r)

    utm_3857 = DynamicUTMTransformer("EPSG:3857")
    _, qa_l = join_mod.count_utm_tentacles(jl, guide_3857, utm_transformer=utm_3857)
    _, qa_r = join_mod.count_utm_tentacles(jr, guide_3857, utm_transformer=utm_3857)

    def _prune_remaining_tentacles(line: LineString, opp: LineString, lbl: str) -> LineString:
        cur = line
        for _pass in range(3):
            _, qa_chk = join_mod.count_utm_tentacles(cur, guide_3857, utm_transformer=utm_3857)
            if qa_chk["n_tentacles"] == 0 and cur.is_simple:
                break
            cur, _ = rbe.prune_dimensionless_confluence_loops(
                bankline=cur,
                guide_line=guide_3857,
                opposite_bank=opp,
                max_mouth_width_m=4500.0,
            )
            cur = rbe.prune_hairpin_loops(cur, guide_line=guide_3857)
            if not cur.is_simple:
                cur = rbe.untangle_bankline_self_intersections(cur)
            # Directly excise any remaining UTM-detected tentacle vertex spans [i0..i1]
            _, qa_chk2 = join_mod.count_utm_tentacles(cur, guide_3857, utm_transformer=utm_3857)
            if qa_chk2["n_tentacles"] > 0:
                coords = list(cur.coords)
                spans = sorted([(int(t[2]), int(t[3])) for t in qa_chk2["tentacles_detail"]], reverse=True)
                for i0, i1 in spans:
                    if 0 <= i0 < i1 < len(coords) - 1:
                        coords = coords[: i0 + 1] + coords[i1:]
                if len(coords) >= 2:
                    cur = LineString(coords)
                if not cur.is_simple:
                    cur = rbe.untangle_bankline_self_intersections(cur)
        return cur

    needs_update = False
    if qa_l["n_tentacles"] > 0 or not jl.is_simple:
        jl = _prune_remaining_tentacles(jl, jr, "Left")
        needs_update = True
    if qa_r["n_tentacles"] > 0 or not jr.is_simple:
        jr = _prune_remaining_tentacles(jr, jl, "Right")
        needs_update = True

    min_req_clear = float(cfg.spatial_filters.min_channel_clearance_m)
    actual_clear = float(jl.distance(jr))
    if actual_clear < min_req_clear or jl.intersects(jr):
        log_msg(
            f"Enforcing river-specific min clearance ({actual_clear:.2f} m < {min_req_clear:.1f} m)...",
            "WARNING",
        )
        jl, jr = rbe.enforce_non_crossing_banks(jl, jr, guide_line=guide_3857, min_clearance_m=min_req_clear)
        if not jl.is_simple:
            jl = rbe.untangle_bankline_self_intersections(jl)
        if not jr.is_simple:
            jr = rbe.untangle_bankline_self_intersections(jr)
        actual_clear = float(jl.distance(jr))
        needs_update = True

    if needs_update:
        _, qa_l = join_mod.count_utm_tentacles(jl, guide_3857, utm_transformer=utm_3857)
        _, qa_r = join_mod.count_utm_tentacles(jr, guide_3857, utm_transformer=utm_3857)
        n_cross_now = 1 if jl.intersects(jr) else 0
        for row_s, qa_upd in zip(join_res["joined_summary"], [qa_l, qa_r]):
            row_s["Length_UTM_km"] = qa_upd["utm_len_km"]
            row_s["Is_Simple"] = 1 if qa_upd["is_simple"] else 0
            row_s["N_Tentacles"] = qa_upd["n_tentacles"]
            row_s["Cross_Bank_Intersections"] = n_cross_now
        for fc_upd, geom_upd, row_s in zip([j_fc_l, j_fc_r], [jl, jr], join_res["joined_summary"]):
            join_mod.write_joined_fc(out_gdb, os.path.basename(fc_upd), row_s, geom_upd)
        with open(os.path.join(out_tables_dir, "full_corridor_joined_summary.csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(join_res["joined_summary"][0].keys()))
            w.writeheader()
            w.writerows(join_res["joined_summary"])
        join_res["qa_left"] = qa_l
        join_res["qa_right"] = qa_r

    neg_ctrl_violations = 0
    if neg_controls:
        def _repel_from_neg_controls(line: LineString) -> Tuple[LineString, bool]:
            changed = False
            for nc in neg_controls:
                g_core = nc["geom_3857"]
                g_pad = g_core.buffer(25.0)
                if not line.intersects(g_pad):
                    continue
                ring = g_pad.exterior
                ring_len = ring.length
                coords = list(line.coords)
                # Walk along line; whenever a contiguous run enters g_pad, route along the shorter arc of ring
                out_pts: List[Tuple[float, float]] = []
                i = 0
                n = len(coords)
                while i < n:
                    pt = Point(coords[i])
                    seg_hits = (i > 0 and LineString([coords[i - 1], coords[i]]).intersects(g_pad))
                    if g_pad.contains(pt) or g_pad.intersects(pt) or seg_hits:
                        changed = True
                        # Find last outside point before entering
                        p_entry = Point(out_pts[-1]) if out_pts else pt
                        # Advance until strictly outside g_pad
                        j = i
                        while j < n and (g_pad.contains(Point(coords[j])) or g_pad.intersects(Point(coords[j]))):
                            j += 1
                        p_exit = Point(coords[j]) if j < n else Point(coords[-1])
                        s_a = ring.project(p_entry)
                        s_b = ring.project(p_exit)
                        # Choose shorter arc around ring
                        d_fwd = (s_b - s_a) % ring_len
                        d_bwd = (s_a - s_b) % ring_len
                        step_m = 40.0
                        if d_fwd <= d_bwd:
                            n_st = max(2, int(math.ceil(d_fwd / step_m)))
                            for k in range(n_st + 1):
                                s_k = (s_a + d_fwd * k / n_st) % ring_len
                                q = ring.interpolate(s_k)
                                out_pts.append((float(q.x), float(q.y)))
                        else:
                            n_st = max(2, int(math.ceil(d_bwd / step_m)))
                            for k in range(n_st + 1):
                                s_k = (s_a - d_bwd * k / n_st) % ring_len
                                q = ring.interpolate(s_k)
                                out_pts.append((float(q.x), float(q.y)))
                        if j == i:
                            out_pts.append((float(coords[i][0]), float(coords[i][1])))
                            i += 1
                        else:
                            i = j
                    else:
                        out_pts.append((float(coords[i][0]), float(coords[i][1])))
                        i += 1
                out_pts = join_mod.dedup_coords(out_pts)
                line = LineString(out_pts)
                if not line.is_simple:
                    line = rbe.untangle_bankline_self_intersections(line)
                    line = LineString(join_mod.dedup_coords(list(line.coords)))
            return line, changed

        jl, ch_l = _repel_from_neg_controls(jl)
        jr, ch_r = _repel_from_neg_controls(jr)
        if ch_l or ch_r:
            needs_update = True
            _, qa_l = join_mod.count_utm_tentacles(jl, guide_3857, utm_transformer=utm_3857)
            _, qa_r = join_mod.count_utm_tentacles(jr, guide_3857, utm_transformer=utm_3857)
            n_cross_now = 1 if jl.intersects(jr) else 0
            actual_clear = float(jl.distance(jr))
            for row_s, qa_upd in zip(join_res["joined_summary"], [qa_l, qa_r]):
                row_s["Length_UTM_km"] = qa_upd["utm_len_km"]
                row_s["Is_Simple"] = 1 if qa_upd["is_simple"] else 0
                row_s["N_Tentacles"] = qa_upd["n_tentacles"]
                row_s["Cross_Bank_Intersections"] = n_cross_now
            for fc_upd, geom_upd, row_s in zip([j_fc_l, j_fc_r], [jl, jr], join_res["joined_summary"]):
                join_mod.write_joined_fc(out_gdb, os.path.basename(fc_upd), row_s, geom_upd)
            with open(os.path.join(out_tables_dir, "full_corridor_joined_summary.csv"), "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=list(join_res["joined_summary"][0].keys()))
                w.writeheader()
                w.writerows(join_res["joined_summary"])
            join_res["qa_left"] = qa_l
            join_res["qa_right"] = qa_r

    for nc in neg_controls:
        if jl.intersects(nc["geom_3857"]) or jr.intersects(nc["geom_3857"]):
            neg_ctrl_violations += 1
            log_msg(f"Negative control penetration detected on '{nc['name']}'!", "WARNING")

    qa_report = {
        "river_id": cfg.river.id,
        "year": year,
        "out_gdb": out_gdb,
        "out_tables_dir": out_tables_dir,
        "joined_fc_left": j_fc_l,
        "joined_fc_right": j_fc_r,
        "n_tiles": len(tiles),
        "qa_left": join_res["qa_left"],
        "qa_right": join_res["qa_right"],
        "min_clearance_m": round(actual_clear, 2),
        "cross_bank_intersections": 1 if jl.intersects(jr) else 0,
        "neg_control_violations": neg_ctrl_violations,
        "joined_summary": join_res["joined_summary"],
    }
    with open(os.path.join(out_tables_dir, "phase_qa_report.json"), "w", encoding="utf-8") as f:
        json.dump(qa_report, f, indent=2, default=str)

    log_msg(
        f"COMPLETED {cfg.river.id} {year}: Left={join_res['qa_left']['utm_len_km']:.2f} km "
        f"(simple={join_res['qa_left']['is_simple']}, tentacles={join_res['qa_left']['n_tentacles']}), "
        f"Right={join_res['qa_right']['utm_len_km']:.2f} km "
        f"(simple={join_res['qa_right']['is_simple']}, tentacles={join_res['qa_right']['n_tentacles']}), "
        f"min_clear={actual_clear:.2f} m, neg_ctrl_violations={neg_ctrl_violations}"
    )
    return qa_report


def _signed_transect_offset(
    transect: LineString,
    origin: Point,
    unit_dir: Tuple[float, float],
    bank_utm: LineString,
) -> Optional[float]:
    """Finds positive lateral distance along `unit_dir` where `transect` crosses `bank_utm`."""
    inter = transect.intersection(bank_utm)
    if inter.is_empty:
        return None
    pts: List[Point] = []
    if isinstance(inter, Point):
        pts.append(inter)
    elif hasattr(inter, "geoms"):
        for g in inter.geoms:
            if isinstance(g, Point):
                pts.append(g)
            elif isinstance(g, LineString):
                pts.append(Point(g.coords[0]))
                pts.append(Point(g.coords[-1]))
    elif isinstance(inter, LineString):
        pts.append(Point(inter.coords[0]))
        pts.append(Point(inter.coords[-1]))

    best_proj: Optional[float] = None
    best_abs = float("inf")
    for p in pts:
        dx = p.x - origin.x
        dy = p.y - origin.y
        proj = dx * unit_dir[0] + dy * unit_dir[1]
        if proj > 0.0 and abs(proj) < best_abs:
            best_abs = abs(proj)
            best_proj = proj
    if best_proj is not None:
        return float(best_proj)
    # Fallback: closest intersection regardless of sign
    if pts:
        p = min(pts, key=lambda q: origin.distance(q))
        return float((p.x - origin.x) * unit_dir[0] + (p.y - origin.y) * unit_dir[1])
    return None


def compute_multi_year_migration_kinematics(
    cfg: RiverConfig,
    year1: int,
    year2: int,
    fc_l1: str,
    fc_r1: str,
    fc_l2: str,
    fc_r2: str,
    out_dir: str,
    spacing_m: float = 500.0,
) -> Dict[str, Any]:
    """
    Computes orthogonal 500 m station migration kinematics (NSM, EPR, channel width)
    between `year1` and `year2` in local UTM zones.
    """
    os.makedirs(out_dir, exist_ok=True)
    dt_years = float(year2 - year1)
    if dt_years <= 0:
        raise ValueError(f"year2 ({year2}) must be > year1 ({year1})")

    guide_wgs84, _ = load_centerline_3857(cfg)
    l1_wgs = shp_transform(TF_3857_TO_4326, join_mod.load_single_line(fc_l1))
    r1_wgs = shp_transform(TF_3857_TO_4326, join_mod.load_single_line(fc_r1))
    l2_wgs = shp_transform(TF_3857_TO_4326, join_mod.load_single_line(fc_l2))
    r2_wgs = shp_transform(TF_3857_TO_4326, join_mod.load_single_line(fc_r2))

    # Load 500 m stations GeoJSON
    stns_path = cfg.resolve_path(cfg.datum.stations_500m_geojson)
    with open(stns_path, "r", encoding="utf-8") as f:
        stns_gj = json.load(f)
    station_feats = stns_gj.get("features", [])

    # Group banklines by UTM EPSG zone for fast projected intersection
    utm_tf = DynamicUTMTransformer("EPSG:4326")
    zone_cache: Dict[int, Dict[str, Any]] = {}

    def _get_zone_geoms(lon: float, lat: float) -> Dict[str, Any]:
        _, epsg = DynamicUTMTransformer.get_zone_and_epsg(lon, lat)
        if epsg not in zone_cache:
            tf_fwd = utm_tf.get_forward_transform(lon, lat)
            tf_inv = utm_tf.get_inverse_transform(lon, lat)
            zone_cache[epsg] = {
                "epsg": epsg,
                "tf_fwd": tf_fwd,
                "tf_inv": tf_inv,
                "l1": shp_transform(tf_fwd, l1_wgs),
                "r1": shp_transform(tf_fwd, r1_wgs),
                "l2": shp_transform(tf_fwd, l2_wgs),
                "r2": shp_transform(tf_fwd, r2_wgs),
            }
        return zone_cache[epsg]

    rows: List[Dict[str, Any]] = []
    geojson_feats: List[Dict[str, Any]] = []

    coords_stns = [(float(f["geometry"]["coordinates"][0]), float(f["geometry"]["coordinates"][1])) for f in station_feats]
    n_stns = len(coords_stns)

    for idx, feat in enumerate(station_feats):
        props = feat.get("properties") or {}
        lon, lat = coords_stns[idx]
        stn_km = float(props.get("station_km", props.get("chainage_km", idx * (spacing_m / 1000.0))))
        stn_m = stn_km * 1000.0
        regime = cfg.get_regime_at_station(stn_m)
        half_len_m = max(regime.corridor_half_width_m + 2500.0, 6000.0)

        z = _get_zone_geoms(lon, lat)
        tf_fwd = z["tf_fwd"]
        tf_inv = z["tf_inv"]

        ox, oy = tf_fwd(lon, lat)
        p_prev = coords_stns[max(0, idx - 1)]
        p_next = coords_stns[min(n_stns - 1, idx + 1)]
        x0, y0 = tf_fwd(p_prev[0], p_prev[1])
        x1, y1 = tf_fwd(p_next[0], p_next[1])
        dx, dy = x1 - x0, y1 - y0
        norm = math.hypot(dx, dy)
        if norm < 1e-6:
            continue
        tx, ty = dx / norm, dy / norm
        # Left normal = (-ty, tx), Right normal = (ty, -tx)
        nl = (-ty, tx)
        nr = (ty, -tx)

        origin = Point(ox, oy)
        # Full two-sided orthogonal transect spanning [-half_len_m, +half_len_m] along nl
        transect_full = LineString(
            [
                (ox - nl[0] * half_len_m, oy - nl[1] * half_len_m),
                (ox + nl[0] * half_len_m, oy + nl[1] * half_len_m),
            ]
        )

        d_l1 = _signed_transect_offset(transect_full, origin, nl, z["l1"])
        d_l2 = _signed_transect_offset(transect_full, origin, nl, z["l2"])
        d_r1 = _signed_transect_offset(transect_full, origin, nr, z["r1"])
        d_r2 = _signed_transect_offset(transect_full, origin, nr, z["r2"])

        if None in (d_l1, d_l2, d_r1, d_r2):
            continue
        w1 = float(d_l1 + d_r1)
        w2 = float(d_l2 + d_r2)
        if w1 <= 0.0 or w2 <= 0.0:
            continue

        nsm_l = float(d_l2 - d_l1)
        nsm_r = float(d_r2 - d_r1)
        epr_l = nsm_l / dt_years
        epr_r = nsm_r / dt_years
        dw = w2 - w1

        rows.append(
            {
                "Station_ID": idx + 1,
                "Station_km": round(stn_km, 3),
                "Lon": round(lon, 6),
                "Lat": round(lat, 6),
                "Regime": regime.name,
                f"Offset_Left_{year1}_m": round(d_l1, 2),
                f"Offset_Left_{year2}_m": round(d_l2, 2),
                "NSM_Left_m": round(nsm_l, 2),
                "EPR_Left_m_yr": round(epr_l, 2),
                f"Offset_Right_{year1}_m": round(d_r1, 2),
                f"Offset_Right_{year2}_m": round(d_r2, 2),
                "NSM_Right_m": round(nsm_r, 2),
                "EPR_Right_m_yr": round(epr_r, 2),
                f"Width_{year1}_m": round(w1, 2),
                f"Width_{year2}_m": round(w2, 2),
                "Delta_Width_m": round(dw, 2),
            }
        )

        # Transect geometry spanning from max Left bank offset to max Right bank offset
        max_l = max(d_l1, d_l2)
        max_r = max(d_r1, d_r2)
        p_l_wgs = tf_inv(ox + nl[0] * max_l, oy + nl[1] * max_l)
        p_r_wgs = tf_inv(ox + nr[0] * max_r, oy + nr[1] * max_r)
        geojson_feats.append(
            {
                "type": "Feature",
                "properties": rows[-1],
                "geometry": {
                    "type": "LineString",
                    "coordinates": [
                        [round(p_l_wgs[0], 6), round(p_l_wgs[1], 6)],
                        [round(p_r_wgs[0], 6), round(p_r_wgs[1], 6)],
                    ],
                },
            }
        )

    if not rows:
        raise RuntimeError(f"Zero valid orthogonal migration transects computed for {cfg.river.id} {year1}-{year2}")

    csv_path = os.path.join(out_dir, "migration_transects_500m.csv")
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    gj_path = os.path.join(out_dir, "migration_transects_500m.geojson")
    with open(gj_path, "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "features": geojson_feats}, f)

    epr_l_arr = np.array([r["EPR_Left_m_yr"] for r in rows], dtype=float)
    epr_r_arr = np.array([r["EPR_Right_m_yr"] for r in rows], dtype=float)
    w1_arr = np.array([r[f"Width_{year1}_m"] for r in rows], dtype=float)
    w2_arr = np.array([r[f"Width_{year2}_m"] for r in rows], dtype=float)
    dw_arr = np.array([r["Delta_Width_m"] for r in rows], dtype=float)

    summary = {
        "river_id": cfg.river.id,
        "year1": year1,
        "year2": year2,
        "n_stations_total": n_stns,
        "n_transects_valid": len(rows),
        "coverage_pct": round(100.0 * len(rows) / max(1, n_stns), 2),
        "mean_epr_left_m_yr": round(float(np.mean(epr_l_arr)), 2),
        "median_epr_left_m_yr": round(float(np.median(epr_l_arr)), 2),
        "p95_abs_epr_left_m_yr": round(float(np.percentile(np.abs(epr_l_arr), 95)), 2),
        "mean_epr_right_m_yr": round(float(np.mean(epr_r_arr)), 2),
        "median_epr_right_m_yr": round(float(np.median(epr_r_arr)), 2),
        "p95_abs_epr_right_m_yr": round(float(np.percentile(np.abs(epr_r_arr), 95)), 2),
        f"mean_width_{year1}_m": round(float(np.mean(w1_arr)), 1),
        f"mean_width_{year2}_m": round(float(np.mean(w2_arr)), 1),
        "mean_delta_width_m": round(float(np.mean(dw_arr)), 1),
        "median_delta_width_m": round(float(np.median(dw_arr)), 1),
        "csv_path": csv_path,
        "geojson_path": gj_path,
    }
    sum_path = os.path.join(out_dir, "migration_summary.json")
    with open(sum_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    log_msg(
        f"MIGRATION KINEMATICS ({cfg.river.id} {year1}->{year2}): "
        f"{len(rows)}/{n_stns} transects ({summary['coverage_pct']:.1f}%), "
        f"Mean Width {summary[f'mean_width_{year1}_m']:.0f} m -> {summary[f'mean_width_{year2}_m']:.0f} m "
        f"(Delta={summary['mean_delta_width_m']:+.1f} m), "
        f"Mean EPR L={summary['mean_epr_left_m_yr']:+.1f} m/yr, R={summary['mean_epr_right_m_yr']:+.1f} m/yr"
    )
    return summary


def render_verification_figure(
    cfg: RiverConfig,
    year1: int,
    year2: int,
    fc_l1: str,
    fc_r1: str,
    fc_l2: str,
    fc_r2: str,
    migration_csv: str,
    out_png: str,
    artifact_dir: Optional[str] = None,
) -> str:
    """Renders multi-panel verification figure (corridor + 3 zoom proof windows + migration profile)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.gridspec import GridSpec

    l1 = shp_transform(TF_3857_TO_4326, join_mod.load_single_line(fc_l1))
    r1 = shp_transform(TF_3857_TO_4326, join_mod.load_single_line(fc_r1))
    l2 = shp_transform(TF_3857_TO_4326, join_mod.load_single_line(fc_l2))
    r2 = shp_transform(TF_3857_TO_4326, join_mod.load_single_line(fc_r2))
    neg_controls = load_negative_control_polygons(cfg)

    with open(migration_csv, "r", encoding="utf-8") as f:
        m_rows = list(csv.DictReader(f))
    stns = np.array([float(r["Station_km"]) for r in m_rows])
    epr_l = np.array([float(r["EPR_Left_m_yr"]) for r in m_rows])
    epr_r = np.array([float(r["EPR_Right_m_yr"]) for r in m_rows])
    w1 = np.array([float(r[f"Width_{year1}_m"]) for r in m_rows])
    w2 = np.array([float(r[f"Width_{year2}_m"]) for r in m_rows])

    fig = plt.figure(figsize=(18, 13), dpi=160)
    gs = GridSpec(3, 3, height_ratios=[1.15, 1.15, 0.95], hspace=0.32, wspace=0.22)

    def _plot_banks(ax, lw=1.2):
        lx1, ly1 = l1.xy
        rx1, ry1 = r1.xy
        lx2, ly2 = l2.xy
        rx2, ry2 = r2.xy
        ax.plot(lx1, ly1, color="#1f77b4", lw=lw, ls="--", alpha=0.85, label=f"{year1} Left Bank")
        ax.plot(rx1, ry1, color="#ff7f0e", lw=lw, ls="--", alpha=0.85, label=f"{year1} Right Bank")
        ax.plot(lx2, ly2, color="#003f88", lw=lw * 1.15, alpha=0.95, label=f"{year2} Left Bank")
        ax.plot(rx2, ry2, color="#d62728", lw=lw * 1.15, alpha=0.95, label=f"{year2} Right Bank")
        for nc in neg_controls:
            pg = nc["geom_wgs84"]
            geoms = list(pg.geoms) if isinstance(pg, MultiPolygon) else [pg]
            for g in geoms:
                px, py = g.exterior.xy
                ax.fill(px, py, facecolor="#ffd166", edgecolor="#b07d00", alpha=0.45, lw=1.2, label=nc["name"])

    # Row 0: Full corridor overview
    ax_ov = fig.add_subplot(gs[0, :])
    _plot_banks(ax_ov, lw=1.1)
    ax_ov.set_title(
        f"{cfg.river.name} ({cfg.river.id}) — Full-Corridor Banklines: {year1} vs {year2}",
        fontsize=13,
        fontweight="bold",
    )
    ax_ov.set_xlabel("Longitude (°E)")
    ax_ov.set_ylabel("Latitude (°N)")
    ax_ov.grid(True, alpha=0.3)
    handles, labels = ax_ov.get_legend_handles_labels()
    by_label = dict(zip(labels, handles))
    ax_ov.legend(by_label.values(), by_label.keys(), loc="upper right", ncol=5, fontsize=9, framealpha=0.9)

    # Row 1: 3 zoomed proof windows
    if cfg.river.id == "brahmaputra_jamuna":
        windows = [
            ("Majuli Island Braid (South Mainstem)", (93.92, 26.78, 94.55, 27.18)),
            ("Guwahati Narrows", (91.45, 26.05, 91.95, 26.32)),
            ("Sirajganj Jamuna Mega-Braid", (89.52, 24.18, 90.02, 24.68)),
        ]
    else:
        windows = [
            ("Upper Ganga (Haridwar–Bijnor)", (78.00, 29.35, 78.35, 29.98)),
            ("Middle Ganga (Mirzapur–Varanasi)", (82.45, 25.08, 83.12, 25.42)),
            ("Bihar/Patna Mega-Braidplain", (84.85, 25.50, 85.45, 25.78)),
        ]

    for col_i, (w_title, (x0, y0, x1, y1)) in enumerate(windows):
        ax_z = fig.add_subplot(gs[1, col_i])
        _plot_banks(ax_z, lw=1.4)
        ax_z.set_xlim(x0, x1)
        ax_z.set_ylim(y0, y1)
        ax_z.set_title(w_title, fontsize=11, fontweight="bold")
        ax_z.set_xlabel("Lon (°E)")
        if col_i == 0:
            ax_z.set_ylabel("Lat (°N)")
        ax_z.grid(True, alpha=0.3)
        # Draw box on overview
        ax_ov.plot([x0, x1, x1, x0, x0], [y0, y0, y1, y1, y0], color="#222222", lw=1.1, ls=":")

    # Row 2: Migration EPR (left 2 cols) & Channel Width (right col)
    ax_epr = fig.add_subplot(gs[2, :2])
    ax_epr.axhline(0.0, color="#444444", lw=0.8)
    ax_epr.plot(stns, epr_l, color="#003f88", lw=0.9, alpha=0.85, label="Left Bank EPR (m/yr)")
    ax_epr.plot(stns, epr_r, color="#d62728", lw=0.9, alpha=0.85, label="Right Bank EPR (m/yr)")
    ax_epr.set_title(f"Longitudinal End-Point Rate (EPR, {year1}→{year2}) along 500 m Stations", fontsize=11, fontweight="bold")
    ax_epr.set_xlabel("Downstream Station (km)")
    ax_epr.set_ylabel("EPR (m/yr) [+ outward]")
    ax_epr.grid(True, alpha=0.3)
    ax_epr.legend(loc="upper right", fontsize=9)

    ax_w = fig.add_subplot(gs[2, 2])
    ax_w.plot(stns, w1 / 1000.0, color="#6c757d", lw=1.0, ls="--", alpha=0.85, label=f"{year1} Width")
    ax_w.plot(stns, w2 / 1000.0, color="#2a9d8f", lw=1.1, alpha=0.9, label=f"{year2} Width")
    ax_w.set_title(f"Channel Belt Width ({year1} vs {year2})", fontsize=11, fontweight="bold")
    ax_w.set_xlabel("Downstream Station (km)")
    ax_w.set_ylabel("Width (km)")
    ax_w.grid(True, alpha=0.3)
    ax_w.legend(loc="upper right", fontsize=9)

    os.makedirs(os.path.dirname(os.path.abspath(out_png)), exist_ok=True)
    fig.savefig(out_png, bbox_inches="tight", dpi=160)
    plt.close(fig)
    log_msg(f"Saved verification figure: {out_png}")

    if artifact_dir:
        os.makedirs(artifact_dir, exist_ok=True)
        shutil.copy2(out_png, os.path.join(artifact_dir, os.path.basename(out_png)))

    return out_png


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Generalized N-Tile River Bankline Extraction & Migration Pipeline")
    p.add_argument("--river", type=str, required=True, help="River ID (e.g. ganga, brahmaputra_jamuna)")
    p.add_argument("--years", type=int, nargs="+", required=True, help="Years to extract (e.g. 2020 or 2022 2024)")
    p.add_argument("--tile-length-km", type=float, default=120.0)
    p.add_argument("--overlap-km", type=float, default=10.0)
    p.add_argument(
        "--compare-year",
        type=int,
        default=None,
        help="Optional existing reference year (e.g. 2022 for Ganga) to compute migration against",
    )
    p.add_argument("--artifact-dir", type=str, default=None, help="Optional artifact directory for figure copy")
    p.add_argument("--force", action="store_true", help="Re-extract tiles even if TileXX_L/_R already exist in GDB")
    return p.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    cfg_path = os.path.join(REPO_ROOT, "rivers", args.river, "config.yaml")
    cfg = load_river_config(cfg_path)

    reports: Dict[int, Dict[str, Any]] = {}
    for yr in sorted(args.years):
        reports[yr] = run_river_year_extraction(
            cfg=cfg,
            year=yr,
            tile_length_km=args.tile_length_km,
            overlap_km=args.overlap_km,
            force=args.force,
        )

    # Determine migration epoch pair
    mig_pair: Optional[Tuple[int, int, str, str, str, str]] = None
    if len(args.years) >= 2:
        y1, y2 = sorted(args.years)[0], sorted(args.years)[-1]
        mig_pair = (
            y1,
            y2,
            reports[y1]["joined_fc_left"],
            reports[y1]["joined_fc_right"],
            reports[y2]["joined_fc_left"],
            reports[y2]["joined_fc_right"],
        )
    elif args.compare_year is not None:
        y_ext = args.years[0]
        y_ref = args.compare_year
        join_title = join_mod.river_title_from_id(cfg.river.id)
        if cfg.river.id == "ganga" and y_ref == 2022:
            ref_gdb = os.path.join(REPO_ROOT, "Ganga_Current_Banklines.gdb")
            ref_l = os.path.join(ref_gdb, "Ganga_2022_Banklines_FullCorridor_Joined_L")
            ref_r = os.path.join(ref_gdb, "Ganga_2022_Banklines_FullCorridor_Joined_R")
        else:
            gdb_title = canonical_gdb_title(cfg.river.id)
            ref_gdb = os.path.join(REPO_ROOT, "outputs", cfg.river.id, str(y_ref), f"{gdb_title}_{y_ref}_Banklines.gdb")
            ref_l = os.path.join(ref_gdb, f"{join_title}_{y_ref}_Banklines_FullCorridor_Joined_L")
            ref_r = os.path.join(ref_gdb, f"{join_title}_{y_ref}_Banklines_FullCorridor_Joined_R")

        if y_ext < y_ref:
            mig_pair = (y_ext, y_ref, reports[y_ext]["joined_fc_left"], reports[y_ext]["joined_fc_right"], ref_l, ref_r)
        else:
            mig_pair = (y_ref, y_ext, ref_l, ref_r, reports[y_ext]["joined_fc_left"], reports[y_ext]["joined_fc_right"])

    if mig_pair is not None:
        y1, y2, fl1, fr1, fl2, fr2 = mig_pair
        mig_dir = os.path.join(REPO_ROOT, "outputs", cfg.river.id, f"migration_{y1}_{y2}")
        mig_sum = compute_multi_year_migration_kinematics(
            cfg=cfg,
            year1=y1,
            year2=y2,
            fc_l1=fl1,
            fc_r1=fr1,
            fc_l2=fl2,
            fc_r2=fr2,
            out_dir=mig_dir,
        )
        if cfg.river.id == "ganga":
            fig_name = f"ganga_{y1}_vs_{y2}_banklines_and_migration.png"
        else:
            fig_name = f"brahmaputra_{y1}_vs_{y2}_banklines_and_proof_windows.png"
        out_png = os.path.join(REPO_ROOT, "outputs", "figures", fig_name)
        render_verification_figure(
            cfg=cfg,
            year1=y1,
            year2=y2,
            fc_l1=fl1,
            fc_r1=fr1,
            fc_l2=fl2,
            fc_r2=fr2,
            migration_csv=mig_sum["csv_path"],
            out_png=out_png,
            artifact_dir=args.artifact_dir,
        )

    return 0


if __name__ == "__main__":
    sys.exit(main())
