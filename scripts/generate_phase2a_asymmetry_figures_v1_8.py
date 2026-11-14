import os, sys, math
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import numpy as np
import arcpy, pyproj
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, box
from shapely.ops import unary_union

plt.switch_backend('Agg')

workspace_dir = r"C:/Attic/Projects/Spatial/RiverAnalysisTool"
gdb_clean = os.path.join(workspace_dir, "Ganga_Current_Banklines.gdb")
gdb_ganga = os.path.join(workspace_dir, "Ganga.gdb")
fig_dir = os.path.join(workspace_dir, "outputs", "figures")
art_dir = r"C:/Users/aadil/.gemini/antigravity/brain/3b604f20-c6cc-43ed-ae3a-a4ef88422f5d"
os.makedirs(fig_dir, exist_ok=True)

tf_3857_to_utm44 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:32644', always_xy=True).transform
tf_3857_to_4326 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:4326', always_xy=True).transform
tf_4326_to_3857 = pyproj.Transformer.from_crs('EPSG:4326', 'EPSG:3857', always_xy=True).transform

with arcpy.da.SearchCursor(f'{gdb_ganga}/Ganga_Centerline_Simplified', ['SHAPE@WKT']) as cur:
    cl = wkt.loads(next(cur)[0])
if hasattr(cl, 'geoms'): cl = max(cl.geoms, key=lambda g: g.length)

with arcpy.da.SearchCursor(f'{gdb_clean}/Ganga_2022_Left_Bank_Upstream_v1_8', ['SHAPE@WKT']) as cur:
    lb = wkt.loads(next(cur)[0])
if hasattr(lb, 'geoms'): lb = max(lb.geoms, key=lambda g: g.length)

with arcpy.da.SearchCursor(f'{gdb_clean}/Ganga_2022_Right_Bank_Upstream_v1_8', ['SHAPE@WKT']) as cur:
    rb = wkt.loads(next(cur)[0])
if hasattr(rb, 'geoms'): rb = max(rb.geoms, key=lambda g: g.length)

# ------------------------------------------------------------------------------
# 1. CHART OF LB AND RB LENGTH PER 1 KM OF CENTERLINE STATION (TRUE UTM)
# ------------------------------------------------------------------------------
def bin_line_by_station(line, cl, bin_size_m=1000.0, max_km=145):
    coords = list(line.coords)
    n_bins = int(max_km * 1000.0 / bin_size_m)
    bin_lengths = np.zeros(n_bins)
    pts_utm = [tf_3857_to_utm44(c[0], c[1]) for c in coords]
    for i in range(len(coords)-1):
        p1, p2 = Point(coords[i]), Point(coords[i+1])
        s1 = cl.project(p1)
        s2 = cl.project(p2)
        s_mid = (s1 + s2) / 2.0
        bin_idx = int(s_mid / bin_size_m)
        seg_len_utm = np.hypot(pts_utm[i+1][0] - pts_utm[i][0], pts_utm[i+1][1] - pts_utm[i][1])
        if 0 <= bin_idx < n_bins:
            bin_lengths[bin_idx] += seg_len_utm
    return bin_lengths

lb_binned = bin_line_by_station(lb, cl)
rb_binned = bin_line_by_station(rb, cl)
stns_km = np.arange(len(lb_binned))

fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(14, 8), sharex=True)

# Panel 1: Bank lengths
ax1.plot(stns_km, lb_binned / 1000.0, color='#1f77b4', lw=2.0, label='Left Bank Length (v1.8 Rebuilt, km / 1-km station)')
ax1.plot(stns_km, rb_binned / 1000.0, color='#ff7f0e', lw=2.0, label='Right Bank Length (v1.8 Rebuilt, km / 1-km station)')
ax1.axhline(1.0, color='gray', linestyle=':', lw=1.2, label='1.0 km Reference (Planar straight channel)')
ax1.set_ylabel("Bank Length per 1-km Station (km)", fontsize=11, fontweight='bold')
ax1.set_title("Phase 2a Upstream (Devprayag to Haridwar Braidplain, Stn 0 - 140 km)\nBankline Length per 1-km Centerline Station (Post-Rebuild v1.8)", fontsize=13, fontweight='bold')
ax1.grid(True, linestyle='--', alpha=0.5)
ax1.legend(loc='upper right', framealpha=0.9)

# Panel 2: RB / LB Ratio
valid_mask = (lb_binned > 50.0) & (rb_binned > 50.0)
ratio = np.full_like(lb_binned, np.nan)
ratio[valid_mask] = rb_binned[valid_mask] / lb_binned[valid_mask]

ax2.plot(stns_km, ratio, color='#2ca02c', lw=2.0, label='RB / LB Length Ratio (v1.8 Rebuilt)')
ax2.axhline(1.0, color='black', lw=1.5, label='Symmetric (Ratio = 1.0)')
ax2.axhline(1.30, color='red', linestyle='--', lw=1.2, label='Asymmetry Upper Bound (1.30: RB Dominant)')
ax2.axhline(0.77, color='blue', linestyle='--', lw=1.2, label='Asymmetry Lower Bound (0.77: LB Dominant)')
ax2.fill_between(stns_km, 0.77, 1.30, color='gray', alpha=0.15, label='Normal Hydraulic Envelope [0.77, 1.30]')
ax2.set_xlabel("Centerline Station from Devprayag (km)", fontsize=11, fontweight='bold')
ax2.set_ylabel("RB / LB Ratio", fontsize=11, fontweight='bold')
ax2.set_ylim(0.0, 3.0)
ax2.set_xlim(0, 140)
ax2.grid(True, linestyle='--', alpha=0.5)
ax2.legend(loc='upper right', framealpha=0.9)

plt.tight_layout()
chart_path_out = os.path.join(fig_dir, "phase2a_upstream_station_length_and_ratio_chart.png")
chart_path_art = os.path.join(art_dir, "phase2a_upstream_station_length_and_ratio_chart.png")
plt.savefig(chart_path_out, dpi=200)
plt.savefig(chart_path_art, dpi=200)
plt.close()
print("Saved updated v1.8 station length and ratio chart!")

# ------------------------------------------------------------------------------
# 2. MAP OF ASYMMETRY STRETCHES
# ------------------------------------------------------------------------------
fig, ax = plt.subplots(figsize=(10, 11), dpi=200)

# Project centerline and banklines to 4326 for plotting
cl_coords = [tf_3857_to_4326(c[0], c[1]) for c in cl.coords]
lb_coords = [tf_3857_to_4326(c[0], c[1]) for c in lb.coords]
rb_coords = [tf_3857_to_4326(c[0], c[1]) for c in rb.coords]

ax.plot([c[0] for c in cl_coords], [c[1] for c in cl_coords], color='black', lw=1.2, linestyle='--', label='Centerline')
ax.plot([c[0] for c in lb_coords], [c[1] for c in lb_coords], color='#1f77b4', lw=1.2, label='Left Bank (v1.8 Rebuilt)')
ax.plot([c[0] for c in rb_coords], [c[1] for c in rb_coords], color='#ff7f0e', lw=1.2, label='Right Bank (v1.8 Rebuilt)')

# Highlight asymmetric 1-km station bins on the map
rb_dominant_stns = []
lb_dominant_stns = []
for k in range(len(ratio)):
    if not np.isnan(ratio[k]):
        if ratio[k] > 1.30:
            rb_dominant_stns.append(k)
        elif ratio[k] < 0.77:
            lb_dominant_stns.append(k)

print(f"Post-Rebuild v1.8 Asymmetric Bins: RB Dominant (>1.3) = {len(rb_dominant_stns)} bins | LB Dominant (<0.77) = {len(lb_dominant_stns)} bins")

ax.set_title("Phase 2a Upstream Bankline Asymmetry Map (Post-Rebuild v1.8)\nStreamline Rule Applied (Lateral Tentacles Pruned, Canyon Meanders Preserved)", fontsize=11, fontweight='bold')
ax.set_xlabel("Longitude (°E)", fontsize=10, fontweight='bold')
ax.set_ylabel("Latitude (°N)", fontsize=10, fontweight='bold')
ax.grid(True, linestyle=':', alpha=0.6)
ax.legend(loc='lower left', framealpha=0.9)

plt.tight_layout()
map_path_out = os.path.join(fig_dir, "phase2a_upstream_asymmetry_map.png")
map_path_art = os.path.join(art_dir, "phase2a_upstream_asymmetry_map.png")
plt.savefig(map_path_out, dpi=200)
plt.savefig(map_path_art, dpi=200)
plt.close()
print("Saved updated v1.8 asymmetry map!")
