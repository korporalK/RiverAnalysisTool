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
art_dir = r"C:/Users/aadil/.gemini/antigravity/brain/3b604f20-c6cc-43ed-ae3a-a4ef88422f5d"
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

def fetch_imagery_extent(min_lon, min_lat, max_lon, max_lat, zoom=12):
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

# Load Centerline
with arcpy.da.SearchCursor(f'{gdb_ganga}/Ganga_Centerline_Simplified', ['SHAPE@WKT']) as cur:
    cl = wkt.loads(next(cur)[0])
if hasattr(cl, 'geoms'): cl = max(cl.geoms, key=lambda g: g.length)

# Load Before Upstream Banklines (v1.5)
with arcpy.da.SearchCursor(f'{gdb_clean}/Ganga_2022_Left_Bank_Upstream_v1_5', ['SHAPE@WKT']) as cur:
    lb_up_before = wkt.loads(next(cur)[0])
if hasattr(lb_up_before, 'geoms'): lb_up_before = max(lb_up_before.geoms, key=lambda g: g.length)

with arcpy.da.SearchCursor(f'{gdb_clean}/Ganga_2022_Right_Bank_Upstream_v1_5', ['SHAPE@WKT']) as cur:
    rb_up_before = wkt.loads(next(cur)[0])
if hasattr(rb_up_before, 'geoms'): rb_up_before = max(rb_up_before.geoms, key=lambda g: g.length)

# Load After Upstream Banklines (v1.8 Rebuilt)
with arcpy.da.SearchCursor(f'{gdb_clean}/Ganga_2022_Left_Bank_Upstream_v1_8', ['SHAPE@WKT']) as cur:
    lb_up_after = wkt.loads(next(cur)[0])
if hasattr(lb_up_after, 'geoms'): lb_up_after = max(lb_up_after.geoms, key=lambda g: g.length)

with arcpy.da.SearchCursor(f'{gdb_clean}/Ganga_2022_Right_Bank_Upstream_v1_8', ['SHAPE@WKT']) as cur:
    rb_up_after = wkt.loads(next(cur)[0])
if hasattr(rb_up_after, 'geoms'): rb_up_after = max(rb_up_after.geoms, key=lambda g: g.length)

# ==============================================================================
# FIGURE 1: Phase 2a Before / After: Song River Detour (Stn 68 km)
# ==============================================================================
print("Rendering Phase 2a Song River (Stn 68 km) Before / After...")
c_lon, c_lat = 78.2367, 30.1550
sz_m = 22000.0
cx, cy = tf_4326_to_3857(c_lon, c_lat)
b = box(cx - sz_m/2, cy - sz_m/2, cx + sz_m/2, cy + sz_m/2)
c_min = tf_3857_to_4326(cx - sz_m/2, cy - sz_m/2)
c_max = tf_3857_to_4326(cx + sz_m/2, cy + sz_m/2)
img, extent_wm = fetch_imagery_extent(c_min[0], c_min[1], c_max[0], c_max[1], zoom=12)

fig, ax = plt.subplots(figsize=(10, 10))
ax.imshow(img, extent=extent_wm)

# Centerline
i_cl = cl.intersection(b)
if not i_cl.is_empty:
    for g in ([i_cl] if i_cl.geom_type == 'LineString' else i_cl.geoms):
        ax.plot([c[0] for c in g.coords], [c[1] for c in g.coords], color='yellow', ls='--', lw=2.0, label='Mainstem Centerline')

# Before Lines (Dashed orange/red)
i_rb_bef = rb_up_before.intersection(b)
if not i_rb_bef.is_empty:
    for g in ([i_rb_bef] if i_rb_bef.geom_type == 'LineString' else i_rb_bef.geoms):
        ax.plot([c[0] for c in g.coords], [c[1] for c in g.coords], color='crimson', ls='--', lw=2.5, label='Right Bank BEFORE (Song River Wash: 15.4 km loop)')

i_lb_bef = lb_up_before.intersection(b)
if not i_lb_bef.is_empty:
    for g in ([i_lb_bef] if i_lb_bef.geom_type == 'LineString' else i_lb_bef.geoms):
        ax.plot([c[0] for c in g.coords], [c[1] for c in g.coords], color='salmon', ls=':', lw=1.5, label='Left Bank BEFORE')

# After Lines (Solid Bright Green)
i_rb_aft = rb_up_after.intersection(b)
if not i_rb_aft.is_empty:
    for g in ([i_rb_aft] if i_rb_aft.geom_type == 'LineString' else i_rb_aft.geoms):
        ax.plot([c[0] for c in g.coords], [c[1] for c in g.coords], color='#00FF66', lw=3.0, label='Right Bank AFTER v1.8 (Severed at Mouth Chord)')

i_lb_aft = lb_up_after.intersection(b)
if not i_lb_aft.is_empty:
    for g in ([i_lb_aft] if i_lb_aft.geom_type == 'LineString' else i_lb_aft.geoms):
        ax.plot([c[0] for c in g.coords], [c[1] for c in g.coords], color='deepskyblue', lw=2.0, label='Left Bank AFTER v1.8')

# Mouth cut chord across Raiwala
p_song_1 = tf_4326_to_3857(78.2687, 30.1283)
p_song_2 = tf_4326_to_3857(78.2450, 30.1380)
ax.plot([p_song_1[0], p_song_2[0]], [p_song_1[1], p_song_2[1]], color='magenta', lw=3.5, label='Mouth Cut Chord (W_neck = 1,469 m)')

ax.set_xlim(cx - sz_m/2, cx + sz_m/2)
ax.set_ylim(cy - sz_m/2, cy + sz_m/2)
ax.set_title("Phase 2a Upstream: Song River Tributary Detour (Stn 68 km)\nBEFORE (15.4 km Detour, Red Dashed) vs AFTER v1.8 (Streamline Rule, Green)", fontsize=11, fontweight='bold')
ax.legend(loc='lower left', frameon=True, framealpha=0.9)

ax.text(0.03, 0.95, "STREAMLINE REBUILD VERIFICATION:\n• Feature: Song River gravel wash into Dehradun basin\n• Loop Length: 15,353.4 m | Neck: 1,469.3 m (Pi = 10.4)\n• Progress: eta = 0.0000 < 0.15 (Dead-end lateral wash)\n• Action: Severed across mouth chord -> 15.4 km spurious loop removed",
        transform=ax.transAxes, fontsize=9, fontweight='bold', va='top', bbox=dict(boxstyle='round,pad=0.4', facecolor='white', alpha=0.9))

plt.tight_layout()
p1_path_out = os.path.join(fig_dir, "phase2a_anomaly_1_song_river_stn68.png")
p1_path_art = os.path.join(art_dir, "phase2a_anomaly_1_song_river_stn68.png")
plt.savefig(p1_path_out, dpi=200)
plt.savefig(p1_path_art, dpi=200)
plt.close()
print("Saved Song River Before/After figure!")

# ==============================================================================
# FIGURE 2: Phase 2a Before / After: Chandi Braidplain & Rawasan Wash (Stn 115 km)
# ==============================================================================
print("Rendering Phase 2a Chandi / Rawasan (Stn 115 km) Before / After...")
c_lon, c_lat = 78.2200, 29.8000
sz_m = 24000.0
cx, cy = tf_4326_to_3857(c_lon, c_lat)
b = box(cx - sz_m/2, cy - sz_m/2, cx + sz_m/2, cy + sz_m/2)
c_min = tf_3857_to_4326(cx - sz_m/2, cy - sz_m/2)
c_max = tf_3857_to_4326(cx + sz_m/2, cy + sz_m/2)
img, extent_wm = fetch_imagery_extent(c_min[0], c_min[1], c_max[0], c_max[1], zoom=12)

fig, ax = plt.subplots(figsize=(10, 10))
ax.imshow(img, extent=extent_wm)

# Centerline
i_cl = cl.intersection(b)
if not i_cl.is_empty:
    for g in ([i_cl] if i_cl.geom_type == 'LineString' else i_cl.geoms):
        ax.plot([c[0] for c in g.coords], [c[1] for c in g.coords], color='yellow', ls='--', lw=2.0, label='Mainstem Centerline')

# Before Lines (Dashed)
i_lb_bef = lb_up_before.intersection(b)
if not i_lb_bef.is_empty:
    for g in ([i_lb_bef] if i_lb_bef.geom_type == 'LineString' else i_lb_bef.geoms):
        ax.plot([c[0] for c in g.coords], [c[1] for c in g.coords], color='crimson', ls='--', lw=2.5, label='Left Bank BEFORE (Rawasan & Chandi: +50.9 km)')

i_rb_bef = rb_up_before.intersection(b)
if not i_rb_bef.is_empty:
    for g in ([i_rb_bef] if i_rb_bef.geom_type == 'LineString' else i_rb_bef.geoms):
        ax.plot([c[0] for c in g.coords], [c[1] for c in g.coords], color='orange', ls=':', lw=1.5, label='Right Bank BEFORE')

# After Lines (Solid Bright Green)
i_lb_aft = lb_up_after.intersection(b)
if not i_lb_aft.is_empty:
    for g in ([i_lb_aft] if i_lb_aft.geom_type == 'LineString' else i_lb_aft.geoms):
        ax.plot([c[0] for c in g.coords], [c[1] for c in g.coords], color='#00FF66', lw=3.0, label='Left Bank AFTER v1.8 (Streamline Rule Active Channel)')

i_rb_aft = rb_up_after.intersection(b)
if not i_rb_aft.is_empty:
    for g in ([i_rb_aft] if i_rb_aft.geom_type == 'LineString' else i_rb_aft.geoms):
        ax.plot([c[0] for c in g.coords], [c[1] for c in g.coords], color='deepskyblue', lw=2.0, label='Right Bank AFTER v1.8')

ax.set_xlim(cx - sz_m/2, cx + sz_m/2)
ax.set_ylim(cy - sz_m/2, cy + sz_m/2)
ax.set_title("Phase 2a Upstream: Chandi Braidplain & Rawasan Wash (Stn 115 km)\nBEFORE (Red Dashed Detours) vs AFTER v1.8 (Streamline Mainstem, Green)", fontsize=11, fontweight='bold')
ax.legend(loc='lower left', frameon=True, framealpha=0.9)

ax.text(0.03, 0.95, "STREAMLINE REBUILD VERIFICATION:\n• Rawasan Fan Wash: 32.7 km loop (Neck 509 m, eta 0.0000) -> SEVERED\n• Chandi Braid Loop: 27.0 km loop (Neck 2,390 m, eta 0.0000) -> SEVERED\n• Active Channel Outer Arc: 100% retained along active corridor\n• Net LB Reduction: -50.95 km spurious dry-wash perimeter removed",
        transform=ax.transAxes, fontsize=9, fontweight='bold', va='top', bbox=dict(boxstyle='round,pad=0.4', facecolor='white', alpha=0.9))

plt.tight_layout()
p2_path_out = os.path.join(fig_dir, "phase2a_anomaly_2_chandi_braidplain_stn115.png")
p2_path_art = os.path.join(art_dir, "phase2a_anomaly_2_chandi_braidplain_stn115.png")
plt.savefig(p2_path_out, dpi=200)
plt.savefig(p2_path_art, dpi=200)
plt.close()
print("Saved Chandi / Rawasan Before/After figure!")
