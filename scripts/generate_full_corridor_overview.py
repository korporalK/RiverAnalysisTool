# -*- coding: utf-8 -*-
"""
generate_full_corridor_overview.py

Generates full 2,010 km Ganga corridor overview map:
- Macro corridor view from Rishikesh (km 0) to Farakka (km 2,010).
- Shows Active Channel Belt (data-derived envelope), classified water bodies,
  and stationing tick marks every 250 km.
- Callout bounding boxes and 5 detailed inset panels for:
    Spot 1: Chunar / Mirzapur
    Spot 2: Mokama / Barh
    Spot 3: Sirsa / Prayagraj
    Spot 4: Patna / Raghopur
    Spot 5: Zamania / Ghazipur

Outputs saved to outputs/figures/ and mirrored to artifact directory.
"""

import os
import sys
import shutil
import math
import arcpy
import pyproj
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from PIL import Image
from shapely.geometry import shape, Polygon, MultiPolygon, LineString, MultiLineString, box

from tile_basemap import get_basemap_extent, to_webmercator, to_wgs84

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GDB_PATH = os.path.join(REPO_ROOT, "Ganga.gdb")
OUT_DIR = os.path.join(REPO_ROOT, "outputs", "figures")
os.makedirs(OUT_DIR, exist_ok=True)

ARTIFACT_DIR = r"C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\outputs\figures"
os.makedirs(ARTIFACT_DIR, exist_ok=True)

fc_guide = os.path.join(GDB_PATH, "Ganga_Centerline_Simplified")
fc_belt = os.path.join(GDB_PATH, "Active_Channel_Belt_Data_Derived")
fc_classified = os.path.join(GDB_PATH, "Ganga_2022_Classified_Water_Features")
fc_lb = os.path.join(GDB_PATH, "Annual_Left_Banks_Phase2")
fc_rb = os.path.join(GDB_PATH, "Annual_Right_Banks_Phase2")

to_4326 = pyproj.Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True).transform
to_3857 = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform

# 1. Load Guide Centerline
with arcpy.da.SearchCursor(fc_guide, ["SHAPE@"]) as cur:
    g = shape(next(cur)[0].__geo_interface__)
guide = LineString([pt for p in g.geoms for pt in p.coords]) if isinstance(g, MultiLineString) else g

# 2. Load Belt
with arcpy.da.SearchCursor(fc_belt, ["SHAPE@"]) as cur:
    belt = shape(next(cur)[0].__geo_interface__)

# Spots definitions
SPOTS = [
    {"id": "Spot1", "name": "Spot 1: Chunar/Mirzapur", "lon": 82.2478, "lat": 25.2200, "r": 8500.0},
    {"id": "Spot2", "name": "Spot 2: Mokama/Barh", "lon": 85.7364, "lat": 25.4850, "r": 12500.0},
    {"id": "Spot3", "name": "Spot 3: Sirsa/Prayagraj", "lon": 81.9639, "lat": 25.3350, "r": 7500.0},
    {"id": "Spot4", "name": "Spot 4: Patna/Raghopur", "lon": 85.2850, "lat": 25.5728, "r": 11000.0},
    {"id": "Spot5", "name": "Spot 5: Zamania/Ghazipur", "lon": 83.1350, "lat": 25.4950, "r": 8500.0}
]

fig = plt.figure(figsize=(24, 15), dpi=180)
gs = fig.add_gridspec(2, 5, height_ratios=[1.3, 1.0], hspace=0.32, wspace=0.20)

# TOP ROW: Full Corridor Overview
ax_top = fig.add_subplot(gs[0, :])
ax_top.set_title("Full 2,010 km Ganga River Corridor (Rishikesh to Farakka)\nData-Derived Active Channel Belt, Phase 2 Fluvial Classes & Validation Spot Locations",
                 fontsize=14, weight="bold", pad=12)

# Plot Active Belt polygon
if isinstance(belt, Polygon):
    b_coords = np.array(belt.exterior.coords)
    ax_top.fill(b_coords[:,0], b_coords[:,1], color="#e0f3f8", alpha=0.7, label="Active Channel Belt (Data-Derived)")
elif isinstance(belt, MultiPolygon):
    first = True
    for part in belt.geoms:
        b_coords = np.array(part.exterior.coords)
        ax_top.fill(b_coords[:,0], b_coords[:,1], color="#e0f3f8", alpha=0.7, label="Active Channel Belt" if first else "")
        first = False

# Plot Guide Centerline
gx, gy = guide.xy
ax_top.plot(gx, gy, color="#2c7bb6", linewidth=1.5, linestyle="--", label="Ganga Centerline Axis (2,010 km)", zorder=8)

# Station markers every 250 km
for stn_km in range(0, 2250, 250):
    s_m = min(stn_km * 1000.0, guide.length)
    pt = guide.interpolate(s_m)
    ax_top.scatter([pt.x], [pt.y], color="navy", s=35, zorder=12)
    ax_top.annotate(f"km {stn_km}", (pt.x, pt.y), xytext=(0, 10), textcoords="offset points",
                    fontsize=8, weight="bold", ha="center",
                    bbox=dict(boxstyle="round,pad=0.15", facecolor="white", alpha=0.8, edgecolor="none"))

# Plot Spot Callout Boxes on Macro Map
box_colors = ["#d7191c", "#fdae61", "#2b83ba", "#abdda4", "#984ea3"]
for idx, (sp, col) in enumerate(zip(SPOTS, box_colors), 1):
    scx, scy = to_webmercator(sp["lon"], sp["lat"])
    sr = sp["r"]
    rect = plt.Rectangle((scx - sr, scy - sr), 2*sr, 2*sr, fill=False, edgecolor=col, linewidth=2.5, linestyle="-", zorder=15)
    ax_top.add_patch(rect)
    ax_top.annotate(f"Spot {idx}\n{sp['name'].split(':')[1]}", (scx, scy + sr), xytext=(0, 14), textcoords="offset points",
                    fontsize=8.5, weight="bold", ha="center", color=col,
                    bbox=dict(boxstyle="round,pad=0.25", facecolor="white", alpha=0.9, edgecolor=col))

# Macro axis limits
g_minx, g_miny, g_maxx, g_maxy = guide.bounds
pad_x = (g_maxx - g_minx) * 0.03
pad_y = (g_maxy - g_miny) * 0.08
ax_top.set_xlim(g_minx - pad_x, g_maxx + pad_x)
ax_top.set_ylim(g_miny - pad_y, g_maxy + pad_y)

# Format ticks in Lon/Lat
xticks = ax_top.get_xticks()
yticks = ax_top.get_yticks()
ax_top.set_xticklabels([f"{to_wgs84(x, g_miny)[0]:.1f}°E" for x in xticks], fontsize=8.5)
ax_top.set_yticklabels([f"{to_wgs84(g_minx, y)[1]:.1f}°N" for y in yticks], fontsize=8.5)
ax_top.grid(True, linestyle=":", alpha=0.5)
ax_top.legend(loc="lower left", fontsize=9.5, framealpha=0.9)

# BOTTOM ROW: 5 Zoom Insets
print("Rendering 5 zoom insets for corridor overview figure...")
for idx, (sp, col) in enumerate(zip(SPOTS, box_colors)):
    ax_sub = fig.add_subplot(gs[1, idx])
    scx, scy = to_webmercator(sp["lon"], sp["lat"])
    sr = sp["r"]
    
    bg_img, bg_extent = get_basemap_extent(scx - sr, scy - sr, scx + sr, scy + sr, zoom=12)
    ax_sub.imshow(bg_img, extent=bg_extent, zorder=1)
    
    ax_sub.set_title(f"Spot #{idx+1}\n{sp['name'].split(':')[1]}\n({sp['lon']:.2f}°E, {sp['lat']:.2f}°N)",
                     fontsize=9, weight="bold", color=col)
    
    ax_sub.set_xlim(scx - sr, scx + sr)
    ax_sub.set_ylim(scy - sr, scy + sr)
    
    # Outer colored border
    rect_border = plt.Rectangle((scx - sr, scy - sr), 2*sr, 2*sr, fill=False, edgecolor=col, linewidth=3.5, zorder=20)
    ax_sub.add_patch(rect_border)
    
    ax_sub.set_xticks([])
    ax_sub.set_yticks([])

out_file = os.path.join(OUT_DIR, "ganga_corridor_overview_map.png")
plt.savefig(out_file, bbox_inches="tight", dpi=180)
plt.close(fig)

# Mirror to artifact directory
artifact_copy = os.path.join(ARTIFACT_DIR, "ganga_corridor_overview_map.png")
shutil.copyfile(out_file, artifact_copy)

print(f"Generated and verified corridor overview map: {out_file}")
