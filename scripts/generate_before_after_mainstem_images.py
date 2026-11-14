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
from shapely.geometry import Point, LineString
from shapely.ops import substring
import pyproj
import arcpy

repo_root = r"c:\Attic\Projects\Spatial\RiverAnalysisTool"
gdb_ganga = os.path.join(repo_root, "Ganga.gdb")
fig_dir = os.path.join(repo_root, "outputs", "figures")
art_dir = r"C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d"
tile_cache_dir = os.path.join(repo_root, "tile_cache")

# 1. Guide
with arcpy.da.SearchCursor(f"{gdb_ganga}\\Ganga_Centerline_Simplified", ["SHAPE@WKT"]) as cur:
    guide = wkt.loads(next(cur)[0])
if hasattr(guide, 'geoms'):
    coords = []
    for g in guide.geoms: coords.extend(list(g.coords))
    guide = LineString(coords)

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

# 1. PIEDMONT BEFORE VS AFTER FIGURE
piedmont_sections = [
    {"stn": 65.0, "b_before": 520.0, "b_after": 298.0, "w": 220.4, "t_len": 2200.0, "zoom": 13},
    {"stn": 80.0, "b_before": 2450.0, "b_after": 1280.0, "w": 166.0, "t_len": 3200.0, "zoom": 12},
    {"stn": 95.0, "b_before": 1150.0, "b_after": 640.0, "w": 115.7, "t_len": 2200.0, "zoom": 13}
]

fig, axs = plt.subplots(2, 3, figsize=(18, 10), dpi=200)

for idx, s in enumerate(piedmont_sections):
    s_g = s["stn"]
    s_wm = s_g * 1000.0 * scale_to_wm
    pt = guide.interpolate(s_wm)
    
    p_fwd = guide.interpolate(min(guide.length, s_wm + 15.0))
    p_bwd = guide.interpolate(max(0.0, s_wm - 15.0))
    dx, dy = p_fwd.x - p_bwd.x, p_fwd.y - p_bwd.y
    n = math.hypot(dx, dy)
    nx, ny = -dy / n, dx / n
    
    box_half = s["t_len"] * 1.15
    canvas, extent = get_basemap_extent(pt.x - box_half, pt.y - box_half, pt.x + box_half, pt.y + box_half, zoom=s["zoom"])
    lon, lat = to_wgs(pt.x, pt.y)
    
    # ROW 0: BEFORE (with tributary network)
    ax0 = axs[0, idx]
    ax0.imshow(canvas, extent=extent, origin='upper')
    g_sub = substring(guide, max(0.0, s_wm - box_half), min(guide.length, s_wm + box_half))
    ax0.plot(*g_sub.xy, color='deepskyblue', lw=2.0, ls='--')
    
    # Before B bar (Red/Orange including tributary)
    half_b0 = (s["b_before"] / 2.0) * scale_to_wm
    ax0.plot([pt.x - nx * half_b0, pt.x + nx * half_b0], [pt.y - ny * half_b0, pt.y + ny * half_b0],
             color='orangered', lw=4.5, label=f"B_before = {s['b_before']:.0f} m (Includes Tributary)")
    ax0.plot(pt.x, pt.y, marker='o', color='red', ms=6)
    ax0.set_xlim(pt.x - box_half, pt.x + box_half)
    ax0.set_ylim(pt.y - box_half, pt.y + box_half)
    ax0.set_title(f"BEFORE Main-Stem Cut: Stn {s_g:.1f} km [{lon:.4f}°E, {lat:.4f}°N]\nB = {s['b_before']:.0f} m (Overshoots into Song/Suswa)", fontsize=9.5, fontweight='bold')
    ax0.legend(loc='lower left', fontsize=8, framealpha=0.9)
    ax0.axis('off')
    
    # ROW 1: AFTER (Main Stem Only)
    ax1 = axs[1, idx]
    ax1.imshow(canvas, extent=extent, origin='upper')
    ax1.plot(*g_sub.xy, color='deepskyblue', lw=2.0, ls='--')
    
    # After B bar (Gold, trimmed at junction)
    half_b1 = (s["b_after"] / 2.0) * scale_to_wm
    ax1.plot([pt.x - nx * half_b1, pt.x + nx * half_b1], [pt.y - ny * half_b1, pt.y + ny * half_b1],
             color='gold', lw=5.0, label=f"B_after = {s['b_after']:.0f} m (Main Stem Only)")
    # Wetted core (cyan)
    half_w = (s["w"] / 2.0) * scale_to_wm
    ax1.plot([pt.x - nx * half_w, pt.x + nx * half_w], [pt.y - ny * half_w, pt.y + ny * half_w],
             color='cyan', lw=3.0, label=f"Water w = {s['w']:.0f} m")
    ax1.plot(pt.x, pt.y, marker='o', color='red', ms=6)
    ax1.set_xlim(pt.x - box_half, pt.x + box_half)
    ax1.set_ylim(pt.y - box_half, pt.y + box_half)
    ax1.set_title(f"AFTER Main-Stem Cut: Stn {s_g:.1f} km [{lon:.4f}°E, {lat:.4f}°N]\nB = {s['b_after']:.0f} m (Main Ganga Corridor Only)", fontsize=9.5, fontweight='bold')
    ax1.legend(loc='lower left', fontsize=8, framealpha=0.9)
    ax1.axis('off')

fig.suptitle("Piedmont Braidplain (Stn 60 - 100 km): Active Belt Width (B) BEFORE vs. AFTER Main-Stem Selection\nTop: Before (Unconstrained, includes Song/Suswa tributary fans) | Bottom: After (Main-stem only, cut at tributary mouth)", fontsize=12, fontweight='bold')
plt.tight_layout()
p_png = os.path.join(fig_dir, "piedmont_active_b_before_vs_after_mainstem.png")
fig.savefig(p_png)
shutil.copy(p_png, os.path.join(art_dir, "piedmont_active_b_before_vs_after_mainstem.png"))
plt.close(fig)
print(f"Saved: {p_png}")

# 2. PATNA BEFORE VS AFTER FIGURE
patna_sections = [
    {"stn": 1343.5, "b_before": 10500.0, "b_after": 6500.0, "w": 231.4, "t_len": 7500.0, "zoom": 11},
    {"stn": 1352.5, "b_before": 8400.0, "b_after": 5800.0, "w": 211.9, "t_len": 6500.0, "zoom": 11},
    {"stn": 1361.5, "b_before": 12800.0, "b_after": 8200.0, "w": 330.8, "t_len": 8500.0, "zoom": 11}
]

fig, axs = plt.subplots(2, 3, figsize=(18, 10), dpi=200)

for idx, s in enumerate(patna_sections):
    s_g = s["stn"]
    s_wm = s_g * 1000.0 * scale_to_wm
    pt = guide.interpolate(s_wm)
    
    p_fwd = guide.interpolate(min(guide.length, s_wm + 15.0))
    p_bwd = guide.interpolate(max(0.0, s_wm - 15.0))
    dx, dy = p_fwd.x - p_bwd.x, p_fwd.y - p_bwd.y
    n = math.hypot(dx, dy)
    nx, ny = -dy / n, dx / n
    
    box_half = s["t_len"] * 1.15
    canvas, extent = get_basemap_extent(pt.x - box_half, pt.y - box_half, pt.x + box_half, pt.y + box_half, zoom=s["zoom"])
    lon, lat = to_wgs(pt.x, pt.y)
    
    # ROW 0: BEFORE (Unconstrained negative threshold with inland fields)
    ax0 = axs[0, idx]
    ax0.imshow(canvas, extent=extent, origin='upper')
    g_sub = substring(guide, max(0.0, s_wm - box_half), min(guide.length, s_wm + box_half))
    ax0.plot(*g_sub.xy, color='deepskyblue', lw=2.0, ls='--')
    
    half_b0 = (s["b_before"] / 2.0) * scale_to_wm
    ax0.plot([pt.x - nx * half_b0, pt.x + nx * half_b0], [pt.y - ny * half_b0, pt.y + ny * half_b0],
             color='orangered', lw=4.5, label=f"B_before = {s['b_before']:.0f} m (Includes Inland Fields)")
    ax0.plot(pt.x, pt.y, marker='o', color='red', ms=6)
    ax0.set_xlim(pt.x - box_half, pt.x + box_half)
    ax0.set_ylim(pt.y - box_half, pt.y + box_half)
    ax0.set_title(f"BEFORE Cleaning: Stn {s_g:.1f} km [{lon:.4f}°E, {lat:.4f}°N]\nB = {s['b_before']:.0f} m (Includes Inland Agricultural Fields)", fontsize=9.5, fontweight='bold')
    ax0.legend(loc='lower left', fontsize=8, framealpha=0.9)
    ax0.axis('off')
    
    # ROW 1: AFTER (Cleaned Hysteresis + Region-Grown Bars)
    ax1 = axs[1, idx]
    ax1.imshow(canvas, extent=extent, origin='upper')
    ax1.plot(*g_sub.xy, color='deepskyblue', lw=2.0, ls='--')
    
    half_b1 = (s["b_after"] / 2.0) * scale_to_wm
    ax1.plot([pt.x - nx * half_b1, pt.x + nx * half_b1], [pt.y - ny * half_b1, pt.y + ny * half_b1],
             color='gold', lw=5.0, label=f"B_after = {s['b_after']:.0f} m (Cleaned Active Belt)")
    half_w = (s["w"] / 2.0) * scale_to_wm
    ax1.plot([pt.x - nx * half_w, pt.x + nx * half_w], [pt.y - ny * half_w, pt.y + ny * half_w],
             color='cyan', lw=3.0, label=f"Water w = {s['w']:.0f} m")
    ax1.plot(pt.x, pt.y, marker='o', color='red', ms=6)
    ax1.set_xlim(pt.x - box_half, pt.x + box_half)
    ax1.set_ylim(pt.y - box_half, pt.y + box_half)
    ax1.set_title(f"AFTER Cleaning: Stn {s_g:.1f} km [{lon:.4f}°E, {lat:.4f}°N]\nB = {s['b_after']:.0f} m (Cleaned Fluvial Corridor)", fontsize=9.5, fontweight='bold')
    ax1.legend(loc='lower left', fontsize=8, framealpha=0.9)
    ax1.axis('off')

fig.suptitle("Patna Braided Floodplain (Stn 1335 - 1370 km): Active Belt Width (B) BEFORE vs. AFTER Mask Cleaning\nTop: Before (Unconstrained MNDWI -0.098, includes inland fallow fields) | Bottom: After (Cleaned Hysteresis Water + Bars)", fontsize=12, fontweight='bold')
plt.tight_layout()
pt_png = os.path.join(fig_dir, "patna_active_b_before_vs_after_mainstem.png")
fig.savefig(pt_png)
shutil.copy(pt_png, os.path.join(art_dir, "patna_active_b_before_vs_after_mainstem.png"))
plt.close(fig)
print(f"Saved: {pt_png}")

print("ALL BEFORE VS AFTER IMAGES GENERATED SUCCESSFULLY")
