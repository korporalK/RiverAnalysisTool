# -*- coding: utf-8 -*-
"""
TopographicConstraint.py

Generalized Geomorphic Topographic Constraint Engine.
Computes station-dependent talweg waterbed elevations along any river guide polyline,
derives local relative relief (Height Above Nearest Drainage / HAND), and constructs
impermeable Topographic Barrier polygons that physically prevent streamlines and banklines
from cutting through mountain ridges and bedrock spurs.

Features:
- Completely elevation-invariant & scale-invariant: Works identically in high-altitude
  gorges (Himalayas, Andes, Rockies) and sea-level alluvial plains (Ganga, Mississippi, Amazon).
- Automated Geomorphic Regime Detection: Distinguishes steep bedrock canyons from unconfined
  alluvial plains based on valley wall relief.
- Universal CRS Handling: Dynamically matches DEM raster spatial reference with project CRS.
- C-Optimized Vectorization: Fast raster-to-polygon translation using GDAL & Shapely.

Author: Raihan Ahmad Khan / Antigravity
"""

import os
import sys
import math
import datetime
from typing import Dict, List, Tuple, Optional, Union, Any, Callable
import numpy as np

try:
    from osgeo import gdal, ogr, osr
    gdal.UseExceptions()
    GDAL_AVAILABLE = True
except ImportError:
    GDAL_AVAILABLE = False

try:
    import shapely
    from shapely.geometry import box, LineString, MultiLineString, Point, Polygon, MultiPolygon
    from shapely.ops import transform, unary_union, substring
    from shapely import wkt
    import pyproj
    from scipy.spatial import cKDTree
    from scipy.ndimage import median_filter
    SHAPELY_AVAILABLE = True
except ImportError:
    SHAPELY_AVAILABLE = False


def log_msg(msg: str, level: str = "INFO"):
    ts = datetime.datetime.now().strftime("%H:%M:%S")
    formatted = f"[{ts}] [TopographicConstraint] {msg}"
    print(formatted)


def get_srs_transformer(source_crs_str: str, dem_ds: Any) -> Tuple[Optional[Callable], Optional[Callable]]:
    """
    Returns (proj_to_dem, dem_to_proj) coordinate transformation functions.
    If source_crs_str matches dem_ds spatial reference, returns (None, None).
    """
    dem_proj = dem_ds.GetProjection()
    if not dem_proj:
        return None, None
    dem_srs = osr.SpatialReference()
    dem_srs.ImportFromWkt(dem_proj)
    src_srs = osr.SpatialReference()
    src_srs.SetFromUserInput(source_crs_str)

    if dem_srs.IsSame(src_srs):
        return None, None

    dem_epsg = dem_srs.GetAuthorityCode(None)
    dem_crs_str = f"EPSG:{dem_epsg}" if dem_epsg else dem_srs.ExportToProj4()

    t_fwd = pyproj.Transformer.from_crs(source_crs_str, dem_crs_str, always_xy=True).transform
    t_inv = pyproj.Transformer.from_crs(dem_crs_str, source_crs_str, always_xy=True).transform
    return t_fwd, t_inv


def extract_riverbed_profile(
    guide_line: Union[LineString, MultiLineString],
    dem_ds: Any,
    sample_interval_m: float = 50.0,
    proj_to_dem: Optional[Callable] = None,
    smoothing_window: int = 11
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Samples the DEM elevation along the river guide polyline at regular station intervals.
    Enforces smooth, downstream-consistent waterbed elevations Z_talweg(s) using a moving median filter.
    
    Returns:
    - stations: 1D array of longitudinal station distances (meters)
    - coords_proj: (N, 2) array of (X, Y) coordinates in projected CRS
    - z_talweg: 1D array of smoothed waterbed elevations (meters)
    """
    if isinstance(guide_line, MultiLineString):
        coords = []
        for part in guide_line.geoms:
            coords.extend(list(part.coords))
        guide_line = LineString(coords)

    total_len = guide_line.length
    stations = np.arange(0, total_len + sample_interval_m / 2.0, sample_interval_m)
    if len(stations) < 2:
        stations = np.array([0.0, total_len])

    pts = [guide_line.interpolate(s) for s in stations]
    coords_proj = np.array([[p.x, p.y] for p in pts])

    gt = dem_ds.GetGeoTransform()
    rb = dem_ds.GetRasterBand(1)
    x_size = dem_ds.RasterXSize
    y_size = dem_ds.RasterYSize

    z_raw = []
    for x, y in coords_proj:
        if proj_to_dem:
            dx, dy = proj_to_dem(x, y)
        else:
            dx, dy = x, y

        px = int((dx - gt[0]) / gt[1])
        py = int((dy - gt[3]) / gt[5])

        if 0 <= px < x_size and 0 <= py < y_size:
            val = rb.ReadAsArray(px, py, 1, 1)
            z_val = float(val[0, 0]) if val is not None else np.nan
        else:
            z_val = np.nan
        z_raw.append(z_val)

    z_raw = np.array(z_raw, dtype=float)

    # Fill any NaNs with linear interpolation
    nans = np.isnan(z_raw)
    if np.all(nans):
        z_raw[:] = 0.0
    elif np.any(nans):
        valid_idx = np.where(~nans)[0]
        z_raw[nans] = np.interp(np.where(nans)[0], valid_idx, z_raw[valid_idx])

    # Smooth waterbed profile to filter out bridges, dams, and DEM pixel noise
    win_size = min(len(z_raw), max(3, smoothing_window if smoothing_window % 2 == 1 else smoothing_window + 1))
    z_talweg = median_filter(z_raw, size=win_size)

    return stations, coords_proj, z_talweg


def detect_valley_confinement(
    guide_line: Union[LineString, MultiLineString],
    dem_path: str,
    proj_crs: str = "EPSG:3857",
    sample_interval_m: float = 200.0,
    lateral_offset_m: float = 350.0
) -> Dict[str, Any]:
    """
    Automated Geomorphic Regime Classifier.
    Measures the valley wall relief: Delta Z = Z(lateral valley flank) - Z(riverbed).
    
    Classification:
    - Confined Bedrock Gorge: Mean valley relief > 60m (requires tight closing & barrier constraint)
    - Unconfined Alluvial Plain: Mean valley relief < 20m (open braidplain / floodplain)
    - Semi-Confined Valley: 20m <= Mean valley relief <= 60m
    """
    if not GDAL_AVAILABLE or not os.path.exists(dem_path):
        return {
            "regime": "Alluvial_Plain",
            "mean_relief_m": 0.0,
            "max_relief_m": 0.0,
            "is_mountain_gorge": False,
            "recommended_closing_m": 800.0
        }

    dem_ds = gdal.Open(dem_path)
    proj_to_dem, _ = get_srs_transformer(proj_crs, dem_ds)
    eff_interval_m = max(sample_interval_m, guide_line.length / 500.0)
    stations, coords_proj, z_talweg = extract_riverbed_profile(guide_line, dem_ds, eff_interval_m, proj_to_dem)

    if len(stations) < 2:
        return {
            "regime": "Alluvial_Plain",
            "mean_relief_m": 0.0,
            "max_relief_m": 0.0,
            "is_mountain_gorge": False,
            "recommended_closing_m": 800.0
        }

    gt = dem_ds.GetGeoTransform()
    rb = dem_ds.GetRasterBand(1)
    x_size = dem_ds.RasterXSize
    y_size = dem_ds.RasterYSize

    reliefs = []
    # Sample transverse cross-sections left and right
    for i in range(1, len(stations) - 1):
        x, y = coords_proj[i]
        dx = coords_proj[i + 1, 0] - coords_proj[i - 1, 0]
        dy = coords_proj[i + 1, 1] - coords_proj[i - 1, 1]
        norm = math.hypot(dx, dy)
        if norm < 1e-3:
            continue
        nx, ny = -dy / norm, dx / norm

        z_river = z_talweg[i]
        for side in [-1.0, 1.0]:
            lx = x + side * nx * lateral_offset_m
            ly = y + side * ny * lateral_offset_m
            if proj_to_dem:
                dlx, dly = proj_to_dem(lx, ly)
            else:
                dlx, dly = lx, ly
            px = int((dlx - gt[0]) / gt[1])
            py = int((dly - gt[3]) / gt[5])
            if 0 <= px < x_size and 0 <= py < y_size:
                val = rb.ReadAsArray(px, py, 1, 1)
                if val is not None:
                    z_flank = float(val[0, 0])
                    reliefs.append(max(0.0, z_flank - z_river))

    mean_relief = float(np.mean(reliefs)) if reliefs else 0.0
    max_relief = float(np.max(reliefs)) if reliefs else 0.0

    # For a river corridor, geomorphic regime classification depends primarily on mean valley relief.
    # A true gorge requires continuous valley confinement (mean >= 50m), or for short localized reaches (< 50 km),
    # strong relief (mean >= 30m and max >= 150m). Single solitary hills along a 2,000 km alluvial river do not make it a gorge.
    is_gorge = mean_relief >= 50.0 or (mean_relief >= 30.0 and max_relief >= 150.0 and guide_line.length < 50000.0)
    if is_gorge:
        regime = "Confined_Bedrock_Gorge"
        rec_closing = 60.0
    elif mean_relief >= 25.0:
        regime = "Semi_Confined_Valley"
        rec_closing = 200.0
    else:
        regime = "Unconfined_Alluvial_Plain"
        rec_closing = 800.0

    return {
        "regime": regime,
        "mean_relief_m": round(mean_relief, 1),
        "max_relief_m": round(max_relief, 1),
        "is_mountain_gorge": is_gorge,
        "recommended_closing_m": rec_closing
    }


def detect_longitudinal_regimes(
    guide_line: Union[LineString, MultiLineString],
    dem_path: str,
    proj_crs: str = "EPSG:3857",
    reach_len_m: float = 50000.0
) -> List[Dict[str, Any]]:
    """
    Reach-Scale Longitudinal Regime Classifier (River Continuum Concept).
    Segments long river corridors into local reaches (default 50 km) and evaluates
    local valley confinement independently, preventing plain reaches from masking mountain gorges.
    """
    if isinstance(guide_line, MultiLineString):
        coords = []
        for part in guide_line.geoms:
            coords.extend(list(part.coords))
        guide_line = LineString(coords)

    total_len = guide_line.length
    reaches = []
    curr_s = 0.0
    while curr_s < total_len:
        s_end = min(total_len, curr_s + reach_len_m)
        sub_guide = substring(guide_line, curr_s, s_end)
        info = detect_valley_confinement(sub_guide, dem_path, proj_crs=proj_crs)
        info["start_station_m"] = curr_s
        info["end_station_m"] = s_end
        reaches.append(info)
        if s_end >= total_len:
            break
        curr_s = s_end

    return reaches



def build_topographic_barrier_polygon(
    guide_line: Union[LineString, MultiLineString],
    dem_path: str,
    corridor_bbox_proj: Optional[Union[box, Tuple[float, float, float, float]]] = None,
    proj_crs: str = "EPSG:3857",
    barrier_relief_m: float = 30.0,
    min_barrier_area_m2: float = 2500.0
) -> Optional[Union[Polygon, MultiPolygon]]:
    """
    Constructs a 2D Topographic Barrier Polygon representing impassable terrain (mountain ridges,
    valley walls) where local relative elevation exceeds the riverbed by barrier_relief_m.
    
    Parameters:
    - guide_line: River guide polyline in projected coordinates
    - dem_path: Path to DEM GeoTIFF covering the corridor
    - corridor_bbox_proj: Bounding box in projected coordinates (minx, miny, maxx, maxy)
    - proj_crs: Projected coordinate system (default: EPSG:3857)
    - barrier_relief_m: Height threshold above local riverbed (default: 30.0m)
    - min_barrier_area_m2: Minimum polygon area to retain (filters pixel noise/trees)
    
    Returns:
    - Shapely Polygon or MultiPolygon representing the Topographic Barrier in projected CRS.
    """
    if not GDAL_AVAILABLE or not os.path.exists(dem_path):
        log_msg("GDAL unavailable or DEM path does not exist; skipping topographic barrier.", level="WARNING")
        return None

    if isinstance(guide_line, MultiLineString):
        coords = []
        for part in guide_line.geoms:
            coords.extend(list(part.coords))
        guide_line = LineString(coords)

    if guide_line.length > 80_000.0 and corridor_bbox_proj is None:
        chunk_size_m = 50_000.0
        overlap_m = 5_000.0
        step_m = chunk_size_m - overlap_m
        n_chunks = int(math.ceil(guide_line.length / step_m))
        log_msg(f"Long river corridor ({guide_line.length/1000:.1f} km): Slicing into {n_chunks} chunk(s) of 50 km for scale-invariant barrier generation...")
        barriers = []
        for c_idx in range(n_chunks):
            start_m = c_idx * step_m
            end_m = min(guide_line.length, start_m + chunk_size_m)
            chunk_line = substring(guide_line, start_m, end_m)
            chunk_box = chunk_line.buffer(4000.0).bounds
            b_chunk = build_topographic_barrier_polygon(
                guide_line=chunk_line,
                dem_path=dem_path,
                corridor_bbox_proj=chunk_box,
                proj_crs=proj_crs,
                barrier_relief_m=barrier_relief_m,
                min_barrier_area_m2=min_barrier_area_m2
            )
            if b_chunk is not None and not b_chunk.is_empty:
                barriers.append(b_chunk)
        if not barriers:
            return None
        merged = unary_union(barriers)
        if not merged.is_valid:
            merged = merged.buffer(0)
        log_msg(f"Combined Topographic Barrier across {len(barriers)} mountain/hill chunk(s): Total Area = {merged.area/1e6:.2f} km^2.")
        return merged

    if corridor_bbox_proj is None:
        minx, miny, maxx, maxy = guide_line.buffer(3000.0).bounds
    elif hasattr(corridor_bbox_proj, "bounds"):
        minx, miny, maxx, maxy = corridor_bbox_proj.bounds
    else:
        minx, miny, maxx, maxy = corridor_bbox_proj

    dem_ds = gdal.Open(dem_path)
    gt = dem_ds.GetGeoTransform()
    x_size = dem_ds.RasterXSize
    y_size = dem_ds.RasterYSize

    proj_to_dem, dem_to_proj = get_srs_transformer(proj_crs, dem_ds)

    # 1. Riverbed talweg elevation profile
    stations, coords_proj, z_talweg = extract_riverbed_profile(
        guide_line=guide_line,
        dem_ds=dem_ds,
        sample_interval_m=50.0,
        proj_to_dem=proj_to_dem
    )

    if len(stations) < 2:
        return None

    # 2. Window DEM extraction for bounding box
    if proj_to_dem:
        min_dx, min_dy = proj_to_dem(minx, miny)
        max_dx, max_dy = proj_to_dem(maxx, maxy)
    else:
        min_dx, min_dy = minx, miny
        max_dx, max_dy = maxx, maxy

    w_minx = min(min_dx, max_dx)
    w_maxx = max(min_dx, max_dx)
    w_miny = min(min_dy, max_dy)
    w_maxy = max(min_dy, max_dy)

    px0 = max(0, int((w_minx - gt[0]) / gt[1]))
    px1 = min(x_size, int((w_maxx - gt[0]) / gt[1]) + 1)
    py0 = max(0, int((w_maxy - gt[3]) / gt[5]))
    py1 = min(y_size, int((w_miny - gt[3]) / gt[5]) + 1)

    if px1 <= px0 or py1 <= py0:
        return None

    rb = dem_ds.GetRasterBand(1)
    sub_dem = rb.ReadAsArray(px0, py0, px1 - px0, py1 - py0)
    if sub_dem is None:
        return None

    # Build grid cell coordinate mesh in DEM CRS
    grid_x = gt[0] + (np.arange(px0, px1) + 0.5) * gt[1]
    grid_y = gt[3] + (np.arange(py0, py1) + 0.5) * gt[5]
    mesh_dx, mesh_dy = np.meshgrid(grid_x, grid_y)

    # Transform grid cell coordinates to projected CRS for KDTree distance query
    if dem_to_proj:
        mesh_x, mesh_y = dem_to_proj(mesh_dx, mesh_dy)
    else:
        mesh_x, mesh_y = mesh_dx, mesh_dy

    grid_coords_proj = np.c_[mesh_x.ravel(), mesh_y.ravel()]

    # Query nearest station on guide line via cKDTree
    tree = cKDTree(coords_proj)
    dists, nearest_idx = tree.query(grid_coords_proj)

    z_river_surface = z_talweg[nearest_idx].reshape(sub_dem.shape)
    delta_z = sub_dem - z_river_surface

    # Barrier condition: Delta Z >= barrier_relief_m
    barrier_mask = (delta_z >= barrier_relief_m).astype(np.uint8)

    # In flat alluvial reaches where Delta Z is small everywhere, return None
    if np.sum(barrier_mask) == 0:
        log_msg("Topographic Barrier: All cells within active valley corridor are below barrier relief threshold.")
        return None

    # 3. Vectorize barrier raster to Shapely Polygon via in-memory OGR
    mem_drv = gdal.GetDriverByName("MEM")
    mask_ds = mem_drv.Create("", px1 - px0, py1 - py0, 1, gdal.GDT_Byte)
    sub_gt = (
        gt[0] + px0 * gt[1],
        gt[1],
        gt[2],
        gt[3] + py0 * gt[5],
        gt[4],
        gt[5]
    )
    mask_ds.SetGeoTransform(sub_gt)
    mask_ds.GetRasterBand(1).WriteArray(barrier_mask)

    mem_ogr = ogr.GetDriverByName("Memory")
    ogr_ds = mem_ogr.CreateDataSource("")
    ogr_lyr = ogr_ds.CreateLayer("barrier", None, ogr.wkbPolygon)
    field_defn = ogr.FieldDefn("val", ogr.OFTInteger)
    ogr_lyr.CreateField(field_defn)

    # Polygonize only barrier cells (value == 1)
    gdal.Polygonize(mask_ds.GetRasterBand(1), mask_ds.GetRasterBand(1), ogr_lyr, 0)

    barrier_geoms = []
    for feat in ogr_lyr:
        geom_ref = feat.GetGeometryRef()
        if geom_ref is not None:
            raw_wkt = geom_ref.ExportToWkt()
            p_dem = wkt.loads(raw_wkt)
            # Reproject to projected metric CRS if needed
            p_proj = transform(dem_to_proj, p_dem) if dem_to_proj else p_dem
            if p_proj.area >= min_barrier_area_m2:
                barrier_geoms.append(p_proj)

    if not barrier_geoms:
        return None

    unified_barrier = unary_union(barrier_geoms)
    if not unified_barrier.is_valid:
        unified_barrier = unified_barrier.buffer(0)

    log_msg(f"Topographic Barrier constructed: Area = {unified_barrier.area / 1e6:.2f} km^2 across {len(barrier_geoms)} components.")
    return unified_barrier
