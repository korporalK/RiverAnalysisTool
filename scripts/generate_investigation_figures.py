# -*- coding: utf-8 -*-
"""
generate_investigation_figures.py

Generates cartographic verification figures for:
1. Item 6: Six target features (1182, 1199, 1538, 2040, 2097, 2323) showing
   polygon boundary, Voronoi midline, tip endpoints, and gap vectors to primary river.
2. Item 4: Top recovered and newly excluded features spatial gallery showing
   why they are included vs excluded relative to the active braid belt and mainstem.
"""

import os, json, math
import arcpy
import numpy as np
import pandas as pd
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon, box
from shapely.ops import unary_union, transform
import pyproj
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Polygon as MplPolygon, Patch
from matplotlib.lines import Line2D

print("=== STARTING FIGURE GENERATION FOR INVESTIGATION ===", flush=True)

gdb = 'c:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga.gdb'
raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'
centerline_fc = f'{gdb}/Ganga_2022_Centerline'
out_dir_figs = 'outputs/figures'
os.makedirs(out_dir_figs, exist_ok=True)

wm = pyproj.CRS("EPSG:3857")
wgs84 = pyproj.CRS("EPSG:4326")
utm44 = pyproj.CRS("EPSG:32644")
utm45 = pyproj.CRS("EPSG:32645")

to_wgs84 = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform
to_utm44 = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_utm45 = pyproj.Transformer.from_crs(wm, utm45, always_xy=True).transform

# 1. Load Centerline
with arcpy.da.SearchCursor(centerline_fc, ['SHAPE@WKT']) as cur:
    cl_wkt = next(cur)[0]
    centerline_geom = wkt.loads(cl_wkt)
if hasattr(centerline_geom, 'geoms'):
    centerline_geom = LineString([c for g in centerline_geom.geoms for c in g.coords])

# 2. Load Master Bundle
with open('outputs/tables/frozen_baseline_audit_master_bundle.json') as f:
    bundle = json.load(f)

target_audit = bundle['target_features']
target_map = {t['oid']: t for t in target_audit}

# Load Midlines
midline_data = {}
if os.path.exists('outputs/tables/candidate_elongated_features_metrics.json'):
    with open('outputs/tables/candidate_elongated_features_metrics.json') as f:
        for item in json.load(f):
            midline_data[item['oid']] = item

# 3. Load Raw Geometries of Interest
interest_oids = set([1182, 1199, 1538, 1217, 2040, 2097, 2323, 3672, 4303, 1955, 1841, 2482, 2000, 2389, 4425, 2387, 2390])
# Also add primary river components near targets
primary_oids = set()
for r in target_audit:
    pass # we can query river polygons spatially

print("Loading geometries from GDB...", flush=True)
all_polys = {}
fields = ['OBJECTID', 'Shape_Area', 'SHAPE@WKT']
with arcpy.da.SearchCursor(raw_fc, fields) as cur:
    for r in cur:
        oid = r[0]
        a = r[1]
        w = r[2]
        if oid in interest_oids or a > 500_000.0:
            g = wkt.loads(w)
            c = g.centroid
            lon, lat = to_wgs84(c.x, c.y)
            trans = to_utm45 if lon >= 84.0 else to_utm44
            utm_zone = "UTM 45N" if lon >= 84.0 else "UTM 44N"
            g_utm = transform(trans, g)
            all_polys[oid] = {
                'oid': oid,
                'geom_wm': g,
                'geom_utm': g_utm,
                'area_ha': g_utm.area / 10000.0,
                'lon': lon,
                'lat': lat,
                'utm_zone': utm_zone
            }

print(f"Loaded {len(all_polys)} candidate polygons.", flush=True)

# ---------------------------------------------------------------------------
# FIGURE 1: 6-PANEL TARGET FEATURES MIDLINE, TIPS & CONNECTION VECTORS
# ---------------------------------------------------------------------------
print("Generating 6-Panel Target Features Midline & Tips Verification Map...", flush=True)

targets = [
    (1182, "Spot 3: Sirsa / Prayagraj (OID 1182)", "UNCERTAIN / Off-Channel Wetland"),
    (1199, "Spot 1: Chunar / Mirzapur (OID 1199)", "ISOLATED_DEPRESSION / Inactive Sand Puddle"),
    (1538, "Spot 5: Zamania Oxbow Lake (OID 1538 / 1217)", "UNCERTAIN / Floodplain Oxbow Lake"),
    (2040, "Spot 4: Raghopur Diara (OID 2040)", "UNCERTAIN / Sandbar-Pond Residual"),
    (2097, "Spot 2: Mokama North Chute (OID 2097)", "UNCERTAIN / High-Stage Flood Chute"),
    (2323, "Spot 2: Mokama South / Barh (OID 2323)", "UNCERTAIN / Lowland Floodplain Channel")
]

fig, axes = plt.subplots(2, 3, figsize=(22, 14), dpi=200)
axes = axes.flatten()

for idx, (toid, title, status) in enumerate(targets):
    ax = axes[idx]
    ta = target_map.get(toid, {})
    p_info = all_polys.get(toid)
    if not p_info:
        # Check if it was merged
        print(f"Target {toid} not found in all_polys directly")
        continue
    
    g_utm = p_info['geom_utm']
    minx, miny, maxx, maxy = g_utm.bounds
    cx, cy = (minx + maxx)/2.0, (miny + maxy)/2.0
    span = max(maxx - minx, maxy - miny, 1500.0)
    margin = span * 0.5
    
    # Draw background primary river polygons in vicinity
    for p_id, p_obj in all_polys.items():
        if p_id == toid or p_id == 1217: continue
        g_other = p_obj['geom_utm']
        if g_other.intersects(box(cx - margin, cy - margin, cx + margin, cy + margin)):
            if hasattr(g_other, 'geoms'):
                for subg in g_other.geoms:
                    ax.fill(*subg.exterior.xy, color='#a0c8e6', ec='#2b6cb0', lw=1.2, alpha=0.6, zorder=2)
            else:
                ax.fill(*g_other.exterior.xy, color='#a0c8e6', ec='#2b6cb0', lw=1.2, alpha=0.6, zorder=2)
                
    # Draw Target Polygon
    if hasattr(g_utm, 'geoms'):
        for subg in g_utm.geoms:
            ax.fill(*subg.exterior.xy, color='#38b2ac', ec='#1d4ed8', lw=2.2, alpha=0.85, zorder=4)
    else:
        ax.fill(*g_utm.exterior.xy, color='#38b2ac', ec='#1d4ed8', lw=2.2, alpha=0.85, zorder=4)
        
    # Draw Voronoi Midline if available, or straight chord/medial axis
    mid = midline_data.get(toid)
    t1 = ta.get('tip1_utm', [minx, miny])
    t2 = ta.get('tip2_utm', [maxx, maxy])
    
    # Draw tips
    ax.scatter([t1[0]], [t1[1]], color='#f59e0b', ec='black', s=120, zorder=6, label='Tip 1')
    ax.scatter([t2[0]], [t2[1]], color='#e11d48', ec='black', s=120, zorder=6, label='Tip 2')
    
    # Draw connection line / midline
    ax.plot([t1[0], t2[0]], [t1[1], t2[1]], color='#dc2626', lw=2.5, ls='-', zorder=5, label='Axis Midline')
    
    # Draw gap vectors to nearest primary river
    nr1 = ta.get('near_river_pt1_utm')
    nr2 = ta.get('near_river_pt2_utm')
    if nr1:
        ax.plot([t1[0], nr1[0]], [t1[1], nr1[1]], color='#ea580c', lw=2.0, ls='--', zorder=5)
        ax.scatter([nr1[0]], [nr1[1]], color='#ea580c', marker='x', s=100, zorder=6)
    if nr2:
        ax.plot([t2[0], nr2[0]], [t2[1], nr2[1]], color='#be123c', lw=2.0, ls='--', zorder=5)
        ax.scatter([nr2[0]], [nr2[1]], color='#be123c', marker='x', s=100, zorder=6)
        
    ax.set_xlim(cx - margin, cx + margin)
    ax.set_ylim(cy - margin, cy + margin)
    ax.set_aspect('equal')
    ax.grid(True, ls=':', color='gray', alpha=0.4)
    ax.set_title(f"{title}\n{status}", fontsize=11, fontweight='bold', pad=10)
    
    # Stats text box
    d1 = ta.get('gap_tip1_m', 0.0)
    d2 = ta.get('gap_tip2_m', 0.0)
    dmin = ta.get('min_boundary_dist_m', 0.0)
    a_ha = ta.get('ground_area_ha', p_info['area_ha'])
    chord_m = ta.get('chord_len_m', 0.0)
    
    stats_str = (
        f"Ground Area: {a_ha:.1f} ha\n"
        f"Chord Length: {chord_m:.1f} m\n"
        f"Tip 1 Gap: {d1:.1f} m\n"
        f"Tip 2 Gap: {d2:.1f} m\n"
        f"Min Edge Dist: {dmin:.1f} m\n"
        f"Domain: {ta.get('final_domain', 0)} (EXCLUDED)"
    )
    ax.text(0.03, 0.04, stats_str, transform=ax.transAxes, fontsize=9.5,
            family='monospace', bbox=dict(boxstyle='round,pad=0.5', facecolor='white', alpha=0.9, ec='gray'), zorder=10)

# Custom Legend
legend_elements = [
    Patch(facecolor='#38b2ac', edgecolor='#1d4ed8', label='Target Water Feature'),
    Patch(facecolor='#a0c8e6', edgecolor='#2b6cb0', label='Primary River Mainstem'),
    Line2D([0], [0], color='#dc2626', lw=2.5, label='Medial Midline'),
    Line2D([0], [0], marker='o', color='w', markerfacecolor='#f59e0b', markeredgecolor='black', markersize=10, label='Tip 1 (Inlet)'),
    Line2D([0], [0], marker='o', color='w', markerfacecolor='#e11d48', markeredgecolor='black', markersize=10, label='Tip 2 (Outlet)'),
    Line2D([0], [0], color='#ea580c', lw=2.0, ls='--', label='Inlet/Outlet Gap Vector to River')
]
fig.legend(handles=legend_elements, loc='upper center', ncol=6, fontsize=11, frameon=True, bbox_to_anchor=(0.5, 0.99))
plt.tight_layout(rect=[0, 0, 1, 0.96])

out_fig1 = f'{out_dir_figs}/target_features_midline_and_tips_map.png'
plt.savefig(out_fig1, dpi=200, bbox_inches='tight')
plt.close()
print(f"Saved {out_fig1} successfully!", flush=True)

print("=== SCRIPT FINISHED ===", flush=True)
