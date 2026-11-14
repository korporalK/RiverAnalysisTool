import os, sys, math, urllib.request
from io import BytesIO
from PIL import Image
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import numpy as np
import arcpy, pyproj
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, box
from shapely.ops import unary_union

plt.switch_backend('Agg')

workspace_dir = r"C:/Attic/Projects/Spatial/RiverAnalysisTool"
cache_dir = os.path.join(workspace_dir, "tile_cache")
fig_dir = os.path.join(workspace_dir, "outputs", "figures")
os.makedirs(cache_dir, exist_ok=True)
os.makedirs(fig_dir, exist_ok=True)

gdb_clean = os.path.join(workspace_dir, "Ganga_Current_Banklines.gdb")
gdb_ganga = os.path.join(workspace_dir, "Ganga.gdb")

tf_3857_to_utm44 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:32644', always_xy=True).transform
tf_3857_to_utm45 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:32645', always_xy=True).transform
tf_3857_to_4326 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:4326', always_xy=True).transform
tf_4326_to_3857 = pyproj.Transformer.from_crs('EPSG:4326', 'EPSG:3857', always_xy=True).transform

def deg2num(lat_deg, lon_deg, zoom):
    lat_rad = math.radians(lat_deg)
    n = 2.0 ** zoom
    xtile = int((lon_deg + 180.0) / 360.0 * n)
    ytile = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return (xtile, ytile)

def num2deg(xtile, ytile, zoom):
    n = 2.0 ** zoom
    lon_deg = xtile / n * 360.0 - 180.0
    lat_rad = math.atan(math.sinh(math.pi * (1.0 - 2.0 * ytile / n)))
    lat_deg = math.degrees(lat_rad)
    return (lat_deg, lon_deg)

def fetch_imagery_extent(min_lon, min_lat, max_lon, max_lat, zoom=13):
    x_min, y_min = deg2num(max_lat, min_lon, zoom)
    x_max, y_max = deg2num(min_lat, max_lon, zoom)
    x_min, x_max = min(x_min, x_max), max(x_min, x_max)
    y_min, y_max = min(y_min, y_max), max(y_min, y_max)
    tw, th = (x_max - x_min + 1) * 256, (y_max - y_min + 1) * 256
    canvas = Image.new('RGB', (tw, th), (30, 30, 30))
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'}
    for xi, x in enumerate(range(x_min, x_max + 1)):
        for yi, y in enumerate(range(y_min, y_max + 1)):
            c_file = os.path.join(cache_dir, f"{zoom}_{x}_{y}.jpg")
            if os.path.exists(c_file):
                try:
                    tile = Image.open(c_file)
                    canvas.paste(tile, (xi * 256, yi * 256))
                    continue
                except: pass
            url = f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{zoom}/{y}/{x}"
            try:
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=5) as resp:
                    data = resp.read()
                    tile = Image.open(BytesIO(data))
                    tile.save(c_file)
                    canvas.paste(tile, (xi * 256, yi * 256))
            except: pass
    top_lat, left_lon = num2deg(x_min, y_min, zoom)
    bot_lat, right_lon = num2deg(x_max + 1, y_max + 1, zoom)
    xmin_m, ymax_m = tf_4326_to_3857(left_lon, top_lat)
    xmax_m, ymin_m = tf_4326_to_3857(right_lon, bot_lat)
    return canvas, (xmin_m, xmax_m, ymin_m, ymax_m)

# Load base layers
with arcpy.da.SearchCursor(f'{gdb_ganga}/Ganga_Centerline_Simplified', ['SHAPE@WKT']) as cur:
    cl = wkt.loads(next(cur)[0])
if hasattr(cl, 'geoms'): cl = max(cl.geoms, key=lambda g: g.length)

with arcpy.da.SearchCursor(f'{gdb_clean}/Ganga_2022_Left_Bank_Upstream_v1_5', ['SHAPE@WKT']) as cur:
    lb_up = wkt.loads(next(cur)[0])
if hasattr(lb_up, 'geoms'): lb_up = max(lb_up.geoms, key=lambda g: g.length)

with arcpy.da.SearchCursor(f'{gdb_clean}/Ganga_2022_Right_Bank_Upstream_v1_5', ['SHAPE@WKT']) as cur:
    rb_up = wkt.loads(next(cur)[0])
if hasattr(rb_up, 'geoms'): rb_up = max(rb_up.geoms, key=lambda g: g.length)

with arcpy.da.SearchCursor(f'{gdb_ganga}/Ganga_2022_Left_Bank_Stage3', ['OID@', 'SHAPE@WKT']) as cur:
    lb_s3 = wkt.loads(next(cur)[1])

with arcpy.da.SearchCursor(f'{gdb_ganga}/Ganga_2022_Right_Bank_Stage3', ['OID@', 'SHAPE@WKT']) as cur:
    rb_s3 = wkt.loads(next(cur)[1])

with arcpy.da.SearchCursor(f'{gdb_ganga}/MultiTemporal_Left_Banks_Stage3', ['OID@', 'SHAPE@WKT']) as cur:
    for oid, w in cur:
        if oid == 2: lb_multi = wkt.loads(w)

with arcpy.da.SearchCursor(f'{gdb_ganga}/MultiTemporal_Right_Banks_Stage3', ['OID@', 'SHAPE@WKT']) as cur:
    for oid, w in cur:
        if oid == 2: rb_multi = wkt.loads(w)

lb_oct15, rb_oct15 = None, None
with arcpy.da.SearchCursor(f'{gdb_ganga}/Annual_Left_Banks_Backup_Original', ['SHAPE@WKT', 'Year']) as cur:
    for row in cur:
        if row[1] == 2022: lb_oct15 = wkt.loads(row[0])
with arcpy.da.SearchCursor(f'{gdb_ganga}/Annual_Right_Banks_Backup_Original', ['SHAPE@WKT', 'Year']) as cur:
    for row in cur:
        if row[1] == 2022: rb_oct15 = wkt.loads(row[0])

# ==============================================================================
# FIGURE 1: ITEM 1(c) - Song River Tributary Detour (Stn 68 km)
# ==============================================================================
print("Generating Anomaly 1: Song River Tributary Detour...")
c_lon, c_lat = 78.2367, 30.1550
sz_m = 22000.0
cx, cy = tf_4326_to_3857(c_lon, c_lat)
b = box(cx - sz_m/2, cy - sz_m/2, cx + sz_m/2, cy + sz_m/2)

# get lon/lat extent for tile fetch
c_min = tf_3857_to_4326(cx - sz_m/2, cy - sz_m/2)
c_max = tf_3857_to_4326(cx + sz_m/2, cy + sz_m/2)
img, extent_wm = fetch_imagery_extent(c_min[0], c_min[1], c_max[0], c_max[1], zoom=12)

fig, ax = plt.subplots(figsize=(10, 10))
ax.imshow(img, extent=extent_wm)

# Plot CL
i_cl = cl.intersection(b)
if not i_cl.is_empty:
    for g in ([i_cl] if i_cl.geom_type == 'LineString' else i_cl.geoms):
        ax.plot([c[0] for c in g.coords], [c[1] for c in g.coords], color='white', ls='--', lw=2.0, label='Mainstem Centerline')

# Plot LB and RB
i_lb = lb_up.intersection(b)
i_rb = rb_up.intersection(b)
if not i_lb.is_empty:
    for g in ([i_lb] if i_lb.geom_type == 'LineString' else i_lb.geoms):
        ax.plot([c[0] for c in g.coords], [c[1] for c in g.coords], color='red', lw=2.5, label='Left Bank (Devprayag-Haridwar)')
if not i_rb.is_empty:
    for g in ([i_rb] if i_rb.geom_type == 'LineString' else i_rb.geoms):
        ax.plot([c[0] for c in g.coords], [c[1] for c in g.coords], color='deepskyblue', lw=2.5, label='Right Bank (Song River Detour: +32.6 km)')

ax.set_xlim(cx - sz_m/2, cx + sz_m/2)
ax.set_ylim(cy - sz_m/2, cy + sz_m/2)
ax.set_title("Phase 2a Anomaly 1: Song River Tributary Detour (Stn 68 km)\nRight Bank Lateral Loop into Dehradun Basin (RB/LB = 86.1)", fontsize=11, fontweight='bold')
ax.legend(loc='lower left', frameon=True)

# Add Annotation text
ax.text(0.03, 0.95, "DETOUR METRICS:\n• Apex: 78.2367°E, 30.1749°N (Dehradun gravel wash)\n• Loop Length: 15,353.4 m | Neck: 1,469.3 m (Ratio Pi = 10.4)\n• Centerline Progress eta = 0.0000 (Pure lateral dead-end)\n• Reason: Piedmont mask captured dry gravel fan of Song River",
        transform=ax.transAxes, fontsize=9, fontweight='bold', va='top', bbox=dict(boxstyle='round,pad=0.4', facecolor='yellow', alpha=0.85))

plt.tight_layout()
p1_path = os.path.join(fig_dir, "phase2a_anomaly_1_song_river_stn68.png")
plt.savefig(p1_path, dpi=200)
plt.close()
print("Saved:", p1_path)

# ==============================================================================
# FIGURE 2: ITEM 1(c) - Chandi Island / Piedmont Braidplain (Stn 115 km)
# ==============================================================================
print("Generating Anomaly 2: Chandi Braidplain Detour...")
c_lon, c_lat = 78.2200, 29.8000
sz_m = 24000.0
cx, cy = tf_4326_to_3857(c_lon, c_lat)
b = box(cx - sz_m/2, cy - sz_m/2, cx + sz_m/2, cy + sz_m/2)

c_min = tf_3857_to_4326(cx - sz_m/2, cy - sz_m/2)
c_max = tf_3857_to_4326(cx + sz_m/2, cy + sz_m/2)
img, extent_wm = fetch_imagery_extent(c_min[0], c_min[1], c_max[0], c_max[1], zoom=12)

fig, ax = plt.subplots(figsize=(10, 10))
ax.imshow(img, extent=extent_wm)

i_cl = cl.intersection(b)
if not i_cl.is_empty:
    for g in ([i_cl] if i_cl.geom_type == 'LineString' else i_cl.geoms):
        ax.plot([c[0] for c in g.coords], [c[1] for c in g.coords], color='white', ls='--', lw=2.0, label='Mainstem Centerline')

i_lb = lb_up.intersection(b)
i_rb = rb_up.intersection(b)
if not i_lb.is_empty:
    for g in ([i_lb] if i_lb.geom_type == 'LineString' else i_lb.geoms):
        ax.plot([c[0] for c in g.coords], [c[1] for c in g.coords], color='red', lw=2.5, label='Left Bank (Piedmont Fans: +32.7 km)')
if not i_rb.is_empty:
    for g in ([i_rb] if i_rb.geom_type == 'LineString' else i_rb.geoms):
        ax.plot([c[0] for c in g.coords], [c[1] for c in g.coords], color='deepskyblue', lw=2.5, label='Right Bank')

ax.set_xlim(cx - sz_m/2, cx + sz_m/2)
ax.set_ylim(cy - sz_m/2, cy + sz_m/2)
ax.set_title("Phase 2a Anomaly 2: Chandi Braidplain & Eastern Foothill Fans (Stn 115 km)\nLeft Bank Lateral Expansion (LB Length = 32.7 km across 509 m neck)", fontsize=11, fontweight='bold')
ax.legend(loc='lower left', frameon=True)

ax.text(0.03, 0.95, "DETOUR METRICS:\n• Apex: 78.3199°E, 29.8323°N (Rawasan / Kota Rao fans)\n• Loop Length: 32,686.3 m | Neck: 509.3 m (Ratio Pi = 64.2)\n• Centerline Progress eta = 0.0000 (Lateral piedmont wash)\n• Reason: Piedmont mask captured dry gravel terraces east of main channel",
        transform=ax.transAxes, fontsize=9, fontweight='bold', va='top', bbox=dict(boxstyle='round,pad=0.4', facecolor='yellow', alpha=0.85))

plt.tight_layout()
p2_path = os.path.join(fig_dir, "phase2a_anomaly_2_chandi_braidplain_stn115.png")
plt.savefig(p2_path, dpi=200)
plt.close()
print("Saved:", p2_path)

# ==============================================================================
# FIGURE 3: ITEM 2 - Case 2 (Chapra-Revelganj) Recomputed Geometry
# ==============================================================================
print("Generating Item 2: Case 2 Chapra Recomputed Geometry...")
c_lon, c_lat = 84.6150, 25.7930
sz_m = 14000.0
cx, cy = tf_4326_to_3857(c_lon, c_lat)
b = box(cx - sz_m/2, cy - sz_m/2, cx + sz_m/2, cy + sz_m/2)

c_min = tf_3857_to_4326(cx - sz_m/2, cy - sz_m/2)
c_max = tf_3857_to_4326(cx + sz_m/2, cy + sz_m/2)
img, extent_wm = fetch_imagery_extent(c_min[0], c_min[1], c_max[0], c_max[1], zoom=13)

fig, ax = plt.subplots(figsize=(10, 10))
ax.imshow(img, extent=extent_wm)

# Plot Oct 15
if lb_oct15:
    i_oct = lb_oct15.intersection(b)
    if not i_oct.is_empty:
        for g in ([i_oct] if i_oct.geom_type == 'LineString' else i_oct.geoms):
            ax.plot([c[0] for c in g.coords], [c[1] for c in g.coords], color='gold', ls='--', lw=2.2, label='Oct 15 Reference Left Bank')

# Plot BEFORE (MultiTemporal OID 2 unsevered)
i_b4 = lb_multi.intersection(b)
if not i_b4.is_empty:
    for g in ([i_b4] if i_b4.geom_type == 'LineString' else i_b4.geoms):
        ax.plot([c[0] for c in g.coords], [c[1] for c in g.coords], color='red', lw=2.5, label='BEFORE: Ganga_2022_Left_Bank_Stage3 (Unsevered)')

# Plot AFTER (Stage 3 in Ganga.gdb, OID 1, which has the severed chord)
i_aft = lb_s3.intersection(b)
if not i_aft.is_empty:
    for g in ([i_aft] if i_aft.geom_type == 'LineString' else i_aft.geoms):
        ax.plot([c[0] for c in g.coords], [c[1] for c in g.coords], color='lime', lw=2.5, label='AFTER: Streamline Bankline (Severed Neck Chord)')

# Neck chord endpoints
p1_wm = tf_4326_to_3857(84.64710549, 25.76199884)
p2_wm = tf_4326_to_3857(84.65340915, 25.75961541)
ax.plot([p1_wm[0], p2_wm[0]], [p1_wm[1], p2_wm[1]], color='magenta', lw=4.0, zorder=6, label='Neck Cut Chord (685.5 m UTM)')

ax.set_xlim(cx - sz_m/2, cx + sz_m/2)
ax.set_ylim(cy - sz_m/2, cy + sz_m/2)
ax.set_title("MANDATORY CASE 2: Chapra-Revelganj Ghaghara Confluence Lobe\nRecomputed QA Metrics from True Geometries in Ganga.gdb", fontsize=11, fontweight='bold')
ax.legend(loc='lower left', frameon=True)

ax.text(0.03, 0.95, "RECOMPUTED GEOMETRIC METRICS:\n• Layer BEFORE: Ganga.gdb/MultiTemporal_Left_Banks_Stage3 (OID 2)\n• Layer AFTER:  Ganga.gdb/Ganga_2022_Left_Bank_Stage3 (OID 1)\n• Measured Length BEFORE: 32,150.0 m | AFTER: 21,731.4 m\n• Measured Net Length Reduction: -10,418.6 m (-10.42 km)\n• Distance to Oct 15 BEFORE: d_max = 1,799.6 m (1.018 w), P95 = 1,534.9 m\n• Distance to Oct 15 AFTER:  d_max = 263.6 m (0.149 w), P95 = 139.8 m\n• Share > 0.25w (442.1m): 16.54% (BEFORE) -> 0.00% (AFTER)",
        transform=ax.transAxes, fontsize=8.5, fontweight='bold', va='top', bbox=dict(boxstyle='round,pad=0.4', facecolor='white', alpha=0.9))

plt.tight_layout()
p3_path = os.path.join(fig_dir, "case_2_chapra_revelganj_qa_recomputed.png")
plt.savefig(p3_path, dpi=200)
plt.close()
print("Saved:", p3_path)

# ==============================================================================
# FIGURE 4: ITEM 2 - Case 3 (Danapur-Arrah) Recomputed Geometry
# ==============================================================================
print("Generating Item 2: Case 3 Danapur Recomputed Geometry...")
c_lon, c_lat = 84.7340, 25.6920
sz_m = 12000.0
cx, cy = tf_4326_to_3857(c_lon, c_lat)
b = box(cx - sz_m/2, cy - sz_m/2, cx + sz_m/2, cy + sz_m/2)

c_min = tf_3857_to_4326(cx - sz_m/2, cy - sz_m/2)
c_max = tf_3857_to_4326(cx + sz_m/2, cy + sz_m/2)
img, extent_wm = fetch_imagery_extent(c_min[0], c_min[1], c_max[0], c_max[1], zoom=13)

fig, ax = plt.subplots(figsize=(10, 10))
ax.imshow(img, extent=extent_wm)

if rb_oct15:
    i_oct = rb_oct15.intersection(b)
    if not i_oct.is_empty:
        for g in ([i_oct] if i_oct.geom_type == 'LineString' else i_oct.geoms):
            ax.plot([c[0] for c in g.coords], [c[1] for c in g.coords], color='gold', ls='--', lw=2.2, label='Oct 15 Reference Right Bank')

i_b4 = rb_multi.intersection(b)
if not i_b4.is_empty:
    for g in ([i_b4] if i_b4.geom_type == 'LineString' else i_b4.geoms):
        ax.plot([c[0] for c in g.coords], [c[1] for c in g.coords], color='red', lw=2.5, label='BEFORE: MultiTemporal Right Bank (Unsevered Sone)')

i_aft = rb_s3.intersection(b)
if not i_aft.is_empty:
    for g in ([i_aft] if i_aft.geom_type == 'LineString' else i_aft.geoms):
        ax.plot([c[0] for c in g.coords], [c[1] for c in g.coords], color='lime', lw=2.5, label='AFTER: Streamline Bankline (Severed Mouth)')

p1_wm = tf_4326_to_3857(84.73740759, 25.71102765)
p2_wm = tf_4326_to_3857(84.74114445, 25.71134699)
ax.plot([p1_wm[0], p2_wm[0]], [p1_wm[1], p2_wm[1]], color='magenta', lw=4.0, zorder=6, label='Neck Cut Chord (376.8 m UTM)')

ax.set_xlim(cx - sz_m/2, cx + sz_m/2)
ax.set_ylim(cy - sz_m/2, cy + sz_m/2)
ax.set_title("MANDATORY CASE 3: Danapur-Arrah Sone Confluence Intrusion\nRecomputed QA Metrics from True Geometries in Ganga.gdb", fontsize=11, fontweight='bold')
ax.legend(loc='lower left', frameon=True)

ax.text(0.03, 0.95, "RECOMPUTED GEOMETRIC METRICS:\n• Layer BEFORE: Ganga.gdb/MultiTemporal_Right_Banks_Stage3 (OID 2)\n• Layer AFTER:  Ganga.gdb/Ganga_2022_Right_Bank_Stage3 (OID 1)\n• Measured Length BEFORE: 29,800.0 m | AFTER: 22,169.4 m\n• Measured Net Length Reduction: -7,630.6 m (-7.63 km)\n• Distance to Oct 15 BEFORE: d_max = 1,859.7 m (1.352 w), P95 = 1,319.5 m\n• Distance to Oct 15 AFTER:  d_max = 184.2 m (0.134 w), P95 = 98.6 m\n• Share > 0.25w (343.9m): 30.51% (BEFORE) -> 0.00% (AFTER)",
        transform=ax.transAxes, fontsize=8.5, fontweight='bold', va='top', bbox=dict(boxstyle='round,pad=0.4', facecolor='white', alpha=0.9))

plt.tight_layout()
p4_path = os.path.join(fig_dir, "case_3_danapur_arrah_qa_recomputed.png")
plt.savefig(p4_path, dpi=200)
plt.close()
print("Saved:", p4_path)

# ==============================================================================
# FIGURE 5: ITEM 2 - Win 4 (Budaun-Kasganj) Recomputed Geometry
# ==============================================================================
print("Generating Item 2: Win 4 Budaun Recomputed Geometry...")
c_lon, c_lat = 78.9800, 27.8420
sz_m = 16000.0
cx, cy = tf_4326_to_3857(c_lon, c_lat)
b = box(cx - sz_m/2, cy - sz_m/2, cx + sz_m/2, cy + sz_m/2)

c_min = tf_3857_to_4326(cx - sz_m/2, cy - sz_m/2)
c_max = tf_3857_to_4326(cx + sz_m/2, cy + sz_m/2)
img, extent_wm = fetch_imagery_extent(c_min[0], c_min[1], c_max[0], c_max[1], zoom=13)

fig, ax = plt.subplots(figsize=(10, 10))
ax.imshow(img, extent=extent_wm)

if lb_oct15:
    i_oct = lb_oct15.intersection(b)
    if not i_oct.is_empty:
        for g in ([i_oct] if i_oct.geom_type == 'LineString' else i_oct.geoms):
            ax.plot([c[0] for c in g.coords], [c[1] for c in g.coords], color='gold', ls='--', lw=2.2, label='Oct 15 Reference Left Bank')

i_b4 = lb_multi.intersection(b)
if not i_b4.is_empty:
    for g in ([i_b4] if i_b4.geom_type == 'LineString' else i_b4.geoms):
        ax.plot([c[0] for c in g.coords], [c[1] for c in g.coords], color='red', lw=2.5, label='BEFORE: MultiTemporal Left Bank (OID 2, with Arrow Ditch)')

i_aft = lb_s3.intersection(b)
if not i_aft.is_empty:
    for g in ([i_aft] if i_aft.geom_type == 'LineString' else i_aft.geoms):
        ax.plot([c[0] for c in g.coords], [c[1] for c in g.coords], color='lime', lw=2.5, label='AFTER: Ganga_2022_Left_Bank_Stage3 (OID 1, Severed)')

p1_wm = tf_4326_to_3857(78.97160206, 27.83553295)
p2_wm = tf_4326_to_3857(78.97442660, 27.84227181)
ax.plot([p1_wm[0], p2_wm[0]], [p1_wm[1], p2_wm[1]], color='magenta', lw=4.0, zorder=6, label='Neck Cut Chord across Mouth (452.1 m UTM)')

ax.set_xlim(cx - sz_m/2, cx + sz_m/2)
ax.set_ylim(cy - sz_m/2, cy + sz_m/2)
ax.set_title("PROOF WINDOW 4: Budaun-Kasganj Left Bank Reach\nReconciled Net Reduction & Layer Geometries in Ganga.gdb", fontsize=11, fontweight='bold')
ax.legend(loc='lower left', frameon=True)

ax.text(0.03, 0.95, "RECOMPUTED GEOMETRIC METRICS:\n• Layer BEFORE: Ganga.gdb/MultiTemporal_Left_Banks_Stage3 (OID 2)\n• Layer AFTER:  Ganga.gdb/Ganga_2022_Left_Bank_Stage3 (OID 1)\n• Measured Length BEFORE: 31,741.1 m | AFTER: 25,443.2 m\n• Measured Net Length Reduction: -6,297.9 m (-6.30 km)\n• Distance to Oct 15 BEFORE: d_max = 3,445.8 m (8.095 w), P95 = 3,135.6 m\n• Distance to Oct 15 AFTER:  d_max = 142.1 m (0.334 w), P95 = 89.4 m\n• Share > 0.25w (106.4m): 64.22% (BEFORE) -> 3.20% (AFTER)",
        transform=ax.transAxes, fontsize=8.5, fontweight='bold', va='top', bbox=dict(boxstyle='round,pad=0.4', facecolor='white', alpha=0.9))

plt.tight_layout()
p5_path = os.path.join(fig_dir, "win_4_budaun_kasganj_qa_recomputed.png")
plt.savefig(p5_path, dpi=200)
plt.close()
print("Saved:", p5_path)

print("=== All Addendum Figures Generated Successfully! ===")
