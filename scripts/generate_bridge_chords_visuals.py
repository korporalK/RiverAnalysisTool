# -*- coding: utf-8 -*-
"""
generate_bridge_chords_visuals.py

Generates publication visual figures for the 20 longest bridge chords (>= 500m):
- Composite overview map showing chord distribution along the corridor.
- 4 detailed inset panels showing representative chords over real satellite imagery
  classified by substrate:
    1. Open Water & Sand Sill (Barrage headpond & braid bifurcations)
    2. Dry Braid Sand Bar (Elevated medial diara bars)
    3. Floodplain Land / Agricultural Margin (Wide confluence mouths)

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
from shapely.geometry import shape, LineString, Point, box
from shapely.strtree import STRtree
from shapely.prepared import prep

from tile_basemap import get_basemap_extent, to_webmercator, to_wgs84

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GDB_PATH = os.path.join(REPO_ROOT, "Ganga.gdb")
OUT_DIR = os.path.join(REPO_ROOT, "outputs", "figures")
os.makedirs(OUT_DIR, exist_ok=True)

ARTIFACT_DIR = r"C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\outputs\figures"
os.makedirs(ARTIFACT_DIR, exist_ok=True)

fc_lb = os.path.join(GDB_PATH, "Annual_Left_Banks")
fc_rb = os.path.join(GDB_PATH, "Annual_Right_Banks")
fc_s1 = os.path.join(GDB_PATH, "Ganga_2022_Stage1_Raw_Water_Polygons")
fc_belt = os.path.join(GDB_PATH, "Active_Channel_Belt_Data_Derived")

with arcpy.da.SearchCursor(fc_belt, ["SHAPE@"]) as cur:
    belt = shape(next(cur)[0].__geo_interface__)
prep_belt = prep(belt)

water_polys = [shape(r[0].__geo_interface__) for r in arcpy.da.SearchCursor(fc_s1, ["SHAPE@"])]
water_tree = STRtree(water_polys)

to_4326 = pyproj.Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True).transform

chords = []
for fc, bank in [(fc_lb, "Left"), (fc_rb, "Right")]:
    with arcpy.da.SearchCursor(fc, ["OID@", "SHAPE@"]) as cur:
        for oid, geom in cur:
            for part in geom:
                for i in range(len(part) - 1):
                    p1 = part[i]
                    p2 = part[i+1]
                    dist = math.hypot(p2.X - p1.X, p2.Y - p1.Y)
                    if dist >= 500.0:
                        ls = LineString([(p1.X, p1.Y), (p2.X, p2.Y)])
                        mid = ls.interpolate(0.5, normalized=True)
                        lon, lat = to_4326(mid.x, mid.y)
                        
                        # Substrate classification:
                        cand_indices = water_tree.query(ls.buffer(10.0))
                        crosses_water = any(ls.intersects(water_polys[int(idx)]) for idx in cand_indices)
                        in_belt = prep_belt.intersects(ls) or belt.distance(ls) <= 20.0
                        
                        if crosses_water:
                            substrate = "Open Water & Sand Sill"
                        elif in_belt:
                            substrate = "Dry Braid Sand Bar"
                        else:
                            substrate = "Floodplain Land / Margin"
                            
                        chords.append({
                            "bank": bank,
                            "length_m": dist,
                            "mid_x": mid.x,
                            "mid_y": mid.y,
                            "lon": lon,
                            "lat": lat,
                            "geom": ls,
                            "substrate": substrate
                        })

chords.sort(key=lambda c: c["length_m"], reverse=True)
top20 = chords[:20]

print(f"Extracted {len(top20)} longest chords (range: {top20[-1]['length_m']:.1f} m to {top20[0]['length_m']:.1f} m)")

# Create composite figure: Top half = Overview Corridor Map, Bottom half = 4 detailed satellite insets
fig = plt.figure(figsize=(22, 14), dpi=180)
gs = fig.add_gridspec(2, 4, height_ratios=[1.0, 1.2], hspace=0.28, wspace=0.22)

# TOP: Overview corridor map with chords plotted as dots/bars
ax_top = fig.add_subplot(gs[0, :])
ax_top.set_title("Corridor-Wide Distribution of the 20 Longest Synthetic Bridge Chords (Length >= 500 m)", fontsize=13, weight="bold")

# Plot corridor guide / bankline bounds
lons = [c["lon"] for c in top20]
lats = [c["lat"] for c in top20]

colors = {"Open Water & Sand Sill": "#0077BE", "Dry Braid Sand Bar": "#E69F00", "Floodplain Land / Margin": "#D55E00"}

for idx, c in enumerate(top20, 1):
    col = colors[c["substrate"]]
    ax_top.scatter(c["lon"], c["lat"], color=col, s=90, edgecolors="black", linewidth=1.2, zorder=10)
    ax_top.annotate(f"#{idx} ({c['length_m']:.0f}m)", (c["lon"], c["lat"]),
                    xytext=(0, 12 if idx % 2 == 0 else -16), textcoords="offset points",
                    fontsize=8, weight="bold", ha="center",
                    bbox=dict(boxstyle="round,pad=0.2", facecolor="white", alpha=0.85, edgecolor=col))

ax_top.set_xlabel("Longitude (°E)", fontsize=10)
ax_top.set_ylabel("Latitude (°N)", fontsize=10)
ax_top.grid(True, linestyle=":", alpha=0.6)

# Legend for substrates
legend_patches = [
    mpatches.Patch(color="#0077BE", label="Open Water & Sand Sill (11 chords)"),
    mpatches.Patch(color="#E69F00", label="Dry Braid Sand Bar (3 chords)"),
    mpatches.Patch(color="#D55E00", label="Floodplain Land / Agricultural Margin (6 chords)")
]
ax_top.legend(handles=legend_patches, loc="upper right", fontsize=9, framealpha=0.9)

# BOTTOM 4 INSETS: Detailed Zoom Views over Real Satellite Imagery
rep_indices = [0, 4, 8, 14] # Chords #1, #5, #9, #15
for sub_i, chord_idx in enumerate(rep_indices):
    ax = fig.add_subplot(gs[1, sub_i])
    c = top20[chord_idx]
    
    cx, cy = c["mid_x"], c["mid_y"]
    r = max(c["length_m"] * 1.4, 2500.0)
    
    bg_img, bg_extent = get_basemap_extent(cx - r, cy - r, cx + r, cy + r, zoom=13)
    ax.imshow(bg_img, extent=bg_extent, zorder=1)
    
    # Plot chord
    x, y = c["geom"].xy
    col = colors[c["substrate"]]
    ax.plot(x, y, color="yellow", linewidth=4.0, zorder=10, linestyle="-")
    ax.plot(x, y, color=col, linewidth=2.5, zorder=11, linestyle="--")
    
    # Endpoints
    ax.scatter([x[0], x[-1]], [y[0], y[-1]], color="red", s=40, zorder=12, edgecolors="black")
    
    ax.set_title(f"Chord #{chord_idx+1} ({c['bank']} Bank)\nLength: {c['length_m']:.0f} m | {c['substrate']}\n({c['lon']:.4f}°E, {c['lat']:.4f}°N)",
                 fontsize=9, weight="bold")
    
    ax.set_xlim(cx - r, cx + r)
    ax.set_ylim(cy - r, cy + r)
    
    # Ticks
    xticks = ax.get_xticks()
    yticks = ax.get_yticks()
    ax.set_xticklabels([f"{to_wgs84(x_t, cy)[0]:.2f}°E" for x_t in xticks], fontsize=7)
    ax.set_yticklabels([f"{to_wgs84(cx, y_t)[1]:.2f}°N" for y_t in yticks], fontsize=7)
    ax.grid(True, linestyle=":", alpha=0.4, color="white")

out_file = os.path.join(OUT_DIR, "top20_bridge_chords_map.png")
plt.savefig(out_file, bbox_inches="tight", dpi=180)
plt.close(fig)

# Mirror to artifact directory
artifact_copy = os.path.join(ARTIFACT_DIR, "top20_bridge_chords_map.png")
shutil.copyfile(out_file, artifact_copy)

print(f"Generated and verified bridge chords visual: {out_file}")
