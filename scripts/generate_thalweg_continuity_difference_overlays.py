# -*- coding: utf-8 -*-
"""
generate_thalweg_continuity_difference_overlays.py

Generates a 6-panel cartographic verification gallery showing the key differences
between the 800 m Baseline and the Thalweg-Continuity Classification:
- OID 85/87: Headworks Canal Excluded (Haridwar)
- OID 4169: Touching Braid Channel Recovered (0 m from river)
- OID 1938 & 1955: Near-River Flood Channels Recovered (32 m & 41 m gap)
- OID 3821 & 2405: Off-River Centerline-Proximate Defect Excluded
"""

import os, json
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
from matplotlib.patches import Patch
from matplotlib.lines import Line2D

print("=== STARTING THALWEG DIFFERENCE OVERLAYS GENERATION ===", flush=True)

gdb = 'c:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga.gdb'
raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'
centerline_fc = f'{gdb}/Ganga_2022_Centerline'
out_dir_figs = 'outputs/figures'

wm = pyproj.CRS("EPSG:3857")
wgs84 = pyproj.CRS("EPSG:4326")
utm44 = pyproj.CRS("EPSG:32644")
utm45 = pyproj.CRS("EPSG:32645")

to_wgs84 = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform
to_utm44 = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_utm45 = pyproj.Transformer.from_crs(wm, utm45, always_xy=True).transform

# Targets to display
targets = [
    (85, "OID 85: Haridwar Canal Intake (186.9 ha)", "EXCLUDED: Canal Blacklist / Barrage Cutoff (800m Dom 1 -> Thalweg Dom 0)", False),
    (87, "OID 87: Upper Ganga Canal Feeder (39.7 ha)", "EXCLUDED: Canal Blacklist / Barrage Cutoff (800m Dom 1 -> Thalweg Dom 0)", False),
    (4169, "OID 4169: Bhagalpur Active Braid Channel (84.5 ha)", "RECOVERED: Touches River Network at 0.0 m (800m Dom 0 -> Thalweg Dom 1)", True),
    (1955, "OID 1955: Near-River Flood Channel (251.9 ha)", "RECOVERED: Within 41.2 m of Thalweg (800m Dom 0 -> Thalweg Dom 1)", True),
    (3821, "OID 3821: Disconnected Terrace Wetland (199.3 ha)", "EXCLUDED: No Connectivity to Thalweg (800m Dom 1 -> Thalweg Dom 0)", False),
    (2405, "OID 2405: Floodplain Basin (190.2 ha)", "EXCLUDED: No Connectivity to Thalweg (800m Dom 1 -> Thalweg Dom 0)", False)
]

oids_needed = set(t[0] for t in targets)

polys = {}
fields = ['OBJECTID', 'Shape_Area', 'SHAPE@WKT']
with arcpy.da.SearchCursor(raw_fc, fields) as cur:
    for r in cur:
        oid = r[0]
        a = r[1]
        w = r[2]
        if oid in oids_needed or a >= 1_000_000.0:
            g = wkt.loads(w)
            c = g.centroid
            lon, lat = to_wgs84(c.x, c.y)
            trans = to_utm45 if lon >= 84.0 else to_utm44
            g_utm = transform(trans, g)
            polys[oid] = {
                'oid': oid,
                'geom_utm': g_utm,
                'area_ha': g_utm.area / 10000.0,
                'lon': lon,
                'lat': lat
            }

fig, axes = plt.subplots(2, 3, figsize=(22, 14), dpi=200)
axes = axes.flatten()

for idx, (toid, title, desc, is_rec) in enumerate(targets):
    ax = axes[idx]
    p_info = polys.get(toid)
    if not p_info:
        continue
    
    g_utm = p_info['geom_utm']
    minx, miny, maxx, maxy = g_utm.bounds
    cx, cy = (minx + maxx)/2.0, (miny + maxy)/2.0
    span = max(maxx - minx, maxy - miny, 2500.0)
    margin = span * 0.60
    
    # Background wetted river
    bbox_utm = box(cx - margin, cy - margin, cx + margin, cy + margin)
    for p_id, other in polys.items():
        if p_id == toid: continue
        g_o = other['geom_utm']
        if g_o.intersects(bbox_utm):
            if hasattr(g_o, 'geoms'):
                for sg in g_o.geoms:
                    ax.fill(*sg.exterior.xy, color='#bfdbfe', ec='#3b82f6', lw=1.2, alpha=0.6, zorder=2)
            else:
                ax.fill(*g_o.exterior.xy, color='#bfdbfe', ec='#3b82f6', lw=1.2, alpha=0.6, zorder=2)
                
    # Target Feature
    fill_col = '#10b981' if is_rec else '#ef4444'
    ec_col = '#047857' if is_rec else '#b91c1c'
    if hasattr(g_utm, 'geoms'):
        for sg in g_utm.geoms:
            ax.fill(*sg.exterior.xy, color=fill_col, ec=ec_col, lw=2.2, alpha=0.85, zorder=4)
    else:
        ax.fill(*g_utm.exterior.xy, color=fill_col, ec=ec_col, lw=2.2, alpha=0.85, zorder=4)
        
    ax.set_xlim(cx - margin, cx + margin)
    ax.set_ylim(cy - margin, cy + margin)
    ax.set_aspect('equal')
    ax.grid(True, ls=':', color='gray', alpha=0.4)
    ax.set_title(title, fontsize=11, fontweight='bold', pad=8, color='#047857' if is_rec else '#b91c1c')
    
    badge_bg = '#d1fae5' if is_rec else '#fee2e2'
    ax.text(0.03, 0.04, desc, transform=ax.transAxes, fontsize=8.5,
            family='sans-serif', bbox=dict(boxstyle='round,pad=0.4', facecolor=badge_bg, alpha=0.9, ec='gray'), zorder=10)

legend_elements = [
    Patch(facecolor='#10b981', edgecolor='#047857', label='Admitted by Thalweg-Continuity (Domain 1)'),
    Patch(facecolor='#ef4444', edgecolor='#b91c1c', label='Excluded by Thalweg-Continuity (Domain 0)'),
    Patch(facecolor='#bfdbfe', edgecolor='#3b82f6', label='Thalweg Trunk River Mainstem')
]
fig.legend(handles=legend_elements, loc='upper center', ncol=3, fontsize=11, frameon=True, bbox_to_anchor=(0.5, 0.99))
plt.tight_layout(rect=[0, 0, 1, 0.96])

out_fig = f'{out_dir_figs}/thalweg_continuity_vs_800m_differences_gallery.png'
plt.savefig(out_fig, dpi=200, bbox_inches='tight')
plt.close()
print(f"Saved {out_fig} successfully!", flush=True)
