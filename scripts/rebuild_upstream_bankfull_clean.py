import os
import sys
import time
import math
import numpy as np
import arcpy
import pyproj
from osgeo import gdal, ogr, osr
from scipy import ndimage
from scipy.spatial import cKDTree
from shapely import wkt as shp_wkt
from shapely.geometry import Point, LineString, MultiLineString, Polygon, MultiPolygon, box
from shapely.ops import transform, unary_union, linemerge, nearest_points

gdal.UseExceptions()
ogr.UseExceptions()
arcpy.env.overwriteOutput = True

repo_root = r"c:\Attic\Projects\Spatial\RiverAnalysisTool"
sys.path.insert(0, os.path.join(repo_root, "scripts"))

import RiverBodyExtractor as rbe

gdb_cur = os.path.join(repo_root, "Ganga_Current_Banklines.gdb")
gdb_gan = os.path.join(repo_root, "Ganga.gdb")
r_dir = os.path.join(repo_root, "river_inputs-20261109T053205Z-1-001", "river_inputs")

tif_gorge = os.path.join(r_dir, "gorge_test_2022_masks(1).tif")
tif_pied = os.path.join(r_dir, "piedmont_test_2022_masks.tif")
cop_dem_path = os.path.join(repo_root, "scratch", "DEM_Cache", "Copernicus_DSM_10_N30_00_E078_00.tif")

tr_3857_to_utm44 = pyproj.Transformer.from_crs("EPSG:3857", "EPSG:32644", always_xy=True)
tr_utm44_to_3857 = pyproj.Transformer.from_crs("EPSG:32644", "EPSG:3857", always_xy=True)
tr_utm44_to_wgs = pyproj.Transformer.from_crs("EPSG:32644", "EPSG:4326", always_xy=True)
tr_3857_to_4326 = pyproj.Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True)


def get_single_line(geom):
    if isinstance(geom, LineString):
        return geom
    if isinstance(geom, MultiLineString):
        coords = []
        for g in geom.geoms:
            coords.extend(list(g.coords))
        return LineString(coords)
    return geom


def tx_3857_to_utm44(g):
    return transform(tr_3857_to_utm44.transform, g)


def tx_utm44_to_3857(g):
    return transform(tr_utm44_to_3857.transform, g)


def densify_long_segments(line: LineString, max_seg_m: float = 200.0) -> LineString:
    coords = list(line.coords)
    if len(coords) < 2:
        return line
    out = [coords[0]]
    for k in range(len(coords) - 1):
        p0, p1 = coords[k], coords[k + 1]
        d = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
        if d > max_seg_m:
            n_sub = int(math.ceil(d / max_seg_m))
            for m in range(1, n_sub):
                t = m / float(n_sub)
                out.append((p0[0] + t * (p1[0] - p0[0]), p0[1] + t * (p1[1] - p0[1])))
        out.append(p1)
    return LineString(out)


def load_centerline_utm44():
    ds = ogr.Open(gdb_cur)
    lyr = ds.GetLayerByName("Ganga_2022_Centerline")
    parts = []
    f = lyr.GetNextFeature()
    while f is not None:
        g = shp_wkt.loads(f.GetGeometryRef().ExportToWkt())
        if isinstance(g, LineString):
            parts.append(g)
        elif isinstance(g, MultiLineString):
            parts.extend(list(g.geoms))
        f = lyr.GetNextFeature()
    u = unary_union(parts)
    merged = linemerge(u) if isinstance(u, MultiLineString) else u
    if isinstance(merged, MultiLineString):
        merged = max(merged.geoms, key=lambda x: x.length)
    coords = list(merged.coords)
    if coords[0][1] < coords[-1][1]:
        merged = LineString(coords[::-1])
    sub_wm = LineString([merged.interpolate(float(s)) for s in np.arange(0, min(160000.0, merged.length), 50.0)])
    return tx_3857_to_utm44(sub_wm)


def load_classified_features(cl_utm44, max_s_m=112500.0):
    ds = ogr.Open(gdb_gan)
    lyr = ds.GetLayerByName("Ganga_2022_Classified_Water_Features")
    bline = LineString([cl_utm44.interpolate(d) for d in np.linspace(0, min(max_s_m, cl_utm44.length), 400)])
    ux0, uy0, ux1, uy1 = bline.buffer(6000.0).bounds
    sx0, sy0 = tr_utm44_to_3857.transform(ux0, uy0)
    sx1, sy1 = tr_utm44_to_3857.transform(ux1, uy1)
    lyr.SetSpatialFilterRect(min(sx0, sx1), min(sy0, sy1), max(sx0, sx1), max(sy0, sy1))
    end_pt = cl_utm44.interpolate(min(max_s_m, cl_utm44.length))
    end_clip_box = box(ux0 - 2000.0, end_pt.y - 500.0, ux1 + 2000.0, uy1 + 5000.0)
    d1_polys, d0_polys = [], []
    for f in lyr:
        dom = f.GetField("In_Bankline_Domain")
        g = shp_wkt.loads(f.GetGeometryRef().ExportToWkt())
        gu = tx_3857_to_utm44(g)
        if not gu.is_valid:
            gu = gu.buffer(0)
        gu = gu.intersection(end_clip_box)
        if gu.is_empty:
            continue
        if dom == 1:
            d1_polys.append(gu)
        elif dom == 0:
            # Exclude distant off-river pits while keeping Haridwar-Shyampur active braided channels
            rsn = str(f.GetField("REASON_CODE") or "")
            if rsn == "POND_OR_PIT" and gu.distance(bline) > 300.0:
                d0_polys.append(gu)
    return d1_polys, d0_polys


def sample_copernicus_dsm_utm_grid(cop_ds, gt_utm, nx, ny):
    band = cop_ds.GetRasterBand(1)
    arr = band.ReadAsArray().astype(np.float32)
    cgt = cop_ds.GetGeoTransform()
    xs = gt_utm[0] + (np.arange(nx) + 0.5) * gt_utm[1]
    ys = gt_utm[3] + (np.arange(ny) + 0.5) * gt_utm[5]
    XX, YY = np.meshgrid(xs, ys)
    lon, lat = tr_utm44_to_wgs.transform(XX, YY)
    col = np.clip(np.floor((lon - cgt[0]) / cgt[1]).astype(int), 0, cop_ds.RasterXSize - 1)
    row = np.clip(np.floor((lat - cgt[3]) / cgt[5]).astype(int), 0, cop_ds.RasterYSize - 1)
    dem = arr[row, col]
    in_bounds = (
        (lon >= cgt[0])
        & (lon <= cgt[0] + cop_ds.RasterXSize * cgt[1])
        & (lat <= cgt[3])
        & (lat >= cgt[3] + cop_ds.RasterYSize * cgt[5])
    )
    return np.where(in_bounds, dem, np.nan)


def analyze_gorge_boundary(cl_utm, cop_ds):
    arr = cop_ds.GetRasterBand(1).ReadAsArray().astype(np.float32)
    cgt = cop_ds.GetGeoTransform()
    stns = np.arange(0, 80000, 500)
    rows = []
    z_list = []
    for s in stns:
        p = cl_utm.interpolate(float(s))
        p_a = cl_utm.interpolate(max(0.0, float(s) - 250.0))
        p_b = cl_utm.interpolate(min(cl_utm.length, float(s) + 250.0))
        dx, dy = p_b.x - p_a.x, p_b.y - p_a.y
        L = max(1e-6, np.hypot(dx, dy))
        nx, ny = -dy / L, dx / L

        def _samp(px, py):
            lon, lat = tr_utm44_to_wgs.transform(px, py)
            c = int((lon - cgt[0]) / cgt[1])
            r = int((lat - cgt[3]) / cgt[5])
            if 0 <= r < arr.shape[0] and 0 <= c < arr.shape[1]:
                return float(arr[r, c])
            return np.nan

        z_c_vals = [_samp(p.x + d * nx, p.y + d * ny) for d in [-30, 0, 30]]
        z_c = float(np.nanmin(z_c_vals)) if np.any(np.isfinite(z_c_vals)) else np.nan
        z_l = [(_samp(p.x + d * nx, p.y + d * ny) - z_c) for d in [150, 250, 350, 450]]
        z_r = [(_samp(p.x - d * nx, p.y - d * ny) - z_c) for d in [150, 250, 350, 450]]
        rel_l = float(np.nanmax(z_l)) if np.any(np.isfinite(z_l)) else np.nan
        rel_r = float(np.nanmax(z_r)) if np.any(np.isfinite(z_r)) else np.nan
        z_list.append(z_c)
        rows.append((s / 1000.0, z_c, rel_l, rel_r))

    gorge_km = 56.0
    for idx in range(len(rows) - 3):
        km = rows[idx][0]
        if km < 45.0:
            continue
        win_l = np.nanmedian([r[2] for r in rows[idx : idx + 4]])
        win_r = np.nanmedian([r[3] for r in rows[idx : idx + 4]])
        if win_l < 15.0 or win_r < 15.0:
            gorge_km = km
            break
    print(f"Copernicus DEM auto-detected bilateral Gorge exit km = {gorge_km:.2f} km (UTM cl)")
    return gorge_km, stns, np.array(z_list)


def extract_tile_water_polygons(tif_path, tag, cl_utm, stns, z_cl, cop_ds, d1_union, d0_union, gorge_end_km):
    ds = gdal.Open(tif_path)
    gt = ds.GetGeoTransform()
    nx, ny = ds.RasterXSize, ds.RasterYSize
    mndwi = ds.GetRasterBand(1).ReadAsArray()
    ndvi = ds.GetRasterBand(2).ReadAsArray()
    water = ds.GetRasterBand(4).ReadAsArray()

    tile_box = box(gt[0], gt[3] + ny * gt[5], gt[0] + nx * gt[1], gt[3])
    srs_utm44 = osr.SpatialReference()
    srs_utm44.ImportFromEPSG(32644)

    def _rasterize(geom):
        if geom.is_empty:
            return np.zeros((ny, nx), dtype=bool)
        inter = geom.intersection(tile_box)
        if inter.is_empty:
            return np.zeros((ny, nx), dtype=bool)
        mds = ogr.GetDriverByName("Memory").CreateDataSource("")
        mlyr = mds.CreateLayer("g", srs_utm44, ogr.wkbMultiPolygon)
        f = ogr.Feature(mlyr.GetLayerDefn())
        f.SetGeometry(ogr.CreateGeometryFromWkt(inter.wkt))
        mlyr.CreateFeature(f)
        rds = gdal.GetDriverByName("MEM").Create("", nx, ny, 1, gdal.GDT_Byte)
        rds.SetGeoTransform(gt)
        rds.GetRasterBand(1).Fill(0)
        gdal.RasterizeLayer(rds, [1], mlyr, burn_values=[1])
        return rds.ReadAsArray() == 1

    r_d1 = _rasterize(d1_union)
    r_d0 = _rasterize(d0_union)
    r_canal_excl = ndimage.binary_dilation(r_d0 & (~r_d1), iterations=2) & (~r_d1)

    dem = sample_copernicus_dsm_utm_grid(cop_ds, gt, nx, ny)
    valid_dem = np.isfinite(dem)
    dem_fill = np.where(valid_dem, dem, 0.0)
    gy, gx = np.gradient(dem_fill, 10.0)
    slope_deg = np.degrees(np.arctan(np.hypot(gx, gy)))
    slope_deg[ndimage.binary_dilation(~valid_dem, iterations=2)] = 0.0

    s_dense = np.arange(0, min(125000.0, cl_utm.length), 100.0)
    cl_pts = np.array([[cl_utm.interpolate(float(s)).x, cl_utm.interpolate(float(s)).y] for s in s_dense])
    fin_z = np.isfinite(z_cl)
    z_dense = np.interp(s_dense, stns[fin_z], z_cl[fin_z])
    tree = cKDTree(cl_pts)

    pure_w = (water == 1) | r_d1
    ys_idx, xs_idx = np.where(pure_w)
    px_x = gt[0] + (xs_idx + 0.5) * gt[1]
    px_y = gt[3] + (ys_idx + 0.5) * gt[5]
    dists, idxs = tree.query(np.column_stack([px_x, px_y]))
    px_stn_km = s_dense[idxs] / 1000.0
    px_zr = z_dense[idxs]
    px_dz = dem[ys_idx, xs_idx] - px_zr
    px_valid_dem = valid_dem[ys_idx, xs_idx]
    px_slope = slope_deg[ys_idx, xs_idx]
    px_ndvi = ndvi[ys_idx, xs_idx]
    px_mndwi = mndwi[ys_idx, xs_idx]

    is_gorge_px = px_stn_km <= gorge_end_km
    corridor_ok = np.where(is_gorge_px, dists <= 450.0, dists <= 2200.0)
    elev_ok = np.where(
        is_gorge_px & px_valid_dem,
        px_dz <= 12.0,
        np.where(px_valid_dem, px_dz <= 20.0, True),
    )
    spectral_shadow_bad = is_gorge_px & (px_ndvi > 1200) & (px_mndwi < 1500)
    steep_cliff_bad = is_gorge_px & px_valid_dem & (px_slope > 28.0) & ((px_dz > 5.0) | (px_mndwi < 1500))
    px_canal_bad = (~is_gorge_px) & r_canal_excl[ys_idx, xs_idx]

    keep_px = corridor_ok & elev_ok & (~spectral_shadow_bad) & (~steep_cliff_bad) & (~px_canal_bad)

    kept_mask = np.zeros((ny, nx), dtype=np.uint8)
    kept_mask[ys_idx[keep_px], xs_idx[keep_px]] = 1

    lbl, _ = ndimage.label(kept_mask)
    sizes = np.bincount(lbl.ravel())
    small_drop = sizes < 5
    small_drop[0] = False
    kept_mask[small_drop[lbl]] = 0

    print(
        f"Tile {os.path.basename(tif_path)} [{tag}]: raw_water_px={len(ys_idx)} -> kept_px={int(kept_mask.sum())} "
        f"(rej_elev={(~elev_ok).sum()}, rej_shadow={spectral_shadow_bad.sum()}, rej_cliff={steep_cliff_bad.sum()}, rej_pit={px_canal_bad.sum()})"
    )

    rds = gdal.GetDriverByName("MEM").Create("", nx, ny, 1, gdal.GDT_Byte)
    rds.SetGeoTransform(gt)
    rds.GetRasterBand(1).WriteArray(kept_mask)
    pds = ogr.GetDriverByName("Memory").CreateDataSource("")
    plyr = pds.CreateLayer("wpolys", srs_utm44, ogr.wkbPolygon)
    plyr.CreateField(ogr.FieldDefn("val", ogr.OFTInteger))
    gdal.Polygonize(rds.GetRasterBand(1), rds.GetRasterBand(1), plyr, 0)
    polys = []
    plyr.ResetReading()
    f = plyr.GetNextFeature()
    while f is not None:
        g = f.GetGeometryRef()
        if g is not None:
            p = shp_wkt.loads(g.ExportToWkt()).buffer(0)
            if p.is_valid and not p.is_empty and p.area >= 400.0:
                polys.append(p)
        f = plyr.GetNextFeature()
    return polys, kept_mask, gt


def water_dist_stats(bankline_utm, water_tree):
    if bankline_utm is None or bankline_utm.is_empty:
        return {}
    lines = [bankline_utm] if isinstance(bankline_utm, LineString) else list(bankline_utm.geoms)
    pts = []
    for ln in lines:
        for d in np.arange(0, ln.length, 25.0):
            pt = ln.interpolate(float(d))
            pts.append([pt.x, pt.y])
    if not pts:
        return {}
    d, _ = water_tree.query(np.array(pts))
    return {
        "n": len(d),
        "p50": float(np.percentile(d, 50)),
        "p90": float(np.percentile(d, 90)),
        "p95": float(np.percentile(d, 95)),
        "max": float(np.max(d)),
        "pct_30m": float(100.0 * np.mean(d <= 30.0)),
    }


def backup_if_needed(gdb_path, src_name, backup_name):
    src = os.path.join(gdb_path, src_name)
    dst = os.path.join(gdb_path, backup_name)
    if arcpy.Exists(src) and not arcpy.Exists(dst):
        arcpy.management.CopyFeatures(src, dst)
        print(f"Backed up {src_name} -> {backup_name}")


def save_line_to_gdb(gdb_path, fc_name, line_wm: LineString, utm_len_km: float):
    fc_path = os.path.join(gdb_path, fc_name)
    sr_wm = arcpy.SpatialReference(3857)
    try:
        if arcpy.Exists(fc_path):
            arcpy.management.Delete(fc_path)
        arcpy.management.CreateFeatureclass(gdb_path, fc_name, "POLYLINE", spatial_reference=sr_wm)
        arcpy.management.AddField(fc_path, "Length_km_UTM", "DOUBLE")
        with arcpy.da.InsertCursor(fc_path, ["SHAPE@WKT", "Length_km_UTM"]) as cur:
            cur.insertRow([line_wm.wkt, float(utm_len_km)])
        print(f"Saved {fc_path} via CreateFeatureclass (UTM len={utm_len_km:.2f} km)")
    except Exception as e:
        print(f"  Delete/Create failed ({e}), trying DeleteRows + InsertCursor...")
        arcpy.management.DeleteRows(fc_path)
        with arcpy.da.InsertCursor(fc_path, ["SHAPE@WKT", "Length_km_UTM"]) as cur:
            cur.insertRow([line_wm.wkt, float(utm_len_km)])
        print(f"Updated {fc_path} via DeleteRows + InsertCursor (UTM len={utm_len_km:.2f} km)")


def main():
    t_start = time.time()
    print("=" * 80)
    print("STEP 2: REBUILDING UPSTREAM BANKLINES (WATER-FIRST + COPERNICUS DSM GORGE-LOCK)")
    print("=" * 80)

    cl_utm = load_centerline_utm44()
    cop_ds = gdal.Open(cop_dem_path)
    gorge_km, stns, z_cl = analyze_gorge_boundary(cl_utm, cop_ds)

    # Cut cleanly at 112.5 km UTM along Ganga_2022_Centerline (~117.1 km ground on Simplified, meets Oct15_fill at ~111.25 km UTM)
    d1_polys, d0_polys = load_classified_features(cl_utm, max_s_m=112500.0)
    print(f"Loaded Classified Water Features: Domain 1={len(d1_polys)}, Domain 0 (pits)={len(d0_polys)}")
    d1_union = unary_union(d1_polys).buffer(0) if d1_polys else Polygon()
    d0_union = unary_union(d0_polys).buffer(0) if d0_polys else Polygon()

    cl_sub = LineString([cl_utm.interpolate(float(s)) for s in np.arange(0, 112550.0, 50.0)])

    polys_gorge, km_g, gt_g = extract_tile_water_polygons(
        tif_gorge, "gorge", cl_sub, stns, z_cl, cop_ds, d1_union, d0_union, gorge_km
    )
    polys_pied, km_p, gt_p = extract_tile_water_polygons(
        tif_pied, "pied", cl_sub, stns, z_cl, cop_ds, d1_union, d0_union, gorge_km
    )

    pied_south_y = gt_p[3] + km_p.shape[0] * gt_p[5]
    d1_tail = []
    for p in d1_polys:
        sc = cl_sub.project(p.representative_point())
        if 107000.0 <= sc <= 112500.0 and p.bounds[1] <= pied_south_y + 200.0 and p.area >= 1000.0:
            d1_tail.append(p)
    print(f"Extra Domain 1 tail polys past piedmont_test: {len(d1_tail)}")

    water_union = unary_union(polys_gorge + polys_pied + d1_tail).buffer(0)
    water_parts = list(water_union.geoms) if isinstance(water_union, MultiPolygon) else [water_union]
    water_parts = [p for p in water_parts if p.area >= 500.0]

    # Spatial trees for water-adherence verification
    g_pts = np.column_stack([
        gt_g[0] + (np.where(km_g == 1)[1] + 0.5) * gt_g[1],
        gt_g[3] + (np.where(km_g == 1)[0] + 0.5) * gt_g[5],
    ])
    p_pts = np.column_stack([
        gt_p[0] + (np.where(km_p == 1)[1] + 0.5) * gt_p[1],
        gt_p[3] + (np.where(km_p == 1)[0] + 0.5) * gt_p[5],
    ])
    tail_pts = []
    for tp in d1_tail:
        tx0, ty0, tx1, ty1 = tp.bounds
        for xx in np.arange(tx0, tx1 + 15.0, 20.0):
            for yy in np.arange(ty0, ty1 + 15.0, 20.0):
                if tp.contains(Point(float(xx), float(yy))):
                    tail_pts.append([float(xx), float(yy)])
    if tail_pts:
        p_pts = np.vstack([p_pts, np.array(tail_pts)])
    water_tree_g = cKDTree(g_pts)
    water_tree_p = cKDTree(p_pts)

    cl_wm = tx_utm44_to_3857(cl_sub)
    water_parts_wm = [tx_utm44_to_3857(p).simplify(2.0, preserve_topology=True).buffer(0) for p in water_parts]
    gorge_s_wm = cl_wm.project(tx_utm44_to_3857(cl_sub.interpolate(gorge_km * 1000.0)))

    unified_wm, connectors_wm = rbe.bridge_channel_gaps(
        water_parts_wm,
        cl_wm,
        bridge_width_m=lambda s: 55.0 if s <= gorge_s_wm else 80.0,
        welding_buffer_m=15.0,
        max_bridge_gap_m=7500.0,
        max_island_area_m2=1_500_000.0,
        max_braid_gap_m=lambda s: 120.0 if s <= gorge_s_wm else 550.0,
        min_braid_area_m2=15_000.0,
        min_braid_char_width_m=20.0,
        max_braid_dist_from_guide_m=lambda s: 400.0 if s <= gorge_s_wm else 1800.0,
        is_mountain_gorge=False,
    )
    if isinstance(unified_wm, MultiPolygon):
        pool = [g for g in unified_wm.geoms if g.area >= 30_000.0 and g.distance(cl_wm) <= 1800.0]
        if pool:
            pool.sort(key=lambda g: g.area, reverse=True)
            main_poly = pool[0]
            rest = pool[1:]
            while rest:
                best_idx, best_d, best_pair = -1, 1e12, None
                main_s = main_poly.simplify(10.0, preserve_topology=True)
                for k, g in enumerate(rest):
                    g_s = g.simplify(10.0, preserve_topology=True)
                    d_gap = main_s.distance(g_s)
                    if d_gap < best_d:
                        best_d = d_gap
                        best_idx = k
                        best_pair = nearest_points(main_s, g_s)
                if best_idx >= 0 and best_d <= 7500.0:
                    g_pick = rest.pop(best_idx)
                    b_geom = LineString([best_pair[0], best_pair[1]]).buffer(40.0)
                    main_poly = unary_union([main_poly, g_pick, b_geom]).buffer(0)
                else:
                    break
            unified_wm = main_poly
        if isinstance(unified_wm, MultiPolygon):
            unified_wm = max(unified_wm.geoms, key=lambda g: g.area)

    unified_wm = rbe.tier3_eradicate_holes(unified_wm, max_island_area_m2=1_500_000.0)
    unified_wm = unified_wm.simplify(3.0, preserve_topology=True).buffer(0)
    if isinstance(unified_wm, MultiPolygon):
        unified_wm = max(unified_wm.geoms, key=lambda g: g.area)

    lb_raw, rb_raw = rbe.split_banks_from_polygon(unified_wm, cl_wm, corridor_width=5000.0)
    lb_raw = rbe.tier5_trim_end_caps(get_single_line(lb_raw), trim_distance_m=150.0)
    rb_raw = rbe.tier5_trim_end_caps(get_single_line(rb_raw), trim_distance_m=150.0)

    split_pt_wm = cl_wm.interpolate(gorge_s_wm)

    def _split_line_at_station(line, split_pt):
        if isinstance(line, MultiLineString):
            line = linemerge(line)
            if isinstance(line, MultiLineString):
                line = max(line.geoms, key=lambda g: g.length)
        coords = list(line.coords)
        if cl_wm.project(Point(coords[0])) > cl_wm.project(Point(coords[-1])):
            coords = coords[::-1]
            line = LineString(coords)
        dists = [Point(c).distance(split_pt) for c in coords]
        idx = int(np.argmin(dists))
        if idx <= 1:
            return None, line
        if idx >= len(coords) - 2:
            return line, None
        return LineString(coords[: idx + 1]), LineString(coords[idx:])

    lb_gorge_wm, lb_pied_wm = _split_line_at_station(lb_raw, split_pt_wm)
    rb_gorge_wm, rb_pied_wm = _split_line_at_station(rb_raw, split_pt_wm)
    cl_guide_s = cl_wm.simplify(15.0, preserve_topology=True)

    # Gorge: Prune ONLY tight tributary-mouth spurs (neck <= 160 m), preserve all canyon bends
    if lb_gorge_wm is not None:
        lb_gorge_wm = rbe.prune_hairpin_loops(
            lb_gorge_wm, max_neck_width=160.0, min_loop_length=250.0, max_loop_length=2500.0,
            opposite_bank=rb_gorge_wm, guide_line=cl_guide_s, max_passes=2
        )
    if rb_gorge_wm is not None:
        rb_gorge_wm = rbe.prune_hairpin_loops(
            rb_gorge_wm, max_neck_width=160.0, min_loop_length=250.0, max_loop_length=2500.0,
            opposite_bank=lb_gorge_wm, guide_line=cl_guide_s, max_passes=2
        )
    lb_gorge_clean = rbe.smooth_bankline_two_step(lb_gorge_wm, cell_size=10.0, is_mountain_gorge=True, prune_hairpins=False, prune_confluence_loops=False) if lb_gorge_wm else None
    rb_gorge_clean = rbe.smooth_bankline_two_step(rb_gorge_wm, cell_size=10.0, is_mountain_gorge=True, prune_hairpins=False, prune_confluence_loops=False) if rb_gorge_wm else None

    # Piedmont: Dimensionless confluence pruning + hairpin pruning + adaptive smoothing
    lb_pied_s = lb_pied_wm.simplify(4.0, preserve_topology=True) if lb_pied_wm else None
    rb_pied_s = rb_pied_wm.simplify(4.0, preserve_topology=True) if rb_pied_wm else None
    rb_guard = rb_pied_s.simplify(15.0, preserve_topology=True) if rb_pied_s else None
    lb_p1, _ = rbe.prune_dimensionless_confluence_loops(lb_pied_s, cl_guide_s, opposite_bank=rb_guard, xi_threshold=0.18, eta_threshold=0.18, max_mouth_width_m=900.0, step_val=3) if lb_pied_s else (None, [])
    lb_guard = lb_p1.simplify(15.0, preserve_topology=True) if lb_p1 else None
    rb_p1, _ = rbe.prune_dimensionless_confluence_loops(rb_pied_s, cl_guide_s, opposite_bank=lb_guard, xi_threshold=0.18, eta_threshold=0.18, max_mouth_width_m=900.0, step_val=3) if rb_pied_s else (None, [])
    lb_p2 = rbe.prune_hairpin_loops(lb_p1, max_neck_width=860.0, min_loop_length=350.0, max_loop_length=25000.0, opposite_bank=rb_guard, guide_line=cl_guide_s, max_passes=4) if lb_p1 else None
    lb_guard2 = lb_p2.simplify(15.0, preserve_topology=True) if lb_p2 else None
    rb_p2 = rbe.prune_hairpin_loops(rb_p1, max_neck_width=860.0, min_loop_length=350.0, max_loop_length=25000.0, opposite_bank=lb_guard2, guide_line=cl_guide_s, max_passes=4) if rb_p1 else None
    lb_pied_clean = rbe.smooth_bankline_two_step(lb_p2, cell_size=10.0, is_mountain_gorge=False, prune_hairpins=False, prune_confluence_loops=False) if lb_p2 else None
    rb_pied_clean = rbe.smooth_bankline_two_step(rb_p2, cell_size=10.0, is_mountain_gorge=False, prune_hairpins=False, prune_confluence_loops=False) if rb_p2 else None

    def _join(a, b):
        if a is None or a.is_empty:
            return b
        if b is None or b.is_empty:
            return a
        ca, cb = list(a.coords), list(b.coords)
        if Point(ca[-1]).distance(Point(cb[-1])) < Point(ca[-1]).distance(Point(cb[0])):
            cb = cb[::-1]
        return LineString(ca + cb[1:])

    lb_wm = _join(lb_gorge_clean, lb_pied_clean)
    rb_wm = _join(rb_gorge_clean, rb_pied_clean)
    lb_wm, rb_wm = rbe.enforce_non_crossing_banks(lb_wm, rb_wm, guide_line=cl_wm, min_clearance_m=10.0)
    lb_fin = densify_long_segments(get_single_line(lb_wm), max_seg_m=200.0)
    rb_fin = densify_long_segments(get_single_line(rb_wm), max_seg_m=200.0)

    lb_gorge_utm = tx_3857_to_utm44(lb_gorge_clean) if lb_gorge_clean else None
    rb_gorge_utm = tx_3857_to_utm44(rb_gorge_clean) if rb_gorge_clean else None
    lb_pied_utm = tx_3857_to_utm44(lb_pied_clean) if lb_pied_clean else None
    rb_pied_utm = tx_3857_to_utm44(rb_pied_clean) if rb_pied_clean else None
    lb_utm = tx_3857_to_utm44(lb_fin)
    rb_utm = tx_3857_to_utm44(rb_fin)

    print("WATER-ADHERENCE QA (dist to kept water pixel center in UTM m):")
    print("  Gorge LB:", water_dist_stats(lb_gorge_utm, water_tree_g))
    print("  Gorge RB:", water_dist_stats(rb_gorge_utm, water_tree_g))
    print("  Pied  LB:", water_dist_stats(lb_pied_utm, water_tree_p))
    print("  Pied  RB:", water_dist_stats(rb_pied_utm, water_tree_p))

    with arcpy.da.SearchCursor(os.path.join(gdb_gan, "Ganga_Centerline_Simplified"), ["SHAPE@WKT"]) as cur:
        cl_simp_wm = get_single_line(shp_wkt.loads(next(cur)[0]))
    scale_ground = 1770.80 / (cl_simp_wm.length / 1000.0)
    lb_stns = [(cl_simp_wm.project(Point(c)) / 1000.0) * scale_ground for c in lb_fin.coords]
    rb_stns = [(cl_simp_wm.project(Point(c)) / 1000.0) * scale_ground for c in rb_fin.coords]

    print(f"FINAL Upstream_v1_8 Left Bank : UTM_len={lb_utm.length/1000.0:.2f} km | ground_stn=[{min(lb_stns):.2f}, {max(lb_stns):.2f}] km | is_simple={lb_fin.is_simple}")
    print(f"FINAL Upstream_v1_8 Right Bank: UTM_len={rb_utm.length/1000.0:.2f} km | ground_stn=[{min(rb_stns):.2f}, {max(rb_stns):.2f}] km | is_simple={rb_fin.is_simple}")
    print(f"Cross-bank intersections: {'0 (PASS)' if not lb_fin.intersects(rb_fin) else 'FAIL'}")

    backup_if_needed(gdb_cur, "Ganga_2022_Left_Bank_Upstream_v1_8", "Ganga_2022_Left_Bank_Upstream_v1_8_pre_fix_backup")
    backup_if_needed(gdb_cur, "Ganga_2022_Right_Bank_Upstream_v1_8", "Ganga_2022_Right_Bank_Upstream_v1_8_pre_fix_backup")

    save_line_to_gdb(gdb_cur, "Ganga_2022_Left_Bank_Upstream_v1_8", lb_fin, lb_utm.length / 1000.0)
    save_line_to_gdb(gdb_cur, "Ganga_2022_Right_Bank_Upstream_v1_8", rb_fin, rb_utm.length / 1000.0)
    print(f"Completed Step 2 in {time.time() - t_start:.1f}s")


if __name__ == "__main__":
    main()
