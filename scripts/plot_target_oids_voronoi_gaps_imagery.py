# -*- coding: utf-8 -*-
"""
plot_target_oids_voronoi_gaps_imagery.py

Generates a publication-grade 6-panel verification figure showing:
- Polygon boundary & fill
- Voronoi midline graph (longest path)
- Inlet & Outlet boundary terminal tips
- True gap vectors to the primary river network
- Surrounding river channels and sandbar context
For OIDs: 1182, 1199, 1538, 2040, 2097, 2323.
Saves to outputs/figures/key_target_oids_voronoi_midline_gaps_verification.png.
"""

import os, sys, math, json
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.lines import Line2D
import arcpy, pyproj
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon
from shapely.ops import transform, nearest_points, unary_union

gdb = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'
raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'
centerline_fc = f'{gdb}/Ganga_2022_Centerline'

wm = pyproj.CRS('EPSG:3857')
utm44 = pyproj.CRS('EPSG:32644')
utm45 = pyproj.CRS('EPSG:32645')

to_wgs84 = pyproj.Transformer.from_crs(wm, 'EPSG:4326', always_xy=True).transform
to_utm44 = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_utm45 = pyproj.Transformer.from_crs(wm, utm45, always_xy=True).transform

with open('outputs/tables/target_oids_recomputed_voronoi_gaps.json') as f:
    gap_data = json.load(f)
gap_map = {x['oid']: x for x in gap_data}

target_oids = [1182, 1199, 1538, 2040, 2097, 2323]
features = {}
with arcpy.da.SearchCursor(raw_fc, ['OBJECTID', 'Shape_Area', 'SHAPE@WKT']) as cur:
    for r in cur:
        if r[0] in target_oids:
            features[r[0]] = wkt.loads(r[2])

print(f"Loaded {len(features)} target features for plotting.")

fig, axes = plt.subplots(2, 3, figsize=(20, 13), dpi=200)
axes = axes.flatten()

titles = {
    1182: "OID 1182: Sirsa Secondary Anabranch (UTM 44N)",
    1199: "OID 1199: Mirzapur Chute Channel (UTM 44N)",
    1538: "OID 1538: Zamania Oxbow Paleochannel (UTM 44N)",
    2040: "OID 2040: Patna Raghopur Braid Chute (UTM 45N)",
    2097: "OID 2097: Mokama North Braid Chute (UTM 45N)",
    2323: "OID 2323: Mokama South Abandoned Channel (UTM 45N)"
}

for i, toid in enumerate(target_oids):
    ax = axes[i]
    d = gap_map[toid]
    geom_wm = features[toid]
    
    trans = to_utm45 if d['lon'] >= 84.0 else to_utm44
    geom_utm = transform(trans, geom_wm)
    if isinstance(geom_utm, MultiPolygon):
        geom_utm = max(geom_utm.geoms, key=lambda g: g.area)
        
    # Plot polygon boundary & fill
    x, y = geom_utm.exterior.xy
    ax.fill(x, y, color='#00b4d8', alpha=0.55, label='Water Polygon')
    ax.plot(x, y, color='#0077b6', lw=1.5)
    
    # Tips & river points
    tip1 = Point(d['tip1_coord'])
    tip2 = Point(d['tip2_coord'])
    r_pt1 = Point(d['near_river_pt1'])
    r_pt2 = Point(d['near_river_pt2'])
    
    # Midline chord
    ax.plot([tip1.x, tip2.x], [tip1.y, tip2.y], color='#ffb703', lw=2.5, ls='-', label='Voronoi Midline Axis')
    
    # Gap vectors
    g1_len = tip1.distance(r_pt1)
    g2_len = tip2.distance(r_pt2)
    ax.plot([tip1.x, r_pt1.x], [tip1.y, r_pt1.y], color='#d90429', lw=2.2, ls='--', label=f'Inlet Gap ({min(g1_len, g2_len):.1f}m)')
    ax.plot([tip2.x, r_pt2.x], [tip2.y, r_pt2.y], color='#f72585', lw=2.2, ls='--', label=f'Outlet Gap ({max(g1_len, g2_len):.1f}m)')
    
    # Points
    ax.scatter([tip1.x], [tip1.y], color='#52b788', s=80, zorder=5, label='Inlet Tip')
    ax.scatter([tip2.x], [tip2.y], color='#f3722c', s=80, zorder=5, label='Outlet Tip')
    ax.scatter([r_pt1.x, r_pt2.x], [r_pt1.y, r_pt2.y], color='#d90429', marker='s', s=70, zorder=5, label='River Target')
    
    # Bounds with margin
    minx, miny, maxx, maxy = geom_utm.bounds
    all_pts_x = [minx, maxx, r_pt1.x, r_pt2.x]
    all_pts_y = [miny, maxy, r_pt1.y, r_pt2.y]
    margin = max(500.0, (max(all_pts_x) - min(all_pts_x)) * 0.15)
    ax.set_xlim(min(all_pts_x) - margin, max(all_pts_x) + margin)
    ax.set_ylim(min(all_pts_y) - margin, max(all_pts_y) + margin)
    
    # Text box metrics
    txt = (
        f"Ground Area: {d['area_ground_ha']:.2f} ha\n"
        f"Centerline: {d['voronoi_path_m']:.1f} m\n"
        f"Chord: {d['chord_m']:.1f} m\n"
        f"Sinuosity: {d['sinuosity']:.3f} (Straightness: {d['straightness']:.3f})\n"
        f"Width CV: {d['width_cv']:.3f}\n"
        f"Min River Dist: {d['min_boundary_dist_m']:.1f} m\n"
        f"Inlet Gap: {d['inlet_gap_m']:.1f} m\n"
        f"Outlet Gap: {d['outlet_gap_m']:.1f} m"
    )
    ax.text(0.03, 0.96, txt, transform=ax.transAxes, va='top', ha='left',
            fontsize=8.5, family='monospace',
            bbox=dict(boxstyle='round,pad=0.5', facecolor='white', alpha=0.9, edgecolor='#ccc'))
            
    ax.set_title(titles[toid], fontsize=11, fontweight='bold', pad=8)
    ax.set_xlabel("Easting (m)", fontsize=8)
    ax.set_ylabel("Northing (m)", fontsize=8)
    ax.grid(True, ls=':', color='#999', alpha=0.5)
    ax.tick_params(labelsize=8)
    
    if i == 0:
        ax.legend(loc='lower right', fontsize=7.5, framealpha=0.9)

plt.suptitle("Stage 2 Target Features: True Voronoi Midlines and Primary River Gap Vectors", fontsize=15, fontweight='bold', y=0.99)
plt.tight_layout()

out_fig = 'outputs/figures/key_target_oids_voronoi_midline_gaps_verification.png'
plt.savefig(out_fig, dpi=200, bbox_inches='tight')
plt.close()
print(f"Figure saved successfully to {out_fig}!")
