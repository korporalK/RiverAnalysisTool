import os, sys, math
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import numpy as np
import arcpy, pyproj
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, box
from shapely.ops import unary_union

# Set headless backend
plt.switch_backend('Agg')

workspace_dir = r"C:/Attic/Projects/Spatial/RiverAnalysisTool"
gdb_clean = os.path.join(workspace_dir, "Ganga_Current_Banklines.gdb")
gdb_ganga = os.path.join(workspace_dir, "Ganga.gdb")
fig_dir = os.path.join(workspace_dir, "outputs", "figures")
os.makedirs(fig_dir, exist_ok=True)

tf_3857_to_utm44 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:32644', always_xy=True).transform
tf_3857_to_4326 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:4326', always_xy=True).transform
tf_4326_to_3857 = pyproj.Transformer.from_crs('EPSG:4326', 'EPSG:3857', always_xy=True).transform

with arcpy.da.SearchCursor(f'{gdb_ganga}/Ganga_Centerline_Simplified', ['SHAPE@WKT']) as cur:
    cl = wkt.loads(next(cur)[0])
if hasattr(cl, 'geoms'): cl = max(cl.geoms, key=lambda g: g.length)

with arcpy.da.SearchCursor(f'{gdb_clean}/Ganga_2022_Left_Bank_Upstream_v1_5', ['SHAPE@WKT']) as cur:
    lb = wkt.loads(next(cur)[0])
if hasattr(lb, 'geoms'): lb = max(lb.geoms, key=lambda g: g.length)

with arcpy.da.SearchCursor(f'{gdb_clean}/Ganga_2022_Right_Bank_Upstream_v1_5', ['SHAPE@WKT']) as cur:
    rb = wkt.loads(next(cur)[0])
if hasattr(rb, 'geoms'): rb = max(rb.geoms, key=lambda g: g.length)

# ------------------------------------------------------------------------------
# 1. CHART OF LB AND RB LENGTH PER 1 KM OF CENTERLINE STATION
# ------------------------------------------------------------------------------
def bin_line_by_station(line, cl, bin_size_m=1000.0, max_km=145):
    coords = list(line.coords)
    n_bins = int(max_km * 1000.0 / bin_size_m)
    bin_lengths = np.zeros(n_bins)
    for i in range(len(coords)-1):
        p1, p2 = Point(coords[i]), Point(coords[i+1])
        s1 = cl.project(p1)
        s2 = cl.project(p2)
        s_mid = (s1 + s2) / 2.0
        bin_idx = int(s_mid / bin_size_m)
        seg_len_utm = p1.distance(p2) * 0.8660
        if 0 <= bin_idx < n_bins:
            bin_lengths[bin_idx] += seg_len_utm
    return bin_lengths

lb_binned = bin_line_by_station(lb, cl)
rb_binned = bin_line_by_station(rb, cl)
stns_km = np.arange(len(lb_binned))

fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(14, 8), sharex=True)

# Panel 1: Bank lengths
ax1.plot(stns_km, lb_binned / 1000.0, color='red', lw=1.8, label='Left Bank Length (km / 1-km station)')
ax1.plot(stns_km, rb_binned / 1000.0, color='blue', lw=1.8, label='Right Bank Length (km / 1-km station)')
ax1.axhline(1.0, color='gray', ls='--', lw=1, label='1:1 Sinuosity Baseline (1.0 km / km)')
ax1.set_ylabel('Bankline Length (km / km)', fontsize=11, fontweight='bold')
ax1.set_title('Phase 2a Bankline Length Distribution per 1 km of Centerline Station (Devprayag to Bijnor)', fontsize=13, fontweight='bold')
ax1.grid(True, alpha=0.3)
ax1.legend(loc='upper right', frameon=True)

# Highlight Stn 68 km Song River spike
ax1.annotate('Stn 68 km: Song River Tributary Detour\nRB = 32.6 km / 1 km station (RB/LB = 86.1)', 
             xy=(68, rb_binned[68]/1000.0), xytext=(75, 25),
             arrowprops=dict(facecolor='black', shrink=0.05, width=1.5, headwidth=8),
             fontsize=10, fontweight='bold', bbox=dict(boxstyle='round,pad=0.3', facecolor='yellow', alpha=0.7))

# Highlight Stn 111-121 km Left Bank braidplain spike
ax1.annotate('Stn 111-121 km: Chandi Island / Piedmont Fans\nLB = 12.0 - 21.0 km / 1 km station', 
             xy=(111, lb_binned[111]/1000.0), xytext=(100, 18),
             arrowprops=dict(facecolor='black', shrink=0.05, width=1.5, headwidth=8),
             fontsize=10, fontweight='bold', bbox=dict(boxstyle='round,pad=0.3', facecolor='orange', alpha=0.7))

# Panel 2: Ratio RB / LB
ratios = np.zeros(len(lb_binned))
for i in range(len(lb_binned)):
    if lb_binned[i] > 10.0:
        ratios[i] = rb_binned[i] / lb_binned[i]
    else:
        ratios[i] = np.nan

ax2.plot(stns_km, ratios, color='purple', lw=1.8, label='Ratio RB / LB')
ax2.axhline(1.30, color='darkred', ls='--', lw=1.2, label='High RB Threshold (> 1.30)')
ax2.axhline(0.77, color='darkblue', ls='--', lw=1.2, label='Low RB Threshold (< 0.77)')
ax2.axhline(1.00, color='gray', ls=':', lw=1)
ax2.set_xlabel('Centerline Station (km)', fontsize=11, fontweight='bold')
ax2.set_ylabel('Ratio RB / LB (log scale)', fontsize=11, fontweight='bold')
ax2.set_yscale('log')
ax2.set_ylim(0.01, 150)
ax2.grid(True, alpha=0.3)
ax2.legend(loc='upper right', frameon=True)

plt.tight_layout()
chart_path = os.path.join(fig_dir, "phase2a_upstream_station_length_and_ratio_chart.png")
plt.savefig(chart_path, dpi=200)
plt.close()
print("Saved Chart ->", chart_path)

# ------------------------------------------------------------------------------
# 2. MAP OF STRETCHES WHERE RB/LB > 1.3 OR < 0.77
# ------------------------------------------------------------------------------
fig, ax = plt.subplots(figsize=(10, 12))

# Plot centerline
cl_coords = list(cl.coords)
cl_lons = [tf_3857_to_4326(c[0], c[1])[0] for c in cl_coords if cl.project(Point(c))*0.90 <= 145000]
cl_lats = [tf_3857_to_4326(c[0], c[1])[1] for c in cl_coords if cl.project(Point(c))*0.90 <= 145000]
ax.plot(cl_lons, cl_lats, color='gray', ls='--', lw=1.5, label='Centerline (Devprayag to Bijnor)')

# Plot segments of centerline color-coded by anomaly
for i in range(len(stns_km)-1):
    s0 = stns_km[i] * 1000.0 / 0.90
    s1 = stns_km[i+1] * 1000.0 / 0.90
    seg = cl.intersection(box(min([c[0] for c in cl_coords]), min([c[1] for c in cl_coords]), max([c[0] for c in cl_coords]), max([c[1] for c in cl_coords])))
    from shapely.ops import substring
    sub = substring(cl, s0, s1)
    if not sub.is_empty:
        c_sub = list(sub.coords)
        xs = [tf_3857_to_4326(c[0], c[1])[0] for c in c_sub]
        ys = [tf_3857_to_4326(c[0], c[1])[1] for c in c_sub]
        r = ratios[i]
        if r > 1.30:
            col = 'blue' # RB dominant
            lw = 4.0
        elif 0 < r < 0.77:
            col = 'red' # LB dominant
            lw = 4.0
        else:
            col = 'lightgray' # Balanced
            lw = 1.5
        ax.plot(xs, ys, color=col, lw=lw)

# Plot actual banklines faintly
lb_coords = list(lb.coords)
rb_coords = list(rb.coords)
ax.plot([tf_3857_to_4326(c[0], c[1])[0] for c in lb_coords], [tf_3857_to_4326(c[0], c[1])[1] for c in lb_coords], color='red', alpha=0.3, lw=0.8, label='Left Bank Upstream v1.5')
ax.plot([tf_3857_to_4326(c[0], c[1])[0] for c in rb_coords], [tf_3857_to_4326(c[0], c[1])[1] for c in rb_coords], color='blue', alpha=0.3, lw=0.8, label='Right Bank Upstream v1.5')

# Mark major key locations
locs = [
    ('Devprayag (Stn 0)', 78.598, 30.145),
    ('Rishikesh (Stn 60)', 78.295, 30.085),
    ('Song River Intrusion (Stn 68)', 78.237, 30.175),
    ('Haridwar / Bhimgoda (Stn 85)', 78.175, 29.955),
    ('Chandi Braidplain (Stn 115)', 78.220, 29.820),
    ('Terminus (Stn 143.7)', 78.115, 29.740)
]
for name, x, y in locs:
    ax.scatter(x, y, s=50, color='black', zorder=5)
    ax.annotate(name, (x, y), textcoords='offset points', xytext=(5, 5), fontsize=9, fontweight='bold',
                bbox=dict(boxstyle='round,pad=0.2', facecolor='white', alpha=0.8))

custom_lines = [
    mpatches.Patch(color='blue', label='RB Dominant (RB/LB > 1.30; e.g. Song River)'),
    mpatches.Patch(color='red', label='LB Dominant (RB/LB < 0.77; e.g. Chandi Braidplain)'),
    mpatches.Patch(color='lightgray', label='Balanced Reach (0.77 <= RB/LB <= 1.30)')
]
ax.legend(handles=custom_lines, loc='lower left', frameon=True)
ax.set_title('Phase 2a Bankline Asymmetry Map: Stretches of Severe Detours', fontsize=12, fontweight='bold')
ax.set_xlabel('Longitude (°E)', fontweight='bold')
ax.set_ylabel('Latitude (°N)', fontweight='bold')
ax.grid(True, alpha=0.3)

plt.tight_layout()
map_path = os.path.join(fig_dir, "phase2a_upstream_asymmetry_map.png")
plt.savefig(map_path, dpi=200)
plt.close()
print("Saved Map ->", map_path)
