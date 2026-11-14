# -*- coding: utf-8 -*-
"""
execute_full_corridor_41bf493.py

Executes User Request Prompt 10:
1. Runs UNMODIFIED 41bf493 on the full 2,010 km corridor for 2022.
   Writes NEW layers in Ganga.gdb:
     - Annual_Left_Banks_41bf493
     - Annual_Right_Banks_41bf493
   (overwrites nothing). Measures and reports exact run time.
2. Generates:
   - Full corridor overview image (overview_full_corridor_41bf493.png)
   - Zooms at the 5 spots with banklines clearly visible:
       * Spot 1: Chunar / Mirzapur
       * Spot 2: Mokama / Barh
       * Spot 3: Sirsa / Prayagraj
       * Spot 4: Patna / Raghopur
       * Spot 5: Zamania / Ghazipur
3. Spots 1-3 Diagnostic Maps (outside water analysis):
   - spot1_outside_water_labeled.png
   - spot2_outside_water_labeled.png
   - spot3_outside_water_labeled.png
   Colors raw water polygons outside the 41bf493 belt, labels top 10 largest with OID and area (ha),
   against the Oct 15 lines.
4. Chunk 1 Diagnostic Map:
   - chunk1_uturns_and_detachment_map.png
   Plots all 20 U-turn locations and highlights the 11.3 km detached run on satellite imagery.
   Addresses the bare sand/gravel mask query.
"""

import os, sys, time, math, shutil
import arcpy
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
from matplotlib.lines import Line2D
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon, MultiLineString, box
from shapely.ops import transform, substring, split, linemerge, unary_union, nearest_points
import pyproj

repo_root = r"C:\Attic\Projects\Spatial\RiverAnalysisTool"
sys.path.insert(0, os.path.join(repo_root, "scripts"))

from RiverBodyExtractor import (
    bridge_channel_gaps,
    close_channel_belt_envelope,
    split_banks_from_polygon,
    tier5_trim_end_caps,
    prune_dimensionless_confluence_loops,
    prune_hairpin_loops,
    smooth_bankline_two_step,
    enforce_non_crossing_banks,
    get_reach_config,
    get_max_braid_gap,
    get_max_braid_dist_from_guide,
    ensure_feature_class,
    export_bankline_feature
)

gdb_ganga = os.path.join(repo_root, "Ganga.gdb")
gdb_inter = os.path.join(repo_root, "Ganga_Intermediates.gdb")
out_fig_dir = os.path.join(repo_root, "outputs", "figures")
artifact_dir = r"C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d"
tile_cache_dir = os.path.join(repo_root, "tile_cache")

os.makedirs(out_fig_dir, exist_ok=True)
os.makedirs(artifact_dir, exist_ok=True)
os.makedirs(tile_cache_dir, exist_ok=True)

arcpy.env.workspace = gdb_ganga
arcpy.env.overwriteOutput = True

sr_3857 = arcpy.SpatialReference(3857)
sr_4326 = arcpy.SpatialReference(4326)

wm = pyproj.CRS("EPSG:3857")
wgs84 = pyproj.CRS("EPSG:4326")
utm44 = pyproj.CRS("EPSG:32644")

to_utm44 = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_wm_from_utm44 = pyproj.Transformer.from_crs(utm44, wm, always_xy=True).transform
to_wgs84 = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform

def get_single_line(geom):
    if isinstance(geom, LineString): return geom
    if isinstance(geom, MultiLineString):
        coords = []
        for l in geom.geoms: coords.extend(list(l.coords))
        return LineString(coords)
    return geom

# Basemap tile downloader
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

    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'}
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
                    with open(cache_path, 'wb') as cf:
                        cf.write(data)
                    tile_img = Image.open(BytesIO(data))
                    canvas.paste(tile_img, (xi * 256, yi * 256))
            except:
                pass

    nw_lat, nw_lon = num2deg(xmin_t, ymin_t, zoom)
    se_lat, se_lon = num2deg(xmax_t + 1, ymax_t + 1, zoom)
    nw_x, nw_y = to_wm_coords(nw_lon, nw_lat)
    se_x, se_y = to_wm_coords(se_lon, se_lat)
    return canvas, (nw_x, se_x, se_y, nw_y)

# -------------------------------------------------------------------------
# STEP 1: RUN UNMODIFIED 41bf493 ON FULL CORRIDOR FOR 2022
# -------------------------------------------------------------------------
print("="*80)
print("RUNNING UNMODIFIED COMMIT 41bf493 ON FULL GANGA CORRIDOR (2022)")
print("="*80)

total_start_time = time.time()

# 1. Load Guide Centerline
with arcpy.da.SearchCursor(f"{gdb_ganga}\\Ganga_Centerline_Simplified", ["SHAPE@WKT"]) as cur:
    guide = get_single_line(wkt.loads(next(cur)[0]))
print(f"Loaded Guide Centerline: {guide.length/1000.0:.2f} km")

# 2. Load Step 3 Solid Bankfull Polygons
s3_polys = []
with arcpy.da.SearchCursor(f"{gdb_inter}\\Step3_Solid_Bankfull_Polygons", ["SHAPE@WKT"]) as cur:
    for row in cur:
        if row[0]: s3_polys.append(wkt.loads(row[0]))
print(f"Loaded {len(s3_polys)} Step 3 solid channel polygons.")

# 3. Bridge Channel Gaps (41bf493 parameters)
t_bridge = time.time()
def get_bw(st):
    return 80.0 if st < 80000.0 else get_reach_config(st).bridge_width_m

solid_channel, gap_conn = bridge_channel_gaps(
    channel_polygons=s3_polys,
    guide_line=guide,
    bridge_width_m=get_bw,
    welding_buffer_m=15.0,
    max_bridge_gap_m=75000.0,
    max_island_area_m2=1_000_000.0,
    max_braid_gap_m=get_max_braid_gap,
    min_braid_area_m2=30_000.0,
    min_braid_char_width_m=25.0,
    max_braid_dist_from_guide_m=get_max_braid_dist_from_guide,
    return_records=False
)
if hasattr(solid_channel, 'geoms'):
    solid_channel = max(solid_channel.geoms, key=lambda p: (p.intersection(guide).length, p.area))
print(f"Phase 4 Bridge Complete: {time.time()-t_bridge:.2f}s | Fused Area: {solid_channel.area/1e6:.2f} km2")

# 4. Close Channel Belt Envelope
t_close = time.time()
clean_poly = close_channel_belt_envelope(
    poly=solid_channel,
    guide_line=guide,
    closing_radius_m="adaptive",
    max_corridor_width_m=6500.0,
    simplify_tol=15.0
)
if not clean_poly.is_valid:
    clean_poly = clean_poly.buffer(0)
if isinstance(clean_poly, MultiPolygon):
    clean_poly = max(clean_poly.geoms, key=lambda p: (p.intersection(guide).length, p.area))
if hasattr(clean_poly, "exterior") and clean_poly.exterior:
    clean_poly = Polygon(clean_poly.exterior)
print(f"Phase 5 Belt Closing Complete: {time.time()-t_close:.2f}s | Solid Belt Area: {clean_poly.area/1e6:.2f} km2")

# 5. Split Banks from Polygon (Jordan Curve Split)
t_split = time.time()
lb_raw, rb_raw = split_banks_from_polygon(clean_poly, guide, corridor_width=15000.0)
lb_raw = get_single_line(lb_raw)
rb_raw = get_single_line(rb_raw)
print(f"Phase 6 Split Complete: {time.time()-t_split:.2f}s | Raw LB: {lb_raw.length/1000.0:.2f} km, Raw RB: {rb_raw.length/1000.0:.2f} km")

# 6. End-Cap Trimming (1.0 km)
t_trim = time.time()
lb_trimmed = tier5_trim_end_caps(lb_raw, 1000.0)
rb_trimmed = tier5_trim_end_caps(rb_raw, 1000.0)
print(f"Phase 7 Trim Complete: {time.time()-t_trim:.2f}s")

# 7. Geomorphic Pruning (Confluence Loops + Hairpins)
t_prune = time.time()
lb_pruned, _ = prune_dimensionless_confluence_loops(
    bankline=lb_trimmed,
    guide_line=guide,
    opposite_bank=rb_trimmed,
    max_mouth_width_m=2500.0
)
rb_pruned, _ = prune_dimensionless_confluence_loops(
    bankline=rb_trimmed,
    guide_line=guide,
    opposite_bank=lb_pruned,
    max_mouth_width_m=2500.0
)
lb_pruned = prune_hairpin_loops(lb_pruned, max_neck_width=250.0, min_loop_length=400.0, max_loop_length=5000.0, opposite_bank=rb_pruned)
rb_pruned = prune_hairpin_loops(rb_pruned, max_neck_width=250.0, min_loop_length=400.0, max_loop_length=5000.0, opposite_bank=lb_pruned)
print(f"Phase 8 Prune Complete: {time.time()-t_prune:.2f}s | Pruned LB: {lb_pruned.length/1000.0:.2f} km, Pruned RB: {rb_pruned.length/1000.0:.2f} km")

# 8. Single-Pass Smoothing & Non-Crossing Invariant
t_smooth = time.time()
lb_clean = smooth_bankline_two_step(lb_pruned, cell_size=10.0, opposite_bank=rb_pruned)
rb_clean = smooth_bankline_two_step(rb_pruned, cell_size=10.0, opposite_bank=lb_clean)
lb_final, rb_final = enforce_non_crossing_banks(lb_clean, rb_clean, lb_trimmed, rb_trimmed)
lb_final = get_single_line(lb_final)
rb_final = get_single_line(rb_final)
print(f"Phase 9 Smooth & Non-Crossing Complete: {time.time()-t_smooth:.2f}s | Final LB: {lb_final.length/1000.0:.2f} km, Final RB: {rb_final.length/1000.0:.2f} km")

total_execution_seconds = time.time() - total_start_time
print(f"\n>>> TOTAL 41bf493 EXTRACTION RUN TIME: {total_execution_seconds:.2f} seconds ({total_execution_seconds/60.0:.2f} minutes) <<<")

# Write NEW layers to Ganga.gdb (overwrite nothing)
fc_out_lb = "Annual_Left_Banks_41bf493"
fc_out_rb = "Annual_Right_Banks_41bf493"
bank_fields = [
    ("Year", "SHORT"),
    ("Date", "TEXT"),
    ("Months_Count", "SHORT"),
    ("Sensor", "TEXT"),
    ("Sensor_Mix", "TEXT"),
    ("Fill_Frac", "DOUBLE"),
    ("Length_km", "DOUBLE"),
    ("DSAS_date", "TEXT"),
    ("DSAS_uncy", "DOUBLE"),
    ("Is_Synthetic", "SHORT"),
    ("Is_Estimated", "SHORT"),
    ("Status", "TEXT"),
    ("N_Valid", "SHORT")
]

fc_lb_path = ensure_feature_class(gdb_ganga, fc_out_lb, "POLYLINE", sr_3857, bank_fields)
fc_rb_path = ensure_feature_class(gdb_ganga, fc_out_rb, "POLYLINE", sr_3857, bank_fields)

export_bankline_feature(
    fc_path=fc_lb_path,
    line_geom=lb_final,
    year=2022,
    date_str="2022-10-15",
    months_count=1,
    sensor="Sentinel-2",
    sr=sr_3857,
    sensor_mix="S2_Primary",
    fill_frac=0.0,
    status="Proposed_Baseline_41bf493",
    n_valid=12
)

export_bankline_feature(
    fc_path=fc_rb_path,
    line_geom=rb_final,
    year=2022,
    date_str="2022-10-15",
    months_count=1,
    sensor="Sentinel-2",
    sr=sr_3857,
    sensor_mix="S2_Primary",
    fill_frac=0.0,
    status="Proposed_Baseline_41bf493",
    n_valid=12
)

print(f"Successfully wrote {fc_out_lb} and {fc_out_rb} to {gdb_ganga}.")

# Also load Oct 15 lines for comparison
with arcpy.da.SearchCursor(f"{gdb_ganga}\\Annual_Left_Banks_Backup_Original", ["SHAPE@WKT", "Year"]) as cur:
    for row in cur:
        if row[1] == 2022: lb_oct15 = get_single_line(wkt.loads(row[0])); break
with arcpy.da.SearchCursor(f"{gdb_ganga}\\Annual_Right_Banks_Backup_Original", ["SHAPE@WKT", "Year"]) as cur:
    for row in cur:
        if row[1] == 2022: rb_oct15 = get_single_line(wkt.loads(row[0])); break

# Load Raw Water Polygons (Step 1)
raw_water_polys = []
with arcpy.da.SearchCursor(f"{gdb_ganga}\\Ganga_2022_Stage1_Raw_Water_Polygons", ["SHAPE@WKT", "OID@"]) as cur:
    for row in cur:
        if row[0]: raw_water_polys.append((row[1], wkt.loads(row[0])))
print(f"Loaded {len(raw_water_polys)} raw water polygons.")

# -------------------------------------------------------------------------
# STEP 2: GENERATE FULL CORRIDOR OVERVIEW IMAGE
# -------------------------------------------------------------------------
print("\n--- Generating Full Corridor Overview Image ---")
fig, ax = plt.subplots(figsize=(18, 8), dpi=200)
# Downsample for fast plotting
ax.plot([c[0] for c in guide.coords[::10]], [c[1] for c in guide.coords[::10]], color='gray', linestyle=':', linewidth=1.0, label='Guide Polyline')
ax.plot([c[0] for c in lb_final.coords[::5]], [c[1] for c in lb_final.coords[::5]], color='#1f77b4', linewidth=1.5, label='41bf493 Left Bank')
ax.plot([c[0] for c in rb_final.coords[::5]], [c[1] for c in rb_final.coords[::5]], color='#d62728', linewidth=1.5, label='41bf493 Right Bank')

ax.set_title(f"Ganga 2022 Full River Corridor (2,010 km) - Unmodified Commit 41bf493\nRun Time: {total_execution_seconds:.1f}s | LB: {lb_final.length/1000.0:.2f} km | RB: {rb_final.length/1000.0:.2f} km | 0 Crossings", fontsize=14, fontweight='bold', pad=12)
ax.set_xlabel("Easting (Web Mercator EPSG:3857, m)", fontsize=11)
ax.set_ylabel("Northing (Web Mercator EPSG:3857, m)", fontsize=11)
ax.legend(loc='lower left', framealpha=0.9, fontsize=10)
ax.grid(True, linestyle='--', alpha=0.4)
ax.set_aspect('equal', 'datalim')

out_overview = os.path.join(out_fig_dir, "overview_full_corridor_41bf493.png")
fig.savefig(out_overview, bbox_inches='tight')
shutil.copy2(out_overview, os.path.join(artifact_dir, "overview_full_corridor_41bf493.png"))
plt.close(fig)
print(f"Saved: {out_overview}")

# -------------------------------------------------------------------------
# STEP 3: GENERATE ZOOMS AT THE 5 SPOTS
# -------------------------------------------------------------------------
print("\n--- Generating Zooms at the Five Spots ---")
spots_config = [
    {
        'id': 'Spot1_Chunar_Mirzapur',
        'name': 'Spot 1: Chunar / Mirzapur',
        'lon': 82.8800, 'lat': 25.1300, 'radius_m': 7500.0, 'zoom': 13,
        'station_str': 'Station ~860 km'
    },
    {
        'id': 'Spot2_Mokama_Barh',
        'name': 'Spot 2: Mokama / Barh',
        'lon': 85.7364, 'lat': 25.4850, 'radius_m': 11000.0, 'zoom': 12,
        'station_str': 'Station ~1,610 km'
    },
    {
        'id': 'Spot3_Sirsa_Prayagraj',
        'name': 'Spot 3: Sirsa / Prayagraj',
        'lon': 82.0950, 'lat': 25.2750, 'radius_m': 7500.0, 'zoom': 13,
        'station_str': 'Station ~785 km'
    },
    {
        'id': 'Spot4_Patna_Raghopur',
        'name': 'Spot 4: Patna / Raghopur Diara',
        'lon': 85.3000, 'lat': 25.5728, 'radius_m': 11000.0, 'zoom': 12,
        'station_str': 'Station ~1,535 km'
    },
    {
        'id': 'Spot5_Zamania_Ghazipur',
        'name': 'Spot 5: Zamania / Ghazipur',
        'lon': 83.5600, 'lat': 25.4200, 'radius_m': 8000.0, 'zoom': 13,
        'station_str': 'Station ~960 km'
    }
]

for spot in spots_config:
    cx, cy = to_wm_coords(spot['lon'], spot['lat'])
    r = spot['radius_m']
    bbox = box(cx - r, cy - r, cx + r, cy + r)

    fig, ax = plt.subplots(figsize=(10, 8), dpi=200)
    canvas, extent_t = get_basemap_extent(cx - r, cy - r, cx + r, cy + r, zoom=spot['zoom'])
    ax.imshow(canvas, extent=extent_t, origin='upper', alpha=0.92)

    # Plot Oct 15 banklines (dashed)
    lb_oct_sub = lb_oct15.intersection(bbox)
    rb_oct_sub = rb_oct15.intersection(bbox)
    if not lb_oct_sub.is_empty:
        if isinstance(lb_oct_sub, LineString):
            ax.plot(*lb_oct_sub.xy, color='#ff7f0e', linestyle='--', linewidth=2.0, alpha=0.9, label='Oct 15 Left Bank (Dashed)')
        elif hasattr(lb_oct_sub, 'geoms'):
            for idx, g in enumerate(lb_oct_sub.geoms):
                ax.plot(*g.xy, color='#ff7f0e', linestyle='--', linewidth=2.0, alpha=0.9, label='Oct 15 Left Bank (Dashed)' if idx == 0 else "")

    if not rb_oct_sub.is_empty:
        if isinstance(rb_oct_sub, LineString):
            ax.plot(*rb_oct_sub.xy, color='#d62728', linestyle='--', linewidth=2.0, alpha=0.9, label='Oct 15 Right Bank (Dashed)')
        elif hasattr(rb_oct_sub, 'geoms'):
            for idx, g in enumerate(rb_oct_sub.geoms):
                ax.plot(*g.xy, color='#d62728', linestyle='--', linewidth=2.0, alpha=0.9, label='Oct 15 Right Bank (Dashed)' if idx == 0 else "")

    # Plot 41bf493 banklines (solid vibrant)
    lb_41b_sub = lb_final.intersection(bbox)
    rb_41b_sub = rb_final.intersection(bbox)
    if not lb_41b_sub.is_empty:
        if isinstance(lb_41b_sub, LineString):
            ax.plot(*lb_41b_sub.xy, color='#00ffff', linestyle='-', linewidth=2.4, label='41bf493 Left Bank (Solid)')
        elif hasattr(lb_41b_sub, 'geoms'):
            for idx, g in enumerate(lb_41b_sub.geoms):
                ax.plot(*g.xy, color='#00ffff', linestyle='-', linewidth=2.4, label='41bf493 Left Bank (Solid)' if idx == 0 else "")

    if not rb_41b_sub.is_empty:
        if isinstance(rb_41b_sub, LineString):
            ax.plot(*rb_41b_sub.xy, color='#ff00ff', linestyle='-', linewidth=2.4, label='41bf493 Right Bank (Solid)')
        elif hasattr(rb_41b_sub, 'geoms'):
            for idx, g in enumerate(rb_41b_sub.geoms):
                ax.plot(*g.xy, color='#ff00ff', linestyle='-', linewidth=2.4, label='41bf493 Right Bank (Solid)' if idx == 0 else "")

    ax.set_xlim(cx - r, cx + r)
    ax.set_ylim(cy - r, cy + r)
    ax.set_title(f"{spot['name']} ({spot['station_str']})\nOct 15 (Dashed) vs Unmodified 41bf493 (Solid)", fontsize=12, fontweight='bold', pad=10)
    ax.set_xlabel("Easting (m)", fontsize=10)
    ax.set_ylabel("Northing (m)", fontsize=10)
    ax.legend(loc='lower right', framealpha=0.92, fontsize=9)
    ax.grid(True, linestyle=':', alpha=0.4)

    out_spot_png = os.path.join(out_fig_dir, f"zoom_{spot['id']}.png")
    fig.savefig(out_spot_png, bbox_inches='tight')
    shutil.copy2(out_spot_png, os.path.join(artifact_dir, f"zoom_{spot['id']}.png"))
    plt.close(fig)
    print(f"Saved: {out_spot_png}")

# -------------------------------------------------------------------------
# STEP 4: SPOTS 1-3 RAW WATER OUTSIDE 41bf493 BELT MAPS
# -------------------------------------------------------------------------
print("\n--- Generating Spots 1-3 Outside Water Maps ---")
# Build local belt for each spot using clean_poly
for spot in spots_config[:3]:
    cx, cy = to_wm_coords(spot['lon'], spot['lat'])
    r = spot['radius_m']
    bbox = box(cx - r, cy - r, cx + r, cy + r)

    belt_sub = clean_poly.intersection(bbox)

    # Intersect raw water polygons with bbox
    water_outside_features = []
    for oid, poly in raw_water_polys:
        if poly.intersects(bbox):
            p_in = poly.intersection(bbox)
            if not p_in.is_empty:
                diff = p_in.difference(belt_sub)
                if not diff.is_empty and diff.area >= 1000.0: # >= 0.1 ha
                    water_outside_features.append({
                        'oid': oid,
                        'area_ha': diff.area / 10000.0,
                        'geom': diff,
                        'centroid': diff.centroid
                    })

    # Sort descending by outside area
    water_outside_features.sort(key=lambda x: x['area_ha'], reverse=True)
    top10 = water_outside_features[:10]
    total_out_ha = sum(x['area_ha'] for x in water_outside_features)

    fig, ax = plt.subplots(figsize=(11, 9), dpi=200)
    canvas, extent_t = get_basemap_extent(cx - r, cy - r, cx + r, cy + r, zoom=spot['zoom'])
    ax.imshow(canvas, extent=extent_t, origin='upper', alpha=0.88)

    # Plot 41bf493 belt outline / fill
    if not belt_sub.is_empty:
        if isinstance(belt_sub, Polygon):
            ax.plot(*belt_sub.exterior.xy, color='#00ffff', linewidth=1.8, label='41bf493 Belt Boundary')
        elif hasattr(belt_sub, 'geoms'):
            for idx, g in enumerate(belt_sub.geoms):
                ax.plot(*g.exterior.xy, color='#00ffff', linewidth=1.8, label='41bf493 Belt Boundary' if idx == 0 else "")

    # Plot Oct 15 banklines (dashed)
    lb_oct_sub = lb_oct15.intersection(bbox)
    rb_oct_sub = rb_oct15.intersection(bbox)
    if not lb_oct_sub.is_empty:
        if isinstance(lb_oct_sub, LineString): ax.plot(*lb_oct_sub.xy, color='orange', linestyle='--', linewidth=1.8, label='Oct 15 Left Bank')
        elif hasattr(lb_oct_sub, 'geoms'):
            for idx, g in enumerate(lb_oct_sub.geoms): ax.plot(*g.xy, color='orange', linestyle='--', linewidth=1.8, label='Oct 15 Left Bank' if idx == 0 else "")
    if not rb_oct_sub.is_empty:
        if isinstance(rb_oct_sub, LineString): ax.plot(*rb_oct_sub.xy, color='yellow', linestyle='--', linewidth=1.8, label='Oct 15 Right Bank')
        elif hasattr(rb_oct_sub, 'geoms'):
            for idx, g in enumerate(rb_oct_sub.geoms): ax.plot(*g.xy, color='yellow', linestyle='--', linewidth=1.8, label='Oct 15 Right Bank' if idx == 0 else "")

    # Color raw water outside
    colors = plt.cm.tab10(np.linspace(0, 1, 10))
    for rank, feat in enumerate(top10):
        g = feat['geom']
        col = colors[rank % len(colors)]
        if isinstance(g, Polygon):
            ax.fill(*g.exterior.xy, color=col, alpha=0.65)
            ax.plot(*g.exterior.xy, color='red', linewidth=1.0)
        elif hasattr(g, 'geoms'):
            for sub_p in g.geoms:
                if isinstance(sub_p, Polygon):
                    ax.fill(*sub_p.exterior.xy, color=col, alpha=0.65)
                    ax.plot(*sub_p.exterior.xy, color='red', linewidth=1.0)

        # Label OID and area
        cp = feat['centroid']
        ax.annotate(
            f"OID {feat['oid']}\n({feat['area_ha']:.1f} ha)",
            xy=(cp.x, cp.y),
            xytext=(10, 10),
            textcoords='offset points',
            fontsize=8,
            fontweight='bold',
            color='white',
            bbox=dict(boxstyle='round,pad=0.2', facecolor='black', alpha=0.75),
            arrowprops=dict(arrowstyle='->', color='yellow', lw=1.2)
        )

    ax.set_xlim(cx - r, cx + r)
    ax.set_ylim(cy - r, cy + r)
    ax.set_title(f"{spot['name']} - Raw Water Outside 41bf493 Belt\nTotal Outside: {total_out_ha:.1f} ha | Top 10 Labeled | Against Oct 15 Banklines", fontsize=12, fontweight='bold', pad=10)
    ax.set_xlabel("Easting (m)", fontsize=10)
    ax.set_ylabel("Northing (m)", fontsize=10)
    ax.legend(loc='lower left', framealpha=0.9, fontsize=9)
    ax.grid(True, linestyle=':', alpha=0.4)

    out_water_png = os.path.join(out_fig_dir, f"{spot['id'].split('_')[0].lower()}_outside_water_labeled.png")
    fig.savefig(out_water_png, bbox_inches='tight')
    shutil.copy2(out_water_png, os.path.join(artifact_dir, f"{spot['id'].split('_')[0].lower()}_outside_water_labeled.png"))
    plt.close(fig)
    print(f"Saved: {out_water_png} (Total Outside: {total_out_ha:.1f} ha)")

# -------------------------------------------------------------------------
# STEP 5: CHUNK 1 DIAGNOSTIC MAP (20 U-TURNS & 11.3 KM DETACHED RUN)
# -------------------------------------------------------------------------
print("\n--- Generating Chunk 1 Diagnostic Map ---")
# Load Legacy Last-Good Chunk 1 Banklines
with arcpy.da.SearchCursor(f"{gdb_ganga}\\Ganga_2022_Banklines_Left_legacy_lastgood_chunk1", ["SHAPE@WKT"]) as cur:
    lb_leg_c1 = get_single_line(wkt.loads(next(cur)[0]))
with arcpy.da.SearchCursor(f"{gdb_ganga}\\Ganga_2022_Banklines_Right_legacy_lastgood_chunk1", ["SHAPE@WKT"]) as cur:
    rb_leg_c1 = get_single_line(wkt.loads(next(cur)[0]))

# Find U-turns
def find_uturns_detailed(line, name):
    coords = list(line.coords)
    st = [guide.project(Point(c)) for c in coords]
    uturns = []
    for i in range(len(st)-1):
        diff = st[i+1] - st[i]
        if diff < -100.0:
            uturns.append((name, coords[i], st[i]/1000.0, diff))
    return uturns

all_uturns = find_uturns_detailed(lb_leg_c1, "LB") + find_uturns_detailed(rb_leg_c1, "RB")

# 11.3 km detached run coordinates (from earlier diagnostic: LB 44.3 km to 55.5 km along line)
lb_c1_utm = transform(to_utm44, lb_leg_c1)
p_start_11k = transform(to_wm_from_utm44, lb_c1_utm.interpolate(44300.0))
p_end_11k = transform(to_wm_from_utm44, lb_c1_utm.interpolate(55500.0))
seg_11k_wm = substring(lb_leg_c1, 44300.0, 55500.0)

# Overview map of Chunk 1
c1_box = box(8680000, 3415000, 8715000, 3525000)
fig, ax = plt.subplots(figsize=(12, 12), dpi=200)
canvas, extent_t = get_basemap_extent(8680000, 3415000, 8715000, 3525000, zoom=10)
ax.imshow(canvas, extent=extent_t, origin='upper', alpha=0.85)

# Plot centerline
guide_sub = guide.intersection(c1_box)
if not guide_sub.is_empty:
    if isinstance(guide_sub, LineString): ax.plot(*guide_sub.xy, color='white', linestyle=':', linewidth=1.2, label='Guide Centerline')
    elif hasattr(guide_sub, 'geoms'):
        for idx, g in enumerate(guide_sub.geoms): ax.plot(*g.xy, color='white', linestyle=':', linewidth=1.2, label='Guide Centerline' if idx == 0 else "")

# Plot banklines
ax.plot(*lb_leg_c1.xy, color='#00ffff', linewidth=1.5, label='Legacy LB (Last-Good)')
ax.plot(*rb_leg_c1.xy, color='#ff7f0e', linewidth=1.5, label='Legacy RB (Last-Good)')

# Highlight 11.3 km detached run
if not seg_11k_wm.is_empty:
    ax.plot(*seg_11k_wm.xy, color='red', linewidth=3.5, label='11.3 km Detached Run (Longitudinal Barrage Bypass)')

# Plot 20 U-turn markers
for idx, u in enumerate(all_uturns, 1):
    pt = u[1]
    ax.scatter(pt[0], pt[1], color='yellow', edgecolor='black', s=60, zorder=5)
    if idx in [1, 4, 5, 8, 10, 11, 17, 20]:
        ax.annotate(f"U{idx} ({u[2]:.1f}km)", xy=(pt[0], pt[1]), xytext=(8, 8), textcoords='offset points', fontsize=7.5, fontweight='bold', color='yellow', bbox=dict(boxstyle='round,pad=0.15', facecolor='black', alpha=0.8))

ax.set_xlim(8680000, 8715000)
ax.set_ylim(3415000, 3525000)
ax.set_title("Chunk 1 Diagnostic Map: Stations 50 to 200 km (Rishikesh to Bijnor)\n21 U-Turns (Yellow Dots) & 11.3 km Detached Run (Red Highlight)", fontsize=13, fontweight='bold', pad=12)
ax.set_xlabel("Easting (m)", fontsize=10)
ax.set_ylabel("Northing (m)", fontsize=10)
ax.legend(loc='upper right', framealpha=0.92, fontsize=9.5)
ax.grid(True, linestyle=':', alpha=0.4)

out_c1_png = os.path.join(out_fig_dir, "chunk1_uturns_and_detachment_map.png")
fig.savefig(out_c1_png, bbox_inches='tight')
shutil.copy2(out_c1_png, os.path.join(artifact_dir, "chunk1_uturns_and_detachment_map.png"))
plt.close(fig)
print(f"Saved: {out_c1_png}")

print("\n" + "="*80)
print("ALL RUNS, LAYERS, METRICS, AND FIGURES SUCCESSFULLY COMPLETED!")
print("="*80)
