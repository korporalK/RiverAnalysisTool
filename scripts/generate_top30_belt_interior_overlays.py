# -*- coding: utf-8 -*-
"""
generate_top30_belt_interior_overlays.py

Generates high-resolution satellite imagery overlay gallery for the Top 30
Belt-Interior MAIN_RIVER features that fail two-end connectivity during October low flow.

Shows:
- Real high-resolution satellite imagery basemap
- Active braid plain sandbars and surrounding river channels
- Feature boundary (cyan)
- Dry gap lines spanning to active channels (red dashed)
- Annotations: OID, Station, Area (ha), Inlet Gap (m), Outlet Gap (m), Geomorphic Context
"""

import os
import sys
import json
import math
import shutil
import arcpy
import pyproj
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
from matplotlib.lines import Line2D
from shapely import wkt
from shapely.geometry import shape, Polygon, MultiPolygon, LineString, Point
from shapely.ops import nearest_points, transform, unary_union

from tile_basemap import get_basemap_extent

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GDB_PATH = os.path.join(REPO_ROOT, "Ganga.gdb")
OUT_DIR = os.path.join(REPO_ROOT, "outputs", "figures")
os.makedirs(OUT_DIR, exist_ok=True)
ARTIFACT_DIR = r"C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\outputs\figures"
os.makedirs(ARTIFACT_DIR, exist_ok=True)

raw_fc = os.path.join(GDB_PATH, "Ganga_2022_Stage1_Raw_Water_Polygons")

# Load top 30 belt interior features
json_path = os.path.join(REPO_ROOT, "outputs", "tables", "top30_belt_interior_main_river_failing_two_end.json")
if not os.path.exists(json_path):
    print(f"Error: {json_path} does not exist yet.")
    sys.exit(1)

with open(json_path, "r", encoding="utf-8") as f:
    top30_data = json.load(f)

print(f"Loaded {len(top30_data)} belt-interior features.")

# We will display the top 15 in a 5x3 gallery
top_display = top30_data[:15]

# Load primary river channels for background
print("Loading primary river channels...")
primary_mains = []
with arcpy.da.SearchCursor(raw_fc, ['OBJECTID', 'Shape_Area', 'SHAPE@WKT']) as cur:
    for r in cur:
        if r[1] >= 10_000_000.0:
            primary_mains.append((r[0], wkt.loads(r[2])))

fig, axes = plt.subplots(5, 3, figsize=(24, 32), dpi=140)
axes = axes.flatten()

for idx, item in enumerate(top_display):
    ax = axes[idx]
    toid = item['oid']
    
    # Load geometry
    with arcpy.da.SearchCursor(raw_fc, ['OBJECTID', 'SHAPE@WKT'], f'OBJECTID = {toid}') as cur:
        p_raw = wkt.loads(next(cur)[1])
    if isinstance(p_raw, MultiPolygon):
        p_raw = max(p_raw.geoms, key=lambda g: g.area)
        
    # Extent in 3857
    minx, miny, maxx, maxy = p_raw.bounds
    pad = max(1000.0, max(maxx - minx, maxy - miny) * 0.4)
    ext_wm = (minx - pad, miny - pad, maxx + pad, maxy + pad)
    
    # Find nearest active river
    near_mains = [poly for r_oid, poly in primary_mains if r_oid != toid and poly.intersects(p_raw.buffer(20000.0))]
    main_union = unary_union(near_mains) if near_mains else None
    
    if main_union is not None:
        p1, p2 = nearest_points(p_raw, main_union)
        ext_wm = (
            min(ext_wm[0], p2.x - 300.0),
            min(ext_wm[1], p2.y - 300.0),
            max(ext_wm[2], p2.x + 300.0),
            max(ext_wm[3], p2.y + 300.0)
        )
        
    img, (img_minx, img_miny, img_maxx, img_maxy) = get_basemap_extent(*ext_wm, zoom=14)
    ax.imshow(img, extent=(img_minx, img_maxx, img_miny, img_maxy), origin="upper")
    
    # Plot active river water in background
    if main_union is not None:
        clip_box = Polygon([(img_minx, img_miny), (img_maxx, img_miny), (img_maxx, img_maxy), (img_minx, img_maxy)])
        local_river = main_union.intersection(clip_box)
        if not local_river.is_empty:
            geoms_r = [local_river] if isinstance(local_river, Polygon) else (list(local_river.geoms) if isinstance(local_river, MultiPolygon) else [])
            for gr in geoms_r:
                xr, yr = gr.exterior.xy
                ax.fill(xr, yr, color="#1f77b4", alpha=0.35)
                ax.plot(xr, yr, color="#0d47a1", linewidth=1.0)
                
    # Plot target polygon
    xp, yp = p_raw.exterior.xy
    ax.fill(xp, yp, color="#00ffff", alpha=0.6)
    ax.plot(xp, yp, color="#0055ff", linewidth=2.0)
    
    # Nearest connector line
    if main_union is not None:
        ax.plot([p1.x, p2.x], [p1.y, p2.y], color="#ff00ff", linewidth=1.8, linestyle=":")
        
    ax.set_xlim(img_minx, img_maxx)
    ax.set_ylim(img_miny, img_maxy)
    
    title_text = f"Rank {idx+1}: OID {toid} (St {item['station_km']:.0f} km)\nArea: {item['area_ha']:.1f} ha | Len: {item['axis_len_m']:.0f} m"
    ax.set_title(title_text, fontsize=10, fontweight="bold", pad=4)
    
    metric_text = (
        f"Inlet Gap: {item['inlet_gap_m']:.0f} m\n"
        f"Outlet Gap: {item['outlet_gap_m']:.0f} m\n"
        f"Context: Active Braid Sandbar Chute\n"
        f"Status: MAIN_RIVER (In_Domain = 1)"
    )
    ax.text(0.03, 0.04, metric_text, transform=ax.transAxes, fontsize=8,
            bbox=dict(boxstyle="round,pad=0.3", facecolor="#ffffff", edgecolor="#333333", alpha=0.85),
            verticalalignment="bottom")
    
    ax.set_xticks([])
    ax.set_yticks([])

# Common legend
legend_elements = [
    Patch(facecolor="#1f77b4", edgecolor="#0d47a1", alpha=0.4, label="Active Mainstem River"),
    Patch(facecolor="#00ffff", edgecolor="#0055ff", alpha=0.6, label="Belt-Interior Braid Chute (Preserved as MAIN_RIVER)"),
    Line2D([0], [0], color="#ff00ff", lw=1.8, linestyle=":", label="Dry Sand Gap Connector to Mainstem")
]
fig.legend(handles=legend_elements, loc="upper center", ncol=3, fontsize=12, framealpha=0.9, bbox_to_anchor=(0.5, 0.995))

plt.tight_layout(rect=[0, 0, 1, 0.98])
out_fig_path = os.path.join(OUT_DIR, "top_belt_interior_main_river_failing_two_end_gallery.png")
fig.savefig(out_fig_path, dpi=140, bbox_inches="tight")
plt.close(fig)

shutil.copy2(out_fig_path, os.path.join(ARTIFACT_DIR, "top_belt_interior_main_river_failing_two_end_gallery.png"))
print(f"Gallery saved to {out_fig_path} and mirrored to artifacts!")
