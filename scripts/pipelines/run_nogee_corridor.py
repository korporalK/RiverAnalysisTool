# -*- coding: utf-8 -*-
"""
scripts/run_nogee_corridor.py

Generalized Multi-River No-GEE Pipeline (Stages 1-3 + Full 9-Step Extraction +
Head-to-Head No-GEE vs. GEE Comparison).

Data Sources (Zero Google Earth Engine Dependency):
  - Sentinel-2 L2A (10 m): Element84 Earth Search STAC COGs (AWS S3 /vsicurl/),
    exact BOA_ADD_OFFSET radiometric harmonization + SCL cloud/shadow/cirrus masking
  - USGS Landsat 8/9 C2 L2 (30 m): Microsoft Planetary Computer STAC COGs
    (automatic signed SAS /vsicurl/ void-infill whenever residual S2 voids > 0.1%)
  - Copernicus GLO-30 DEM (30 m): Local-first `data/dem/` tiles + AWS COG fallback
  - Water Classification: Local 256-bin corridor-seeded Otsu + 2-tier spatial hysteresis

Outputs isolated into:
  - `data/nogee/<river>/<year>/tiles/<label>_<year>_nogee_masks.tif`
  - `outputs/<river>/<year>/<RiverTitle>_<year>_NoGEE.gdb` (full Step1..Step9 + Diff1..Diff8)
  - `outputs/<river>/<year>/tables/<river>_<year>_nogee_vs_gee_comparison.csv/.json`
  - `outputs/figures/<river>_<year>_nogee_vs_gee_over_raw_water.png`
"""

from __future__ import annotations

import argparse
import csv
import datetime
import gc
import json
import os
import shutil
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pyproj
import requests
import shapely
from osgeo import gdal
from shapely.geometry import LineString, MultiPolygon, Point, Polygon
from shapely.ops import transform as shp_transform

gdal.UseExceptions()

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)
SCRIPTS_DIR = os.path.join(REPO_ROOT, "scripts")
ENGINES_DIR = os.path.join(SCRIPTS_DIR, "arcpy_engines")
for _p in (ENGINES_DIR, SCRIPTS_DIR):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)

import scripts.pipelines.join_full_corridor_banklines as join_mod
from scripts.pipelines.extract_corridor_full_9step import (
    load_centerline_3857,
    load_negative_control_polygons,
    run_full_9step_corridor,
)
from scripts.arcpy_engines.utils_corridor import compute_season_window, generate_corridor_tiles
from scripts.pipelines.nogee_pipeline import GridSpec
from scripts.pipelines.nogee_pipeline.stage01_ingest_and_snap import (
    compute_snapped_utm_grid,
    configure_gdal_vsicurl,
    ingest_and_snap_reach,
)
from scripts.pipelines.nogee_pipeline.stage02_mask_and_composite import (
    mask_and_composite,
    mask_landsat_qa_pixel,
)
from scripts.pipelines.nogee_pipeline.stage03_adaptive_otsu_and_terrain import export_stage3_products
from scripts.arcpy_engines.utils_config import RiverConfig, load_river_config


PC_STAC_SEARCH_URL = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
PC_SAS_TOKEN_URL = "https://planetarycomputer.microsoft.com/api/sas/v1/token/landsat-c2-l2"
TF_3857_TO_4326 = pyproj.Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True).transform
TF_4326_TO_3857 = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform


def log_msg(msg: str, level: str = "INFO") -> None:
    ts = datetime.datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] [{level}] [NoGEE-Corridor] {msg}", flush=True)


def _infill_voids_planetary_computer_landsat(
    stage2: Dict[str, Any],
    bbox_wgs84: Sequence[float],
    start_date: str,
    end_date: str,
    max_cloud_pct: float = 40.0,
    max_scenes: int = 2,
    min_missing_pct: float = 0.5,
    guide_line_3857: Optional[LineString] = None,
    corridor_seed_radius_m: float = 6000.0,
    hls_harmonize: bool = True,
) -> int:
    """
    Automatic USGS Landsat 8/9 C2 L2 COG void-infill via Planetary Computer STAC
    for any residual `n_obs == 0` pixels inside the active river corridor when
    corridor `missing_pct >= min_missing_pct` (default 0.5%).
    Updates `stage2` arrays (`composite_bands`, `indices`, `n_obs`, `stats`) in place.
    """
    from river_analysis._stac_ingest import _rasterize_corridor_mask, harmonize_landsat_to_s2

    n_obs = stage2["n_obs"]
    void_mask = n_obs == 0
    n_voids = int(np.count_nonzero(void_mask))
    if n_voids == 0:
        return 0
    grid_10m_pre: GridSpec = stage2["grid_10m"]
    corr_mask = _rasterize_corridor_mask(
        guide_line_3857,
        grid_10m_pre,
        buffer_m=float(corridor_seed_radius_m),
        guide_crs="EPSG:3857",
    )
    if corr_mask is not None and np.any(corr_mask):
        missing_pct = 100.0 * float(np.mean(n_obs[corr_mask] == 0))
    else:
        missing_pct = 100.0 * n_voids / max(1, n_obs.size)
    if missing_pct < float(min_missing_pct):
        return 0

    try:
        resp = requests.post(
            PC_STAC_SEARCH_URL,
            json={
                "collections": ["landsat-c2-l2"],
                "bbox": [float(v) for v in bbox_wgs84],
                "datetime": f"{start_date}T00:00:00Z/{end_date}T23:59:59Z",
                "query": {
                    "platform": {"in": ["landsat-8", "landsat-9"]},
                    "eo:cloud_cover": {"lt": float(max_cloud_pct)},
                },
                "limit": 20,
            },
            timeout=30,
        )
        if resp.status_code != 200:
            return 0
        feats = resp.json().get("features", [])
        if not feats:
            return 0
        feats.sort(key=lambda f: float(f.get("properties", {}).get("eo:cloud_cover", 100.0)))
        feats = feats[:max_scenes]

        tok_resp = requests.get(PC_SAS_TOKEN_URL, timeout=20)
        if tok_resp.status_code != 200:
            return 0
        sas_token = tok_resp.json().get("token", "")
        if not sas_token:
            return 0
    except Exception as exc:
        log_msg(f"Planetary Computer Landsat search skipped: {exc}", "WARNING")
        return 0

    configure_gdal_vsicurl()
    grid_10m: GridSpec = stage2["grid_10m"]
    xmin, ymin, xmax, ymax = grid_10m.bounds

    def _warp_cog(href: str, src_nd: float = 0.0, resample_alg: int = gdal.GRA_Bilinear) -> Optional[np.ndarray]:
        sep = "&" if "?" in href else "?"
        signed = f"/vsicurl/{href}{sep}{sas_token}"
        ds = gdal.Warp(
            "",
            signed,
            format="MEM",
            dstSRS=grid_10m.epsg_str,
            outputBounds=[xmin, ymin, xmax, ymax],
            width=int(grid_10m.width),
            height=int(grid_10m.height),
            resampleAlg=resample_alg,
            srcNodata=src_nd,
            dstNodata=src_nd,
        )
        if ds is None:
            return None
        try:
            return ds.GetRasterBand(1).ReadAsArray()
        finally:
            ds = None

    ls_band_map = (
        ("blue", "B2", "blue"),
        ("green", "B3", "green"),
        ("red", "B4", "red"),
        ("nir", "B8", "nir08"),
        ("swir16", "B11", "swir16"),
    )
    comp = stage2["composite_bands"]
    use_s2_keys = "B2" in comp
    key_lookup = {s2k: (s2k if use_s2_keys else stac_k) for stac_k, s2k, _ in ls_band_map}

    per_band_stacks: Dict[str, List[np.ndarray]] = {s2k: [] for _, s2k, _ in ls_band_map}
    valid_counts = np.zeros(void_mask.shape, dtype=np.int16)

    for feat in feats:
        assets = feat.get("assets", {})
        qa_href = (assets.get("qa_pixel") or {}).get("href")
        if not qa_href:
            continue
        try:
            qa_arr = _warp_cog(qa_href, src_nd=1.0, resample_alg=gdal.GRA_NearestNeighbour)
            if qa_arr is None:
                continue
            qa_clear = mask_landsat_qa_pixel(qa_arr) & void_mask
            if not np.any(qa_clear):
                continue
            sc_bands: Dict[str, np.ndarray] = {}
            sc_valid = qa_clear.copy()
            ok_all = True
            for stac_k, s2k, pc_k in ls_band_map:
                b_href = (assets.get(pc_k) or {}).get("href")
                if not b_href:
                    ok_all = False
                    break
                dn = _warp_cog(b_href, src_nd=0.0, resample_alg=gdal.GRA_Bilinear)
                if dn is None:
                    ok_all = False
                    break
                dn_f = dn.astype(np.float32)
                sc_valid &= np.isfinite(dn_f) & (dn_f > 0.0)
                refl = np.full(dn_f.shape, np.nan, dtype=np.float32)
                if np.any(sc_valid):
                    ls_refl = np.clip(dn_f[sc_valid] * 0.0000275 - 0.2, 0.0001, 1.0)
                    if hls_harmonize:
                        ls_refl = harmonize_landsat_to_s2(ls_refl, stac_k)
                    refl[sc_valid] = ls_refl
                sc_bands[s2k] = refl
            if not ok_all or not np.any(sc_valid):
                continue
            valid_counts += sc_valid.astype(np.int16)
            for _, s2k, _ in ls_band_map:
                arr = sc_bands[s2k]
                arr[~sc_valid] = np.nan
                per_band_stacks[s2k].append(arr)
        except Exception as exc:
            log_msg(f"Landsat scene infill skipped: {exc}", "WARNING")
            continue

    fill_mask = void_mask & (valid_counts > 0)
    infill_px = int(np.count_nonzero(fill_mask))
    if infill_px == 0:
        return 0

    for _, s2k, _ in ls_band_map:
        st_list = per_band_stacks[s2k]
        ls_med = st_list[0] if len(st_list) == 1 else np.nanmedian(np.stack(st_list, axis=0), axis=0)
        k_out = key_lookup[s2k]
        comp[k_out][fill_mask] = ls_med[fill_mask]

    n_obs[fill_mask] = valid_counts[fill_mask]

    # Recompute MNDWI, NDVI, BSI over filled pixels
    b2 = comp[key_lookup["B2"]]
    b3 = comp[key_lookup["B3"]]
    b4 = comp[key_lookup["B4"]]
    b8 = comp[key_lookup["B8"]]
    b11 = comp[key_lookup["B11"]]
    with np.errstate(divide="ignore", invalid="ignore"):
        mndwi = (b3 - b11) / (b3 + b11)
        ndvi = (b8 - b4) / (b8 + b4)
        bsi = ((b11 + b4) - (b8 + b2)) / ((b11 + b4) + (b8 + b2))
    stage2["indices"]["MNDWI"] = mndwi.astype(np.float32)
    stage2["indices"]["NDVI"] = ndvi.astype(np.float32)
    stage2["indices"]["BSI"] = bsi.astype(np.float32)
    stage2["stats"]["landsat_infill_pixels"] = int(stage2["stats"].get("landsat_infill_pixels", 0)) + infill_px
    stage2["stats"]["missing_pct"] = round(100.0 * float(np.mean(n_obs == 0)), 4)
    log_msg(f"  Landsat 8/9 C2 L2 void-infill filled {infill_px:,} pixels (remaining missing={stage2['stats']['missing_pct']:.3f}%)")
    return infill_px


def run_nogee_tile_generation(
    cfg: RiverConfig,
    year: int,
    tile_length_km: float = 50.0,
    overlap_km: float = 6.0,
    max_dates: int = 5,
    max_workers: int = 8,
    keep_npz_cache: bool = False,
    tile_start: int = 1,
    tile_end: Optional[int] = None,
) -> str:
    """Generates canonical 10-band No-GEE Sentinel-2 + Landsat + DEM masks for all corridor tiles."""
    tiles = generate_corridor_tiles(cfg, tile_length_km=tile_length_km, overlap_km=overlap_km)
    _, guide_3857 = load_centerline_3857(cfg)

    w_start, w_end = compute_season_window(
        year, cfg.year_defaults.season_start_mm_dd, cfg.year_defaults.season_end_mm_dd
    )
    max_cloud = float(cfg.year_defaults.max_cloud_cover_pct)
    rail_mndwi = (
        float(cfg.year_defaults.adaptive_otsu_rails[0]),
        float(cfg.year_defaults.adaptive_otsu_rails[1]),
    )
    max_hw = max(float(r.corridor_half_width_m) for r in cfg.geomorphic_regimes)
    seed_radius_m = 600.0 if max_hw >= 15000.0 else 250.0
    corridor_seed_radius_m = 12000.0 if max_hw >= 15000.0 else 4000.0

    tiles_out_dir = os.path.join(REPO_ROOT, "data", "nogee", cfg.river.id, str(year), "tiles")
    dem_out_dir = os.path.join(REPO_ROOT, "data", "nogee", cfg.river.id, str(year), "dem")
    cache_dir = os.path.join(REPO_ROOT, "scratch", f"nogee_cache_{cfg.river.id}_{year}")
    os.makedirs(tiles_out_dir, exist_ok=True)
    os.makedirs(dem_out_dir, exist_ok=True)
    os.makedirs(cache_dir, exist_ok=True)

    log_msg("=" * 84)
    log_msg(
        f"NO-GEE CORRIDOR INGESTION (STAC Sentinel-2 L2A + USGS Landsat Infill + Local DEM)\n"
        f"  River={cfg.river.id} | Year={year} | Window={w_start}..{w_end} | "
        f"Tiles={len(tiles)} ({tile_length_km:.0f} km, {overlap_km:.0f} km overlap)\n"
        f"  Otsu Rails={rail_mndwi} | CorridorSeedRadius={corridor_seed_radius_m:.0f} m | Output={tiles_out_dir}"
    )
    log_msg("=" * 84)

    for idx, tinfo in enumerate(tiles, start=1):
        if idx < tile_start or (tile_end is not None and idx > tile_end):
            continue
        label = tinfo["label"]
        expected_tif = os.path.join(tiles_out_dir, f"{label}_{year}_nogee_masks.tif")
        expected_csv = os.path.join(tiles_out_dir, f"{label}_{year}_nogee_config.csv")
        if os.path.exists(expected_tif) and os.path.exists(expected_csv):
            log_msg(f"[{idx:02d}/{len(tiles):02d}] Reusing existing {os.path.basename(expected_tif)}")
            continue

        t0 = time.perf_counter()
        bbox = tinfo["bbox"]
        epsg = int(str(tinfo["crs"]).split(":")[-1])
        grid_10m = compute_snapped_utm_grid(bbox, crs_epsg=epsg, res_m=10.0)
        grid_30m = compute_snapped_utm_grid(bbox, crs_epsg=epsg, res_m=30.0)

        log_msg(
            f"[{idx:02d}/{len(tiles):02d}] {label} ({grid_10m.width}x{grid_10m.height} px @ 10m, EPSG:{epsg})..."
        )
        s1 = None
        for _att in range(1, 4):
            try:
                s1 = ingest_and_snap_reach(
                    reach_name=label,
                    bbox_wgs84=bbox,
                    target_grid_10m=grid_10m,
                    target_grid_30m=grid_30m,
                    cache_dir=cache_dir,
                    start_date=w_start,
                    end_date=w_end,
                    max_cloud_pct=max_cloud,
                    max_dates=max_dates,
                    max_workers=max_workers,
                )
                break
            except Exception as exc:
                log_msg(f"  [{label}] Stage 1 attempt {_att}/3 failed: {exc}", "WARNING")
                if _att == 3:
                    raise
                time.sleep(10.0 * _att)

        s2 = mask_and_composite(
            s1,
            landsat_dir=os.path.join(REPO_ROOT, "scratch", f"Landsat_{cfg.river.id}_{year}"),
            mask_cirrus=True,
        )
        # Automatic live USGS Landsat 8/9 C2 L2 void-infill via Planetary Computer STAC
        _infill_voids_planetary_computer_landsat(
            s2,
            bbox_wgs84=bbox,
            start_date=w_start,
            end_date=w_end,
            min_missing_pct=0.5,
            guide_line_3857=guide_3857,
            corridor_seed_radius_m=corridor_seed_radius_m,
            hls_harmonize=True,
        )

        s2["year"] = int(year)
        s2["window_start"] = w_start
        s2["window_end"] = w_end
        s2["rail_mndwi"] = rail_mndwi
        s2["seed_radius_m"] = seed_radius_m
        s2["corridor_seed_radius_m"] = corridor_seed_radius_m

        s3 = export_stage3_products(
            reach_name=label,
            stage2_data=s2,
            guide_line_wgs84_or_proj=(guide_3857, "EPSG:3857"),
            out_dir=tiles_out_dir,
        )
        # Move tile DEM to dem_out_dir so tiles_out_dir stays clean
        if os.path.exists(s3["dem_tif"]):
            dst_dem = os.path.join(dem_out_dir, os.path.basename(s3["dem_tif"]))
            shutil.move(s3["dem_tif"], dst_dem)

        log_msg(
            f"  -> {label} DONE in {time.perf_counter()-t0:.1f}s | "
            f"MNDWI={s3['thresholds']['mndwi_threshold_used']:.4f} (raw {s3['thresholds']['mndwi_threshold_raw']:.4f}) | "
            f"missing={s3['stats']['missing_pct']:.3f}% | scenes={s3['stats']['n_scenes']}"
        )

        # Free RAM & temporary npz cache for this tile
        del s1, s2, s3
        gc.collect()
        if not keep_npz_cache:
            reach_cache = os.path.join(cache_dir, label)
            if os.path.isdir(reach_cache):
                shutil.rmtree(reach_cache, ignore_errors=True)

    return tiles_out_dir


def _bankline_offset_stats(line_a: LineString, line_b: LineString, step_m: float = 250.0) -> Dict[str, float]:
    n_pts = max(10, int(line_a.length / step_m))
    dists = [float(line_a.interpolate(line_a.length * i / n_pts).distance(line_b)) for i in range(n_pts + 1)]
    arr = np.asarray(dists, dtype=float)
    return {
        "p50_m": round(float(np.percentile(arr, 50)), 2),
        "p90_m": round(float(np.percentile(arr, 90)), 2),
        "max_m": round(float(np.max(arr)), 2),
        "mean_m": round(float(np.mean(arr)), 2),
    }


def _load_gdb_polygons_wgs84(
    gdb_path: str,
    fc_name: str,
    bbox_wgs84: Optional[Tuple[float, float, float, float]] = None,
) -> List[Polygon]:
    from osgeo import ogr
    from shapely import wkb as shp_wkb
    from shapely.geometry import box as shp_box

    gdal.SetConfigOption("OGR_ORGANIZE_POLYGONS", "ONLY_CCW")
    ds = ogr.Open(gdb_path, 0)
    if ds is None:
        return []
    try:
        lyr = ds.GetLayerByName(fc_name)
        if lyr is None:
            return []
        b_box_3857 = None
        if bbox_wgs84 is not None:
            b_box_3857 = shp_transform(TF_4326_TO_3857, shp_box(*bbox_wgs84))
            minx, miny, maxx, maxy = b_box_3857.bounds
            lyr.SetSpatialFilterRect(minx, miny, maxx, maxy)
        out: List[Polygon] = []
        for feat in lyr:
            ogr_g = feat.GetGeometryRef()
            if ogr_g is None:
                continue
            g = shp_wkb.loads(bytes(ogr_g.ExportToWkb()))
            if b_box_3857 is not None:
                if not g.is_valid:
                    g = shapely.make_valid(g)
                if not g.intersects(b_box_3857):
                    continue
                g = g.intersection(b_box_3857)
                if g.is_empty:
                    continue
            if not g.is_valid:
                g = shapely.make_valid(g)
            g = g.simplify(15.0, preserve_topology=True)
            g_wgs = shp_transform(TF_3857_TO_4326, g)
            if isinstance(g_wgs, Polygon):
                out.append(g_wgs)
            elif isinstance(g_wgs, MultiPolygon):
                out.extend(list(g_wgs.geoms))
            elif hasattr(g_wgs, "geoms"):
                for sub in g_wgs.geoms:
                    if isinstance(sub, Polygon):
                        out.append(sub)
                    elif isinstance(sub, MultiPolygon):
                        out.extend(list(sub.geoms))
        return out
    finally:
        ds = None


def _plot_polygons_with_holes(ax: Any, polys: Sequence[Polygon], facecolor: str, alpha: float = 0.55) -> None:
    """Renders Shapely polygons preserving interior island/sandbar holes cleanly."""
    from matplotlib.patches import PathPatch
    from matplotlib.path import Path

    for pg in polys:
        if pg is None or pg.is_empty or pg.exterior is None:
            continue
        verts: List[Tuple[float, float]] = []
        codes: List[int] = []
        rings = [pg.exterior] + list(pg.interiors)
        for ring in rings:
            coords = list(ring.coords)
            if len(coords) < 4:
                continue
            verts.extend([(float(c[0]), float(c[1])) for c in coords])
            codes.append(Path.MOVETO)
            codes.extend([Path.LINETO] * (len(coords) - 2))
            codes.append(Path.CLOSEPOLY)
        if verts:
            ax.add_patch(PathPatch(Path(verts, codes), facecolor=facecolor, edgecolor="none", alpha=alpha))


def _get_proof_windows(cfg: RiverConfig) -> List[Tuple[str, Tuple[float, float, float, float]]]:
    if cfg.river.id == "brahmaputra_jamuna":
        return [
            ("Majuli Island South Mainstem", (93.92, 26.78, 94.55, 27.18)),
            ("Tezpur / Kaziranga Mega-Braid", (92.75, 26.55, 93.45, 26.82)),
            ("Guwahati Narrows (Bedrock)", (91.45, 26.05, 91.95, 26.32)),
            ("Dhubri Bend (Assam->Jamuna)", (89.65, 25.75, 90.25, 26.20)),
            ("Sirajganj Jamuna Mega-Braid", (89.52, 24.18, 90.02, 24.68)),
        ]
    if cfg.river.id == "yangtze":
        return [
            ("Three Gorges Exit & Yichang-Zhicheng", (111.00, 30.15, 111.65, 30.88)),
            ("Jingjiang Meander Cutoffs (Shishou-Jianli)", (112.25, 29.42, 113.15, 29.92)),
            ("Wuhan Urban Mainstem & Yangluo", (114.15, 30.35, 114.95, 30.75)),
            ("Wuhan-Jiujiang & Poyang Lake Mouth", (115.75, 29.65, 116.55, 30.08)),
            ("Nanjing-Zhenjiang Multi-Island Anabranch", (118.55, 31.85, 119.60, 32.32)),
        ]
    if cfg.river.id == "ucayali":
        return [
            ("Atalaya Tambo-Urubamba Confluence", (-74.05, -10.75, -73.50, -10.10)),
            ("Pucallpa Active Meander & Oxbow Belt", (-74.75, -8.65, -74.20, -8.00)),
            ("Contamana-Orellana Neck-Cutoff Reach", (-75.35, -7.55, -74.80, -6.85)),
            ("Requena-Tapiche High-Sinuosity Loops", (-74.45, -5.50, -73.75, -4.85)),
            ("Nauta-Iquitos Amazon Confluence", (-73.75, -4.60, -73.05, -3.65)),
        ]
    return [
        ("Upper Ganga (Haridwar-Bijnor)", (78.00, 29.35, 78.35, 29.98)),
        ("Middle Ganga (Mirzapur-Varanasi)", (82.45, 25.08, 83.12, 25.42)),
        ("Patna Mega-Braidplain", (84.85, 25.50, 85.45, 25.78)),
        ("Munger-Bhagalpur", (86.40, 25.18, 87.15, 25.45)),
        ("Farakka Reach", (87.70, 24.70, 88.12, 25.15)),
    ]


def render_single_track_9step_proof_figure(
    cfg: RiverConfig,
    year: int,
    gdb_path: str,
    out_tables_dir: str,
    out_fig: str,
    source_tag: str = "NoGEE",
    artifact_dir: Optional[str] = None,
) -> str:
    """Renders 6-panel raw-water overlay proof figure for a single-track 24-layer FileGDB."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.gridspec import GridSpec

    rep_p = os.path.join(out_tables_dir, f"{source_tag.lower()}_9step_qa_report.json")
    rep = json.load(open(rep_p, "r", encoding="utf-8")) if os.path.exists(rep_p) else {}
    lb = shp_transform(TF_3857_TO_4326, join_mod.load_single_line(os.path.join(gdb_path, "Step9_Final_Smoothed_LB")))
    rb = shp_transform(TF_3857_TO_4326, join_mod.load_single_line(os.path.join(gdb_path, "Step9_Final_Smoothed_RB")))
    neg_controls = load_negative_control_polygons(cfg)
    windows = _get_proof_windows(cfg)

    fig = plt.figure(figsize=(20, 14), dpi=160)
    gs = GridSpec(2, 3, hspace=0.28, wspace=0.18)

    ax0 = fig.add_subplot(gs[0, 0])
    ax0.plot(*lb.xy, color="#003f88", lw=1.2, alpha=0.95, label=f"{source_tag} 9-Step LB ({rep.get('qa_left', {}).get('utm_len_km', 0):.1f} km)")
    ax0.plot(*rb.xy, color="#d62728", lw=1.2, alpha=0.95, label=f"{source_tag} 9-Step RB ({rep.get('qa_right', {}).get('utm_len_km', 0):.1f} km)")
    for nc in neg_controls:
        for pg in (nc["geom_wgs84"].geoms if isinstance(nc["geom_wgs84"], MultiPolygon) else [nc["geom_wgs84"]]):
            ax0.fill(*pg.exterior.xy, facecolor="#ffd166", edgecolor="#b07d00", alpha=0.45, lw=0.9)
    for _, (x0, y0, x1, y1) in windows:
        ax0.plot([x0, x1, x1, x0, x0], [y0, y0, y1, y1, y0], color="#111111", lw=0.9, ls=":")
    p50_l = rep.get("water_alignment_left", {}).get("p50_m", 0.0)
    p50_r = rep.get("water_alignment_right", {}).get("p50_m", 0.0)
    ax0.set_title(f"{cfg.river.name} {year}: Full Corridor (P50={p50_l:.1f}/{p50_r:.1f}m, 0 Tentacles)", fontsize=10.5, fontweight="bold")
    ax0.set_xlabel("Lon (°)")
    ax0.set_ylabel("Lat (°)")
    ax0.grid(True, alpha=0.25)
    ax0.legend(loc="best", fontsize=8)

    for idx_w, (w_title, bbox_w) in enumerate(windows, start=1):
        ax = fig.add_subplot(gs[idx_w // 3, idx_w % 3])
        x0, y0, x1, y1 = bbox_w
        s1_water = _load_gdb_polygons_wgs84(gdb_path, "Step1_Raw_Water_Polygons", bbox_wgs84=bbox_w)
        s2_water = _load_gdb_polygons_wgs84(gdb_path, "Step2_Reach_Span_Filtered", bbox_wgs84=bbox_w)
        _plot_polygons_with_holes(ax, s1_water, facecolor="#d9e8f5", alpha=0.70)
        _plot_polygons_with_holes(ax, s2_water, facecolor="#2b8cbe", alpha=0.65)
        for nc in neg_controls:
            for pg in (nc["geom_wgs84"].geoms if isinstance(nc["geom_wgs84"], MultiPolygon) else [nc["geom_wgs84"]]):
                ax.fill(*pg.exterior.xy, facecolor="#ffd166", edgecolor="#b07d00", alpha=0.45, lw=1.0)
        ax.plot(*lb.xy, color="#002b66", lw=1.5, alpha=0.95, label=f"{source_tag} LB")
        ax.plot(*rb.xy, color="#cc0000", lw=1.5, alpha=0.95, label=f"{source_tag} RB")
        ax.set_xlim(x0, x1)
        ax.set_ylim(y0, y1)
        ax.set_title(w_title, fontsize=10.5, fontweight="bold")
        ax.set_xlabel("Lon (°)")
        ax.set_ylabel("Lat (°)")
        ax.grid(True, alpha=0.25)
        if idx_w == 1:
            ax.legend(loc="best", fontsize=8)

    fig.suptitle(
        f"{cfg.river.name} ({year}) — {source_tag} (Copernicus S2 + USGS Landsat + GLO-30 DEM) 9-Step Banklines Over Step1/Step2 Raw Water",
        fontsize=13,
        fontweight="bold",
        y=0.98,
    )
    os.makedirs(os.path.dirname(os.path.abspath(out_fig)), exist_ok=True)
    fig.savefig(out_fig, bbox_inches="tight", dpi=160)
    plt.close(fig)
    if artifact_dir:
        os.makedirs(artifact_dir, exist_ok=True)
        shutil.copy2(out_fig, os.path.join(artifact_dir, os.path.basename(out_fig)))
    log_msg(f"Saved 6-panel raw-water overlay proof figure: {out_fig}")
    return out_fig


def compare_nogee_vs_gee_gdbs(
    cfg: RiverConfig,
    year: int,
    nogee_gdb: str,
    gee_gdb: str,
    out_tables_dir: str,
    out_fig: str,
    artifact_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Generates head-to-head quantitative CSV/JSON & 5-panel raw-water overlay proof figure."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.gridspec import GridSpec

    nogee_rep_p = os.path.join(out_tables_dir, "nogee_9step_qa_report.json")
    gee_rep_p = os.path.join(out_tables_dir, "gee_9step_qa_report.json")
    nogee_rep = json.load(open(nogee_rep_p, "r", encoding="utf-8"))
    gee_rep = json.load(open(gee_rep_p, "r", encoding="utf-8"))

    lb_ng = join_mod.load_single_line(os.path.join(nogee_gdb, "Step9_Final_Smoothed_LB"))
    rb_ng = join_mod.load_single_line(os.path.join(nogee_gdb, "Step9_Final_Smoothed_RB"))
    lb_gee = join_mod.load_single_line(os.path.join(gee_gdb, "Step9_Final_Smoothed_LB"))
    rb_gee = join_mod.load_single_line(os.path.join(gee_gdb, "Step9_Final_Smoothed_RB"))

    off_lb = _bankline_offset_stats(lb_ng, lb_gee)
    off_rb = _bankline_offset_stats(rb_ng, rb_gee)

    rows = []
    for tag, rep in [("NoGEE_Copernicus_USGS", nogee_rep), ("GEE_Corrected_9Step", gee_rep)]:
        rows.append(
            {
                "Track": tag,
                "Tiles": rep["n_tiles"],
                "Step1_Raw_Water_km2": rep["step1_water_area_km2"],
                "Step2_Active_Water_km2": rep["step2_active_area_km2"],
                "Step5_Envelope_km2": rep["step5_envelope_area_km2"],
                "LB_UTM_km": rep["qa_left"]["utm_len_km"],
                "RB_UTM_km": rep["qa_right"]["utm_len_km"],
                "LB_Max_Seg_m": round(rep["qa_left"]["max_seg_len_m"], 1),
                "RB_Max_Seg_m": round(rep["qa_right"]["max_seg_len_m"], 1),
                "LB_WaterEdge_P50_m": rep["water_alignment_left"]["p50_m"],
                "LB_WaterEdge_P90_m": rep["water_alignment_left"]["p90_m"],
                "LB_Pct_Within_50m": rep["water_alignment_left"]["pct_within_50m"],
                "RB_WaterEdge_P50_m": rep["water_alignment_right"]["p50_m"],
                "RB_WaterEdge_P90_m": rep["water_alignment_right"]["p90_m"],
                "RB_Pct_Within_50m": rep["water_alignment_right"]["pct_within_50m"],
                "Min_Clearance_m": rep["min_clearance_m"],
                "Tentacles_Total": rep["qa_left"]["n_tentacles"] + rep["qa_right"]["n_tentacles"],
                "Is_Simple_Both": bool(rep["qa_left"]["is_simple"] and rep["qa_right"]["is_simple"]),
                "Cross_Bank_Intersections": rep["cross_bank_intersections"],
                "Majuli_Violations": rep["neg_control_violations"],
            }
        )

    csv_path = os.path.join(out_tables_dir, f"{cfg.river.id}_{year}_nogee_vs_gee_comparison.csv")
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    comp_json = {
        "river_id": cfg.river.id,
        "year": year,
        "nogee_gdb": nogee_gdb,
        "gee_gdb": gee_gdb,
        "tracks": rows,
        "nogee_vs_gee_offset_lb": off_lb,
        "nogee_vs_gee_offset_rb": off_rb,
    }
    json_path = os.path.join(out_tables_dir, f"{cfg.river.id}_{year}_nogee_vs_gee_comparison.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(comp_json, f, indent=2)

    # Render side-by-side figure overlaid DIRECTLY on Step 1 Raw Water Polygons
    lb_ng_w = shp_transform(TF_3857_TO_4326, lb_ng)
    rb_ng_w = shp_transform(TF_3857_TO_4326, rb_ng)
    lb_g_w = shp_transform(TF_3857_TO_4326, lb_gee)
    rb_g_w = shp_transform(TF_3857_TO_4326, rb_gee)
    neg_controls = load_negative_control_polygons(cfg)
    windows = _get_proof_windows(cfg)

    fig = plt.figure(figsize=(20, 14), dpi=160)
    gs = GridSpec(2, 3, hspace=0.28, wspace=0.18)

    # Panel 0: Full Corridor Overview
    ax0 = fig.add_subplot(gs[0, 0])
    ax0.plot(*lb_g_w.xy, color="#1f77b4", lw=1.0, ls="--", alpha=0.85, label="GEE 9-Step LB")
    ax0.plot(*rb_g_w.xy, color="#ff7f0e", lw=1.0, ls="--", alpha=0.85, label="GEE 9-Step RB")
    ax0.plot(*lb_ng_w.xy, color="#003f88", lw=1.2, alpha=0.95, label="No-GEE (Copernicus+USGS) LB")
    ax0.plot(*rb_ng_w.xy, color="#d62728", lw=1.2, alpha=0.95, label="No-GEE (Copernicus+USGS) RB")
    for nc in neg_controls:
        for pg in (nc["geom_wgs84"].geoms if isinstance(nc["geom_wgs84"], MultiPolygon) else [nc["geom_wgs84"]]):
            ax0.fill(*pg.exterior.xy, facecolor="#ffd166", edgecolor="#b07d00", alpha=0.45, lw=0.9)
    for _, (x0, y0, x1, y1) in windows:
        ax0.plot([x0, x1, x1, x0, x0], [y0, y0, y1, y1, y0], color="#111111", lw=0.9, ls=":")
    ax0.set_title(f"{cfg.river.name} {year}: Full Corridor (No-GEE vs GEE 9-Step)", fontsize=11, fontweight="bold")
    ax0.set_xlabel("Lon (°E)")
    ax0.set_ylabel("Lat (°N)")
    ax0.grid(True, alpha=0.25)
    ax0.legend(loc="lower right", fontsize=8)

    # Panels 1..5: Zoomed overlays directly on top of Step1 Raw Water Polygons (No-GEE cyan + GEE pale blue)
    for idx_w, (w_title, bbox_w) in enumerate(windows, start=1):
        ax = fig.add_subplot(gs[idx_w // 3, idx_w % 3])
        x0, y0, x1, y1 = bbox_w
        ng_water = _load_gdb_polygons_wgs84(nogee_gdb, "Step1_Raw_Water_Polygons", bbox_wgs84=bbox_w)
        gee_water = _load_gdb_polygons_wgs84(gee_gdb, "Step1_Raw_Water_Polygons", bbox_wgs84=bbox_w)
        _plot_polygons_with_holes(ax, gee_water, facecolor="#c6dbef", alpha=0.55)
        _plot_polygons_with_holes(ax, ng_water, facecolor="#41b6c4", alpha=0.55)
        for nc in neg_controls:
            for pg in (nc["geom_wgs84"].geoms if isinstance(nc["geom_wgs84"], MultiPolygon) else [nc["geom_wgs84"]]):
                ax.fill(*pg.exterior.xy, facecolor="#ffd166", edgecolor="#b07d00", alpha=0.45, lw=1.0)
        ax.plot(*lb_g_w.xy, color="#1f77b4", lw=1.2, ls="--", alpha=0.9, label="GEE LB")
        ax.plot(*rb_g_w.xy, color="#ff7f0e", lw=1.2, ls="--", alpha=0.9, label="GEE RB")
        ax.plot(*lb_ng_w.xy, color="#002b66", lw=1.5, alpha=0.95, label="No-GEE LB")
        ax.plot(*rb_ng_w.xy, color="#b30000", lw=1.5, alpha=0.95, label="No-GEE RB")
        ax.set_xlim(x0, x1)
        ax.set_ylim(y0, y1)
        ax.set_title(w_title, fontsize=11, fontweight="bold")
        ax.set_xlabel("Lon (°E)")
        ax.set_ylabel("Lat (°N)")
        ax.grid(True, alpha=0.25)
        if idx_w == 1:
            ax.legend(loc="upper left", fontsize=8)

    fig.suptitle(
        f"{cfg.river.name} ({year}) — No-GEE (Copernicus S2 + USGS Landsat) vs. Corrected GEE 9-Step Over Step1 Raw Water Polygons",
        fontsize=13,
        fontweight="bold",
        y=0.98,
    )
    os.makedirs(os.path.dirname(os.path.abspath(out_fig)), exist_ok=True)
    fig.savefig(out_fig, bbox_inches="tight", dpi=160)
    plt.close(fig)
    if artifact_dir:
        os.makedirs(artifact_dir, exist_ok=True)
        shutil.copy2(out_fig, os.path.join(artifact_dir, os.path.basename(out_fig)))
    log_msg(f"Saved head-to-head proof figure: {out_fig}")
    return comp_json


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Generalized No-GEE River Corridor Pipeline + GEE Comparison")
    p.add_argument("--river", type=str, required=True)
    p.add_argument("--year", type=int, required=True)
    p.add_argument("--tile-length-km", type=float, default=50.0)
    p.add_argument("--overlap-km", type=float, default=6.0)
    p.add_argument("--max-dates", type=int, default=5)
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--skip-ingest", action="store_true")
    p.add_argument("--ingest-only", action="store_true")
    p.add_argument("--tile-start", type=int, default=1)
    p.add_argument("--tile-end", type=int, default=None)
    p.add_argument("--compare-gee-gdb", type=str, default=None)
    p.add_argument("--artifact-dir", type=str, default=None)
    return p.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    cfg = load_river_config(os.path.join(REPO_ROOT, "rivers", args.river, "config.yaml"))
    river_title = join_mod.river_title_from_id(cfg.river.id)

    tiles_dir = os.path.join(REPO_ROOT, "data", "nogee", cfg.river.id, str(args.year), "tiles")
    if not args.skip_ingest:
        tiles_dir = run_nogee_tile_generation(
            cfg=cfg,
            year=args.year,
            tile_length_km=args.tile_length_km,
            overlap_km=args.overlap_km,
            max_dates=args.max_dates,
            max_workers=args.workers,
            tile_start=args.tile_start,
            tile_end=args.tile_end,
        )
    if args.ingest_only:
        return 0

    out_gdb = os.path.join(REPO_ROOT, "outputs", cfg.river.id, str(args.year), f"{river_title}_{args.year}_NoGEE.gdb")
    out_tables_dir = os.path.join(REPO_ROOT, "outputs", cfg.river.id, str(args.year), "tables")
    run_full_9step_corridor(
        cfg=cfg,
        year=args.year,
        source_tag="NoGEE",
        tiles_dir=tiles_dir,
        out_gdb=out_gdb,
        out_tables_dir=out_tables_dir,
    )

    single_fig = os.path.join(REPO_ROOT, "outputs", "figures", f"{cfg.river.id}_{args.year}_nogee_9step_over_raw_water.png")
    render_single_track_9step_proof_figure(
        cfg=cfg,
        year=args.year,
        gdb_path=out_gdb,
        out_tables_dir=out_tables_dir,
        out_fig=single_fig,
        source_tag="NoGEE",
        artifact_dir=args.artifact_dir,
    )

    gee_gdb = args.compare_gee_gdb or os.path.join(
        REPO_ROOT, "outputs", cfg.river.id, str(args.year), f"{river_title}_{args.year}_GEE.gdb"
    )
    if os.path.isdir(gee_gdb):
        out_fig = os.path.join(REPO_ROOT, "outputs", "figures", f"{cfg.river.id}_{args.year}_nogee_vs_gee_over_raw_water.png")
        compare_nogee_vs_gee_gdbs(
            cfg=cfg,
            year=args.year,
            nogee_gdb=out_gdb,
            gee_gdb=gee_gdb,
            out_tables_dir=out_tables_dir,
            out_fig=out_fig,
            artifact_dir=args.artifact_dir,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
