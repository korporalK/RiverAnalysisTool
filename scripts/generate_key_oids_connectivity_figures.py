# -*- coding: utf-8 -*-
"""
generate_key_oids_connectivity_figures.py

Generates high-resolution satellite imagery comparison and connectivity diagnostic
figures for the 6 key target OIDs:
  - OID 1182: Sirsa (Prayagraj Loop) - Detached chute / pool
  - OID 1199: Chunar (Mirzapur Flank) - Marginal pool
  - OID 1538: Zamania (Ghazipur South) - 5.2 km U-loop Oxbow Lake
  - OID 2040: Patna (Raghopur Diara) - Active Braid Chute Channel
  - OID 2097: Mokama (Barh South) - Wetland depression / borrow pit
  - OID 2323: Mokama (South Pocket) - Marginal side embayment

For each feature:
- High-resolution real satellite basemap (from tile_basemap)
- Water polygon boundary and fill
- Principal medial axis and terminal endpoints (End 1, End 2)
- Gap connector lines spanning dry sand/land to the active river channel
- Nearest boundary distance connector line
- Metrics box and scale bar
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
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from PIL import Image
from shapely import wkt
from shapely.geometry import shape, Polygon, MultiPolygon, LineString, Point, MultiPoint
from shapely.ops import nearest_points, transform, unary_union

from tile_basemap import get_basemap_extent, to_webmercator, to_wgs84

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GDB_PATH = os.path.join(REPO_ROOT, "Ganga.gdb")
OUT_DIR = os.path.join(REPO_ROOT, "outputs", "figures")
os.makedirs(OUT_DIR, exist_ok=True)
ARTIFACT_DIR = r"C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\outputs\figures"
os.makedirs(ARTIFACT_DIR, exist_ok=True)

raw_fc = os.path.join(GDB_PATH, "Ganga_2022_Stage1_Raw_Water_Polygons")

# Load connectivity audit results
with open(os.path.join(REPO_ROOT, "outputs", "tables", "target_oids_connectivity_audit.json")) as f:
    audit_data = {r['oid']: r for r in json.load(f)}

# Transformers
wm = pyproj.CRS('EPSG:3857')
wgs84 = pyproj.CRS('EPSG:4326')
utm44 = pyproj.CRS('EPSG:32644')
utm45 = pyproj.CRS('EPSG:32645')

to_wgs84 = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform
to_wm = pyproj.Transformer.from_crs(wgs84, wm, always_xy=True).transform
to_utm44 = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_utm45 = pyproj.Transformer.from_crs(wm, utm45, always_xy=True).transform

# Load primary river channels
print("Loading primary river channels...")
primary_mains = []
with arcpy.da.SearchCursor(raw_fc, ['OBJECTID', 'Shape_Area', 'SHAPE@WKT']) as cur:
    for r in cur:
        if r[1] >= 10_000_000.0:  # >= 10 km2
            primary_mains.append((r[0], wkt.loads(r[2])))
print(f"Loaded {len(primary_mains)} primary river channels.")

target_configs = [
    {
        'oid': 1538,
        'title': 'Spot 5 / OID 1538: Zamania Oxbow Lake (Isolated Fluvial Paleochannel)',
        'loc_name': 'Zamania (Ghazipur)',
        'status': 'UNCERTAIN',
        'domain': 'EXCLUDED (In_Domain = 0)',
        'zoom_pad_m': 2000.0
    },
    {
        'oid': 2323,
        'title': 'Spot 2 / OID 2323: Mokama South Pocket (Blind Side Embayment)',
        'loc_name': 'Mokama (Barh)',
        'status': 'UNCERTAIN',
        'domain': 'EXCLUDED (In_Domain = 0)',
        'zoom_pad_m': 2500.0
    },
    {
        'oid': 2040,
        'title': 'Spot 4 / OID 2040: Raghopur Diara South Braid Chute (Active Braid Channel)',
        'loc_name': 'Patna (Raghopur)',
        'status': 'MAIN_RIVER',
        'domain': 'INCLUDED (In_Domain = 1)',
        'zoom_pad_m': 1200.0
    },
    {
        'oid': 1182,
        'title': 'Spot 3 / OID 1182: Sirsa Oxbow Loop (Detached Floodplain Chute)',
        'loc_name': 'Sirsa (Prayagraj)',
        'status': 'UNCERTAIN',
        'domain': 'EXCLUDED (In_Domain = 0)',
        'zoom_pad_m': 2000.0
    },
    {
        'oid': 2097,
        'title': 'Spot 2 / OID 2097: Mokama South Flank Pool (Off-Channel Wetland)',
        'loc_name': 'Mokama (Barh)',
        'status': 'UNCERTAIN',
        'domain': 'EXCLUDED (In_Domain = 0)',
        'zoom_pad_m': 2500.0
    },
    {
        'oid': 1199,
        'title': 'Spot 1 / OID 1199: Chunar Marginal Pool (Off-Corridor Depression)',
        'loc_name': 'Chunar (Mirzapur)',
        'status': 'UNCERTAIN',
        'domain': 'EXCLUDED (In_Domain = 0)',
        'zoom_pad_m': 2000.0
    }
]

# Create a composite 2x3 panel figure
fig, axes = plt.subplots(3, 2, figsize=(22, 26), dpi=150)
axes = axes.flatten()

for idx, cfg in enumerate(target_configs):
    ax = axes[idx]
    toid = cfg['oid']
    info = audit_data[toid]
    
    # Load geometry
    with arcpy.da.SearchCursor(raw_fc, ['OBJECTID', 'SHAPE@WKT'], f'OBJECTID = {toid}') as cur:
        p_raw = wkt.loads(next(cur)[1])
    if isinstance(p_raw, MultiPolygon):
        p_raw = max(p_raw.geoms, key=lambda g: g.area)
        
    lon, lat = to_wgs84(p_raw.centroid.x, p_raw.centroid.y)
    trans = to_utm45 if lon >= 84.0 else to_utm44
    p_utm = transform(trans, p_raw)
    
    # Find nearby active river
    near_mains = [poly for r_oid, poly in primary_mains if r_oid != toid and poly.intersects(p_raw.buffer(30000.0))]
    main_union = unary_union(near_mains) if near_mains else None
    
    # Map extent in EPSG:3857
    minx, miny, maxx, maxy = p_raw.bounds
    pad = cfg['zoom_pad_m']
    ext_wm = (minx - pad, miny - pad, maxx + pad, maxy + pad)
    
    # Expand extent to include nearest active river water if not already inside
    if main_union is not None:
        p1_wm, p2_wm = nearest_points(p_raw, main_union)
        ext_wm = (
            min(ext_wm[0], p2_wm.x - 500.0),
            min(ext_wm[1], p2_wm.y - 500.0),
            max(ext_wm[2], p2_wm.x + 500.0),
            max(ext_wm[3], p2_wm.y + 500.0)
        )
        
    # Get satellite basemap
    img, (img_minx, img_miny, img_maxx, img_maxy) = get_basemap_extent(*ext_wm, zoom=14)
    ax.imshow(img, extent=(img_minx, img_maxx, img_miny, img_maxy), origin="upper")
    
    # Plot active river water in background (semi-transparent blue)
    if main_union is not None:
        clip_box = Polygon([(img_minx, img_miny), (img_maxx, img_miny), (img_maxx, img_maxy), (img_minx, img_maxy)])
        local_river = main_union.intersection(clip_box)
        if not local_river.is_empty:
            if isinstance(local_river, Polygon):
                geoms_r = [local_river]
            elif isinstance(local_river, MultiPolygon):
                geoms_r = list(local_river.geoms)
            else:
                geoms_r = []
            for gr in geoms_r:
                xr, yr = gr.exterior.xy
                ax.fill(xr, yr, color="#1f77b4", alpha=0.35, label="Active Mainstem Channel" if idx == 0 else "")
                ax.plot(xr, yr, color="#0d47a1", linewidth=1.2)
                
    # Plot target polygon
    x_poly, y_poly = p_raw.exterior.xy
    poly_color = "#00ffff" if cfg['status'] == "MAIN_RIVER" else "#ff9900"
    ax.fill(x_poly, y_poly, color=poly_color, alpha=0.6, label=f"Target Feature ({cfg['status']})")
    ax.plot(x_poly, y_poly, color="#ff3300" if cfg['status'] == "UNCERTAIN" else "#0066cc", linewidth=2.0)
    
    # Compute principal axis and connector lines in 3857
    mrr_wm = p_raw.minimum_rotated_rectangle
    coords_wm = list(mrr_wm.exterior.coords)
    edges_wm = [LineString([coords_wm[i], coords_wm[i+1]]) for i in range(4)]
    edges_wm.sort(key=lambda e: e.length, reverse=True)
    mid1_wm = Point((edges_wm[0].coords[0][0] + edges_wm[1].coords[1][0])/2.0, (edges_wm[0].coords[0][1] + edges_wm[1].coords[1][1])/2.0)
    mid2_wm = Point((edges_wm[0].coords[1][0] + edges_wm[1].coords[0][0])/2.0, (edges_wm[0].coords[1][1] + edges_wm[1].coords[0][1])/2.0)
    axis_wm = LineString([mid1_wm, mid2_wm])
    
    proj_wm = [(axis_wm.project(Point(pt)), Point(pt)) for pt in p_raw.exterior.coords]
    proj_wm.sort(key=lambda x: x[0])
    end1_wm = proj_wm[0][1]
    end2_wm = proj_wm[-1][1]
    
    # Plot principal axis
    ax.plot([end1_wm.x, end2_wm.x], [end1_wm.y, end2_wm.y], color="#ffff00", linewidth=2.5, linestyle="-", label="Principal Axis")
    ax.plot(end1_wm.x, end1_wm.y, marker="o", color="#ffff00", markeredgecolor="#000000", markersize=7)
    ax.plot(end2_wm.x, end2_wm.y, marker="o", color="#ffff00", markeredgecolor="#000000", markersize=7)
    ax.text(end1_wm.x, end1_wm.y, " End 1", color="#ffff00", fontsize=9, fontweight="bold")
    ax.text(end2_wm.x, end2_wm.y, " End 2", color="#ffff00", fontsize=9, fontweight="bold")
    
    # Plot nearest boundary point connector to river
    if main_union is not None:
        p_near_poly, p_near_river = nearest_points(p_raw, main_union)
        ax.plot([p_near_poly.x, p_near_river.x], [p_near_poly.y, p_near_river.y], color="#ff00ff", linewidth=2.0, linestyle=":", label=f"Nearest Dist ({info['min_boundary_dist_m']:.0f}m)")
        ax.plot([p_near_poly.x, p_near_river.x], [p_near_poly.y, p_near_river.y], marker="x", color="#ff00ff", markersize=6)
        
        # Plot gap lines from End 1 and End 2
        p_end1_poly, p_end1_river = nearest_points(end1_wm, main_union)
        ax.plot([end1_wm.x, p_end1_river.x], [end1_wm.y, p_end1_river.y], color="#ff3333", linewidth=1.8, linestyle="--", label=f"End 1 Gap ({info['inlet_gap_m']:.0f}m)")
        
        p_end2_poly, p_end2_river = nearest_points(end2_wm, main_union)
        ax.plot([end2_wm.x, p_end2_river.x], [end2_wm.y, p_end2_river.y], color="#ff3333", linewidth=1.8, linestyle="--", label=f"End 2 Gap ({info['outlet_gap_m']:.0f}m)")
        
    ax.set_xlim(img_minx, img_maxx)
    ax.set_ylim(img_miny, img_maxy)
    ax.set_title(cfg['title'], fontsize=11, fontweight="bold", pad=8)
    
    # Annotation box with metrics
    metric_text = (
        f"OID: {toid} ({cfg['loc_name']})\n"
        f"Ground Area: {info['area_ha']:.1f} ha\n"
        f"MRR Axis: {info['mrr_len_m']:.0f} m (Wid: {info['mrr_wid_m']:.0f} m)\n"
        f"Voronoi Skeleton: {info['vor_contains_len_m']:.0f} m (Bug Truncation)\n"
        f"Nearest River Dist: {info['min_boundary_dist_m']:.0f} m\n"
        f"Inlet Gap: {info['inlet_gap_m']:.0f} m | Outlet Gap: {info['outlet_gap_m']:.0f} m\n"
        f"Status: {cfg['status']} | Domain: {cfg['domain']}"
    )
    ax.text(0.02, 0.03, metric_text, transform=ax.transAxes, fontsize=8.5,
            bbox=dict(boxstyle="round,pad=0.4", facecolor="#ffffff", edgecolor="#333333", alpha=0.85),
            verticalalignment="bottom")
    
    # Scale bar (1 km)
    scale_len_m = 1000.0
    scale_x = img_maxx - 1500.0
    scale_y = img_miny + 300.0
    ax.plot([scale_x, scale_x + scale_len_m], [scale_y, scale_y], color="white", linewidth=4.0)
    ax.plot([scale_x, scale_x + scale_len_m], [scale_y, scale_y], color="black", linewidth=2.0)
    ax.text(scale_x + scale_len_m/2.0, scale_y + 80.0, "1 km (3857)", color="white", fontsize=8, fontweight="bold", ha="center")
    
    ax.set_xticks([])
    ax.set_yticks([])

# Create consolidated legend at top
legend_elements = [
    Patch(facecolor="#1f77b4", edgecolor="#0d47a1", alpha=0.4, label="Active Mainstem Channel"),
    Patch(facecolor="#00ffff", edgecolor="#0066cc", alpha=0.6, label="MAIN_RIVER (Two-End Connected / Braid Chute)"),
    Patch(facecolor="#ff9900", edgecolor="#ff3300", alpha=0.6, label="UNCERTAIN (Isolated Oxbow / Slough, Excluded)"),
    Line2D([0], [0], color="#ffff00", lw=2.5, label="Principal Medial Axis (Endpoints End 1 & End 2)"),
    Line2D([0], [0], color="#ff00ff", lw=2.0, linestyle=":", label="Nearest Boundary Connector to Active River"),
    Line2D([0], [0], color="#ff3333", lw=1.8, linestyle="--", label="Dry Gap Connector to Active River")
]
fig.legend(handles=legend_elements, loc="upper center", ncol=3, fontsize=11, framealpha=0.9, bbox_to_anchor=(0.5, 0.995))

plt.tight_layout(rect=[0, 0, 1, 0.98])
out_fig_path = os.path.join(OUT_DIR, "key_target_oids_connectivity_and_skeleton_audit.png")
fig.savefig(out_fig_path, dpi=150, bbox_inches="tight")
plt.close(fig)

# Copy to artifact dir
shutil.copy2(out_fig_path, os.path.join(ARTIFACT_DIR, "key_target_oids_connectivity_and_skeleton_audit.png"))
print(f"Connectivity audit figure saved to {out_fig_path} and mirrored to artifacts!")
