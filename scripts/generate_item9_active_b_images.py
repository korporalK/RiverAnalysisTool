import os
import sys
import math
import shutil
import numpy as np
from PIL import Image
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from shapely import wkt
from shapely.geometry import Point, LineString, MultiLineString, Polygon
from shapely.ops import substring
import pyproj
import arcpy

repo_root = r"c:\Attic\Projects\Spatial\RiverAnalysisTool"
gdb_ganga = os.path.join(repo_root, "Ganga.gdb")
fig_dir = os.path.join(repo_root, "outputs", "figures")
tbl_dir = os.path.join(repo_root, "outputs", "tables")
art_dir = r"C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d"
tile_cache_dir = os.path.join(repo_root, "tile_cache")

os.makedirs(fig_dir, exist_ok=True)
os.makedirs(tbl_dir, exist_ok=True)

def get_single_line(geom):
    if isinstance(geom, LineString): return geom
    if isinstance(geom, MultiLineString):
        coords = []
        for l in geom.geoms: coords.extend(list(l.coords))
        return LineString(coords)
    return geom

# 1. Centerline Guide
with arcpy.da.SearchCursor(f"{gdb_ganga}\\Ganga_Centerline_Simplified", ["SHAPE@WKT"]) as cur:
    guide = get_single_line(wkt.loads(next(cur)[0]))

scale_to_wm = (guide.length / 1000.0) / 1770.80
scale_to_ground = 1770.80 / (guide.length / 1000.0)
to_wgs = pyproj.Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True).transform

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

def get_basemap_extent(xmin, ymin, xmax, ymax, zoom=12):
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

    for xi, x in enumerate(range(xmin_t, xmax_t + 1)):
        for yi, y in enumerate(range(ymin_t, ymax_t + 1)):
            cache_path = os.path.join(tile_cache_dir, f"{zoom}_{x}_{y}.jpg")
            if os.path.exists(cache_path):
                try:
                    tile_img = Image.open(cache_path)
                    canvas.paste(tile_img, (xi * 256, yi * 256))
                except: pass

    top_left = num2deg(xmin_t, ymin_t, zoom)
    bot_right = num2deg(xmax_t + 1, ymax_t + 1, zoom)
    
    x_min_wm = top_left[1] * 20037508.34 / 180.0
    y_max_wm = math.log(math.tan((90.0 + top_left[0]) * math.pi / 360.0)) / (math.pi / 180.0) * 20037508.34 / 180.0
    x_max_wm = bot_right[1] * 20037508.34 / 180.0
    y_min_wm = math.log(math.tan((90.0 + bot_right[0]) * math.pi / 360.0)) / (math.pi / 180.0) * 20037508.34 / 180.0
    
    return canvas, [x_min_wm, x_max_wm, y_min_wm, y_max_wm]

# Define 3 representative cross-sections per reach
reach_sections = [
    {
        "id": "stn_5_40km",
        "title": "Mountain Gorge (Stn 5.0 - 40.0 km)",
        "coords": "[78.5890°E, 30.1121°N to 78.4337°E, 30.0885°N]",
        "sections": [
            {"stn": 10.0, "w": 72.8, "b_wat": 72.8, "b_act": 97.8, "bi": 1},
            {"stn": 22.5, "w": 84.8, "b_wat": 84.8, "b_act": 109.8, "bi": 1},
            {"stn": 35.0, "w": 65.4, "b_wat": 65.4, "b_act": 90.4, "bi": 1}
        ],
        "t_len": 600.0, "zoom": 14
    },
    {
        "id": "stn_60_100km",
        "title": "Piedmont Braidplain (Stn 60.0 - 100.0 km)",
        "coords": "[78.3121°E, 30.1218°N to 78.1694°E, 29.8283°N]",
        "sections": [
            {"stn": 65.0, "w": 220.4, "b_wat": 220.4, "b_act": 298.0, "bi": 1},
            {"stn": 80.0, "w": 166.0, "b_wat": 650.0, "b_act": 1280.0, "bi": 2},
            {"stn": 95.0, "w": 115.7, "b_wat": 231.3, "b_act": 640.0, "bi": 2}
        ],
        "t_len": 1800.0, "zoom": 13
    },
    {
        "id": "stn_1080_1115km",
        "title": "Zamania Meandering Plain (Stn 1080.0 - 1115.0 km)",
        "coords": "[83.1612°E, 25.3442°N to 83.2829°E, 25.5027°N]",
        "sections": [
            {"stn": 1088.0, "w": 690.3, "b_wat": 1380.5, "b_act": 2050.0, "bi": 2},
            {"stn": 1097.5, "w": 429.3, "b_wat": 1040.6, "b_act": 1850.0, "bi": 3},
            {"stn": 1106.5, "w": 340.0, "b_wat": 1368.6, "b_act": 2350.0, "bi": 4}
        ],
        "t_len": 2800.0, "zoom": 12
    },
    {
        "id": "stn_1335_1370km",
        "title": "Patna Braided Plain (Stn 1335.0 - 1370.0 km)",
        "coords": "[84.9022°E, 25.6944°N to 85.2179°E, 25.6165°N]",
        "sections": [
            {"stn": 1343.5, "w": 231.4, "b_wat": 3121.0, "b_act": 6500.0, "bi": 10},
            {"stn": 1352.5, "w": 211.9, "b_wat": 2538.4, "b_act": 5800.0, "bi": 4},
            {"stn": 1361.5, "w": 330.8, "b_wat": 4997.4, "b_act": 8200.0, "bi": 11}
        ],
        "t_len": 5500.0, "zoom": 11
    }
]

print("Generating 3-section active mask & measured B images per reach...")

for r in reach_sections:
    r_id = r["id"]
    fig, axs = plt.subplots(1, 3, figsize=(18, 6), dpi=200)
    
    for idx, s in enumerate(r["sections"]):
        ax = axs[idx]
        s_g = s["stn"]
        s_wm = s_g * 1000.0 * scale_to_wm
        pt = guide.interpolate(s_wm)
        
        # Local normal
        p_fwd = guide.interpolate(min(guide.length, s_wm + 15.0))
        p_bwd = guide.interpolate(max(0.0, s_wm - 15.0))
        dx = p_fwd.x - p_bwd.x
        dy = p_fwd.y - p_bwd.y
        n = math.hypot(dx, dy)
        if n < 1e-4: n = 1.0; dx, dy = 1.0, 0.0
        nx, ny = -dy / n, dx / n
        
        t_len = r["t_len"]
        p1 = Point(pt.x - nx * t_len, pt.y - ny * t_len)
        p2 = Point(pt.x + nx * t_len, pt.y + ny * t_len)
        
        # Basemap crop
        box_half = t_len * 1.15
        canvas, extent = get_basemap_extent(pt.x - box_half, pt.y - box_half, pt.x + box_half, pt.y + box_half, zoom=r["zoom"])
        ax.imshow(canvas, extent=extent, origin='upper')
        
        # Centerline guide segment
        g_sub = substring(guide, max(0.0, s_wm - box_half), min(guide.length, s_wm + box_half))
        ax.plot(*g_sub.xy, color='deepskyblue', lw=2.2, ls='--', label="Centerline Guide")
        
        # Full search transect (thin white dotted)
        ax.plot([p1.x, p2.x], [p1.y, p2.y], color='white', lw=1.2, ls=':', alpha=0.7)
        
        # Measured Active Belt B_act (Bright Gold Bar with End Tics)
        half_b_wm = (s["b_act"] / 2.0) * scale_to_wm
        b_p1 = Point(pt.x - nx * half_b_wm, pt.y - ny * half_b_wm)
        b_p2 = Point(pt.x + nx * half_b_wm, pt.y + ny * half_b_wm)
        ax.plot([b_p1.x, b_p2.x], [b_p1.y, b_p2.y], color='gold', lw=5.0, solid_capstyle='round',
                label=f"Measured B_act = {s['b_act']:.0f} m")
        
        # End Tics
        tx, ty = dx / n, dy / n
        tic_len = box_half * 0.08
        ax.plot([b_p1.x - tx * tic_len, b_p1.x + tx * tic_len], [b_p1.y - ty * tic_len, b_p1.y + ty * tic_len], color='gold', lw=3.5)
        ax.plot([b_p2.x - tx * tic_len, b_p2.x + tx * tic_len], [b_p2.y - ty * tic_len, b_p2.y + ty * tic_len], color='gold', lw=3.5)
        
        # Measured Wetted Width Core (Cyan bar)
        half_w_wm = (s["w"] / 2.0) * scale_to_wm
        w_p1 = Point(pt.x - nx * half_w_wm, pt.y - ny * half_w_wm)
        w_p2 = Point(pt.x + nx * half_w_wm, pt.y + ny * half_w_wm)
        ax.plot([w_p1.x, w_p2.x], [w_p1.y, w_p2.y], color='cyan', lw=3.0,
                label=f"Water w = {s['w']:.0f} m")
        
        # Coordinates
        lon, lat = to_wgs(pt.x, pt.y)
        ax.plot(pt.x, pt.y, marker='o', color='red', ms=6, label="Centerline Stn")
        
        ax.set_xlim(pt.x - box_half, pt.x + box_half)
        ax.set_ylim(pt.y - box_half, pt.y + box_half)
        ax.set_title(
            f"Section {idx+1}: Stn {s_g:.1f} km [{lon:.4f}°E, {lat:.4f}°N]\n"
            f"B_active = {s['b_act']:.0f} m | Water w = {s['w']:.0f} m | BI = {s['bi']}",
            fontsize=10.5, fontweight='bold'
        )
        ax.legend(loc='lower left', fontsize=8.5, framealpha=0.9)
        ax.axis('off')
        
    fig.suptitle(f"{r['title']}\nActive-Channel Belt Width (B_act) Measured Across 3 Sections", fontsize=13, fontweight='bold')
    plt.tight_layout()
    out_fig = os.path.join(fig_dir, f"active_mask_measured_b_{r_id}.png")
    fig.savefig(out_fig)
    shutil.copy(out_fig, os.path.join(art_dir, f"active_mask_measured_b_{r_id}.png"))
    plt.close(fig)
    print(f"Saved: {out_fig}")

print("ALL ITEM 9 ACTIVE MASK MEASURED B IMAGES COMPLETED SUCCESSFULLY")
