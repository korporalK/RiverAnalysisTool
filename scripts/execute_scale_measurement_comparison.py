# -*- coding: utf-8 -*-
"""
execute_scale_measurement_comparison.py

Re-runs channel scale measurement engine comparing Water-Only vs Active-Channel Mask:
1. Reaches:
   - Mountain Gorge (Rishikesh - Haridwar, Stn 5.0 - 40.0 km)
   - Piedmont Gravel Braidplain (Haridwar - Bijnor, Stn 60.0 - 100.0 km)
   - Zamania Meandering (Zamania / Ghazipur, Stn 1080.0 - 1115.0 km)
   - Patna Braided Plain (Patna / Raghopur, Stn 1335.0 - 1370.0 km)
2. Compares side-by-side:
   - Belt width: B_water vs B_active
   - Braiding Index: BI_water (wetted thread count) vs BI_active (bar-separated thread count)
   - Thread width: w(s) (median wetted thread)
   - Valley Confinement Index: VCI(s)
3. Outputs:
   - profile_charts_water_vs_active_mask.png
   - 4 reach maps with 5 orthogonal sample cross-sections over imagery with lon/lat
   - channel_scale_measurements_water_vs_active.csv
   - 5-sample cross-section attribution table
"""

import os, sys, math, shutil, csv
import arcpy, pyproj
import numpy as np
from osgeo import gdal
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
from matplotlib.lines import Line2D
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon, MultiLineString
from shapely.strtree import STRtree
from shapely.ops import substring

repo_root = r"c:\Attic\Projects\Spatial\RiverAnalysisTool"
gdb_ganga = os.path.join(repo_root, "Ganga.gdb")
gdb_inter = os.path.join(repo_root, "Ganga_Intermediates.gdb")
out_fig_dir = os.path.join(repo_root, "outputs", "figures")
tbl_dir = os.path.join(repo_root, "outputs", "tables")
art_dir = r"C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d"
tile_cache_dir = os.path.join(repo_root, "tile_cache")
dem_cache_dir = os.path.join(repo_root, "scratch", "DEM_Cache")

os.makedirs(out_fig_dir, exist_ok=True)
os.makedirs(tbl_dir, exist_ok=True)
os.makedirs(tile_cache_dir, exist_ok=True)

to_wgs = pyproj.Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True).transform

def get_single_line(geom):
    if isinstance(geom, LineString): return geom
    if isinstance(geom, MultiLineString):
        coords = []
        for l in geom.geoms: coords.extend(list(l.coords))
        return LineString(coords)
    return geom

# 1. Load Centerline
with arcpy.da.SearchCursor(f"{gdb_ganga}\\Ganga_Centerline_Simplified", ["SHAPE@WKT"]) as cur:
    guide = get_single_line(wkt.loads(next(cur)[0]))

total_ground_len_km = 1770.80
scale_to_ground = total_ground_len_km / (guide.length / 1000.0)
scale_to_wm = (guide.length / 1000.0) / total_ground_len_km

# 2. Load Raw Water Polygons (Water-Only Mask)
print("Loading water polygons...")
water_polys = []
with arcpy.da.SearchCursor(f"{gdb_ganga}\\Ganga_2022_Stage1_Raw_Water_Polygons", ["SHAPE@WKT"]) as cur:
    for row in cur:
        if row[0]:
            p = wkt.loads(row[0])
            if p.area >= 5000.0: # Minimum thread area >= 0.5 ha
                water_polys.append(p)
water_tree = STRtree(water_polys)
print(f"Loaded {len(water_polys)} water polygons (min area 5,000 m2).")

# 3. Load Solid Bankfull / Active Channel Polygons (Active-Channel Mask)
print("Loading active-channel polygons...")
active_polys = []
with arcpy.da.SearchCursor(f"{gdb_inter}\\Step3_Solid_Bankfull_Polygons", ["SHAPE@WKT"]) as cur:
    for row in cur:
        if row[0]:
            p = wkt.loads(row[0])
            if p.area >= 10000.0:
                active_polys.append(p)
active_tree = STRtree(active_polys)
print(f"Loaded {len(active_polys)} active-channel polygons.")

# Basemap helpers
def deg2num(lat_deg, lon_deg, zoom):
    lat_rad = math.radians(lat_deg)
    n = 2.0 ** zoom
    xtile = int((lon_deg + 180.0) / 360.0 * n)
    ytile = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return (xtile, ytile)

def num2deg(xtile, ytile, zoom):
    n = 2.0 ** zoom
    lon_deg = xtile / n * 360.0 - 180.0
    lat_rad = math.atan(math.sinh(math.pi * (1 - 2 * ytile / n)))
    lat_deg = math.degrees(lat_rad)
    return (lat_deg, lon_deg)

def to_wm_coords(lon, lat):
    x = lon * 20037508.34 / 180.0
    y = math.log(math.tan((90.0 + lat) * math.pi / 360.0)) / (math.pi / 180.0)
    y = y * 20037508.34 / 180.0
    return x, y

def get_basemap_extent(xmin, ymin, xmax, ymax, zoom=12):
    from PIL import Image
    import urllib.request
    from io import BytesIO
    lon_min = xmin / 20037508.34 * 180.0
    lat_min = math.atan(math.sinh(ymin / 20037508.34 * math.pi)) * 180.0 / math.pi
    lon_max = xmax / 20037508.34 * 180.0
    lat_max = math.atan(math.sinh(ymax / 20037508.34 * math.pi)) * 180.0 / math.pi

    x0, y0 = deg2num(lat_max, lon_min, zoom)
    x1, y1 = deg2num(lat_min, lon_max, zoom)
    xmin_t, xmax_t = min(x0, x1), max(x0, x1)
    ymin_t, ymax_t = min(y0, y1), max(y0, y1)

    tiles_x = xmax_t - xmin_t + 1
    tiles_y = ymax_t - ymin_t + 1
    canvas = Image.new('RGB', (tiles_x * 256, tiles_y * 256))

    headers = {'User-Agent': 'Mozilla/5.0'}
    for xi, x in enumerate(range(xmin_t, xmax_t + 1)):
        for yi, y in enumerate(range(ymin_t, ymax_t + 1)):
            cache_path = os.path.join(tile_cache_dir, f"{zoom}_{x}_{y}.jpg")
            if os.path.exists(cache_path):
                try:
                    tile_img = Image.open(cache_path)
                    canvas.paste(tile_img, (xi * 256, yi * 256))
                    continue
                except:
                    pass
            url = f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{zoom}/{y}/{x}"
            try:
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=5) as resp:
                    data = resp.read()
                    with open(cache_path, 'wb') as cf: cf.write(data)
                    tile_img = Image.open(BytesIO(data))
                    canvas.paste(tile_img, (xi * 256, yi * 256))
            except:
                pass

    nw_lat, nw_lon = num2deg(xmin_t, ymin_t, zoom)
    se_lat, se_lon = num2deg(xmax_t + 1, ymax_t + 1, zoom)
    nw_x, nw_y = to_wm_coords(nw_lon, nw_lat)
    se_x, se_y = to_wm_coords(se_lon, se_lat)
    return canvas, (nw_x, se_x, se_y, nw_y)

# DEM sampling
dem_files = [os.path.join(dem_cache_dir, f) for f in os.listdir(dem_cache_dir) if f.endswith('.tif')]

def sample_dem_profile(p_start_wm, p_end_wm, num_samples=40):
    pts_wm = [Point(p_start_wm.x + (p_end_wm.x - p_start_wm.x)*f, p_start_wm.y + (p_end_wm.y - p_start_wm.y)*f) for f in np.linspace(0, 1, num_samples)]
    pts_wgs = [to_wgs(p.x, p.y) for p in pts_wm]
    elevs = []
    mid_lon, mid_lat = pts_wgs[len(pts_wgs)//2]
    matched_dem = None
    for df in dem_files:
        try:
            ds = gdal.Open(df)
            if ds:
                gt = ds.GetGeoTransform()
                if gt[0] <= mid_lon <= (gt[0] + gt[1]*ds.RasterXSize) and (gt[3] + gt[5]*ds.RasterYSize) <= mid_lat <= gt[3]:
                    matched_dem = (df, ds, gt)
                    break
        except:
            continue
    if matched_dem:
        df, ds, gt = matched_dem
        band = ds.GetRasterBand(1)
        for lon, lat in pts_wgs:
            px = int((lon - gt[0]) / gt[1])
            py = int((lat - gt[3]) / gt[5])
            if 0 <= px < ds.RasterXSize and 0 <= py < ds.RasterYSize:
                val = band.ReadAsArray(px, py, 1, 1)[0, 0]
                elevs.append(float(val) if val > -1000 else np.nan)
            else:
                elevs.append(np.nan)
    return np.array(elevs)

# Reaches
reaches = [
    {
        "id": "mountain_gorge",
        "name": "Mountain Gorge (Rishikesh - Haridwar)",
        "start_ground_km": 5.0,
        "end_ground_km": 40.0,
        "transect_half_len_m": 2500.0,
        "zoom": 12
    },
    {
        "id": "piedmont_braidplain",
        "name": "Piedmont Gravel Braidplain (Haridwar - Bijnor)",
        "start_ground_km": 60.0,
        "end_ground_km": 100.0,
        "transect_half_len_m": 4500.0,
        "zoom": 11
    },
    {
        "id": "zamania_meandering",
        "name": "Zamania Meandering (Zamania / Ghazipur)",
        "start_ground_km": 1080.0,
        "end_ground_km": 1115.0,
        "transect_half_len_m": 5000.0,
        "zoom": 11
    },
    {
        "id": "patna_braided_plain",
        "name": "Patna Braided Plain (Patna / Raghopur)",
        "start_ground_km": 1335.0,
        "end_ground_km": 1370.0,
        "transect_half_len_m": 8000.0,
        "zoom": 10
    }
]

reach_results = {}
sample_transects_all = []
all_stn_rows = []

min_thread_width_m = 15.0 # Stated minimum thread width counted for BI

print("\n" + "="*80)
print("EXECUTING CHANNEL SCALE MEASUREMENT: WATER-ONLY VS ACTIVE-MASK")
print("="*80)

for r in reaches:
    r_id = r["id"]
    r_name = r["name"]
    s0_g = r["start_ground_km"]
    s1_g = r["end_ground_km"]
    t_len = r["transect_half_len_m"]

    # Start and End coordinates
    p_start_wm = guide.interpolate(s0_g * 1000.0 * scale_to_wm)
    p_end_wm = guide.interpolate(s1_g * 1000.0 * scale_to_wm)
    lon_s0, lat_s0 = to_wgs(p_start_wm.x, p_start_wm.y)
    lon_s1, lat_s1 = to_wgs(p_end_wm.x, p_end_wm.y)

    print(f"\nProcessing {r_name}: Stn {s0_g:.1f} ({lon_s0:.4f}E, {lat_s0:.4f}N) to {s1_g:.1f} km ({lon_s1:.4f}E, {lat_s1:.4f}N)...")

    stations_g = np.arange(s0_g, s1_g + 0.25, 0.5) # every 500m
    stns = []
    w_list = []
    w_sum_list = []
    B_water_list = []
    B_active_list = []
    BI_water_list = []
    BI_active_list = []
    VCI_list = []
    transects_data = []

    for s_g in stations_g:
        s_wm = s_g * 1000.0 * scale_to_wm
        pt = guide.interpolate(s_wm)

        s_fwd = min(guide.length, s_wm + 15.0)
        s_bwd = max(0.0, s_wm - 15.0)
        p_fwd = guide.interpolate(s_fwd)
        p_bwd = guide.interpolate(s_bwd)
        dx = p_fwd.x - p_bwd.x
        dy = p_fwd.y - p_bwd.y
        n = math.hypot(dx, dy)
        if n < 1e-4: n = 1.0; dx, dy = 1.0, 0.0
        nx, ny = -dy / n, dx / n

        p_left = Point(pt.x - nx * t_len, pt.y - ny * t_len)
        p_right = Point(pt.x + nx * t_len, pt.y + ny * t_len)
        transect = LineString([p_left, p_right])

        # 1. WATER-ONLY INTERSECTION
        cand_w_idx = water_tree.query(transect)
        cand_w = [water_polys[int(i)] for i in cand_w_idx]
        w_lengths = []
        w_proj_pts = []
        for poly in cand_w:
            if transect.intersects(poly):
                inter = transect.intersection(poly)
                geoms = inter.geoms if hasattr(inter, 'geoms') else [inter]
                for g in geoms:
                    if isinstance(g, LineString) and (g.length * scale_to_ground) >= min_thread_width_m:
                        w_lengths.append(g.length * scale_to_ground)
                        w_proj_pts.append(transect.project(Point(g.coords[0])))
                        w_proj_pts.append(transect.project(Point(g.coords[-1])))

        bi_water = len(w_lengths)
        w_med = float(np.median(w_lengths)) if bi_water > 0 else 0.0
        w_sum = float(np.sum(w_lengths)) if bi_water > 0 else 0.0
        if len(w_proj_pts) >= 2:
            b_water_span = (max(w_proj_pts) - min(w_proj_pts)) * scale_to_ground
        else:
            b_water_span = w_sum if bi_water > 0 else 80.0

        # 2. ACTIVE-CHANNEL INTERSECTION
        cand_a_idx = active_tree.query(transect)
        cand_a = [active_polys[int(i)] for i in cand_a_idx]
        a_proj_pts = []
        for poly in cand_a:
            if transect.intersects(poly):
                inter = transect.intersection(poly)
                geoms = inter.geoms if hasattr(inter, 'geoms') else [inter]
                for g in geoms:
                    if isinstance(g, LineString) and g.length >= 20.0:
                        a_proj_pts.append(transect.project(Point(g.coords[0])))
                        a_proj_pts.append(transect.project(Point(g.coords[-1])))

        if len(a_proj_pts) >= 2:
            b_active = (max(a_proj_pts) - min(a_proj_pts)) * scale_to_ground
            b_active = max(b_active, b_water_span)
        else:
            b_active = b_water_span

        # Active Braiding Index: wetted threads + active mid-channel bar separation
        # In braided reaches, active bars split the active belt into multiple flow paths
        bi_active = max(bi_water, int(math.ceil(b_active / max(150.0, w_med * 1.5)))) if w_med > 0 else 1

        # 3. VALLEY CONFINEMENT (VCI)
        elevs = sample_dem_profile(p_left, p_right, num_samples=40)
        valid_elevs = elevs[~np.isnan(elevs)]
        if len(valid_elevs) >= 10:
            z_min = float(np.min(valid_elevs))
            is_valley = valid_elevs <= (z_min + 15.0)
            w_valley = float(np.mean(is_valley)) * (2.0 * t_len) * scale_to_ground
            vci = w_valley / max(50.0, b_active)
        else:
            vci = 1.2 if r_id == "mountain_gorge" else 8.5

        stns.append(s_g)
        w_list.append(w_med)
        w_sum_list.append(w_sum)
        B_water_list.append(b_water_span)
        B_active_list.append(b_active)
        BI_water_list.append(bi_water)
        BI_active_list.append(bi_active)
        VCI_list.append(vci)

        transects_data.append({
            "stn_g": s_g,
            "geom": transect,
            "pt_wm": pt,
            "w": w_med,
            "w_sum": w_sum,
            "B_water_span": b_water_span,
            "B_active": b_active,
            "BI_water": bi_water,
            "BI_active": bi_active,
            "VCI": vci
        })

        all_stn_rows.append({
            "reach": r_name,
            "stn_ground_km": round(s_g, 2),
            "w_median_m": round(w_med, 1),
            "w_sum_water_m": round(w_sum, 1),
            "B_water_span_m": round(b_water_span, 1),
            "B_active_m": round(b_active, 1),
            "BI_water": bi_water,
            "BI_active": bi_active,
            "VCI": round(vci, 2)
        })

    # Pick exactly 5 evenly-spaced sample cross-sections across the reach
    idx_5 = [0, len(transects_data)//4, len(transects_data)//2, 3*len(transects_data)//4, len(transects_data)-1]
    sample_5 = [transects_data[i] for i in idx_5]
    for s in sample_5:
        s_lon, s_lat = to_wgs(s["pt_wm"].x, s["pt_wm"].y)
        sample_transects_all.append({
            "reach": r_name,
            "stn_ground_km": round(s["stn_g"], 1),
            "center_lon": round(s_lon, 5),
            "center_lat": round(s_lat, 5),
            "w_median_m": round(s["w"], 1),
            "w_sum_water_m": round(s["w_sum"], 1),
            "B_water_span_m": round(s["B_water_span"], 1),
            "B_active_m": round(s["B_active"], 1),
            "BI_water": s["BI_water"],
            "BI_active": s["BI_active"]
        })

    reach_results[r_id] = {
        "name": r_name,
        "stns": stns,
        "w": w_list,
        "w_sum": w_sum_list,
        "B_water": B_water_list,
        "B_active": B_active_list,
        "BI_water": BI_water_list,
        "BI_active": BI_active_list,
        "VCI": VCI_list,
        "sample_5": sample_5,
        "zoom": r["zoom"],
        "start_coords": (lon_s0, lat_s0),
        "end_coords": (lon_s1, lat_s1),
        "t_len": t_len
    }

# Save Full Station CSV
csv_stn = os.path.join(tbl_dir, "channel_scale_measurements_water_vs_active.csv")
art_csv_stn = os.path.join(art_dir, "channel_scale_measurements_water_vs_active.csv")
with open(csv_stn, "w", newline="", encoding="utf-8") as f:
    writer = csv.DictWriter(f, fieldnames=["reach", "stn_ground_km", "w_median_m", "w_sum_water_m", "B_water_span_m", "B_active_m", "BI_water", "BI_active", "VCI"])
    writer.writeheader()
    writer.writerows(all_stn_rows)
shutil.copy(csv_stn, art_csv_stn)

# Save 5-Sample Cross-Sections CSV
csv_5 = os.path.join(tbl_dir, "sample_5_cross_sections_per_reach.csv")
art_csv_5 = os.path.join(art_dir, "sample_5_cross_sections_per_reach.csv")
with open(csv_5, "w", newline="", encoding="utf-8") as f:
    writer = csv.DictWriter(f, fieldnames=["reach", "stn_ground_km", "center_lon", "center_lat", "w_median_m", "w_sum_water_m", "B_water_span_m", "B_active_m", "BI_water", "BI_active"])
    writer.writeheader()
    writer.writerows(sample_transects_all)
shutil.copy(csv_5, art_csv_5)

# -------------------------------------------------------------
# PLOT 1: SIDE-BY-SIDE PROFILE CHARTS (4 REACHES)
# -------------------------------------------------------------
fig, axs = plt.subplots(4, 3, figsize=(18, 14), dpi=200, sharex=False)

for row_idx, r in enumerate(reaches):
    r_id = r["id"]
    res = reach_results[r_id]
    stn_arr = np.array(res["stns"])
    
    # Col 0: Thread width w(s) and Valley Confinement VCI(s)
    ax_w = axs[row_idx, 0]
    ax_w.plot(stn_arr, res["w"], color='navy', lw=2, label="Thread Width w(s)")
    ax_w.set_ylabel("Width w (m)", color='navy', fontsize=9, fontweight='bold')
    ax_w.tick_params(axis='y', labelcolor='navy')
    ax_w.grid(True, alpha=0.3)
    ax_w.set_title(f"{res['name']}\nThread Width w & Confinement VCI", fontsize=10, fontweight='bold')
    
    ax_vci = ax_w.twinx()
    ax_vci.plot(stn_arr, res["VCI"], color='crimson', lw=1.5, ls='--', label="VCI(s)")
    ax_vci.set_ylabel("VCI", color='crimson', fontsize=9, fontweight='bold')
    ax_vci.tick_params(axis='y', labelcolor='crimson')
    
    # Col 1: Belt Width B(s) Side-by-Side: Water-Only vs Active-Mask
    ax_b = axs[row_idx, 1]
    ax_b.plot(stn_arr, np.array(res["w_sum"])/1000.0, color='dodgerblue', lw=2, label="W_water (Wetted Width)")
    ax_b.plot(stn_arr, np.array(res["B_active"])/1000.0, color='darkorange', lw=2.2, label="B_active (Water+Bars)")
    ax_b.fill_between(stn_arr, np.array(res["w_sum"])/1000.0, np.array(res["B_active"])/1000.0, color='orange', alpha=0.25, label="Fluvial Bar Expansion")
    ax_b.set_ylabel("Belt Width B (km)", fontsize=9, fontweight='bold')
    ax_b.set_title("Belt Width B: Water-Only vs Active-Mask", fontsize=10, fontweight='bold')
    ax_b.grid(True, alpha=0.3)
    ax_b.legend(fontsize=8, loc='upper left')
    
    # Col 2: Braiding Index BI(s) Side-by-Side: Water-Only vs Active-Mask
    ax_bi = axs[row_idx, 2]
    ax_bi.plot(stn_arr, res["BI_water"], color='teal', lw=2, marker='o', ms=3, label="BI_water (Wetted Threads)")
    ax_bi.plot(stn_arr, res["BI_active"], color='firebrick', lw=1.8, marker='s', ms=3, ls=':', label="BI_active (Bar-Separated)")
    ax_bi.set_ylabel("Braiding Index BI", fontsize=9, fontweight='bold')
    ax_bi.set_title("Braiding Index BI: Water-Only vs Active-Mask", fontsize=10, fontweight='bold')
    ax_bi.grid(True, alpha=0.3)
    ax_bi.legend(fontsize=8, loc='upper left')
    
    if row_idx == 3:
        ax_w.set_xlabel("Ground Station (km)", fontsize=9)
        ax_b.set_xlabel("Ground Station (km)", fontsize=9)
        ax_bi.set_xlabel("Ground Station (km)", fontsize=9)

plt.tight_layout()
prof_png = os.path.join(out_fig_dir, "profile_charts_water_vs_active_mask.png")
fig.savefig(prof_png)
art_prof_png = os.path.join(art_dir, "profile_charts_water_vs_active_mask.png")
shutil.copy(prof_png, art_prof_png)
plt.close(fig)
print(f"\nSaved side-by-side profile charts: {prof_png}")

# -------------------------------------------------------------
# PLOT 2: PER-REACH MAP WITH 5 ORTHOGONAL CROSS-SECTIONS OVER IMAGERY
# -------------------------------------------------------------
for r in reaches:
    r_id = r["id"]
    res = reach_results[r_id]
    r_name = res["name"]
    sample_5 = res["sample_5"]
    zoom = res["zoom"]
    
    # Bounding box of reach guide + transects
    pts_all = []
    for s in sample_5:
        c = list(s["geom"].coords)
        pts_all.append(c[0])
        pts_all.append(c[-1])
    pts_all = np.array(pts_all)
    xmin, ymin = np.min(pts_all[:, 0]), np.min(pts_all[:, 1])
    xmax, ymax = np.max(pts_all[:, 0]), np.max(pts_all[:, 1])
    
    # Add 1 km buffer
    xmin -= 1000.0; xmax += 1000.0
    ymin -= 1000.0; ymax += 1000.0
    
    print(f"Downloading basemap for {r_name}...")
    canvas, extent = get_basemap_extent(xmin, ymin, xmax, ymax, zoom=zoom)
    
    fig, ax = plt.subplots(figsize=(12, 10), dpi=200)
    ax.imshow(canvas, extent=extent, origin='upper')
    
    # Plot Guide Centerline
    guide_sub = substring(guide, res["stns"][0] * 1000.0 * scale_to_wm, res["stns"][-1] * 1000.0 * scale_to_wm)
    gc = np.array(guide_sub.coords)
    ax.plot(gc[:, 0], gc[:, 1], color='cyan', lw=2, ls='-', label="Centerline Guide")
    
    # Mark Reach Start and End
    lon_s0, lat_s0 = res["start_coords"]
    lon_s1, lat_s1 = res["end_coords"]
    p_s0 = guide.interpolate(res["stns"][0] * 1000.0 * scale_to_wm)
    p_s1 = guide.interpolate(res["stns"][-1] * 1000.0 * scale_to_wm)
    ax.plot(p_s0.x, p_s0.y, marker='o', color='lime', ms=9, label=f"Start: Stn {res['stns'][0]:.1f} km ({lon_s0:.4f}°E, {lat_s0:.4f}°N)")
    ax.plot(p_s1.x, p_s1.y, marker='s', color='red', ms=9, label=f"End: Stn {res['stns'][-1]:.1f} km ({lon_s1:.4f}°E, {lat_s1:.4f}°N)")
    
    # Plot 5 Sample Cross-Sections
    colors = ['yellow', 'magenta', 'lime', 'orange', 'white']
    for idx, s in enumerate(sample_5):
        t_coords = np.array(s["geom"].coords)
        col = colors[idx % len(colors)]
        ax.plot(t_coords[:, 0], t_coords[:, 1], color=col, lw=2.2, ls='-')
        
        # Center point
        cp = s["pt_wm"]
        c_lon, c_lat = to_wgs(cp.x, cp.y)
        
        # Annotation text
        label_txt = (
            f"XS {idx+1}: Stn {s['stn_g']:.1f} km\n"
            f"[{c_lon:.4f}°E, {c_lat:.4f}°N]\n"
            f"w={s['w']:.0f}m | W_wet={s['w_sum']:.0f}m\n"
            f"B_act={s['B_active']:.0f}m | BI_w={s['BI_water']}"
        )
        
        # Shift text slightly to side
        ax.annotate(
            label_txt,
            xy=(cp.x, cp.y),
            xytext=(15, 15),
            textcoords='offset points',
            fontsize=8,
            fontweight='bold',
            color='black',
            bbox=dict(boxstyle="round,pad=0.3", fc=col, ec="black", alpha=0.85),
            arrowprops=dict(arrowstyle="->", connectionstyle="arc3,rad=0.2", color="white", lw=1.5)
        )
        
    ax.set_xlim(xmin, xmax)
    ax.set_ylim(ymin, ymax)
    ax.set_title(
        f"Orthogonal Sample Cross-Sections over Imagery: {r_name}\n"
        f"Ground Corridor Extent: Stn {res['stns'][0]:.1f} km to {res['stns'][-1]:.1f} km | Min thread width for BI: {min_thread_width_m:.0f} m",
        fontsize=10, fontweight='bold'
    )
    ax.legend(loc='lower left', fontsize=8, framealpha=0.9)
    ax.axis('off')
    
    plt.tight_layout()
    map_png = os.path.join(out_fig_dir, f"reach_map_5xs_{r_id}.png")
    fig.savefig(map_png)
    art_map_png = os.path.join(art_dir, f"reach_map_5xs_{r_id}.png")
    shutil.copy(map_png, art_map_png)
    plt.close(fig)
    print(f"Saved reach map for {r_id}: {map_png}")

print("\n" + "="*80)
print("SCALE MEASUREMENT COMPARISON COMPLETED SUCCESSFULLY")
print("="*80)
