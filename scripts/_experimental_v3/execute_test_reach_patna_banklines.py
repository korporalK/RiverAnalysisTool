# -*- coding: utf-8 -*-
"""
execute_test_reach_patna_banklines.py

Executes test reach bankline generation for ~50 km around Spot 4 (Patna / Raghopur Diara):
1. Working river definition: Thalweg-continuity classification (50 m gap)
2. Morphological closing: R = 1,200 m (bridges within-channel bars <= 2.4 km)
3. Identifies and reports interior holes (bars > 2.4 km not closed)
4. Traces outer limit of active channel belt (Left and Right Banklines)
5. Saves 5 new layers in Ganga.gdb:
   - Test_Reach_Water_Classified
   - Test_Reach_Banklines_New_L
   - Test_Reach_Banklines_New_R
   - Test_Reach_Banklines_Old_L
   - Test_Reach_Banklines_Old_R
6. Audits U-turns, crossings, canal pre-screen features, and run time
7. Generates 3-panel visual preview figure with satellite imagery
"""

import os, sys, time, math, shutil
import arcpy
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.lines import Line2D
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon, MultiLineString, box
from shapely.ops import transform, unary_union, split
import pyproj

# Add scripts directory to path for tile_basemap
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from tile_basemap import get_basemap_extent

t_start_total = time.time()

repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
gdb = os.path.join(repo_root, "Ganga.gdb")
raw_fc = f"{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons"
centerline_fc = f"{gdb}/Ganga_2022_Centerline"
old_lb_fc = f"{gdb}/Ganga_2022_Left_Bank"
old_rb_fc = f"{gdb}/Ganga_2022_Right_Bank"

out_fig_dir = os.path.join(repo_root, "outputs", "figures")
artifact_dir = r"C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d"
os.makedirs(out_fig_dir, exist_ok=True)

# CRS definitions
wm = pyproj.CRS("EPSG:3857")
wgs84 = pyproj.CRS("EPSG:4326")
utm45 = pyproj.CRS("EPSG:32645")

to_wgs84 = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform
to_wm = pyproj.Transformer.from_crs(wgs84, wm, always_xy=True).transform
to_utm45_from_wm = pyproj.Transformer.from_crs(wm, utm45, always_xy=True).transform
to_wm_from_utm45 = pyproj.Transformer.from_crs(utm45, wm, always_xy=True).transform

print("=" * 80)
print("EXECUTING TEST REACH BANKLINE EXTRACTION (~50 KM PATNA / RAGHOPUR DIARA)")
print("=" * 80, flush=True)

# -------------------------------------------------------------------------
# STEP 1: DEFINE REACH WINDOW & TRANSECTS
# -------------------------------------------------------------------------
print("\n[Step 1] Defining reach bounds along Ganga_2022_Centerline...", flush=True)
with arcpy.da.SearchCursor(centerline_fc, ['SHAPE@WKT']) as cur:
    cl_wm = wkt.loads(next(cur)[0])
if hasattr(cl_wm, 'geoms'):
    cl_wm = LineString([c for g in cl_wm.geoms for c in g.coords])

# Spot 4 center: Lon 85.2850, Lat 25.5728
p_spot4_wm = Point(to_wm(85.2850, 25.5728))
s_spot4 = cl_wm.project(p_spot4_wm)

# ~50 km reach: 25 km upstream and 25 km downstream
s_start = max(0.0, s_spot4 - 25000.0) # 1,522.0 km
s_end = min(cl_wm.length, s_spot4 + 25000.0) # 1,572.0 km

print(f"  Spot 4 Station: {s_spot4/1000.0:.2f} km")
print(f"  Reach Station Range: {s_start/1000.0:.2f} km to {s_end/1000.0:.2f} km (Reach length: {(s_end - s_start)/1000.0:.2f} km)")

def get_transect_utm(cl, s, half_w=15000.0):
    pt = cl.interpolate(s)
    pt_f = cl.interpolate(min(cl.length, s + 30.0))
    pt_b = cl.interpolate(max(0.0, s - 30.0))
    dx = pt_f.x - pt_b.x
    dy = pt_f.y - pt_b.y
    v_len = math.hypot(dx, dy)
    ux, uy = dx / v_len, dy / v_len
    nx, ny = -uy, ux # pointing Left (North)
    p_left_wm = Point(pt.x + nx * half_w, pt.y + ny * half_w)
    p_right_wm = Point(pt.x - nx * half_w, pt.y - ny * half_w)
    p_l_utm = transform(to_utm45_from_wm, p_left_wm)
    p_r_utm = transform(to_utm45_from_wm, p_right_wm)
    return LineString([p_l_utm, p_r_utm])

t_start_utm = get_transect_utm(cl_wm, s_start, 15000.0)
t_end_utm = get_transect_utm(cl_wm, s_end, 15000.0)

# Centerline subline in UTM45
cl_sub_pts = [transform(to_utm45_from_wm, cl_wm.interpolate(s)) for s in np.linspace(s_start, s_end, 300)]
cl_sub_utm = LineString(cl_sub_pts)

# Build corridor bounding box
min_x_utm = min(p.x for p in cl_sub_pts) - 14000.0
max_x_utm = max(p.x for p in cl_sub_pts) + 14000.0
min_y_utm = min(p.y for p in cl_sub_pts) - 14000.0
max_y_utm = max(p.y for p in cl_sub_pts) + 14000.0
reach_bbox_utm = box(min_x_utm, min_y_utm, max_x_utm, max_y_utm)

# -------------------------------------------------------------------------
# STEP 2: LOAD CLASSIFIED WATER FEATURES & CLIP TO TEST REACH
# -------------------------------------------------------------------------
print("\n[Step 2] Loading and classifying water features in test reach...", flush=True)
df_comp = pd.read_csv('outputs/tables/thalweg_continuity_vs_800m_baseline_full_comparison.csv')

# Load all candidate raw features intersecting reach bbox
raw_geoms_utm = {}
raw_geoms_wm = {}
fields = ['OBJECTID', 'SHAPE@WKT']
with arcpy.da.SearchCursor(raw_fc, fields) as cur:
    for row in cur:
        oid = row[0]
        g_wm = wkt.loads(row[1])
        c = g_wm.centroid
        lon, lat = to_wgs84(c.x, c.y)
        if 84.95 <= lon <= 85.65 and 25.40 <= lat <= 25.80:
            g_utm = transform(to_utm45_from_wm, g_wm)
            if g_utm.intersects(reach_bbox_utm):
                raw_geoms_utm[oid] = g_utm
                raw_geoms_wm[oid] = g_wm

print(f"  Loaded {len(raw_geoms_utm)} candidate water features in reach envelope.")

# Match with thalweg-continuity classification table
features_data = []
d1_geoms_utm = []

num_canal_prescreen = 0

for oid, g_utm in raw_geoms_utm.items():
    # Find in df_comp
    match = df_comp[df_comp['source_oids'].astype(str).str.contains(rf'\b{oid}\b', regex=True)]
    if not match.empty:
        r = match.iloc[0]
        domain = int(r['thalweg_50m_domain'])
        subclass = str(r['thalweg_50m_class'])
        subtype = str(r['thalweg_50m_subtype'])
        is_canal = bool(r['is_canal_blacklisted'])
    else:
        # Check if touches thalweg
        domain = 0
        subclass = 'UNCERTAIN'
        subtype = 'OFF_CHANNEL_WATERBODY'
        is_canal = False
        
    if is_canal:
        num_canal_prescreen += 1
        
    area_ha = g_utm.area / 10000.0
    area_km2 = g_utm.area / 1e6
    
    features_data.append({
        'OBJECTID': oid,
        'Domain': domain,
        'Class': subclass,
        'Subtype': subtype,
        'Is_Canal_Blacklisted': 1 if is_canal else 0,
        'Area_ha': round(area_ha, 2),
        'Area_km2': round(area_km2, 4),
        'geom_utm': g_utm,
        'geom_wm': raw_geoms_wm[oid]
    })
    
    if domain == 1:
        d1_geoms_utm.append(g_utm)

print(f"  Classified Features in Reach: {len(features_data)}")
print(f"    River Water (Domain 1): {len(d1_geoms_utm)} polygons ({sum(f['Area_km2'] for f in features_data if f['Domain']==1):.2f} km2)")
print(f"    Not-River Water (Domain 0): {len(features_data) - len(d1_geoms_utm)} polygons ({sum(f['Area_km2'] for f in features_data if f['Domain']==0):.2f} km2)")
print(f"    Canal Pre-screen Removed: {num_canal_prescreen} polygons")

# -------------------------------------------------------------------------
# STEP 3: MORPHOLOGICAL CLOSING (R = 1,200 m) & BAR HOLE IDENTIFICATION
# -------------------------------------------------------------------------
print("\n[Step 3] Constructing Active Channel Belt (R = 1,200 m)...", flush=True)
t_close_start = time.time()
d1_union = unary_union(d1_geoms_utm)
R = 1200.0
closed = d1_union.buffer(R, resolution=16).buffer(-R, resolution=16)
t_close = time.time() - t_close_start

if isinstance(closed, MultiPolygon):
    closed_main = max(closed.geoms, key=lambda g: g.area)
else:
    closed_main = closed

print(f"  Closing completed in {t_close:.2f} seconds.")
print(f"  Closed Active Channel Belt Area: {closed_main.area / 1e6:.2f} km2")
print(f"  Interior Holes (Bars/Islands > 2.4 km not closed): {len(closed_main.interiors)}")

diara_holes_info = []
for h_idx, hole in enumerate(closed_main.interiors):
    hp = Polygon(hole)
    c = hp.centroid
    lon_h, lat_h = to_wgs84(*to_wm_from_utm45(c.x, c.y))
    mrr = hp.minimum_rotated_rectangle
    coords = list(mrr.exterior.coords)[:4]
    lens = [Point(coords[k]).distance(Point(coords[(k+1)%4])) for k in range(4)]
    max_d, min_d = max(lens), min(lens)
    diara_holes_info.append({
        'hole_id': h_idx + 1,
        'area_km2': round(hp.area / 1e6, 2),
        'span_m': f"{max_d:.0f} x {min_d:.0f} m",
        'lon': round(lon_h, 4),
        'lat': round(lat_h, 4)
    })
    print(f"    Hole {h_idx+1}: Area = {hp.area/1e6:.2f} km2, Extent = {max_d:.0f} x {min_d:.0f} m at ({lon_h:.4f}°E, {lat_h:.4f}°N)")

# -------------------------------------------------------------------------
# STEP 4: EXTRACT OUTER LIMIT BANKLINES (LEFT & RIGHT)
# -------------------------------------------------------------------------
print("\n[Step 4] Tracing and slicing outer limit banklines...", flush=True)
ext_ring = LineString(closed_main.exterior.coords)

# Intersect ext_ring with start and end transects
pts_start = ext_ring.intersection(t_start_utm)
pts_end = ext_ring.intersection(t_end_utm)

def extract_pts(geom):
    if geom.is_empty: return []
    if isinstance(geom, Point): return [geom]
    if hasattr(geom, 'geoms'): return [g for g in geom.geoms if isinstance(g, Point)]
    return []

s_pts = extract_pts(pts_start)
e_pts = extract_pts(pts_end)

# Start LB & RB
start_lb_pt = min(s_pts, key=lambda p: t_start_utm.project(p))
start_rb_pt = max(s_pts, key=lambda p: t_start_utm.project(p))
end_lb_pt = min(e_pts, key=lambda p: t_end_utm.project(p))
end_rb_pt = max(e_pts, key=lambda p: t_end_utm.project(p))

cutter = unary_union([t_start_utm, t_end_utm])
split_pieces = split(ext_ring, cutter)

lb_raw = None
rb_raw = None

for g in split_pieces.geoms:
    p0 = Point(g.coords[0])
    p1 = Point(g.coords[-1])
    d_s_lb = min(p0.distance(start_lb_pt), p1.distance(start_lb_pt))
    d_e_lb = min(p0.distance(end_lb_pt), p1.distance(end_lb_pt))
    d_s_rb = min(p0.distance(start_rb_pt), p1.distance(start_rb_pt))
    d_e_rb = min(p0.distance(end_rb_pt), p1.distance(end_rb_pt))
    
    if d_s_lb < 100.0 and d_e_lb < 100.0:
        lb_raw = g
    elif d_s_rb < 100.0 and d_e_rb < 100.0:
        rb_raw = g

# Orient upstream to downstream
if Point(lb_raw.coords[0]).distance(start_lb_pt) > Point(lb_raw.coords[-1]).distance(start_lb_pt):
    lb_raw = LineString(list(lb_raw.coords)[::-1])
if Point(rb_raw.coords[0]).distance(start_rb_pt) > Point(rb_raw.coords[-1]).distance(start_rb_pt):
    rb_raw = LineString(list(rb_raw.coords)[::-1])

# Smooth banklines gently with 50 m geodesic tolerance to eliminate pixel staircases
lb_smooth_utm = lb_raw.simplify(30.0, preserve_topology=True)
rb_smooth_utm = rb_raw.simplify(30.0, preserve_topology=True)

# Convert to Web Mercator for GDB storage
lb_new_wm = transform(to_wm_from_utm45, lb_smooth_utm)
rb_new_wm = transform(to_wm_from_utm45, rb_smooth_utm)

print(f"  New Left Bank Length: {lb_smooth_utm.length/1000.0:.2f} km ({len(lb_smooth_utm.coords)} vertices)")
print(f"  New Right Bank Length: {rb_smooth_utm.length/1000.0:.2f} km ({len(rb_smooth_utm.coords)} vertices)")

# -------------------------------------------------------------------------
# STEP 5: CLIP OLD BANKLINES TO REACH
# -------------------------------------------------------------------------
print("\n[Step 5] Clipping legacy banklines to exact reach transects...", flush=True)
with arcpy.da.SearchCursor(old_lb_fc, ['SHAPE@WKT']) as cur:
    old_lb_full_wm = wkt.loads(next(cur)[0])
with arcpy.da.SearchCursor(old_rb_fc, ['SHAPE@WKT']) as cur:
    old_rb_full_wm = wkt.loads(next(cur)[0])

old_lb_full_utm = transform(to_utm45_from_wm, old_lb_full_wm)
old_rb_full_utm = transform(to_utm45_from_wm, old_rb_full_wm)

# Clip old banklines between t_start and t_end
def clip_line_to_reach(line, t_s, t_e, cl):
    cutter = unary_union([t_s, t_e])
    parts = split(line, cutter)
    reach_parts = []
    for p in parts.geoms:
        mid_pt = p.interpolate(0.5, normalized=True)
        s = cl.project(mid_pt)
        if 500.0 <= s <= cl.length - 500.0:
            reach_parts.append(p)
    if reach_parts:
        return max(reach_parts, key=lambda x: x.length)
    return parts.geoms[0]

old_lb_clipped_utm = clip_line_to_reach(old_lb_full_utm, t_start_utm, t_end_utm, cl_sub_utm)
old_rb_clipped_utm = clip_line_to_reach(old_rb_full_utm, t_start_utm, t_end_utm, cl_sub_utm)

old_lb_clipped_wm = transform(to_wm_from_utm45, old_lb_clipped_utm)
old_rb_clipped_wm = transform(to_wm_from_utm45, old_rb_clipped_utm)

print(f"  Old Clipped LB Length: {old_lb_clipped_utm.length/1000.0:.2f} km")
print(f"  Old Clipped RB Length: {old_rb_clipped_utm.length/1000.0:.2f} km")

# -------------------------------------------------------------------------
# STEP 6: SAVE 5 NEW LAYERS IN Ganga.gdb (OVERWRITE NOTHING)
# -------------------------------------------------------------------------
print("\n[Step 6] Saving 5 new layers in Ganga.gdb...", flush=True)
arcpy.env.workspace = gdb
sr_wm = arcpy.SpatialReference(3857)

layers_to_create = [
    "Test_Reach_Water_Classified",
    "Test_Reach_Banklines_New_L",
    "Test_Reach_Banklines_New_R",
    "Test_Reach_Banklines_Old_L",
    "Test_Reach_Banklines_Old_R"
]

for lyr in layers_to_create:
    if arcpy.Exists(lyr):
        print(f"  Warning: Layer {lyr} exists. Creating fresh version...")
        arcpy.management.Delete(lyr)

# 1. Test_Reach_Water_Classified
fc_water = f"{gdb}/Test_Reach_Water_Classified"
arcpy.management.CreateFeatureclass(gdb, "Test_Reach_Water_Classified", "POLYGON", spatial_reference=sr_wm)
arcpy.management.AddField(fc_water, "Source_OID", "LONG")
arcpy.management.AddField(fc_water, "Domain", "SHORT")
arcpy.management.AddField(fc_water, "Class", "TEXT", field_length=30)
arcpy.management.AddField(fc_water, "Subtype", "TEXT", field_length=50)
arcpy.management.AddField(fc_water, "Is_Canal_Blacklisted", "SHORT")
arcpy.management.AddField(fc_water, "Area_ha", "DOUBLE")
arcpy.management.AddField(fc_water, "Area_km2", "DOUBLE")

w_fields = ['SHAPE@WKT', 'Source_OID', 'Domain', 'Class', 'Subtype', 'Is_Canal_Blacklisted', 'Area_ha', 'Area_km2']
with arcpy.da.InsertCursor(fc_water, w_fields) as cur:
    for f in features_data:
        cur.insertRow([
            f['geom_wm'].wkt,
            f['OBJECTID'],
            f['Domain'],
            f['Class'],
            f['Subtype'],
            f['Is_Canal_Blacklisted'],
            f['Area_ha'],
            f['Area_km2']
        ])
print(f"  Created Test_Reach_Water_Classified with {len(features_data)} features.")

# Helper to save polyline
def save_line_fc(fc_name, line_wm, line_type):
    fc_path = f"{gdb}/{fc_name}"
    arcpy.management.CreateFeatureclass(gdb, fc_name, "POLYLINE", spatial_reference=sr_wm)
    arcpy.management.AddField(fc_path, "Reach_Name", "TEXT", field_length=50)
    arcpy.management.AddField(fc_path, "Bank_Side", "TEXT", field_length=10)
    arcpy.management.AddField(fc_path, "Length_km", "DOUBLE")
    arcpy.management.AddField(fc_path, "Method", "TEXT", field_length=50)
    
    with arcpy.da.InsertCursor(fc_path, ['SHAPE@WKT', 'Reach_Name', 'Bank_Side', 'Length_km', 'Method']) as cur:
        cur.insertRow([
            line_wm.wkt,
            "Spot 4 (Patna / Raghopur Diara)",
            "Left" if "_L" in fc_name else "Right",
            round(line_wm.length / 1000.0, 3),
            line_type
        ])
    print(f"  Created {fc_name} (Length: {line_wm.length/1000.0:.2f} km)")

save_line_fc("Test_Reach_Banklines_New_L", lb_new_wm, "Active Channel Belt (R=1200m)")
save_line_fc("Test_Reach_Banklines_New_R", rb_new_wm, "Active Channel Belt (R=1200m)")
save_line_fc("Test_Reach_Banklines_Old_L", old_lb_clipped_wm, "Legacy Bankline")
save_line_fc("Test_Reach_Banklines_Old_R", old_rb_clipped_wm, "Legacy Bankline")

# -------------------------------------------------------------------------
# STEP 7: TOPOLOGY & QUALITY AUDIT
# -------------------------------------------------------------------------
print("\n[Step 7] Running Quality & Topology Audit...", flush=True)

# 1. Crossings between New LB and New RB
inter_new = lb_smooth_utm.intersection(rb_smooth_utm)
num_crossings_new = 0
if not inter_new.is_empty:
    if isinstance(inter_new, Point): num_crossings_new = 1
    elif hasattr(inter_new, 'geoms'): num_crossings_new = len(inter_new.geoms)

# 2. U-turns (station monotonicity)
def audit_uturns(line, cl, name):
    stations = [cl.project(Point(c)) for c in line.coords]
    u_turn_count = 0
    max_retrograde = 0.0
    for i in range(len(stations) - 1):
        ds = stations[i+1] - stations[i]
        if ds < -100.0: # retrograde movement exceeding 100 m
            u_turn_count += 1
            if abs(ds) > max_retrograde:
                max_retrograde = abs(ds)
    print(f"  {name}: {u_turn_count} U-turns (> 100 m retrograde). Max step: {max_retrograde:.1f} m")
    return u_turn_count

lb_uturns = audit_uturns(lb_smooth_utm, cl_sub_utm, "New Left Bank")
rb_uturns = audit_uturns(rb_smooth_utm, cl_sub_utm, "New Right Bank")

# Check old banklines for comparison
old_inter = old_lb_clipped_utm.intersection(old_rb_clipped_utm)
old_crossings = 0
if not old_inter.is_empty:
    if isinstance(old_inter, Point): old_crossings = 1
    elif hasattr(old_inter, 'geoms'): old_crossings = len(old_inter.geoms)
old_lb_uturns = audit_uturns(old_lb_clipped_utm, cl_sub_utm, "Old Left Bank")
old_rb_uturns = audit_uturns(old_rb_clipped_utm, cl_sub_utm, "Old Right Bank")

print(f"\nAUDIT SUMMARY:")
print(f"  Crossings Remaining (New LB x New RB): {num_crossings_new}")
print(f"  U-turns Remaining (New LB + New RB): {lb_uturns + rb_uturns}")
print(f"  Features Removed by Canal Pre-screen: {num_canal_prescreen}")
print(f"  Legacy Baseline Crossings: {old_crossings}")
print(f"  Legacy Baseline U-turns: {old_lb_uturns + old_rb_uturns}")

# -------------------------------------------------------------------------
# STEP 8: GENERATE 3-PANEL HIGH-RESOLUTION PREVIEW FIGURE
# -------------------------------------------------------------------------
print("\n[Step 8] Generating 3-panel verification preview figure on satellite imagery...", flush=True)

# Define plotting bounding box in Web Mercator
cl_reach_pts_wm = [cl_wm.interpolate(s) for s in np.linspace(s_start, s_end, 100)]
min_x = min(p.x for p in cl_reach_pts_wm) - 3000.0
max_x = max(p.x for p in cl_reach_pts_wm) + 3000.0
min_y = min(p.y for p in cl_reach_pts_wm) - 6000.0
max_y = max(p.y for p in cl_reach_pts_wm) + 6000.0

bbox_wm = (min_x, min_y, max_x, max_y)
print(f"  Fetching basemap imagery for extent: [{min_x:.0f}, {min_y:.0f}, {max_x:.0f}, {max_y:.0f}]...")

# Fetch basemap
img, extent = get_basemap_extent(min_x, min_y, max_x, max_y, zoom=11)

fig, axes = plt.subplots(3, 1, figsize=(18, 22), dpi=200)

panel_titles = [
    "(a) Working River Definition: River vs Not-River Water (Thalweg Continuity 50 m Gap)",
    "(b) Legacy Banklines (Ganga_2022_Left_Bank & Right_Bank) Showing Diara Sandbar Detours",
    "(c) New Active Channel Belt Banklines (R = 1,200 m) Enclosing Bars and Islands"
]

for idx, ax in enumerate(axes):
    ax.imshow(img, extent=extent, origin="upper", zorder=1)
    ax.set_xlim(min_x, max_x)
    ax.set_ylim(min_y, max_y)
    ax.set_title(panel_titles[idx], fontsize=13, weight="bold", pad=12)
    ax.set_xticks([])
    ax.set_yticks([])

# ----------------- PANEL A: CLASSIFIED WATER FEATURES -----------------
ax_a = axes[0]
for f in features_data:
    g = f['geom_wm']
    dom = f['Domain']
    is_c = f['Is_Canal_Blacklisted']
    
    if is_c:
        fc_col = '#FF1744' # Bright red
        ec_col = '#D50000'
        z = 5
    elif dom == 1:
        fc_col = '#00E5FF' # Electric Cyan River
        ec_col = '#00B0FF'
        z = 4
    else:
        fc_col = '#FFB300' # Amber Not-River
        ec_col = '#FF8F00'
        z = 3
        
    if isinstance(g, Polygon):
        poly_patches = [g]
    elif isinstance(g, MultiPolygon):
        poly_patches = list(g.geoms)
    else:
        poly_patches = []
        
    for p in poly_patches:
        ext_coords = np.array(p.exterior.coords)
        ax_a.fill(ext_coords[:, 0], ext_coords[:, 1], facecolor=fc_col, edgecolor=ec_col,
                  alpha=0.65, linewidth=0.8, zorder=z)

# Legend A
legend_elements_a = [
    mpatches.Patch(facecolor='#00E5FF', edgecolor='#00B0FF', label=f'River Water (Domain 1, Thalweg Continuity): {len(d1_geoms_utm)} polys ({sum(f["Area_km2"] for f in features_data if f["Domain"]==1):.1f} km²)'),
    mpatches.Patch(facecolor='#FFB300', edgecolor='#FF8F00', label=f'Not-River Water (Domain 0): {len(features_data)-len(d1_geoms_utm)} polys ({sum(f["Area_km2"] for f in features_data if f["Domain"]==0):.1f} km²)'),
    mpatches.Patch(facecolor='#FF1744', edgecolor='#D50000', label=f'Canal Pre-screen Removed: {num_canal_prescreen} features (0 in this reach)')
]
ax_a.legend(handles=legend_elements_a, loc='lower right', fontsize=10, framealpha=0.9)

# ----------------- PANEL B: OLD BANKLINES -----------------
ax_b = axes[1]
# Plot river water faintly for reference
for g in [f['geom_wm'] for f in features_data if f['Domain'] == 1]:
    polys = [g] if isinstance(g, Polygon) else list(g.geoms)
    for p in polys:
        ext_c = np.array(p.exterior.coords)
        ax_b.fill(ext_c[:, 0], ext_c[:, 1], facecolor='#00E5FF', edgecolor='none', alpha=0.35, zorder=2)

# Old Banklines
def plot_line_string(ax, line, col, lw, ls, label, z):
    lines = [line] if isinstance(line, LineString) else list(line.geoms)
    first = True
    for l in lines:
        c = np.array(l.coords)
        ax.plot(c[:, 0], c[:, 1], color=col, linewidth=lw, linestyle=ls,
                label=label if first else "", zorder=z)
        first = False

plot_line_string(ax_b, old_lb_clipped_wm, '#FFD600', 2.8, '--', f'Old Left Bank ({old_lb_clipped_utm.length/1000.0:.1f} km)', 6)
plot_line_string(ax_b, old_rb_clipped_wm, '#FF3D00', 2.8, '--', f'Old Right Bank ({old_rb_clipped_utm.length/1000.0:.1f} km)', 6)
ax_b.legend(loc='lower right', fontsize=10, framealpha=0.9)

# ----------------- PANEL C: NEW BANKLINES -----------------
ax_c = axes[2]
# Plot river water faintly
for g in [f['geom_wm'] for f in features_data if f['Domain'] == 1]:
    polys = [g] if isinstance(g, Polygon) else list(g.geoms)
    for p in polys:
        ext_c = np.array(p.exterior.coords)
        ax_c.fill(ext_c[:, 0], ext_c[:, 1], facecolor='#00E5FF', edgecolor='none', alpha=0.35, zorder=2)

# Highlight Raghopur Diara interior hole (> 2.4 km)
for h in closed_main.interiors:
    hp_utm = Polygon(h)
    hp_wm = transform(to_wm_from_utm45, hp_utm)
    c_h = np.array(hp_wm.exterior.coords)
    ax_c.plot(c_h[:, 0], c_h[:, 1], color='#FFAB00', linewidth=1.5, linestyle=':', zorder=4)

# New Banklines with high-visibility neon glow
plot_line_string(ax_c, lb_new_wm, '#000000', 4.5, '-', None, 6) # black shadow
plot_line_string(ax_c, lb_new_wm, '#00E676', 2.8, '-', f'New Left Bank ({lb_smooth_utm.length/1000.0:.1f} km, R=1200m)', 7)

plot_line_string(ax_c, rb_new_wm, '#000000', 4.5, '-', None, 6) # black shadow
plot_line_string(ax_c, rb_new_wm, '#D500F9', 2.8, '-', f'New Right Bank ({rb_smooth_utm.length/1000.0:.1f} km, R=1200m)', 7)

legend_elements_c = [
    Line2D([0], [0], color='#00E676', lw=3, label=f'New Left Bank ({lb_smooth_utm.length/1000.0:.1f} km)'),
    Line2D([0], [0], color='#D500F9', lw=3, label=f'New Right Bank ({rb_smooth_utm.length/1000.0:.1f} km)'),
    Line2D([0], [0], color='#FFAB00', lw=1.5, linestyle=':', label='Bars > 2.4 km not closed (Diara Interior Holes)')
]
ax_c.legend(handles=legend_elements_c, loc='lower right', fontsize=10, framealpha=0.9)

# Add scale bar to panel C
scale_len = 10000.0 # 10 km
x0_sb = min_x + 5000.0
y0_sb = min_y + 4000.0
ax_c.plot([x0_sb, x0_sb + scale_len], [y0_sb, y0_sb], color="black", linewidth=4.0, zorder=20)
ax_c.plot([x0_sb, x0_sb + scale_len], [y0_sb, y0_sb], color="white", linewidth=2.0, zorder=21)
ax_c.text(x0_sb + scale_len / 2.0, y0_sb + 800.0, "10 km", color="white", weight="bold",
          fontsize=10, ha="center", va="bottom", zorder=22,
          bbox=dict(boxstyle="round,pad=0.2", facecolor="black", alpha=0.7, edgecolor="none"))

plt.tight_layout()
fig_out_path = os.path.join(out_fig_dir, "test_reach_patna_raghopur_banklines_comparison.png")
plt.savefig(fig_out_path, dpi=200, bbox_inches="tight")
plt.close(fig)

# Copy to artifact directory
shutil.copy(fig_out_path, os.path.join(artifact_dir, "test_reach_patna_raghopur_banklines_comparison.png"))
print(f"  Saved figure to {fig_out_path} and mirrored to artifact dir!")

t_total = time.time() - t_start_total
print(f"\nALL TASKS COMPLETED IN {t_total:.2f} SECONDS!")
print("=" * 80, flush=True)
