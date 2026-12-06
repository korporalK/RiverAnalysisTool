"""
Stage 4: Vector Bankline Extraction, Topographic QA Gate, Parity Metrics & Comparison Figure.

Operates strictly read-only on `Ganga.gdb\\Ganga_Centerline_Simplified` and writes
all intermediate and final vector bankline outputs solely to an approved test
File Geodatabase (default: `Ganga_Intermediates_Test.gdb`). Never opens
`Ganga.gdb` or `Ganga_Current_Banklines.gdb` for writing.
"""

from __future__ import annotations

import csv
import math
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
import numpy as np
import pandas as pd
import pyproj
from osgeo import gdal, osr
from shapely import wkt as shapely_wkt
from shapely.geometry import (
    GeometryCollection,
    LineString,
    MultiLineString,
    MultiPolygon,
    Point,
    Polygon,
    box,
)
from shapely.ops import linemerge, transform as shapely_transform, unary_union
from shapely.strtree import STRtree
from scripts.arcpy_engines import RiverBodyExtractor as rbe
from scripts.arcpy_engines import TopographicConstraint as tc
from scripts.pipelines.nogee_pipeline import BENCHMARK_REACHES


REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
DEFAULT_CENTERLINE_FC = os.path.join(REPO_ROOT, "Ganga.gdb", "Ganga_Centerline_Simplified")
DEFAULT_TEST_GDB = os.path.join(REPO_ROOT, "Ganga_Intermediates_Test.gdb")
DEFAULT_PARITY_CSV = os.path.join(
    REPO_ROOT, "outputs", "tables", "nogee_vs_gee_parity_metrics.csv"
)
DEFAULT_PARITY_FIG = os.path.join(
    REPO_ROOT, "outputs", "figures", "nogee_vs_gee_4reaches_comparison.png"
)
COORDINATOR_ARTIFACT_DIR = (
    r"C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d"
)

PROTECTED_GDB_NAMES = frozenset({"ganga.gdb", "ganga_current_banklines.gdb"})


def assert_safe_gdb(gdb_path: str) -> str:
    """
    Guardrail ensuring write operations NEVER target `Ganga.gdb` or
    `Ganga_Current_Banklines.gdb` (by name or resolved path).
    """
    if not gdb_path or not str(gdb_path).strip():
        raise ValueError("Output GDB path cannot be empty.")

    raw_str = os.fspath(gdb_path)
    norm_parts = [p.lower() for p in Path(os.path.abspath(raw_str)).parts]
    for part in norm_parts:
        if part in PROTECTED_GDB_NAMES:
            raise ValueError(
                f"PROTECTED GDB GUARDRAIL: Refusing write access to '{raw_str}'. "
                f"Protected production GDBs ({sorted(PROTECTED_GDB_NAMES)}) are strictly read-only."
            )

    abs_norm = os.path.normcase(os.path.abspath(raw_str))
    for prot in ("Ganga.gdb", "Ganga_Current_Banklines.gdb"):
        prot_abs = os.path.normcase(os.path.abspath(os.path.join(REPO_ROOT, prot)))
        if abs_norm == prot_abs or abs_norm.startswith(prot_abs + os.sep):
            raise ValueError(
                f"PROTECTED GDB GUARDRAIL: Refusing write access to '{raw_str}' "
                f"(matches protected GDB '{prot_abs}')."
            )
    return os.path.abspath(raw_str)


def ensure_gdb(gdb_path: str) -> str:
    """Create the target File Geodatabase if missing, after enforcing `assert_safe_gdb`."""
    safe_gdb = assert_safe_gdb(gdb_path)
    import arcpy
    parent_dir = os.path.dirname(safe_gdb)
    if parent_dir:
        os.makedirs(parent_dir, exist_ok=True)
    if not arcpy.Exists(safe_gdb):
        arcpy.management.CreateFileGDB(parent_dir, os.path.basename(safe_gdb))
    return safe_gdb


def _as_single_linestring(geom: Any) -> Optional[LineString]:
    """Convert LineString / MultiLineString into a single continuous LineString."""
    if geom is None or geom.is_empty:
        return None
    if isinstance(geom, LineString):
        return geom if len(geom.coords) >= 2 else None
    if isinstance(geom, MultiLineString):
        merged = linemerge(geom)
        if isinstance(merged, LineString):
            return merged if len(merged.coords) >= 2 else None
        if isinstance(merged, MultiLineString) and len(merged.geoms) > 0:
            longest = max(merged.geoms, key=lambda g: g.length)
            return longest if len(longest.coords) >= 2 else None
    if hasattr(geom, "geoms"):
        lines = [
            sub
            for g in geom.geoms
            for sub in ([g] if isinstance(g, LineString) else list(getattr(g, "geoms", [])))
            if isinstance(sub, LineString) and len(sub.coords) >= 2
        ]
        if lines:
            merged = linemerge(MultiLineString(lines))
            if isinstance(merged, LineString):
                return merged
            if isinstance(merged, MultiLineString):
                return max(merged.geoms, key=lambda g: g.length)
    return None


def load_full_centerline_3857(
    centerline_fc: str = DEFAULT_CENTERLINE_FC,
) -> LineString:
    """
    Read `Ganga.gdb\\Ganga_Centerline_Simplified` strictly in read-only mode
    using `arcpy.da.SearchCursor` and return a continuous EPSG:3857 LineString.
    """
    import arcpy

    if not arcpy.Exists(centerline_fc):
        raise FileNotFoundError(f"Centerline feature class not found: {centerline_fc}")

    parts: List[LineString] = []
    with arcpy.da.SearchCursor(centerline_fc, ["SHAPE@WKT"]) as cursor:
        for row in cursor:
            if not row or not row[0]:
                continue
            geom = shapely_wkt.loads(row[0])
            line = _as_single_linestring(geom)
            if line is not None:
                parts.append(line)

    if not parts:
        raise RuntimeError(f"No valid centerline geometry found in {centerline_fc}")

    if len(parts) == 1:
        return parts[0]
    merged = _as_single_linestring(MultiLineString(parts))
    if merged is None:
        return max(parts, key=lambda g: g.length)
    return merged


def _transform_geometry(geom: Any, src_epsg: int, dst_epsg: int) -> Any:
    """Reproject a Shapely geometry cleanly between EPSG codes (xy order)."""
    if src_epsg == dst_epsg or geom is None or geom.is_empty:
        return geom
    transformer = pyproj.Transformer.from_crs(
        f"EPSG:{src_epsg}", f"EPSG:{dst_epsg}", always_xy=True
    ).transform
    return shapely_transform(transformer, geom)


def load_reach_guide_utm(
    bbox_wgs84: Sequence[float],
    crs_epsg: int,
    raster_bounds_utm: Optional[Tuple[float, float, float, float]] = None,
    buffer_m: float = 2000.0,
    guide_3857: Optional[LineString] = None,
    centerline_fc: str = DEFAULT_CENTERLINE_FC,
) -> Tuple[LineString, float]:
    """
    Reproject `Ganga_Centerline_Simplified` to `EPSG:{crs_epsg}`, clip to the reach bbox
    buffered by `buffer_m` (and optionally intersect with `raster_bounds_utm` to prevent
    synthetic bridge tails outside valid raster data), and compute reach midpoint chainage
    `s_mid_wm` on the full EPSG:3857 centerline.
    """
    if guide_3857 is None:
        guide_3857 = load_full_centerline_3857(centerline_fc)

    lon_min, lat_min, lon_max, lat_max = [float(v) for v in bbox_wgs84]
    tf_4326_to_3857 = pyproj.Transformer.from_crs(
        "EPSG:4326", "EPSG:3857", always_xy=True
    ).transform
    mx, my = tf_4326_to_3857(0.5 * (lon_min + lon_max), 0.5 * (lat_min + lat_max))
    s_mid_wm = float(guide_3857.project(Point(mx, my)))

    tf_4326_to_utm = pyproj.Transformer.from_crs(
        "EPSG:4326", f"EPSG:{crs_epsg}", always_xy=True
    ).transform
    corners_utm = [
        tf_4326_to_utm(lon, lat)
        for lon in (lon_min, lon_max)
        for lat in (lat_min, lat_max)
    ]
    xs = [c[0] for c in corners_utm]
    ys = [c[1] for c in corners_utm]
    clip_box = box(
        min(xs) - buffer_m, min(ys) - buffer_m, max(xs) + buffer_m, max(ys) + buffer_m
    )

    guide_utm_full = _transform_geometry(guide_3857, 3857, crs_epsg)
    guide_clipped = guide_utm_full.intersection(clip_box)
    if raster_bounds_utm is not None:
        rbox = box(*raster_bounds_utm)
        in_raster = guide_clipped.intersection(rbox)
        if not in_raster.is_empty and in_raster.length > 500.0:
            guide_clipped = in_raster

    guide_utm = _as_single_linestring(guide_clipped)
    if guide_utm is None or guide_utm.is_empty:
        raise RuntimeError(
            f"Clipped UTM guide line is empty for bbox={bbox_wgs84}, crs=EPSG:{crs_epsg}"
        )
    return guide_utm, s_mid_wm


def _write_single_band_uint8_geotiff(
    out_path: str,
    arr_u8: np.ndarray,
    gt: Tuple[float, ...],
    crs_epsg: int,
) -> str:
    """Write a 1-band uint8 GeoTIFF preserving exact GeoTransform and CRS."""
    h, w = arr_u8.shape
    driver = gdal.GetDriverByName("GTiff")
    ds = driver.Create(out_path, w, h, 1, gdal.GDT_Byte, options=["COMPRESS=LZW"])
    ds.SetGeoTransform(gt)
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(int(crs_epsg))
    ds.SetProjection(srs.ExportToWkt())
    band = ds.GetRasterBand(1)
    band.WriteArray(arr_u8.astype(np.uint8, copy=False))
    band.FlushCache()
    ds = None
    return out_path


def _run_vector_cleaning_pipeline(
    masks_tif_path: str,
    dem_tif_path: str,
    bbox_wgs84: Sequence[float],
    crs_epsg: int,
    guide_3857: LineString,
) -> Dict[str, Any]:
    """
    Shared vector extraction + topographic cleaning pipeline invoked identically
    on both No-GEE and GEE Reference rasters in local metric UTM (`EPSG:{crs_epsg}`).
    """
    ds = gdal.Open(masks_tif_path, gdal.GA_ReadOnly)
    if ds is None:
        raise RuntimeError(f"Could not open masks GeoTIFF: {masks_tif_path}")
    gt = ds.GetGeoTransform()
    w, h = ds.RasterXSize, ds.RasterYSize
    water_band = ds.GetRasterBand(4).ReadAsArray()
    nobs_band = ds.GetRasterBand(10).ReadAsArray()
    ds = None

    rbox_utm = (
        float(gt[0]),
        float(gt[3] + h * gt[5]),
        float(gt[0] + w * gt[1]),
        float(gt[3]),
    )
    water_u8 = np.where((nobs_band > 0) & (water_band > 0), 1, 0).astype(np.uint8)
    guide_utm, s_mid_wm = load_reach_guide_utm(
        bbox_wgs84=bbox_wgs84,
        crs_epsg=crs_epsg,
        raster_bounds_utm=rbox_utm,
        buffer_m=2000.0,
        guide_3857=guide_3857,
    )

    with tempfile.TemporaryDirectory() as tmp_dir:
        water_tif = os.path.join(tmp_dir, "water_mask_u8.tif")
        _write_single_band_uint8_geotiff(water_tif, water_u8, gt, crs_epsg)
        res_m = float(abs(gt[1])) if abs(gt[1]) > 0.1 else 10.0
        eff_k = int(rbe.compute_sensor_scaled_params(res_m)["kernel_radius"])
        raw_polys = rbe.vectorize_water_mask_single_pass(
            water_tif, min_area_m2=20000.0, kernel_radius=eff_k
        )

    if not raw_polys:
        raise RuntimeError(f"Vectorization produced no water polygons for {masks_tif_path}")

    tier2_polys = rbe.tier2_reach_span_filter(
        raw_polys,
        guide_utm,
        corridor_width_m=4000.0,
        min_reach_span_ratio=0.25,
        min_reach_span_m=1000.0,
        max_lateral_distance_m=500.0,
        min_primary_channel_area_m2=500_000.0,
    )
    if not tier2_polys:
        tier2_polys = raw_polys

    tier3_polys = [rbe.tier3_eradicate_holes(p, max_island_area_m2=1_000_000.0) for p in tier2_polys]

    proj_crs = f"EPSG:{crs_epsg}"
    confinement = tc.detect_valley_confinement(
        guide_utm, dem_tif_path, proj_crs=proj_crs
    )
    barrier = tc.build_topographic_barrier_polygon(
        guide_utm,
        dem_tif_path,
        corridor_bbox_proj=rbox_utm,
        proj_crs=proj_crs,
    )

    is_gorge = bool(confinement.get("is_mountain_gorge", False))
    regime = confinement.get("regime")
    rcfg = rbe.get_reach_config(s_mid_wm)

    unified_poly, _ = rbe.bridge_channel_gaps(
        tier3_polys,
        guide_utm,
        mountain_barrier=barrier,
        is_mountain_gorge=is_gorge,
    )
    belt_poly = rbe.close_channel_belt_envelope(
        unified_poly,
        guide_utm,
        closing_radius_m=60.0 if is_gorge else rcfg.closing_longitudinal_m,
        lateral_closing_radius_m=20.0 if is_gorge else rcfg.closing_lateral_m,
        max_corridor_width_m=1200.0 if is_gorge else rcfg.corridor_half_width_m,
        mountain_barrier=barrier,
        primary_water=raw_polys,
        preserve_large_islands=True,
    )

    split_belt = Polygon(belt_poly.exterior) if hasattr(belt_poly, "exterior") and belt_poly.exterior is not None else belt_poly
    lb_raw, rb_raw = rbe.split_banks_from_polygon(
        split_belt,
        guide_utm,
        corridor_width=max(6000.0, float(rcfg.corridor_half_width_m)),
    )

    lb_trim = rbe.tier5_trim_end_caps(lb_raw, trim_distance_m=1000.0) or lb_raw
    rb_trim = rbe.tier5_trim_end_caps(rb_raw, trim_distance_m=1000.0) or rb_raw

    lb_conf, _ = rbe.prune_dimensionless_confluence_loops(
        lb_trim,
        guide_utm,
        opposite_bank=rb_trim,
        mountain_barrier=barrier,
        is_mountain_gorge=is_gorge,
        regime=regime,
        step1_water=raw_polys,
    )
    rb_conf, _ = rbe.prune_dimensionless_confluence_loops(
        rb_trim,
        guide_utm,
        opposite_bank=lb_conf,
        mountain_barrier=barrier,
        is_mountain_gorge=is_gorge,
        regime=regime,
        step1_water=raw_polys,
    )

    lb_hp = rbe.prune_hairpin_loops(
        lb_conf,
        max_neck_width=750.0,
        min_loop_length=400.0,
        max_loop_length=15000.0,
        opposite_bank=rb_conf,
        guide_line=guide_utm,
        max_passes=4,
    )
    rb_hp = rbe.prune_hairpin_loops(
        rb_conf,
        max_neck_width=750.0,
        min_loop_length=400.0,
        max_loop_length=15000.0,
        opposite_bank=lb_hp,
        guide_line=guide_utm,
        max_passes=4,
    )

    lb_sm = rbe.smooth_bankline_two_step(
        lb_hp,
        cell_size=10.0,
        prune_hairpins=True,
        is_mountain_gorge=is_gorge,
        regime=regime,
        opposite_bank=rb_hp,
        guide_line=guide_utm,
        prune_confluence_loops=True,
        mountain_barrier=barrier,
    )
    rb_sm = rbe.smooth_bankline_two_step(
        rb_hp,
        cell_size=10.0,
        prune_hairpins=True,
        is_mountain_gorge=is_gorge,
        regime=regime,
        opposite_bank=lb_sm,
        guide_line=guide_utm,
        prune_confluence_loops=True,
        mountain_barrier=barrier,
    )

    lb_final, rb_final = rbe.enforce_non_crossing_banks(
        lb_sm,
        rb_sm,
        lb_raw=lb_raw,
        rb_raw=rb_raw,
        guide_line=guide_utm,
        min_clearance_m=10.0,
    )

    water_poly_utm = belt_poly if belt_poly is not None else unified_poly
    return {
        "lb_utm": _as_single_linestring(lb_final) or lb_final,
        "rb_utm": _as_single_linestring(rb_final) or rb_final,
        "water_poly_utm": water_poly_utm,
        "guide_utm": guide_utm,
        "confinement": confinement,
        "s_mid_wm": s_mid_wm,
        "raster_bounds_utm": rbox_utm,
    }


def _scan_tentacles_utm(line: LineString, guide_utm: LineString) -> List[Tuple[float, ...]]:
    """
    Exact step=1 tentacle scan in local UTM meters matching
    `scripts/validate_global_banklines_qa.py`:
    L_UTM >= 500 m, neck_UTM <= 750 m, xi = neck_UTM / L_UTM <= 0.16,
    and closure chord does not intersect `guide_utm`.
    """
    coords = list(line.coords)
    n = len(coords)
    if n < 5:
        return []

    cum_utm = [0.0] * n
    for k in range(1, n):
        cum_utm[k] = cum_utm[k - 1] + math.hypot(
            coords[k][0] - coords[k - 1][0], coords[k][1] - coords[k - 1][1]
        )

    pt_tree = STRtree([Point(c) for c in coords])
    cands: List[Tuple[float, ...]] = []
    q_m = 755.0
    for i in range(n - 4):
        x0, y0 = coords[i][0], coords[i][1]
        q_box = box(x0 - q_m, y0 - q_m, x0 + q_m, y0 + q_m)
        for j_raw in pt_tree.query(q_box):
            j = int(j_raw)
            if j <= i + 3:
                continue
            l_utm = cum_utm[j] - cum_utm[i]
            if l_utm < 500.0 or l_utm > 40000.0:
                continue
            x1, y1 = coords[j][0], coords[j][1]
            neck_utm = math.hypot(x1 - x0, y1 - y0)
            if neck_utm <= 750.0 and (neck_utm / l_utm) <= 0.16:
                chord = LineString([(x0, y0), (x1, y1)])
                if not chord.intersects(guide_utm):
                    cands.append((neck_utm / l_utm, -l_utm, i, j, neck_utm, l_utm))

    cands.sort(key=lambda item: (item[0], item[1]))
    selected: List[Tuple[float, ...]] = []
    for c in cands:
        if any(not (c[3] <= s[2] or c[2] >= s[3]) for s in selected):
            continue
        selected.append(c)
    return selected


def _count_cross_bank_intersections(lb_utm: LineString, rb_utm: LineString) -> int:
    """Count distinct geometric intersection components between Left and Right banks."""
    if lb_utm is None or rb_utm is None or lb_utm.is_empty or rb_utm.is_empty:
        return 0
    if not lb_utm.intersects(rb_utm):
        return 0
    inter = lb_utm.intersection(rb_utm)
    if inter.is_empty:
        return 0
    if isinstance(inter, (Point, LineString)):
        return 1
    if hasattr(inter, "geoms"):
        return len([g for g in inter.geoms if not g.is_empty])
    return 1


def run_utm_bankline_qa(
    lb_utm: LineString, rb_utm: LineString, guide_utm: LineString
) -> Dict[str, Any]:
    """Run local UTM step=1 tentacle scan, cross-bank intersection, and simplicity QA."""
    lb_t = _scan_tentacles_utm(lb_utm, guide_utm) if lb_utm and not lb_utm.is_empty else []
    rb_t = _scan_tentacles_utm(rb_utm, guide_utm) if rb_utm and not rb_utm.is_empty else []
    n_cross = _count_cross_bank_intersections(lb_utm, rb_utm)
    is_simple = bool(
        lb_utm is not None
        and rb_utm is not None
        and not lb_utm.is_empty
        and not rb_utm.is_empty
        and lb_utm.is_simple
        and rb_utm.is_simple
    )
    return {
        "n_tentacles": len(lb_t) + len(rb_t),
        "lb_tentacles": len(lb_t),
        "rb_tentacles": len(rb_t),
        "cross_bank_intersections": int(n_cross),
        "is_simple": is_simple,
        "lb_len_km": round(lb_utm.length / 1000.0, 3) if lb_utm else 0.0,
        "rb_len_km": round(rb_utm.length / 1000.0, 3) if rb_utm else 0.0,
    }


def _recreate_polyline_fc(
    gdb_path: str,
    fc_name: str,
    sr_3857: Any,
) -> str:
    """Create or replace a Polyline feature class in `EPSG:3857` inside an approved GDB."""
    import arcpy

    safe_gdb = assert_safe_gdb(gdb_path)
    fc_path = os.path.join(safe_gdb, fc_name)
    if arcpy.Exists(fc_path):
        arcpy.management.Delete(fc_path)

    extra_fields = [
        ("Reach", "TEXT"),
        ("Source", "TEXT"),
        ("Year", "LONG"),
        ("Date", "TEXT"),
        ("Months_Count", "LONG"),
        ("Sensor", "TEXT"),
        ("Sensor_Mix", "TEXT"),
        ("Length_km", "DOUBLE"),
        ("Status", "TEXT"),
        ("N_Valid", "LONG"),
    ]
    rbe.ensure_feature_class(safe_gdb, fc_name, "POLYLINE", sr_3857, extra_fields)
    return fc_path


def _insert_polyline_row(
    fc_path: str,
    line_3857: LineString,
    reach_name: str,
    source_tag: str,
    sensor_label: str,
    year: int = 2022,
    date_str: str = "2022-11-30",
    months_count: int = 1,
) -> None:
    """Insert a Shapely LineString into a Polyline feature class via `arcpy.da.InsertCursor`."""
    import arcpy

    assert_safe_gdb(os.path.dirname(fc_path))
    sr_3857 = arcpy.SpatialReference(3857)
    rbe.export_bankline_feature(
        fc_path=fc_path,
        line_geom=line_3857,
        year=year,
        date_str=date_str,
        months_count=months_count,
        sensor=sensor_label,
        sr=sr_3857,
        sensor_mix=source_tag,
        fill_frac=0.0,
        is_synthetic=0,
        status="Definitive",
        n_valid=months_count,
    )
    fields = {f.name.lower() for f in arcpy.ListFields(fc_path)}
    update_cols = []
    if "reach" in fields:
        update_cols.append("Reach")
    if "source" in fields:
        update_cols.append("Source")
    if update_cols:
        with arcpy.da.UpdateCursor(
            fc_path, ["OID@"] + update_cols, sql_clause=(None, "ORDER BY OBJECTID DESC")
        ) as ucur:
            for row in ucur:
                for idx, col in enumerate(update_cols, start=1):
                    row[idx] = reach_name if col == "Reach" else source_tag
                ucur.updateRow(row)
                break


def _polygon_to_arcpy(poly_geom: Any, sr_3857: Any) -> Any:
    """Convert Shapely Polygon/MultiPolygon (with holes) into an `arcpy.Polygon`."""
    import arcpy

    polys = (
        list(poly_geom.geoms)
        if isinstance(poly_geom, MultiPolygon)
        else [poly_geom]
    )
    rings = arcpy.Array()
    for p in polys:
        if not isinstance(p, Polygon) or p.is_empty:
            continue
        ext_arr = arcpy.Array([arcpy.Point(x, y) for x, y in p.exterior.coords])
        rings.add(ext_arr)
        for interior in p.interiors:
            int_arr = arcpy.Array([arcpy.Point(x, y) for x, y in interior.coords])
            rings.add(int_arr)
    return arcpy.Polygon(rings, sr_3857)


def _write_polygon_fc(
    gdb_path: str,
    fc_name: str,
    poly_3857: Any,
    reach_name: str,
    source_tag: str,
    year: int = 2022,
) -> str:
    """Create or replace a Polygon feature class in `EPSG:3857` inside an approved GDB."""
    import arcpy

    safe_gdb = assert_safe_gdb(gdb_path)
    sr_3857 = arcpy.SpatialReference(3857)
    fc_path = os.path.join(safe_gdb, fc_name)
    if arcpy.Exists(fc_path):
        arcpy.management.Delete(fc_path)

    rbe.ensure_feature_class(
        safe_gdb,
        fc_name,
        "POLYGON",
        sr_3857,
        [("Reach", "TEXT"), ("Source", "TEXT"), ("Year", "LONG"), ("Area_km2", "DOUBLE")],
    )
    arc_poly = _polygon_to_arcpy(poly_3857, sr_3857)
    area_km2 = round(float(poly_3857.area) / 1e6, 4) if poly_3857 is not None else 0.0
    with arcpy.da.InsertCursor(
        fc_path, ["SHAPE@", "Reach", "Source", "Year", "Area_km2"]
    ) as cur:
        cur.insertRow([arc_poly, reach_name, source_tag, int(year), area_km2])
    return fc_path


def aggregate_nogee_banklines_to_gdb(
    out_gdb: str = DEFAULT_TEST_GDB,
    year: int = 2022,
) -> Tuple[str, str]:
    """
    Build aggregate `NoGEE_<year>_Left_Banks` and `NoGEE_<year>_Right_Banks` feature
    classes in `EPSG:3857` from all per-reach `NoGEE_<year>_<reach>_LB` and `_RB` layers
    present in `out_gdb`.
    """
    safe_gdb = assert_safe_gdb(out_gdb)
    import arcpy

    safe_gdb = ensure_gdb(safe_gdb)
    sr_3857 = arcpy.SpatialReference(3857)
    arcpy.env.overwriteOutput = True

    prefix = f"NoGEE_{year}_"
    orig_ws = arcpy.env.workspace
    try:
        arcpy.env.workspace = safe_gdb
        fcs_in_gdb = arcpy.ListFeatureClasses(f"{prefix}*") or []
    finally:
        arcpy.env.workspace = orig_ws

    lb_fcs = sorted(
        fc for fc in fcs_in_gdb if fc.endswith("_LB") and fc != f"{prefix}Left_Banks"
    )
    rb_fcs = sorted(
        fc for fc in fcs_in_gdb if fc.endswith("_RB") and fc != f"{prefix}Right_Banks"
    )

    agg_lb_name = f"{prefix}Left_Banks"
    agg_rb_name = f"{prefix}Right_Banks"
    agg_lb_path = _recreate_polyline_fc(safe_gdb, agg_lb_name, sr_3857)
    agg_rb_path = _recreate_polyline_fc(safe_gdb, agg_rb_name, sr_3857)

    for src_fcs, dst_path in ((lb_fcs, agg_lb_path), (rb_fcs, agg_rb_path)):
        for fc in src_fcs:
            reach = fc[len(prefix) : -3]
            src_path = os.path.join(safe_gdb, fc)
            with arcpy.da.SearchCursor(src_path, ["SHAPE@WKT"]) as cur:
                for row in cur:
                    if not row or not row[0]:
                        continue
                    line_3857 = _as_single_linestring(shapely_wkt.loads(row[0]))
                    if line_3857 is not None:
                        _insert_polyline_row(
                            fc_path=dst_path,
                            line_3857=line_3857,
                            reach_name=reach,
                            source_tag="NoGEE_STAC_Otsu",
                            sensor_label="Sentinel-2_STAC",
                            year=year,
                        )
    return agg_lb_path, agg_rb_path


def extract_reach_banklines_to_gdb(
    reach_name: str,
    nogee_masks_tif: str,
    nogee_dem_tif: str,
    ref_masks_tif: Optional[str] = None,
    ref_dem_tif: Optional[str] = None,
    bbox_wgs84: Optional[Sequence[float]] = None,
    crs_epsg: Optional[int] = None,
    out_gdb: str = DEFAULT_TEST_GDB,
    centerline_fc: str = DEFAULT_CENTERLINE_FC,
    year: int = 2022,
    update_aggregates: bool = True,
) -> Dict[str, Any]:
    """
    Extract both No-GEE and controlled GEE-Reference banklines for `reach_name` in local UTM
    via `RiverBodyExtractor` + `TopographicConstraint`, store outputs in `EPSG:3857`
    inside `out_gdb` (never `Ganga.gdb` or `Ganga_Current_Banklines.gdb`), and return
    UTM geometries + QA diagnostics.
    """
    safe_gdb = assert_safe_gdb(out_gdb)
    import arcpy

    safe_gdb = ensure_gdb(safe_gdb)
    arcpy.env.overwriteOutput = True
    sr_3857 = arcpy.SpatialReference(3857)

    bench = BENCHMARK_REACHES.get(reach_name, {})
    if ref_masks_tif is None:
        ref_masks_tif = bench.get("ref_mask_path")
    if ref_dem_tif is None:
        ref_dem_tif = bench.get("ref_dem_path")
    if bbox_wgs84 is None:
        bbox_wgs84 = bench.get("bbox_wgs84")
    if crs_epsg is None:
        crs_epsg = bench.get("crs_epsg")

    if bbox_wgs84 is None or crs_epsg is None:
        raise ValueError(
            f"bbox_wgs84 and crs_epsg are required for unknown reach '{reach_name}'."
        )
    if ref_masks_tif is None or ref_dem_tif is None:
        raise ValueError(
            f"ref_masks_tif and ref_dem_tif are required for reach '{reach_name}'."
        )

    guide_3857 = load_full_centerline_3857(centerline_fc)

    nogee_res = _run_vector_cleaning_pipeline(
        masks_tif_path=nogee_masks_tif,
        dem_tif_path=nogee_dem_tif,
        bbox_wgs84=bbox_wgs84,
        crs_epsg=int(crs_epsg),
        guide_3857=guide_3857,
    )
    gee_res = _run_vector_cleaning_pipeline(
        masks_tif_path=ref_masks_tif,
        dem_tif_path=ref_dem_tif,
        bbox_wgs84=bbox_wgs84,
        crs_epsg=int(crs_epsg),
        guide_3857=guide_3857,
    )

    nogee_qa = run_utm_bankline_qa(
        nogee_res["lb_utm"], nogee_res["rb_utm"], nogee_res["guide_utm"]
    )
    gee_qa = run_utm_bankline_qa(
        gee_res["lb_utm"], gee_res["rb_utm"], gee_res["guide_utm"]
    )

    # Reproject UTM -> EPSG:3857 so all layers overlay directly with Ganga_Centerline_Simplified
    nogee_lb_3857 = _as_single_linestring(
        _transform_geometry(nogee_res["lb_utm"], int(crs_epsg), 3857)
    )
    nogee_rb_3857 = _as_single_linestring(
        _transform_geometry(nogee_res["rb_utm"], int(crs_epsg), 3857)
    )
    nogee_poly_3857 = _transform_geometry(nogee_res["water_poly_utm"], int(crs_epsg), 3857)

    gee_lb_3857 = _as_single_linestring(
        _transform_geometry(gee_res["lb_utm"], int(crs_epsg), 3857)
    )
    gee_rb_3857 = _as_single_linestring(
        _transform_geometry(gee_res["rb_utm"], int(crs_epsg), 3857)
    )

    fc_nogee_lb = f"NoGEE_{year}_{reach_name}_LB"
    fc_nogee_rb = f"NoGEE_{year}_{reach_name}_RB"
    fc_nogee_poly = f"NoGEE_{year}_{reach_name}_WaterPoly"
    fc_gee_lb = f"GEE_Ref_{year}_{reach_name}_LB"
    fc_gee_rb = f"GEE_Ref_{year}_{reach_name}_RB"

    for fc_name, line_geom, src_tag, sensor_lbl in (
        (fc_nogee_lb, nogee_lb_3857, "NoGEE_STAC_Otsu", "Sentinel-2_STAC"),
        (fc_nogee_rb, nogee_rb_3857, "NoGEE_STAC_Otsu", "Sentinel-2_STAC"),
        (fc_gee_lb, gee_lb_3857, "GEE_Ref_Otsu", "Sentinel-2_GEE"),
        (fc_gee_rb, gee_rb_3857, "GEE_Ref_Otsu", "Sentinel-2_GEE"),
    ):
        fc_path = _recreate_polyline_fc(safe_gdb, fc_name, sr_3857)
        if line_geom is not None:
            _insert_polyline_row(
                fc_path=fc_path,
                line_3857=line_geom,
                reach_name=reach_name,
                source_tag=src_tag,
                sensor_label=sensor_lbl,
                year=year,
            )

    _write_polygon_fc(
        safe_gdb,
        fc_nogee_poly,
        nogee_poly_3857,
        reach_name=reach_name,
        source_tag="NoGEE_STAC_Otsu",
        year=year,
    )

    agg_lb_path = None
    agg_rb_path = None
    if update_aggregates:
        agg_lb_path, agg_rb_path = aggregate_nogee_banklines_to_gdb(safe_gdb, year=year)

    return {
        "reach_name": reach_name,
        "crs_epsg": int(crs_epsg),
        "out_gdb": safe_gdb,
        "nogee_lb_utm": nogee_res["lb_utm"],
        "nogee_rb_utm": nogee_res["rb_utm"],
        "nogee_water_poly_utm": nogee_res["water_poly_utm"],
        "gee_ref_lb_utm": gee_res["lb_utm"],
        "gee_ref_rb_utm": gee_res["rb_utm"],
        "guide_utm": nogee_res["guide_utm"],
        "confinement": nogee_res["confinement"],
        "nogee_qa": nogee_qa,
        "gee_ref_qa": gee_qa,
        "written_fcs": {
            "nogee_lb": os.path.join(safe_gdb, fc_nogee_lb),
            "nogee_rb": os.path.join(safe_gdb, fc_nogee_rb),
            "nogee_water_poly": os.path.join(safe_gdb, fc_nogee_poly),
            "gee_ref_lb": os.path.join(safe_gdb, fc_gee_lb),
            "gee_ref_rb": os.path.join(safe_gdb, fc_gee_rb),
            "agg_lb": agg_lb_path,
            "agg_rb": agg_rb_path,
        },
    }


def _read_overlap_windows(
    path_a: str,
    path_b: str,
    bands: Sequence[int],
) -> Dict[str, Any]:
    """
    Open two aligned UTM rasters via GDAL, compute their exact geographic intersection
    window in pixel coordinates, and read the requested 1-based bands over the exact overlap.
    """
    ds_a = gdal.Open(path_a, gdal.GA_ReadOnly)
    ds_b = gdal.Open(path_b, gdal.GA_ReadOnly)
    if ds_a is None:
        raise RuntimeError(f"Failed to open raster A: {path_a}")
    if ds_b is None:
        ds_a = None
        raise RuntimeError(f"Failed to open raster B: {path_b}")

    gt_a = ds_a.GetGeoTransform()
    gt_b = ds_b.GetGeoTransform()
    px_w = float(gt_a[1])
    px_h = abs(float(gt_a[5]))

    ax0, ay1 = float(gt_a[0]), float(gt_a[3])
    ax1 = ax0 + ds_a.RasterXSize * px_w
    ay0 = ay1 + ds_a.RasterYSize * float(gt_a[5])

    bx0, by1 = float(gt_b[0]), float(gt_b[3])
    bx1 = bx0 + ds_b.RasterXSize * float(gt_b[1])
    by0 = by1 + ds_b.RasterYSize * float(gt_b[5])

    ix0 = max(ax0, bx0)
    iy0 = max(ay0, by0)
    ix1 = min(ax1, bx1)
    iy1 = min(ay1, by1)
    if ix1 <= ix0 or iy1 <= iy0:
        ds_a = None
        ds_b = None
        raise ValueError(
            f"Rasters have no spatial overlap: A=({ax0},{ay0},{ax1},{ay1}) vs B=({bx0},{by0},{bx1},{by1})"
        )

    # Round cleanly onto pixel grid indices
    a_xoff = int(round((ix0 - ax0) / px_w))
    a_yoff = int(round((ay1 - iy1) / px_h))
    b_xoff = int(round((ix0 - bx0) / abs(float(gt_b[1]))))
    b_yoff = int(round((by1 - iy1) / abs(float(gt_b[5]))))

    w_a = int(round((ix1 - ix0) / px_w))
    h_a = int(round((iy1 - iy0) / px_h))
    w_b = int(round((ix1 - ix0) / abs(float(gt_b[1]))))
    h_b = int(round((iy1 - iy0) / abs(float(gt_b[5]))))

    xsize = min(w_a, w_b, ds_a.RasterXSize - a_xoff, ds_b.RasterXSize - b_xoff)
    ysize = min(h_a, h_b, ds_a.RasterYSize - a_yoff, ds_b.RasterYSize - b_yoff)
    if xsize <= 0 or ysize <= 0:
        ds_a = None
        ds_b = None
        raise ValueError("Computed overlap window has non-positive pixel dimensions.")

    arrays_a = {
        b: ds_a.GetRasterBand(b).ReadAsArray(a_xoff, a_yoff, xsize, ysize)
        for b in bands
    }
    arrays_b = {
        b: ds_b.GetRasterBand(b).ReadAsArray(b_xoff, b_yoff, xsize, ysize)
        for b in bands
    }
    ds_a = None
    ds_b = None

    overlap_gt = (
        ax0 + a_xoff * px_w,
        px_w,
        0.0,
        ay1 - a_yoff * px_h,
        0.0,
        -px_h,
    )
    return {
        "gt_a": gt_a,
        "gt_b": gt_b,
        "overlap_gt": overlap_gt,
        "width": xsize,
        "height": ysize,
        "arrays_a": arrays_a,
        "arrays_b": arrays_b,
    }


def _subpixel_phase_shift(delta: float, res_m: float = 10.0) -> float:
    """Compute modulo-`res_m` subpixel phase shift, clamping floating noise near `res_m` to 0."""
    rem = float(delta) % float(res_m)
    if abs(rem) < 1e-6 or abs(rem - float(res_m)) < 1e-6:
        return 0.0
    return round(rem, 6)


def _sample_bank_offset_metrics(
    nogee_line: LineString,
    gee_ref_line: LineString,
    step_m: float = 50.0,
) -> Dict[str, float]:
    """
    Sample points every `step_m` along `nogee_line` in UTM meters and measure nearest
    Euclidean distance to `gee_ref_line`.
    """
    if (
        nogee_line is None
        or gee_ref_line is None
        or nogee_line.is_empty
        or gee_ref_line.is_empty
        or nogee_line.length <= 0.0
    ):
        return {"p50": float("nan"), "p90": float("nan"), "max": float("nan")}

    length = float(nogee_line.length)
    dists_s = list(np.arange(0.0, length, float(step_m)))
    if not dists_s or dists_s[-1] < length:
        dists_s.append(length)

    offsets = np.array(
        [float(gee_ref_line.distance(nogee_line.interpolate(s))) for s in dists_s],
        dtype=np.float64,
    )
    return {
        "p50": round(float(np.percentile(offsets, 50.0)), 2),
        "p90": round(float(np.percentile(offsets, 90.0)), 2),
        "max": round(float(np.max(offsets)), 2),
    }


def _read_thresh_csv(csv_path: Optional[str]) -> Tuple[float, float]:
    """Read `(mndwi_threshold_used, ndvi_threshold_used)` from a GEE or No-GEE config CSV."""
    if not csv_path or not os.path.exists(csv_path):
        return float("nan"), float("nan")
    with open(csv_path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            m_val = row.get("mndwi_threshold_used", row.get("mndwi_threshold_raw", "nan"))
            n_val = row.get("ndvi_threshold_used", row.get("ndvi_threshold_raw", "nan"))
            return float(m_val), float(n_val)
    return float("nan"), float("nan")


def compute_parity_and_qa_metrics(
    reach_specs: Sequence[Dict[str, Any]],
    out_csv_path: str = DEFAULT_PARITY_CSV,
    copy_artifact_dir: Optional[str] = COORDINATOR_ARTIFACT_DIR,
) -> pd.DataFrame:
    """
    Compare No-GEE vs GEE Reference rasters and banklines over each reach's exact
    overlapping UTM GDAL window, evaluate the QA gate, and save parity metrics CSV.
    """
    rows: List[Dict[str, Any]] = []

    for spec in reach_specs:
        reach = spec["reach_name"]
        bench = BENCHMARK_REACHES.get(reach, {})
        nogee_masks = spec["nogee_masks_tif"]
        nogee_dem = spec["nogee_dem_tif"]
        nogee_cfg = spec.get("nogee_config_csv")
        ref_masks = spec.get("ref_masks_tif") or bench["ref_mask_path"]
        ref_dem = spec.get("ref_dem_tif") or bench["ref_dem_path"]
        ref_cfg = spec.get("ref_config_csv") or bench.get("ref_config_path")

        ext_res = spec.get("extraction_result")
        if ext_res is None:
            raise ValueError(
                f"reach_spec for '{reach}' must include 'extraction_result' from extract_reach_banklines_to_gdb."
            )

        # 10m mask overlap (NoGEE vs GEE)
        ov10 = _read_overlap_windows(nogee_masks, ref_masks, bands=(1, 4, 10))
        gt_ng = ov10["gt_a"]
        gt_gee = ov10["gt_b"]

        origin_dx = round(float(gt_ng[0] - gt_gee[0]), 6)
        origin_dy = round(float(gt_ng[3] - gt_gee[3]), 6)
        phase_x = _subpixel_phase_shift(origin_dx, 10.0)
        phase_y = _subpixel_phase_shift(origin_dy, 10.0)

        ng_mndwi = ov10["arrays_a"][1].astype(np.float64) / 10000.0
        ng_water = ov10["arrays_a"][4] > 0
        ng_nobs = ov10["arrays_a"][10]

        gee_mndwi = ov10["arrays_b"][1].astype(np.float64) / 10000.0
        gee_water = ov10["arrays_b"][4] > 0
        gee_nobs = ov10["arrays_b"][10]

        gee_missing_pct = round(100.0 * float(np.mean(gee_nobs == 0)), 4)
        nogee_missing_pct = round(100.0 * float(np.mean(ng_nobs == 0)), 4)

        valid_obs = (
            (gee_nobs > 0)
            & (ng_nobs > 0)
            & np.isfinite(gee_mndwi)
            & np.isfinite(ng_mndwi)
        )
        if np.any(valid_obs):
            gm = gee_mndwi[valid_obs]
            nm = ng_mndwi[valid_obs]
            mndwi_mae = round(float(np.mean(np.abs(nm - gm))), 5)
            mndwi_corr = (
                round(float(np.corrcoef(gm, nm)[0, 1]), 5)
                if np.std(gm) > 1e-12 and np.std(nm) > 1e-12
                else float("nan")
            )
            gw = gee_water[valid_obs]
            nw = ng_water[valid_obs]
            inter = int(np.sum(gw & nw))
            union = int(np.sum(gw | nw))
            water_iou = round(float(inter / union), 5) if union > 0 else 1.0
            water_agree_pct = round(100.0 * float(np.mean(gw == nw)), 4)
        else:
            mndwi_mae = float("nan")
            mndwi_corr = float("nan")
            water_iou = float("nan")
            water_agree_pct = float("nan")

        # 30m DEM overlap
        ov30 = _read_overlap_windows(nogee_dem, ref_dem, bands=(1, 2))
        ng_elev = ov30["arrays_a"][1].astype(np.float64)
        ng_slope = ov30["arrays_a"][2].astype(np.float64)
        gee_elev = ov30["arrays_b"][1].astype(np.float64)
        gee_slope = ov30["arrays_b"][2].astype(np.float64)

        valid_elev = (
            np.isfinite(ng_elev)
            & np.isfinite(gee_elev)
            & (ng_elev > -9000.0)
            & (gee_elev > -9000.0)
        )
        dem_elev_mae = (
            round(float(np.mean(np.abs(ng_elev[valid_elev] - gee_elev[valid_elev]))), 4)
            if np.any(valid_elev)
            else float("nan")
        )
        valid_slope = (
            np.isfinite(ng_slope)
            & np.isfinite(gee_slope)
            & (ng_slope >= 0.0)
            & (gee_slope >= 0.0)
        )
        dem_slope_mae = (
            round(float(np.mean(np.abs(ng_slope[valid_slope] - gee_slope[valid_slope]))), 4)
            if np.any(valid_slope)
            else float("nan")
        )

        # Thresholds
        gee_m_t, gee_n_t = _read_thresh_csv(ref_cfg)
        ng_m_t, ng_n_t = _read_thresh_csv(nogee_cfg)

        # 50 m bankline nearest offsets (NoGEE vs GEE_Ref)
        lb_off = _sample_bank_offset_metrics(
            ext_res["nogee_lb_utm"], ext_res["gee_ref_lb_utm"], step_m=50.0
        )
        rb_off = _sample_bank_offset_metrics(
            ext_res["nogee_rb_utm"], ext_res["gee_ref_rb_utm"], step_m=50.0
        )

        ng_qa = ext_res["nogee_qa"]
        gr_qa = ext_res["gee_ref_qa"]

        qa_passed = bool(
            ng_qa["n_tentacles"] == 0
            and ng_qa["cross_bank_intersections"] == 0
            and ng_qa["is_simple"]
            and phase_x == 0.0
            and phase_y == 0.0
            and np.isfinite(water_iou)
            and water_iou >= 0.70
            and np.isfinite(mndwi_corr)
            and mndwi_corr >= 0.80
        )

        rows.append(
            {
                "reach_name": reach,
                "crs_epsg": int(ext_res["crs_epsg"]),
                "grid_phase_shift_x_m": phase_x,
                "grid_phase_shift_y_m": phase_y,
                "origin_delta_x_m": origin_dx,
                "origin_delta_y_m": origin_dy,
                "overlap_width_px": int(ov10["width"]),
                "overlap_height_px": int(ov10["height"]),
                "gee_missing_pct": gee_missing_pct,
                "nogee_missing_pct": nogee_missing_pct,
                "gee_mndwi_thresh": round(gee_m_t, 5) if np.isfinite(gee_m_t) else gee_m_t,
                "nogee_mndwi_thresh": round(ng_m_t, 5) if np.isfinite(ng_m_t) else ng_m_t,
                "gee_ndvi_thresh": round(gee_n_t, 5) if np.isfinite(gee_n_t) else gee_n_t,
                "nogee_ndvi_thresh": round(ng_n_t, 5) if np.isfinite(ng_n_t) else ng_n_t,
                "mndwi_mae": mndwi_mae,
                "mndwi_corr": mndwi_corr,
                "water_mask_iou": water_iou,
                "water_mask_agreement_pct": water_agree_pct,
                "dem_elev_mae_m": dem_elev_mae,
                "dem_slope_mae_deg": dem_slope_mae,
                "lb_offset_p50_m": lb_off["p50"],
                "lb_offset_p90_m": lb_off["p90"],
                "lb_offset_max_m": lb_off["max"],
                "rb_offset_p50_m": rb_off["p50"],
                "rb_offset_p90_m": rb_off["p90"],
                "rb_offset_max_m": rb_off["max"],
                "nogee_n_tentacles": int(ng_qa["n_tentacles"]),
                "nogee_cross_bank_intersections": int(ng_qa["cross_bank_intersections"]),
                "nogee_is_simple": bool(ng_qa["is_simple"]),
                "gee_ref_n_tentacles": int(gr_qa["n_tentacles"]),
                "gee_ref_cross_bank_intersections": int(gr_qa["cross_bank_intersections"]),
                "gee_ref_is_simple": bool(gr_qa["is_simple"]),
                "qa_gate_passed": qa_passed,
            }
        )

    df = pd.DataFrame(rows)
    os.makedirs(os.path.dirname(os.path.abspath(out_csv_path)), exist_ok=True)
    df.to_csv(out_csv_path, index=False)

    if copy_artifact_dir:
        os.makedirs(copy_artifact_dir, exist_ok=True)
        dst_csv = os.path.join(copy_artifact_dir, os.path.basename(out_csv_path))
        if os.path.abspath(dst_csv) != os.path.abspath(out_csv_path):
            shutil.copy2(out_csv_path, dst_csv)

    return df


def _plot_line_km(ax: Any, line: LineString, **kwargs: Any) -> None:
    """Plot a UTM Shapely LineString scaled in kilometers."""
    if line is None or line.is_empty:
        return
    xs, ys = line.xy
    ax.plot(np.asarray(xs) / 1000.0, np.asarray(ys) / 1000.0, **kwargs)


def render_parity_comparison_figure(
    reach_specs: Sequence[Dict[str, Any]],
    parity_df: Optional[pd.DataFrame] = None,
    out_png_path: str = DEFAULT_PARITY_FIG,
    copy_artifact_dir: Optional[str] = COORDINATOR_ARTIFACT_DIR,
) -> str:
    """
    Generate a 4-row x 3-col visual comparison figure:
      Col 1: GEE MNDWI + GEE Ref Left/Right banklines
      Col 2: No-GEE MNDWI + No-GEE Left/Right banklines
      Col 3: Pixel agreement / water difference map + both bankline pairs overlaid
    """
    n_rows = max(1, len(reach_specs))
    metrics_by_reach = (
        {row["reach_name"]: row for row in parity_df.to_dict("records")}
        if parity_df is not None and not parity_df.empty
        else {}
    )

    fig, axes = plt.subplots(
        n_rows, 3, figsize=(16.5, 4.4 * n_rows), squeeze=False
    )
    fig.patch.set_facecolor("white")
    last_mndwi_im = None

    # Agreement map classes:
    # 0 = Invalid / NoData (white)
    # 1 = Both Non-Water (light gray)
    # 2 = Both Water (deep river blue)
    # 3 = GEE-only Water (orange)
    # 4 = No-GEE-only Water (cyan)
    diff_cmap = ListedColormap(["#ffffff", "#efefef", "#1f4e78", "#e67e22", "#00bcd4"])

    for r_idx, spec in enumerate(reach_specs):
        reach = spec["reach_name"]
        bench = BENCHMARK_REACHES.get(reach, {})
        nogee_masks = spec["nogee_masks_tif"]
        ref_masks = spec.get("ref_masks_tif") or bench["ref_mask_path"]
        ext = spec["extraction_result"]
        row_m = metrics_by_reach.get(reach, {})

        ov10 = _read_overlap_windows(nogee_masks, ref_masks, bands=(1, 4, 10))
        gt_ov = ov10["overlap_gt"]
        h, w = ov10["height"], ov10["width"]
        stride = max(1, int(math.ceil(max(h, w) / 900.0)))

        ng_mndwi = ov10["arrays_a"][1][::stride, ::stride].astype(np.float32) / 10000.0
        ng_water = ov10["arrays_a"][4][::stride, ::stride] > 0
        ng_nobs = ov10["arrays_a"][10][::stride, ::stride] > 0

        gee_mndwi = ov10["arrays_b"][1][::stride, ::stride].astype(np.float32) / 10000.0
        gee_water = ov10["arrays_b"][4][::stride, ::stride] > 0
        gee_nobs = ov10["arrays_b"][10][::stride, ::stride] > 0

        ng_mndwi = np.where(ng_nobs, ng_mndwi, np.nan)
        gee_mndwi = np.where(gee_nobs, gee_mndwi, np.nan)

        diff_code = np.zeros_like(ng_water, dtype=np.uint8)
        both_valid = ng_nobs & gee_nobs
        diff_code[both_valid & (~gee_water) & (~ng_water)] = 1
        diff_code[both_valid & gee_water & ng_water] = 2
        diff_code[both_valid & gee_water & (~ng_water)] = 3
        diff_code[both_valid & (~gee_water) & ng_water] = 4

        xmin_km = gt_ov[0] / 1000.0
        xmax_km = (gt_ov[0] + w * gt_ov[1]) / 1000.0
        ymax_km = gt_ov[3] / 1000.0
        ymin_km = (gt_ov[3] + h * gt_ov[5]) / 1000.0
        extent = [xmin_km, xmax_km, ymin_km, ymax_km]

        ax0, ax1, ax2 = axes[r_idx]
        mndwi_cmap = plt.get_cmap("RdYlBu").copy()
        mndwi_cmap.set_bad("#f8f8f8")

        im0 = ax0.imshow(
            gee_mndwi, extent=extent, origin="upper", cmap=mndwi_cmap, vmin=-0.6, vmax=0.6
        )
        last_mndwi_im = im0
        _plot_line_km(ax0, ext["gee_ref_lb_utm"], color="#ff2a2a", lw=1.4, label="GEE LB")
        _plot_line_km(ax0, ext["gee_ref_rb_utm"], color="#111111", lw=1.4, label="GEE RB")
        ax0.set_title(
            f"{reach} | GEE MNDWI + GEE Ref Banks", fontsize=10, fontweight="bold"
        )
        ax0.set_ylabel(f"UTM Northing (km)\nEPSG:{ext['crs_epsg']}", fontsize=9)

        im1 = ax1.imshow(
            ng_mndwi, extent=extent, origin="upper", cmap=mndwi_cmap, vmin=-0.6, vmax=0.6
        )
        _plot_line_km(ax1, ext["nogee_lb_utm"], color="#ff2a2a", lw=1.4, label="No-GEE LB")
        _plot_line_km(ax1, ext["nogee_rb_utm"], color="#111111", lw=1.4, label="No-GEE RB")
        r_str = (
            f"r={row_m.get('mndwi_corr', float('nan')):.3f}, "
            f"IoU={row_m.get('water_mask_iou', float('nan')):.3f}"
            if row_m
            else ""
        )
        ax1.set_title(f"{reach} | No-GEE MNDWI + Banks ({r_str})", fontsize=10, fontweight="bold")

        ax2.imshow(
            diff_code, extent=extent, origin="upper", cmap=diff_cmap, vmin=0, vmax=4, interpolation="nearest"
        )
        _plot_line_km(ax2, ext["gee_ref_lb_utm"], color="#d62728", lw=1.2, ls="--", alpha=0.9)
        _plot_line_km(ax2, ext["gee_ref_rb_utm"], color="#222222", lw=1.2, ls="--", alpha=0.9)
        _plot_line_km(ax2, ext["nogee_lb_utm"], color="#ff00aa", lw=1.3, ls="-", alpha=0.95)
        _plot_line_km(ax2, ext["nogee_rb_utm"], color="#006622", lw=1.3, ls="-", alpha=0.95)

        if row_m:
            qa_txt = "PASS" if row_m.get("qa_gate_passed") else "FAIL"
            sub = (
                f"Agree={row_m.get('water_mask_agreement_pct', 0):.1f}% | "
                f"LB/RB P50={row_m.get('lb_offset_p50_m', 0):.1f}/{row_m.get('rb_offset_p50_m', 0):.1f}m | "
                f"QA={qa_txt}"
            )
        else:
            sub = "Agreement + Overlay"
        ax2.set_title(sub, fontsize=10, fontweight="bold")

        for ax in (ax0, ax1, ax2):
            ax.set_aspect("equal", adjustable="box")
            ax.tick_params(labelsize=8)
            if r_idx == n_rows - 1:
                ax.set_xlabel("UTM Easting (km)", fontsize=9)

    legend_handles = [
        Patch(facecolor="#1f4e78", edgecolor="none", label="Both Water"),
        Patch(facecolor="#e67e22", edgecolor="none", label="GEE-Only Water"),
        Patch(facecolor="#00bcd4", edgecolor="none", label="No-GEE-Only Water"),
        Patch(facecolor="#efefef", edgecolor="#cccccc", label="Both Non-Water"),
        Line2D([0], [0], color="#d62728", lw=1.3, ls="--", label="GEE Ref LB / RB (black dashed)"),
        Line2D([0], [0], color="#ff00aa", lw=1.4, ls="-", label="No-GEE LB (green=RB)"),
    ]
    fig.subplots_adjust(left=0.06, right=0.985, top=0.945, bottom=0.095, wspace=0.16, hspace=0.24)
    if last_mndwi_im is not None:
        cax = fig.add_axes([0.08, 0.036, 0.34, 0.011])
        cbar = fig.colorbar(last_mndwi_im, cax=cax, orientation="horizontal")
        cbar.set_label("MNDWI (dimensionless)", fontsize=9, fontweight="bold")
        cbar.ax.tick_params(labelsize=8)
    fig.legend(
        handles=legend_handles,
        loc="lower center",
        ncol=2,
        frameon=True,
        fontsize=8.5,
        bbox_to_anchor=(0.73, 0.012),
    )
    fig.suptitle(
        "No-GEE (STAC Sentinel-2 + Water-Seeded Otsu + Copernicus DEM) vs GEE Reference Parity",
        fontsize=13,
        fontweight="bold",
        y=0.982,
    )

    os.makedirs(os.path.dirname(os.path.abspath(out_png_path)), exist_ok=True)
    fig.savefig(out_png_path, dpi=220)
    plt.close(fig)

    if copy_artifact_dir:
        os.makedirs(copy_artifact_dir, exist_ok=True)
        dst_png = os.path.join(copy_artifact_dir, os.path.basename(out_png_path))
        if os.path.abspath(dst_png) != os.path.abspath(out_png_path):
            shutil.copy2(out_png_path, dst_png)

    return out_png_path
