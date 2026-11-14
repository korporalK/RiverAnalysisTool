# -*- coding: utf-8 -*-
"""
generate_off_diagonal_gallery.py

Generates an 8-panel cartographic verification gallery showing:
- 4 Top Recovered Features (Legacy REMOVED -> Now Domain 1): OID 1236, 1527, 940, 1156
- 4 Top Newly Excluded Features (Legacy RETAINED -> Now Domain 0): OID 3672, 4303, 1955, 1841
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

print("=== STARTING OFF-DIAGONAL GALLERY GENERATION ===", flush=True)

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

# Load Centerline
with arcpy.da.SearchCursor(centerline_fc, ['SHAPE@WKT']) as cur:
    centerline_geom = wkt.loads(next(cur)[0])
if hasattr(centerline_geom, 'geoms'):
    centerline_geom = LineString([c for g in centerline_geom.geoms for c in g.coords])

target_oids = [
    # Recovered (Legacy Removed -> Domain 1)
    (1236, "RECOVERED: OID 1236 (Varanasi / Chandauli)", "Connected Active Anabranch (37.9 ha, Dist to River: 0 m)", True),
    (1527, "RECOVERED: OID 1527 (Buxar / Ghazipur)", "Connected Active Anabranch (24.7 ha, Dist to River: 0 m)", True),
    (940, "RECOVERED: OID 940 (Kanpur Dehat)", "Connected Active Braid Channel (22.2 ha, Dist to River: 0 m)", True),
    (1156, "RECOVERED: OID 1156 (Prayagraj / Phaphamau)", "Connected Active Anabranch (19.2 ha, Dist to River: 0 m)", True),
    # Newly Excluded (Legacy Retained -> Domain 0)
    (3672, "EXCLUDED: OID 3672 (Ballia Floodplain)", "Off-Channel Floodplain Wetland (2,280.3 ha, 912 m from CL)", False),
    (4303, "EXCLUDED: OID 4303 (Katihar / Manihari)", "Floodplain Terrace Wetland (463.7 ha, 2,059 m from CL)", False),
    (1955, "EXCLUDED: OID 1955 (Patna East Floodplain)", "Disconnected Terrace Slough (252.0 ha, 1,503 m from CL)", False),
    (1841, "EXCLUDED: OID 1841 (Danapur North Wetland)", "Off-Channel Agriculture Slough (215.8 ha, 1,002 m from CL)", False)
]

oids_needed = set(t[0] for t in target_oids)

# Query geometries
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
                'geom_wm': g,
                'geom_utm': g_utm,
                'lon': lon,
                'lat': lat,
                'area_ha': g_utm.area / 10000.0
            }

fig, axes = plt.subplots(2, 4, figsize=(24, 12), dpi=200)
axes = axes.flatten()

for idx, (toid, title, desc, is_rec) in enumerate(target_oids):
    ax = axes[idx]
    p_info = polys.get(toid)
    if not p_info:
        continue
    
    g_utm = p_info['geom_utm']
    minx, miny, maxx, maxy = g_utm.bounds
    cx, cy = (minx + maxx)/2.0, (miny + maxy)/2.0
    span = max(maxx - minx, maxy - miny, 2500.0)
    margin = span * 0.65
    
    # Vicinity background water
    bbox_utm = box(cx - margin, cy - margin, cx + margin, cy + margin)
    for p_id, other in polys.items():
        if p_id == toid: continue
        g_o = other['geom_utm']
        if g_o.intersects(bbox_utm):
            if hasattr(g_o, 'geoms'):
                for sg in g_o.geoms:
                    ax.fill(*sg.exterior.xy, color='#bfdbfe', ec='#3b82f6', lw=1.0, alpha=0.6, zorder=2)
            else:
                ax.fill(*g_o.exterior.xy, color='#bfdbfe', ec='#3b82f6', lw=1.0, alpha=0.6, zorder=2)
                
    # Target Polygon
    fill_col = '#10b981' if is_rec else '#ef4444'
    ec_col = '#047857' if is_rec else '#b91c1c'
    if hasattr(g_utm, 'geoms'):
        for sg in g_utm.geoms:
            ax.fill(*sg.exterior.xy, color=fill_col, ec=ec_col, lw=2.0, alpha=0.85, zorder=4)
    else:
        ax.fill(*g_utm.exterior.xy, color=fill_col, ec=ec_col, lw=2.0, alpha=0.85, zorder=4)
        
    ax.set_xlim(cx - margin, cx + margin)
    ax.set_ylim(cy - margin, cy + margin)
    ax.set_aspect('equal')
    ax.grid(True, ls=':', color='gray', alpha=0.4)
    ax.set_title(title, fontsize=10.5, fontweight='bold', pad=8, color='#047857' if is_rec else '#b91c1c')
    
    # Description box
    badge_color = '#d1fae5' if is_rec else '#fee2e2'
    ax.text(0.03, 0.04, desc, transform=ax.transAxes, fontsize=8.5,
            family='sans-serif', bbox=dict(boxstyle='round,pad=0.4', facecolor=badge_color, alpha=0.9, ec='gray'), zorder=10)

legend_elements = [
    Patch(facecolor='#10b981', edgecolor='#047857', label='Recovered Feature (Domain 1 - Active Anabranch)'),
    Patch(facecolor='#ef4444', edgecolor='#b91c1c', label='Newly Excluded Defect (Domain 0 - Floodplain Wetland)'),
    Patch(facecolor='#bfdbfe', edgecolor='#3b82f6', label='Active River Mainstem')
]
fig.legend(handles=legend_elements, loc='upper center', ncol=3, fontsize=12, frameon=True, bbox_to_anchor=(0.5, 0.99))
plt.tight_layout(rect=[0, 0, 1, 0.96])

out_fig2 = f'{out_dir_figs}/top_off_diagonal_overlays_gallery.png'
plt.savefig(out_fig2, dpi=200, bbox_inches='tight')
plt.close()
print(f"Saved {out_fig2} successfully!", flush=True)
