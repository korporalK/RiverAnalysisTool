# -*- coding: utf-8 -*-
"""
scripts/generate_gee_script.py

Option A: Parameterized Google Earth Engine (GEE) Code Editor JavaScript generator.
Reads a river's declarative `config.yaml` (`rivers/<river_id>/config.yaml`), generates a
continuous, overlapping chain of N corridor tiles along its oriented WGS84 centerline,
and emits an executable GEE JavaScript file (`scripts/RiverInputExport_<river_id>.js`).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

from shapely.geometry import LineString

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from scripts.arcpy_engines.utils_config import RiverConfig, load_river_config
from scripts.arcpy_engines.utils_crs import DynamicUTMTransformer


def load_centerline_coords_wgs84(centerline_path: str) -> List[Tuple[float, float]]:
    """Loads the primary WGS84 centerline coordinates from a GeoJSON file."""
    if not os.path.exists(centerline_path):
        raise FileNotFoundError(
            f"Centerline GeoJSON not found: {centerline_path}. "
            "Ensure the river datum centerline has been exported/generated."
        )
    with open(centerline_path, "r", encoding="utf-8") as f:
        gj = json.load(f)

    features = gj.get("features", [])
    if not features:
        raise ValueError(f"Centerline GeoJSON contains no features: {centerline_path}")

    geom = features[0].get("geometry", {})
    gtype = geom.get("type")
    coords = geom.get("coordinates", [])
    if gtype == "LineString":
        pts = [(float(c[0]), float(c[1])) for c in coords]
    elif gtype == "MultiLineString":
        pts = [(float(c[0]), float(c[1])) for part in coords for c in part]
    else:
        raise ValueError(f"Unsupported centerline geometry type {gtype!r} in {centerline_path}")

    if len(pts) < 2:
        raise ValueError(f"Centerline geometry has fewer than 2 vertices: {centerline_path}")
    return pts


def _slice_centerline_by_distance(
    coords: Sequence[Tuple[float, float]],
    cum_dists_m: Sequence[float],
    s_start_m: float,
    s_end_m: float,
) -> List[Tuple[float, float]]:
    """Extracts centerline coordinates spanning [s_start_m, s_end_m]."""
    out: List[Tuple[float, float]] = []
    n = len(coords)
    for i in range(n - 1):
        d0, d1 = cum_dists_m[i], cum_dists_m[i + 1]
        if d1 < s_start_m - 1e-6 or d0 > s_end_m + 1e-6:
            continue
        seg_len = d1 - d0
        p0, p1 = coords[i], coords[i + 1]
        if not out:
            if seg_len > 1e-9 and s_start_m > d0:
                t0 = max(0.0, min(1.0, (s_start_m - d0) / seg_len))
                out.append((p0[0] + t0 * (p1[0] - p0[0]), p0[1] + t0 * (p1[1] - p0[1])))
            else:
                out.append(p0)
        if d1 <= s_end_m + 1e-6:
            if out[-1] != p1:
                out.append(p1)
        else:
            if seg_len > 1e-9:
                t1 = max(0.0, min(1.0, (s_end_m - d0) / seg_len))
                pt_end = (p0[0] + t1 * (p1[0] - p0[0]), p0[1] + t1 * (p1[1] - p0[1]))
                if out[-1] != pt_end:
                    out.append(pt_end)
            break
    if len(out) < 2 and len(coords) >= 2:
        out = [coords[-2], coords[-1]]
    return out


def generate_corridor_tiles(
    cfg: RiverConfig,
    tile_length_km: float = 120.0,
    overlap_km: float = 10.0,
    buffer_margin_m: float = 2000.0,
    corridor_buffer_km: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """
    Partitions a river's oriented WGS84 centerline into a continuous chain of N
    overlapping corridor bounding-box tiles sized to local geomorphic half-widths.
    """
    if tile_length_km <= 0.0:
        raise ValueError(f"tile_length_km must be > 0, got {tile_length_km}")
    if overlap_km < 0.0 or overlap_km >= tile_length_km:
        raise ValueError(
            f"overlap_km ({overlap_km}) must satisfy 0 <= overlap_km < tile_length_km ({tile_length_km})"
        )

    cl_path = cfg.resolve_path(cfg.datum.centerline_geojson)
    coords = load_centerline_coords_wgs84(cl_path)

    utm_tf = DynamicUTMTransformer("EPSG:4326")
    cum_utm_m: List[float] = [0.0]
    for i in range(len(coords) - 1):
        p1, p2 = coords[i], coords[i + 1]
        mlon = 0.5 * (p1[0] + p2[0])
        mlat = 0.5 * (p1[1] + p2[1])
        tf = utm_tf.get_forward_transform(mlon, mlat)
        x1, y1 = tf(p1[0], p1[1])
        x2, y2 = tf(p2[0], p2[1])
        cum_utm_m.append(cum_utm_m[-1] + math.hypot(x2 - x1, y2 - y1))

    total_m = cum_utm_m[-1]
    tile_len_m = tile_length_km * 1000.0
    step_m = (tile_length_km - overlap_km) * 1000.0

    # Generate contiguous start/end intervals covering 100% of corridor
    intervals: List[Tuple[float, float]] = []
    s0 = 0.0
    while s0 < total_m - 1e-6:
        s1 = min(total_m, s0 + tile_len_m)
        intervals.append((s0, s1))
        if s1 >= total_m - 1e-6:
            break
        s0 += step_m

    tiles: List[Dict[str, Any]] = []
    for idx, (s_start, s_end) in enumerate(intervals, start=1):
        sub_coords = _slice_centerline_by_distance(coords, cum_utm_m, s_start, s_end)
        mid_pt = sub_coords[len(sub_coords) // 2]

        # Determine local corridor half-width across regimes intersecting this tile
        if corridor_buffer_km is not None:
            half_width_m = float(corridor_buffer_km) * 1000.0
        else:
            overlapping_regimes = [
                r
                for r in cfg.geomorphic_regimes
                if r.station_end_m > s_start and r.station_start_m < s_end
            ]
            if not overlapping_regimes:
                overlapping_regimes = [cfg.get_regime_at_station(0.5 * (s_start + s_end))]
            max_regime_hw = max(r.corridor_half_width_m for r in overlapping_regimes)
            half_width_m = max_regime_hw + buffer_margin_m

        # Buffer in midpoint's local UTM CRS and convert envelope back to WGS84
        sub_line_utm = utm_tf.project_geometry_to_local_utm(
            LineString(sub_coords), mid_pt[0], mid_pt[1]
        )
        env_utm = sub_line_utm.buffer(half_width_m).envelope
        env_wgs84 = utm_tf.project_geometry_from_local_utm(env_utm, mid_pt[0], mid_pt[1])
        min_lon, min_lat, max_lon, max_lat = env_wgs84.bounds

        _, epsg = DynamicUTMTransformer.get_zone_and_epsg(
            0.5 * (min_lon + max_lon), 0.5 * (min_lat + max_lat)
        )
        s0_km = int(round(s_start / 1000.0))
        s1_km = int(round(s_end / 1000.0))
        label = f"tile_{idx:02d}_stn{s0_km:04d}_{s1_km:04d}"

        tiles.append(
            {
                "label": label,
                "bbox": [
                    round(min_lon, 5),
                    round(min_lat, 5),
                    round(max_lon, 5),
                    round(max_lat, 5),
                ],
                "crs": f"EPSG:{epsg}",
                "station_start_km": round(s_start / 1000.0, 2),
                "station_end_km": round(s_end / 1000.0, 2),
                "half_width_m": round(half_width_m, 1),
                "corridor_coords_wgs84": [[round(c[0], 6), round(c[1], 6)] for c in sub_coords],
            }
        )

    return tiles


def render_gee_javascript(
    cfg: RiverConfig,
    reaches: List[Dict[str, Any]],
    years: Sequence[int],
    sensor: Optional[str] = None,
    drive_folder: Optional[str] = None,
    seed_radius_m: Optional[int] = None,
    export_terrain: bool = True,
) -> str:
    """
    Renders a complete, browser-ready Google Earth Engine JavaScript export script
    with precomputed per-tile UTM CRS (zero synchronous .getInfo() CRS stalls),
    Sentinel-2 / Landsat-8/9 sensor handling, and Dynamic World pre-2015 fallback.
    """
    eff_sensor = (sensor or cfg.year_defaults.default_sensor).upper()
    is_landsat = eff_sensor.startswith("LANDSAT")
    scale_m = 30 if is_landsat else 10

    if seed_radius_m is None:
        max_hw = max(r.corridor_half_width_m for r in cfg.geomorphic_regimes)
        eff_seed_radius = 1000 if max_hw >= 15000.0 else 250
    else:
        eff_seed_radius = int(seed_radius_m)

    years_list = [int(y) for y in years]
    rail_mndwi = cfg.year_defaults.adaptive_otsu_rails
    rail_ndvi = [0.10, 0.45]

    reach_lines: List[str] = []
    for r in reaches:
        bbox = r["bbox"]
        crs = r.get("crs")
        if not crs:
            _, epsg = DynamicUTMTransformer.get_zone_and_epsg(
                0.5 * (bbox[0] + bbox[2]), 0.5 * (bbox[1] + bbox[3])
            )
            crs = f"EPSG:{epsg}"
        stn_comment = ""
        if "station_start_km" in r and "station_end_km" in r:
            stn_comment = f" // Stn {r['station_start_km']:.1f}-{r['station_end_km']:.1f} km"
        reach_lines.append(
            f"  {{label: '{r['label']}', crs: '{crs}', "
            f"aoi: ee.Geometry.Rectangle([{bbox[0]}, {bbox[1]}, {bbox[2]}, {bbox[3]}])}},{stn_comment}"
        )
    if reach_lines:
        # Remove trailing comma before optional comment on final entry
        last = reach_lines[-1]
        reach_lines[-1] = last.replace("}),", "})", 1)

    reaches_block = "\n".join(reach_lines)
    folder_expr = (
        f"'{drive_folder}'"
        if drive_folder
        else f"'river_inputs_{cfg.river.id}_' + year"
    )

    return f"""// ===== Parameterized River Input Export: {cfg.river.name} ({cfg.river.id}) =====
// Auto-generated by scripts/generate_gee_script.py from {cfg.config_path or f'rivers/{cfg.river.id}/config.yaml'}
// Basin: {cfg.river.basin} | Flow Direction: {cfg.river.flow_direction} | Tiles: {len(reaches)}
//
// BATCH TASK RUNNER (Paste into browser developer console to launch all tasks at once):
//   $$('.run-button').forEach(btn => btn.click());
//   setTimeout(() => {{ $$('.modal-dialog .ok-button, .modal-dialog button[type="submit"]').forEach(b => b.click()); }}, 1000);

// ---- 1. SETTINGS ----
var riverId = '{cfg.river.id}';
var sensor = '{eff_sensor}';
var reaches = [
{reaches_block}
];
var years = {json.dumps(years_list)};
var seasonStart = '{cfg.year_defaults.season_start_mm_dd}';
var seasonEnd   = '{cfg.year_defaults.season_end_mm_dd}';
var maxCloudPct = {cfg.year_defaults.max_cloud_cover_pct};
var scale = {scale_m};
var mndwiThresholdOverride = null;
var ndviThresholdOverride  = null;
var railMNDWI = [{rail_mndwi[0]}, {rail_mndwi[1]}];
var railNDVI  = [{rail_ndvi[0]}, {rail_ndvi[1]}];
var seedRadiusM = {eff_seed_radius};
var includeRawBands = false;
var exportTerrain = {'true' if export_terrain else 'false'};

// ---- 2. HELPERS ----
function maskS2(img) {{
  var scl = img.select('SCL');
  var bad = scl.eq(1).or(scl.eq(3)).or(scl.eq(8)).or(scl.eq(9)).or(scl.eq(10)).or(scl.eq(11));
  return img.updateMask(bad.not());
}}

function maskAndScaleL89(img) {{
  var qa = img.select('QA_PIXEL');
  var mask = qa.bitwiseAnd(1 << 1).eq(0)   // Dilated cloud
      .and(qa.bitwiseAnd(1 << 2).eq(0))    // Cirrus
      .and(qa.bitwiseAnd(1 << 3).eq(0))    // Cloud
      .and(qa.bitwiseAnd(1 << 4).eq(0))    // Cloud shadow
      .and(qa.bitwiseAnd(1 << 5).eq(0));   // Snow
  var optical = img.select(['SR_B2', 'SR_B3', 'SR_B4', 'SR_B5', 'SR_B6'])
      .multiply(0.0000275).add(-0.2)
      .rename(['B2', 'B3', 'B4', 'B8', 'B11']);
  return optical.updateMask(mask);
}}

function otsu(histogram) {{
  histogram = ee.Dictionary(histogram);
  var counts = ee.Array(histogram.get('histogram'));
  var means = ee.Array(histogram.get('bucketMeans'));
  var size = means.length().get([0]);
  var total = counts.reduce(ee.Reducer.sum(), [0]).get([0]);
  var sum = means.multiply(counts).reduce(ee.Reducer.sum(), [0]).get([0]);
  var mean = sum.divide(total);
  var bss = ee.List.sequence(1, size).map(function(i) {{
    var aCounts = counts.slice(0, 0, i);
    var aCount = aCounts.reduce(ee.Reducer.sum(), [0]).get([0]);
    var aMean = means.slice(0, 0, i).multiply(aCounts)
        .reduce(ee.Reducer.sum(), [0]).get([0]).divide(aCount);
    var bCount = total.subtract(aCount);
    var bMean = sum.subtract(aCount.multiply(aMean)).divide(bCount);
    return aCount.multiply(aMean.subtract(mean).pow(2))
        .add(bCount.multiply(bMean.subtract(mean).pow(2)));
  }});
  return means.sort(bss).get([-1]);
}}

function histThreshold(img, band, aoi) {{
  var h = img.reduceRegion({{reducer: ee.Reducer.histogram(255, 0.01), geometry: aoi,
                            scale: 30, maxPixels: 1e10, bestEffort: true}}).get(band);
  return ee.Number(otsu(h));
}}

function seededThreshold(img, band, seedMask, aoi) {{
  var cnt = ee.Dictionary(seedMask.rename('s').reduceRegion({{
      reducer: ee.Reducer.sum(), geometry: aoi, scale: 30, maxPixels: 1e10, bestEffort: true}}));
  var n = ee.Number(cnt.get('s', 0));
  return ee.Number(ee.Algorithms.If(n.gt(200),
      histThreshold(img.updateMask(seedMask), band, aoi),
      histThreshold(img, band, aoi)));
}}

function windowFor(year) {{
  var endYear = (seasonEnd < seasonStart) ? year + 1 : year;
  return [year + '-' + seasonStart, endYear + '-' + seasonEnd];
}}

// ---- 3. PER REACH, PER YEAR ----
function buildYear(r, year) {{
  var aoi = r.aoi, label = r.label, exportCrs = r.crs;
  var w = windowFor(year);
  var driveFolder = {folder_expr};
  var useLandsat = (sensor.indexOf('LANDSAT') === 0) || (year < 2016);
  var effScale = useLandsat ? 30 : scale;

  var coll;
  var med;
  if (useLandsat) {{
    var l8 = ee.ImageCollection('LANDSAT/LC08/C02/T1_L2').filterBounds(aoi).filterDate(w[0], w[1]);
    var l9 = ee.ImageCollection('LANDSAT/LC09/C02/T1_L2').filterBounds(aoi).filterDate(w[0], w[1]);
    coll = l8.merge(l9).filter(ee.Filter.lt('CLOUD_COVER', maxCloudPct)).map(maskAndScaleL89);
    med = coll.select(['B2', 'B3', 'B4', 'B8', 'B11']).median();
  }} else {{
    coll = ee.ImageCollection('COPERNICUS/S2_SR_HARMONIZED')
        .filterBounds(aoi).filterDate(w[0], w[1])
        .filter(ee.Filter.lt('CLOUDY_PIXEL_PERCENTAGE', maxCloudPct))
        .map(maskS2);
    med = coll.select(['B2', 'B3', 'B4', 'B8', 'B11']).median().divide(10000);
  }}

  var nScenes = coll.size();
  var nScenesClient = nScenes.getInfo();
  print(label + ' ' + year + ': scenes', nScenesClient);
  if (nScenesClient === 0) {{
    print('No usable scenes for ' + label + ' ' + year + '. Skipping.');
    return;
  }}

  var nObs = coll.select('B3').count().rename('n_obs');
  var mndwi = med.normalizedDifference(['B3', 'B11']).rename('MNDWI');
  var ndvi  = med.normalizedDifference(['B8', 'B4']).rename('NDVI');
  var bsi = med.expression('((SW + R) - (NIR + B)) / ((SW + R) + (NIR + B))', {{
      SW: med.select('B11'), R: med.select('B4'), NIR: med.select('B8'), B: med.select('B2')
  }}).rename('BSI');

  var dwCol = ee.ImageCollection('GOOGLE/DYNAMICWORLD/V1').filterBounds(aoi).filterDate(w[0], w[1]).select('label');
  var hasDw = (year >= 2016) && (dwCol.size().getInfo() > 0);
  var dwAll = hasDw ? dwCol.mode().rename('dw_label') : ee.Image.constant(0).rename('dw_label').toInt16();
  var seed = hasDw
      ? dwAll.eq(0).focal_max({{radius: seedRadiusM, units: 'meters'}})
      : mndwi.gt(0.05).focal_max({{radius: seedRadiusM, units: 'meters'}});

  var tWraw = (mndwiThresholdOverride !== null) ? ee.Number(mndwiThresholdOverride)
                                                : seededThreshold(mndwi, 'MNDWI', seed, aoi);
  var tW = tWraw.max(railMNDWI[0]).min(railMNDWI[1]);
  var water = mndwi.gt(tW).rename('water');

  var tVraw = (ndviThresholdOverride !== null) ? ee.Number(ndviThresholdOverride)
                                               : histThreshold(ndvi.updateMask(water.not()), 'NDVI', aoi);
  var tV = tVraw.max(railNDVI[0]).min(railNDVI[1]);
  var veg = ndvi.gt(tV).and(water.not()).rename('veg');

  var built = hasDw ? dwAll.eq(7).rename('built') : ee.Image.constant(0).rename('built').toInt16();
  var dwBare = hasDw ? dwAll.eq(6).rename('dw_bare') : ee.Image.constant(0).rename('dw_bare').toInt16();
  var bare = water.not().and(veg.not()).and(built.not()).rename('bare');

  var out = ee.Image.cat([
      mndwi.multiply(10000), ndvi.multiply(10000), bsi.multiply(10000),
      water, veg, bare, built, dwBare, dwAll, nObs
  ]).unmask(0).toInt16();
  if (includeRawBands) {{ out = out.addBands(med.multiply(10000).toInt16()); }}
  out = out.clip(aoi);

  var meta = ee.Feature(null, {{
      river_id: riverId, label: label, year: year, window_start: w[0], window_end: w[1],
      n_scenes: nScenes, mndwi_threshold_raw: tWraw, mndwi_threshold_used: tW,
      ndvi_threshold_raw: tVraw, ndvi_threshold_used: tV,
      rail_mndwi: railMNDWI.join(','), rail_ndvi: railNDVI.join(','),
      crs: exportCrs, scale_m: effScale,
      sensor: useLandsat ? 'LANDSAT_89' : 'SENTINEL_2',
      dw: hasDw ? 'GOOGLE/DYNAMICWORLD/V1' : 'FALLBACK_MNDWI_SEED'
  }});

  var suffix = useLandsat ? '_ls_masks' : '_s2_masks';
  Export.image.toDrive({{image: out, description: label + suffix, folder: driveFolder,
      region: aoi, scale: effScale, crs: exportCrs, maxPixels: 1e13, fileFormat: 'GeoTIFF'}});
  Export.table.toDrive({{collection: ee.FeatureCollection([meta]), description: label + '_' + year + '_config',
      folder: driveFolder, fileFormat: 'CSV'}});
}}

// ---- 4. PER REACH, TERRAIN (once) ----
function buildTerrain(r) {{
  var demCol = ee.ImageCollection('COPERNICUS/DEM/GLO30').filterBounds(r.aoi).select('DEM');
  var dem = demCol.mosaic().setDefaultProjection(demCol.first().projection());
  var slope = ee.Terrain.slope(dem).rename('slope_deg');
  var hand = ee.Image('MERIT/Hydro/v1_0_1').select('hnd').rename('hand_m');
  var demOut = ee.Image.cat([dem.rename('elev_m'), slope, hand]).toFloat().clip(r.aoi);
  Export.image.toDrive({{image: demOut, description: r.label + '_dem', folder: 'river_inputs_' + riverId + '_dem',
      region: r.aoi, scale: 30, crs: r.crs, maxPixels: 1e13, fileFormat: 'GeoTIFF'}});
}}

// ---- 5. RUN ----
reaches.forEach(function(r) {{
  print(r.label + ' export CRS (precomputed)', r.crs);
  years.forEach(function(y) {{ buildYear(r, y); }});
  if (exportTerrain) {{ buildTerrain(r); }}
}});
Map.centerObject(reaches[0].aoi, 8);
"""


def generate_gee_script(
    river_id_or_config: str,
    years: Sequence[int],
    tile_length_km: float = 120.0,
    overlap_km: float = 10.0,
    corridor_buffer_km: Optional[float] = None,
    sensor: Optional[str] = None,
    drive_folder: Optional[str] = None,
    out_path: Optional[str] = None,
    repo_root: Optional[str] = None,
    use_proof_windows: bool = False,
    export_terrain: bool = True,
) -> str:
    """
    Loads `RiverConfig`, generates continuous corridor tiles (or proof windows if requested),
    renders the parameterized GEE JS file, and returns its output file path.
    """
    cfg = load_river_config(river_id_or_config, repo_root=repo_root)
    if use_proof_windows:
        if not cfg.verification_proof_windows:
            raise ValueError(f"No verification_proof_windows defined in {cfg.river.id} config")
        reaches = [
            {
                "label": w.label,
                "bbox": [w.lon_min, w.lat_min, w.lon_max, w.lat_max],
            }
            for w in cfg.verification_proof_windows
        ]
    else:
        reaches = generate_corridor_tiles(
            cfg,
            tile_length_km=tile_length_km,
            overlap_km=overlap_km,
            corridor_buffer_km=corridor_buffer_km,
        )

    js_text = render_gee_javascript(
        cfg=cfg,
        reaches=reaches,
        years=years,
        sensor=sensor,
        drive_folder=drive_folder,
        export_terrain=export_terrain,
    )

    if out_path is None:
        base_root = cfg.repo_root or REPO_ROOT
        out_path = os.path.join(base_root, "scripts", f"RiverInputExport_{cfg.river.id}.js")
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(js_text)
    return out_path


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Option A: Generate a parameterized GEE Code Editor JS script from rivers/<id>/config.yaml"
    )
    parser.add_argument(
        "--river",
        "--config",
        dest="river",
        required=True,
        help="River ID (e.g. 'ganga', 'brahmaputra_jamuna') or path to config.yaml",
    )
    parser.add_argument(
        "--year",
        "--years",
        dest="years",
        type=int,
        nargs="+",
        default=[2022],
        help="Target year(s), e.g. --year 2022 or --years 2020 2022",
    )
    parser.add_argument("--tile-length-km", type=float, default=120.0, help="Corridor tile length (km)")
    parser.add_argument("--overlap-km", type=float, default=10.0, help="Consecutive tile overlap (km)")
    parser.add_argument("--corridor-buffer-km", type=float, default=None, help="Override corridor half-width buffer (km)")
    parser.add_argument("--sensor", type=str, default=None, help="Override sensor (SENTINEL_2 or LANDSAT_89)")
    parser.add_argument("--drive-folder", type=str, default=None, help="Override Google Drive folder name")
    parser.add_argument("--out", type=str, default=None, help="Output JS file path")
    parser.add_argument(
        "--use-proof-windows",
        action="store_true",
        help="Export verification_proof_windows instead of centerline corridor tiles",
    )
    parser.add_argument(
        "--skip-terrain",
        action="store_true",
        help="Set exportTerrain=false in generated JS when local Copernicus DEM VRT already covers 100%% of tiles",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    out = generate_gee_script(
        river_id_or_config=args.river,
        years=args.years,
        tile_length_km=args.tile_length_km,
        overlap_km=args.overlap_km,
        corridor_buffer_km=args.corridor_buffer_km,
        sensor=args.sensor,
        drive_folder=args.drive_folder,
        out_path=args.out,
        use_proof_windows=args.use_proof_windows,
        export_terrain=not args.skip_terrain,
    )
    print(f"Generated parameterized GEE script: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
