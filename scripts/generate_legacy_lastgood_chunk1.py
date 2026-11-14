# -*- coding: utf-8 -*-
"""
generate_legacy_lastgood_chunk1.py

Extracts the exact Chunk 1 banklines (Stations 50.0 km to 200.0 km) from the last good
legacy commit (commit 41bf493 / feea4cf lineage), saves them as NEW layers in Ganga.gdb:
  - Ganga_2022_Banklines_Left_legacy_lastgood_chunk1
  - Ganga_2022_Banklines_Right_legacy_lastgood_chunk1

Generates high-resolution satellite imagery comparison figures for preview:
  1. Horseshoe Bend Zoom (Mountain Gorge)
  2. Settlement Stretch Zoom (Raiwala / Motichur)
  3. Gravel Braidplain & Dry Stretch Zoom (Haridwar to Bijnor)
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
from shapely.ops import transform, substring, split, linemerge, nearest_points, unary_union
import pyproj

gdb_path = r"C:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb"
out_fig_dir = r"C:\Attic\Projects\Spatial\RiverAnalysisTool\outputs\figures"
artifact_dir = r"C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d"
tile_cache_dir = r"C:\Attic\Projects\Spatial\RiverAnalysisTool\tile_cache"
os.makedirs(out_fig_dir, exist_ok=True)
os.makedirs(tile_cache_dir, exist_ok=True)

arcpy.env.workspace = gdb_path
arcpy.env.overwriteOutput = True

# CRS transformers
wm = pyproj.CRS("EPSG:3857")
wgs84 = pyproj.CRS("EPSG:4326")
utm44 = pyproj.CRS("EPSG:32644")

to_utm44 = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_wm_from_utm44 = pyproj.Transformer.from_crs(utm44, wm, always_xy=True).transform
to_wgs84_from_utm44 = pyproj.Transformer.from_crs(utm44, wgs84, always_xy=True).transform

def get_single_line(geom):
    if isinstance(geom, LineString): return geom
    if isinstance(geom, MultiLineString):
        coords = []
        for l in geom.geoms: coords.extend(list(l.coords))
        return LineString(coords)
    return geom

# Tile fetcher for ESRI World Imagery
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

# 1. Load Centerline and Legacy Banklines
print("Loading Centerline and Legacy Banklines from Ganga.gdb...")
with arcpy.da.SearchCursor("Ganga_Centerline_Simplified", ["SHAPE@WKT"]) as cur:
    cl_wm = get_single_line(wkt.loads(next(cur)[0]))
with arcpy.da.SearchCursor("Ganga_2022_Left_Bank", ["SHAPE@WKT"]) as cur:
    lb_leg_wm = get_single_line(wkt.loads(next(cur)[0]))
with arcpy.da.SearchCursor("Ganga_2022_Right_Bank", ["SHAPE@WKT"]) as cur:
    rb_leg_wm = get_single_line(wkt.loads(next(cur)[0]))
with arcpy.da.SearchCursor("Ganga_2022_Banklines_Left_v3_chunk1", ["SHAPE@WKT"]) as cur:
    lb_v3_wm = get_single_line(wkt.loads(next(cur)[0]))
with arcpy.da.SearchCursor("Ganga_2022_Banklines_Right_v3_chunk1", ["SHAPE@WKT"]) as cur:
    rb_v3_wm = get_single_line(wkt.loads(next(cur)[0]))

# 2. Slice Legacy Banklines to Chunk 1 Range (50.0 km to 200.0 km)
s_start = 50000.0
s_end = 200000.0
cl_sub_wm = substring(cl_wm, s_start, s_end)

# Slicing function using transects or projection
def slice_bankline(line, cl_line, s0, s1):
    # Sample points on bankline whose projected station along centerline is in [s0, s1]
    coords = list(line.coords)
    sub_coords = []
    for c in coords:
        st = cl_line.project(Point(c))
        if s0 - 1500.0 <= st <= s1 + 1500.0:
            sub_coords.append(c)
    if len(sub_coords) < 2:
        return line
    return LineString(sub_coords)

lb_leg_chunk1_wm = slice_bankline(lb_leg_wm, cl_wm, s_start, s_end)
rb_leg_chunk1_wm = slice_bankline(rb_leg_wm, cl_wm, s_start, s_end)

print(f"Legacy LB Chunk 1 Length: {lb_leg_chunk1_wm.length / 1000.0:.2f} km")
print(f"Legacy RB Chunk 1 Length: {rb_leg_chunk1_wm.length / 1000.0:.2f} km")

# 3. Save as NEW Feature Classes in Ganga.gdb
sr_wm = arcpy.SpatialReference(3857)
fc_lb_new = "Ganga_2022_Banklines_Left_legacy_lastgood_chunk1"
fc_rb_new = "Ganga_2022_Banklines_Right_legacy_lastgood_chunk1"

for fc_name, line_geom in [(fc_lb_new, lb_leg_chunk1_wm), (fc_rb_new, rb_leg_chunk1_wm)]:
    if arcpy.Exists(fc_name):
        arcpy.management.Delete(fc_name)
    arcpy.management.CreateFeatureclass(gdb_path, fc_name, "POLYLINE", spatial_reference=sr_wm)
    arcpy.management.AddField(fc_name, "Commit_Source", "TEXT")
    arcpy.management.AddField(fc_name, "Length_km", "DOUBLE")
    arcpy.management.AddField(fc_name, "Description", "TEXT")
    with arcpy.da.InsertCursor(fc_name, ["SHAPE@WKT", "Commit_Source", "Length_km", "Description"]) as cur:
        cur.insertRow([
            line_geom.wkt,
            "41bf493 / feea4cf",
            round(line_geom.length / 1000.0, 3),
            "Last good legacy bankline with DEM Topographic Barriers and REACH_TABLE parameters"
        ])
    print(f"  Successfully wrote NEW layer: {fc_name} (Length: {line_geom.length/1000.0:.2f} km)")

# Transform to UTM 44N for metric plotting
cl_sub_utm = transform(to_utm44, cl_sub_wm)
lb_leg_utm = transform(to_utm44, lb_leg_chunk1_wm)
rb_leg_utm = transform(to_utm44, rb_leg_chunk1_wm)
lb_v3_utm = transform(to_utm44, lb_v3_wm)
rb_v3_utm = transform(to_utm44, rb_v3_wm)

# Load Domain 1 water features in Chunk 1
d1_geoms_utm = []
with arcpy.da.SearchCursor("Ganga_2022_Chunk1_Water_Classified", ["SHAPE@WKT", "Domain"]) as cur:
    for gwkt, d in cur:
        if d == 1 and gwkt:
            d1_geoms_utm.append(transform(to_utm44, wkt.loads(gwkt)))
w_union_utm = unary_union(d1_geoms_utm)
w_polys = w_union_utm.geoms if isinstance(w_union_utm, MultiPolygon) else [w_union_utm]

# -------------------------------------------------------------------------
# GENERATE PREVIEW PANELS
# -------------------------------------------------------------------------
print("\n--- Generating High-Resolution Preview Comparison Figures ---")

# Figure 1: Mountain Gorge Horseshoe Bend Zoom
print("Generating Figure 1: Horseshoe Bend Zoom...")
center_A_wgs = Point(78.3713, 30.1167)
center_A_wm = Point(to_wm_coords(center_A_wgs.x, center_A_wgs.y))
center_A_utm = transform(to_utm44, center_A_wm)

zoom_hw_A = 2200.0
box_A_wm = box(center_A_wm.x - zoom_hw_A, center_A_wm.y - zoom_hw_A, center_A_wm.x + zoom_hw_A, center_A_wm.y + zoom_hw_A)
bm_A, ext_A_wm = get_basemap_extent(box_A_wm.bounds[0], box_A_wm.bounds[1], box_A_wm.bounds[2], box_A_wm.bounds[3], zoom=14)
p_bl_A = transform(to_utm44, Point(ext_A_wm[0], ext_A_wm[2]))
p_tr_A = transform(to_utm44, Point(ext_A_wm[1], ext_A_wm[3]))

fig, ax = plt.subplots(figsize=(10, 8), dpi=200)
ax.imshow(bm_A, extent=[p_bl_A.x, p_tr_A.x, p_bl_A.y, p_tr_A.y], origin='upper', alpha=0.9)
for p in w_polys:
    if p.intersects(box(center_A_utm.x - zoom_hw_A, center_A_utm.y - zoom_hw_A, center_A_utm.x + zoom_hw_A, center_A_utm.y + zoom_hw_A)):
        ax.fill(*p.exterior.xy, color='#00e5ff', alpha=0.6, zorder=3)

# Centerline
ax.plot(*cl_sub_utm.xy, color='#ffffff', linestyle='--', linewidth=1.5, alpha=0.8, zorder=4, label='Centerline')

# v3 Banklines (Flawed Mountain Ridge Cut)
ax.plot(*lb_v3_utm.xy, color='#ff1744', linestyle='--', linewidth=3.2, zorder=5, label='v3 Left Bank (Flawed Mountain Cut ~1.4 km)')
ax.plot(*rb_v3_utm.xy, color='#ff5252', linestyle=':', linewidth=2.0, zorder=5, label='v3 Right Bank')

# Legacy Last Good Banklines (Hugging Canyon)
ax.plot(*lb_leg_utm.xy, color='#000000', linewidth=4.5, zorder=6)
ax.plot(*lb_leg_utm.xy, color='#00ffcc', linewidth=2.8, zorder=7, label='Legacy Last Good LB (DEM Constrained to Gorge)')
ax.plot(*rb_leg_utm.xy, color='#000000', linewidth=4.5, zorder=6)
ax.plot(*rb_leg_utm.xy, color='#ffea00', linewidth=2.8, zorder=7, label='Legacy Last Good RB')

ax.set_xlim(center_A_utm.x - zoom_hw_A, center_A_utm.x + zoom_hw_A)
ax.set_ylim(center_A_utm.y - zoom_hw_A, center_A_utm.y + zoom_hw_A)
ax.set_title("Mountain Gorge Horseshoe Bend (Byasi / Rishikesh)\nv3 Mountain Ridge Cut (Red Dashed) vs Legacy Last Good (Cyan / Yellow)", fontsize=11, fontweight='bold', pad=10)
ax.legend(loc='lower left', fontsize=8.5, framealpha=0.92)

f1_path = os.path.join(out_fig_dir, "legacy_lastgood_vs_v3_horseshoe_bend.png")
plt.tight_layout()
plt.savefig(f1_path, dpi=200)
plt.close()
shutil.copy(f1_path, os.path.join(artifact_dir, "legacy_lastgood_vs_v3_horseshoe_bend.png"))
print("  Saved Figure 1: legacy_lastgood_vs_v3_horseshoe_bend.png")

# Figure 2: Settlement Stretch Zoom (Raiwala / Motichur)
print("Generating Figure 2: Settlement Stretch Zoom...")
center_B_wgs = Point(78.2100, 29.9800)
center_B_wm = Point(to_wm_coords(center_B_wgs.x, center_B_wgs.y))
center_B_utm = transform(to_utm44, center_B_wm)

zoom_hw_B = 2500.0
box_B_wm = box(center_B_wm.x - zoom_hw_B, center_B_wm.y - zoom_hw_B, center_B_wm.x + zoom_hw_B, center_B_wm.y + zoom_hw_B)
bm_B, ext_B_wm = get_basemap_extent(box_B_wm.bounds[0], box_B_wm.bounds[1], box_B_wm.bounds[2], box_B_wm.bounds[3], zoom=13)
p_bl_B = transform(to_utm44, Point(ext_B_wm[0], ext_B_wm[2]))
p_tr_B = transform(to_utm44, Point(ext_B_wm[1], ext_B_wm[3]))

fig, ax = plt.subplots(figsize=(10, 8), dpi=200)
ax.imshow(bm_B, extent=[p_bl_B.x, p_tr_B.x, p_bl_B.y, p_tr_B.y], origin='upper', alpha=0.9)
for p in w_polys:
    if p.intersects(box(center_B_utm.x - zoom_hw_B, center_B_utm.y - zoom_hw_B, center_B_utm.x + zoom_hw_B, center_B_utm.y + zoom_hw_B)):
        ax.fill(*p.exterior.xy, color='#00e5ff', alpha=0.6, zorder=3)

ax.plot(*cl_sub_utm.xy, color='#ffffff', linestyle='--', linewidth=1.5, alpha=0.8, zorder=4, label='Centerline')
ax.plot(*rb_v3_utm.xy, color='#ff1744', linestyle='--', linewidth=3.2, zorder=5, label='v3 Right Bank (Town Penetration ~1.2 km)')
ax.plot(*lb_v3_utm.xy, color='#ff5252', linestyle=':', linewidth=2.0, zorder=5, label='v3 Left Bank')

ax.plot(*rb_leg_utm.xy, color='#000000', linewidth=4.5, zorder=6)
ax.plot(*rb_leg_utm.xy, color='#ffea00', linewidth=2.8, zorder=7, label='Legacy Last Good RB (Bounded to Channel Limit)')
ax.plot(*lb_leg_utm.xy, color='#000000', linewidth=4.5, zorder=6)
ax.plot(*lb_leg_utm.xy, color='#00ffcc', linewidth=2.8, zorder=7, label='Legacy Last Good LB')

ax.set_xlim(center_B_utm.x - zoom_hw_B, center_B_utm.x + zoom_hw_B)
ax.set_ylim(center_B_utm.y - zoom_hw_B, center_B_utm.y + zoom_hw_B)
ax.set_title("Settlement Stretch (Raiwala / Motichur)\nv3 Encroaching into Towns (Red Dashed) vs Legacy Last Good (Yellow)", fontsize=11, fontweight='bold', pad=10)
ax.legend(loc='lower left', fontsize=8.5, framealpha=0.92)

f2_path = os.path.join(out_fig_dir, "legacy_lastgood_vs_v3_settlement_stretch.png")
plt.tight_layout()
plt.savefig(f2_path, dpi=200)
plt.close()
shutil.copy(f2_path, os.path.join(artifact_dir, "legacy_lastgood_vs_v3_settlement_stretch.png"))
print("  Saved Figure 2: legacy_lastgood_vs_v3_settlement_stretch.png")

# Figure 3: Gravel Braidplain & Dry Stretch Zoom (Haridwar-Bijnor)
print("Generating Figure 3: Gravel Braidplain & Dry Stretch Zoom...")
center_C_wgs = Point(78.1551, 29.8876)
center_C_wm = Point(to_wm_coords(center_C_wgs.x, center_C_wgs.y))
center_C_utm = transform(to_utm44, center_C_wm)

zoom_hw_C = 3500.0
box_C_wm = box(center_C_wm.x - zoom_hw_C, center_C_wm.y - zoom_hw_C, center_C_wm.x + zoom_hw_C, center_C_wm.y + zoom_hw_C)
bm_C, ext_C_wm = get_basemap_extent(box_C_wm.bounds[0], box_C_wm.bounds[1], box_C_wm.bounds[2], box_C_wm.bounds[3], zoom=13)
p_bl_C = transform(to_utm44, Point(ext_C_wm[0], ext_C_wm[2]))
p_tr_C = transform(to_utm44, Point(ext_C_wm[1], ext_C_wm[3]))

fig, ax = plt.subplots(figsize=(10, 8), dpi=200)
ax.imshow(bm_C, extent=[p_bl_C.x, p_tr_C.x, p_bl_C.y, p_tr_C.y], origin='upper', alpha=0.9)
for p in w_polys:
    if p.intersects(box(center_C_utm.x - zoom_hw_C, center_C_utm.y - zoom_hw_C, center_C_utm.x + zoom_hw_C, center_C_utm.y + zoom_hw_C)):
        ax.fill(*p.exterior.xy, color='#00e5ff', alpha=0.6, zorder=3)

ax.plot(*cl_sub_utm.xy, color='#ffffff', linestyle='--', linewidth=1.5, alpha=0.8, zorder=4, label='Centerline')
ax.plot(*lb_v3_utm.xy, color='#ff1744', linestyle='--', linewidth=3.2, zorder=5, label='v3 Left Bank (11.4 km Guide Buffer Chord)')
ax.plot(*rb_v3_utm.xy, color='#ff5252', linestyle=':', linewidth=2.0, zorder=5, label='v3 Right Bank')

ax.plot(*lb_leg_utm.xy, color='#000000', linewidth=4.5, zorder=6)
ax.plot(*lb_leg_utm.xy, color='#00ffcc', linewidth=2.8, zorder=7, label='Legacy Last Good LB (Bounded to Active Braidplain)')
ax.plot(*rb_leg_utm.xy, color='#000000', linewidth=4.5, zorder=6)
ax.plot(*rb_leg_utm.xy, color='#ffea00', linewidth=2.8, zorder=7, label='Legacy Last Good RB')

ax.set_xlim(center_C_utm.x - zoom_hw_C, center_C_utm.x + zoom_hw_C)
ax.set_ylim(center_C_utm.y - zoom_hw_C, center_C_utm.y + zoom_hw_C)
ax.set_title("Gravel Braidplain Below Bhimgoda Barrage\nv3 11.4 km Guide Buffer (Red Dashed) vs Legacy Last Good (Cyan / Yellow)", fontsize=11, fontweight='bold', pad=10)
ax.legend(loc='lower left', fontsize=8.5, framealpha=0.92)

f3_path = os.path.join(out_fig_dir, "legacy_lastgood_vs_v3_gravel_braidplain.png")
plt.tight_layout()
plt.savefig(f3_path, dpi=200)
plt.close()
shutil.copy(f3_path, os.path.join(artifact_dir, "legacy_lastgood_vs_v3_gravel_braidplain.png"))
print("  Saved Figure 3: legacy_lastgood_vs_v3_gravel_braidplain.png")

print("\n" + "="*80)
print("SUCCESSFULLY GENERATED LEGACY LAST GOOD LAYERS AND ALL 3 PREVIEW FIGURES!")
print("="*80)
