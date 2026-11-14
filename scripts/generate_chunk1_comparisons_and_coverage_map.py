# -*- coding: utf-8 -*-
"""
generate_chunk1_comparisons_and_coverage_map.py

Generates:
1. corridor_coverage_gaps_map.png:
   Full 1,770.8 km ground corridor map showing:
     - Covered Reach: Ground Stn 639.7 to 1,540.5 km (Green)
     - Upstream Gap: Ground Stn 0.0 to 639.7 km (Red, Dropped)
     - Downstream Gap: Ground Stn 1,540.5 to 1,770.8 km (Red, Dropped)
2. Three-way preview comparisons in Chunk 1 (Oct 15, 41bf493, v3):
   - chunk1_horseshoe_bend_3way_comparison.png
   - chunk1_settlement_stretch_3way_comparison.png
   - chunk1_gravel_braidplain_3way_comparison.png
"""

import os, sys, math, shutil
import arcpy
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon, MultiLineString, box
from shapely.ops import transform, substring, unary_union
import pyproj

repo_root = r"C:\Attic\Projects\Spatial\RiverAnalysisTool"
gdb_ganga = os.path.join(repo_root, "Ganga.gdb")
out_fig_dir = os.path.join(repo_root, "outputs", "figures")
artifact_dir = r"C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d"
tile_cache_dir = os.path.join(repo_root, "tile_cache")

os.makedirs(out_fig_dir, exist_ok=True)
os.makedirs(artifact_dir, exist_ok=True)
os.makedirs(tile_cache_dir, exist_ok=True)

arcpy.env.workspace = gdb_ganga

wm = pyproj.CRS("EPSG:3857")
utm44 = pyproj.CRS("EPSG:32644")
to_utm44 = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_wm_from_utm44 = pyproj.Transformer.from_crs(utm44, wm, always_xy=True).transform

def get_single(g):
    if isinstance(g, LineString): return g
    if hasattr(g, 'geoms'):
        c = []
        for l in g.geoms: c.extend(list(l.coords))
        return LineString(c)
    return g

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

def get_basemap_extent(xmin, ymin, xmax, ymax, zoom=13):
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
# 1. LOAD LAYERS
# -------------------------------------------------------------------------
print("Loading layers...")
with arcpy.da.SearchCursor(f"{gdb_ganga}\\Ganga_Centerline_Simplified", ["SHAPE@WKT"]) as cur:
    cl_wm = get_single(wkt.loads(next(cur)[0]))
cl_utm = transform(to_utm44, cl_wm)

# Oct 15 Legacy Banklines
with arcpy.da.SearchCursor(f"{gdb_ganga}\\Annual_Left_Banks_Backup_Original", ["SHAPE@WKT", "Year"]) as cur:
    for row in cur:
        if row[1] == 2022: lb_oct15 = get_single(wkt.loads(row[0])); break
with arcpy.da.SearchCursor(f"{gdb_ganga}\\Annual_Right_Banks_Backup_Original", ["SHAPE@WKT", "Year"]) as cur:
    for row in cur:
        if row[1] == 2022: rb_oct15 = get_single(wkt.loads(row[0])); break

# Legacy Last Good (41bf493 on Chunk 1)
with arcpy.da.SearchCursor(f"{gdb_ganga}\\Ganga_2022_Banklines_Left_legacy_lastgood_chunk1", ["SHAPE@WKT"]) as cur:
    lb_41b_c1 = get_single(wkt.loads(next(cur)[0]))
with arcpy.da.SearchCursor(f"{gdb_ganga}\\Ganga_2022_Banklines_Right_legacy_lastgood_chunk1", ["SHAPE@WKT"]) as cur:
    rb_41b_c1 = get_single(wkt.loads(next(cur)[0]))

# v3 Banklines on Chunk 1
with arcpy.da.SearchCursor(f"{gdb_ganga}\\Ganga_2022_Banklines_Left_v3_chunk1", ["SHAPE@WKT"]) as cur:
    lb_v3_c1 = get_single(wkt.loads(next(cur)[0]))
with arcpy.da.SearchCursor(f"{gdb_ganga}\\Ganga_2022_Banklines_Right_v3_chunk1", ["SHAPE@WKT"]) as cur:
    rb_v3_c1 = get_single(wkt.loads(next(cur)[0]))

# -------------------------------------------------------------------------
# 2. GENERATE CORRIDOR COVERAGE GAPS MAP
# -------------------------------------------------------------------------
print("Generating Corridor Coverage Gaps Map...")
fig, ax = plt.subplots(figsize=(16, 7), dpi=200)

# Full centerline in Web Mercator
ax.plot([c[0] for c in cl_wm.coords], [c[1] for c in cl_wm.coords], color='#888888', linestyle=':', linewidth=1.5, label='Ganga Centerline (1,770.8 Ground km / 2,010 km 3857)')

# Upstream Gap: 0 to 728.8 km (Web Mercator) / 0 to 639.7 km (Ground)
gap_up_wm = substring(cl_wm, 0.0, 728800.0)
ax.plot([c[0] for c in gap_up_wm.coords], [c[1] for c in gap_up_wm.coords], color='#ff0000', linewidth=3.5, label='DROPPED Upstream Reach (0.0 to 639.7 Ground km) - No Banklines')

# Covered Reach: 728.8 to 1728.4 km (Web Mercator) / 639.7 to 1540.5 km (Ground)
cov_wm = substring(cl_wm, 728800.0, 1728400.0)
ax.plot([c[0] for c in cov_wm.coords], [c[1] for c in cov_wm.coords], color='#00e676', linewidth=4.0, label='COVERED 41bf493 Baseline (639.7 to 1540.5 Ground km / 1,004.5 Ground km)')

# Downstream Gap: 1728.4 to 2010.5 km (Web Mercator) / 1540.5 to 1770.8 km (Ground)
gap_down_wm = substring(cl_wm, 1728400.0, cl_wm.length)
ax.plot([c[0] for c in gap_down_wm.coords], [c[1] for c in gap_down_wm.coords], color='#ff0055', linewidth=3.5, label='DROPPED Downstream Reach (1540.5 to 1770.8 Ground km) - No Banklines')

# Annotate Major Stations
st_locs = [
    ("Rishikesh / Haridwar (Stn 0-82 km)", 0.0, 'top'),
    ("Narora (Stn ~348 km)", 348000.0 * (cl_wm.length/cl_utm.length), 'bottom'),
    ("Kanpur (Stn ~640 km / Cutoff)", 639650.0 * (cl_wm.length/cl_utm.length), 'top'),
    ("Prayagraj / Varanasi (Stn ~780-920 km)", 850000.0 * (cl_wm.length/cl_utm.length), 'bottom'),
    ("Patna (Stn ~1,350 km)", 1350000.0 * (cl_wm.length/cl_utm.length), 'top'),
    ("Kahalgaon (Stn ~1,540 km / Cutoff)", 1540470.0 * (cl_wm.length/cl_utm.length), 'bottom'),
    ("Farakka / Delta (Stn ~1,770 km)", cl_wm.length - 20000.0, 'top')
]

for label, s_m, va in st_locs:
    pt = cl_wm.interpolate(min(s_m, cl_wm.length))
    ax.scatter(pt.x, pt.y, color='black', s=40, zorder=5)
    ax.annotate(label, xy=(pt.x, pt.y), xytext=(0, 15 if va=='top' else -20), textcoords='offset points',
                fontsize=8.5, fontweight='bold', ha='center',
                bbox=dict(boxstyle='round,pad=0.2', facecolor='white', alpha=0.85, edgecolor='black'))

ax.set_title("Ganga 2022 Corridor Coverage Audit (Unmodified Commit 41bf493)\nCovered: 639.7 to 1,540.5 Ground km (1,004.5 km) | Dropped: 0 to 639.7 km & 1,540.5 to 1,770.8 km (Total 870 km Dropped)", fontsize=12, fontweight='bold', pad=12)
ax.set_xlabel("Easting (Web Mercator m)", fontsize=10)
ax.set_ylabel("Northing (Web Mercator m)", fontsize=10)
ax.legend(loc='lower left', framealpha=0.92, fontsize=9.5)
ax.grid(True, linestyle=':', alpha=0.4)
ax.set_aspect('equal', 'datalim')

p_map = os.path.join(out_fig_dir, "corridor_coverage_gaps_map.png")
fig.savefig(p_map, bbox_inches='tight')
shutil.copy2(p_map, os.path.join(artifact_dir, "corridor_coverage_gaps_map.png"))
plt.close(fig)
print(f"Saved: {p_map}")

# -------------------------------------------------------------------------
# 3. GENERATE 3-WAY COMPARISONS IN CHUNK 1
# -------------------------------------------------------------------------
scenes = [
    {
        'id': 'horseshoe_bend',
        'title': 'Mountain Gorge Horseshoe Bend (Byasi / Rishikesh)',
        'subtitle': 'Oct 15 (Yellow Dashed) vs 41bf493 (Cyan Solid) vs v3 (Red Dashed Ridge Cut)',
        'lon': 78.3713, 'lat': 30.1167, 'radius_m': 2200.0, 'zoom': 14
    },
    {
        'id': 'settlement_stretch',
        'title': 'Settlement Stretch (Raiwala / Motichur)',
        'subtitle': 'Oct 15 (Yellow Dashed) vs 41bf493 (Cyan Solid) vs v3 (Red Dashed Town Cut)',
        'lon': 78.2100, 'lat': 29.9800, 'radius_m': 2500.0, 'zoom': 13
    },
    {
        'id': 'gravel_braidplain',
        'title': 'Gravel Braidplain Below Bhimgoda Barrage',
        'subtitle': 'Oct 15 (Yellow Dashed) vs 41bf493 (Cyan Solid) vs v3 (Red Dashed 11.4 km Buffer Chord)',
        'lon': 78.1551, 'lat': 29.8876, 'radius_m': 3500.0, 'zoom': 13
    }
]

for sc in scenes:
    cx, cy = to_wm_coords(sc['lon'], sc['lat'])
    r = sc['radius_m']
    bbox = box(cx - r, cy - r, cx + r, cy + r)

    fig, ax = plt.subplots(figsize=(10, 8), dpi=200)
    canvas, extent_t = get_basemap_extent(cx - r, cy - r, cx + r, cy + r, zoom=sc['zoom'])
    ax.imshow(canvas, extent=extent_t, origin='upper', alpha=0.92)

    # Centerline
    cl_sub = cl_wm.intersection(bbox)
    if not cl_sub.is_empty:
        if isinstance(cl_sub, LineString): ax.plot(*cl_sub.xy, color='white', linestyle=':', linewidth=1.2, alpha=0.8, label='Centerline')
        elif hasattr(cl_sub, 'geoms'):
            for idx, g in enumerate(cl_sub.geoms): ax.plot(*g.xy, color='white', linestyle=':', linewidth=1.2, alpha=0.8, label='Centerline' if idx==0 else "")

    # 1. Oct 15 Legacy (Dashed Yellow/Orange, thick)
    lb_o = lb_oct15.intersection(bbox)
    rb_o = rb_oct15.intersection(bbox)
    if not lb_o.is_empty:
        if isinstance(lb_o, LineString): ax.plot(*lb_o.xy, color='#ffe600', linestyle='--', linewidth=3.5, label='Oct 15 Legacy Left Bank')
        elif hasattr(lb_o, 'geoms'):
            for idx, g in enumerate(lb_o.geoms): ax.plot(*g.xy, color='#ffe600', linestyle='--', linewidth=3.5, label='Oct 15 Legacy Left Bank' if idx==0 else "")
    if not rb_o.is_empty:
        if isinstance(rb_o, LineString): ax.plot(*rb_o.xy, color='#ff9100', linestyle='--', linewidth=3.5, label='Oct 15 Legacy Right Bank')
        elif hasattr(rb_o, 'geoms'):
            for idx, g in enumerate(rb_o.geoms): ax.plot(*g.xy, color='#ff9100', linestyle='--', linewidth=3.5, label='Oct 15 Legacy Right Bank' if idx==0 else "")

    # 2. 41bf493 (Solid Cyan, overlaying Oct 15 showing identity)
    lb_4 = lb_41b_c1.intersection(bbox)
    rb_4 = rb_41b_c1.intersection(bbox)
    if not lb_4.is_empty:
        if isinstance(lb_4, LineString): ax.plot(*lb_4.xy, color='#00e5ff', linestyle='-', linewidth=2.0, label='41bf493 Left Bank (Identical to Oct 15)')
        elif hasattr(lb_4, 'geoms'):
            for idx, g in enumerate(lb_4.geoms): ax.plot(*g.xy, color='#00e5ff', linestyle='-', linewidth=2.0, label='41bf493 Left Bank (Identical to Oct 15)' if idx==0 else "")
    if not rb_4.is_empty:
        if isinstance(rb_4, LineString): ax.plot(*rb_4.xy, color='#00b0ff', linestyle='-', linewidth=2.0, label='41bf493 Right Bank (Identical to Oct 15)')
        elif hasattr(rb_4, 'geoms'):
            for idx, g in enumerate(rb_4.geoms): ax.plot(*g.xy, color='#00b0ff', linestyle='-', linewidth=2.0, label='41bf493 Right Bank (Identical to Oct 15)' if idx==0 else "")

    # 3. v3 (Red Dashed)
    lb_3 = lb_v3_c1.intersection(bbox)
    rb_3 = rb_v3_c1.intersection(bbox)
    if not lb_3.is_empty:
        if isinstance(lb_3, LineString): ax.plot(*lb_3.xy, color='#ff1744', linestyle='--', linewidth=2.6, label='v3 Left Bank (Flawed Departure)')
        elif hasattr(lb_3, 'geoms'):
            for idx, g in enumerate(lb_3.geoms): ax.plot(*g.xy, color='#ff1744', linestyle='--', linewidth=2.6, label='v3 Left Bank (Flawed Departure)' if idx==0 else "")
    if not rb_3.is_empty:
        if isinstance(rb_3, LineString): ax.plot(*rb_3.xy, color='#d500f9', linestyle=':', linewidth=2.2, label='v3 Right Bank')
        elif hasattr(rb_3, 'geoms'):
            for idx, g in enumerate(rb_3.geoms): ax.plot(*g.xy, color='#d500f9', linestyle=':', linewidth=2.2, label='v3 Right Bank' if idx==0 else "")

    ax.set_xlim(cx - r, cx + r)
    ax.set_ylim(cy - r, cy + r)
    ax.set_title(f"{sc['title']}\n{sc['subtitle']}", fontsize=11, fontweight='bold', pad=10)
    ax.set_xlabel("Easting (m)", fontsize=10)
    ax.set_ylabel("Northing (m)", fontsize=10)
    ax.legend(loc='lower left', framealpha=0.92, fontsize=8.5)
    ax.grid(True, linestyle=':', alpha=0.4)

    out_p = os.path.join(out_fig_dir, f"chunk1_{sc['id']}_3way_comparison.png")
    fig.savefig(out_p, bbox_inches='tight')
    shutil.copy2(out_p, os.path.join(artifact_dir, f"chunk1_{sc['id']}_3way_comparison.png"))
    plt.close(fig)
    print(f"Saved: {out_p}")

print("All figures successfully created.")
