# -*- coding: utf-8 -*-
"""
execute_test_reaches_A_and_B.py

Executes the frozen bankline extraction pipeline on two additional test reaches (~50 km each):
- Reach A: Zamania / Ghazipur (Spot 5, Stations 1,205.0 km to 1,255.0 km, UTM Zone 44N)
- Reach B: Canal-rich single-thread reach (Kachhla Bridge to Fatehgarh, Stations 430.0 km to 480.0 km, UTM Zone 44N)

FROZEN CONFIGURATION (Strictly identical to Reach 1, no retuning):
- River Definition: Thalweg-continuity classification (50 m gap)
- Canal Pre-screen: Aspect > 8.0, Width < 120 m, Width CV <= 0.35, Barrage cutoffs
- Metric CRS: UTM Zone 44N (EPSG:32644)
- Closing Radius: R = 1,200 m (disk structuring element, gap bridging 2R = 2,400 m)
- Simplification: 30 m topological tolerance
- Bankline Slicing: Normal cutting transects T_start and T_end (half-width 15 km)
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
utm44 = pyproj.CRS("EPSG:32644")

to_wgs84 = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform
to_wm = pyproj.Transformer.from_crs(wgs84, wm, always_xy=True).transform
to_utm44_from_wm = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_wm_from_utm44 = pyproj.Transformer.from_crs(utm44, wm, always_xy=True).transform

# 1. Load Centerline
with arcpy.da.SearchCursor(centerline_fc, ['SHAPE@WKT']) as cur:
    cl_wm = wkt.loads(next(cur)[0])
if hasattr(cl_wm, 'geoms'):
    cl_wm = LineString([c for g in cl_wm.geoms for c in g.coords])

# Load Thalweg-Continuity classification table
df_comp = pd.read_csv('outputs/tables/thalweg_continuity_vs_800m_baseline_full_comparison.csv')

# Load full old banklines
with arcpy.da.SearchCursor(old_lb_fc, ['SHAPE@WKT']) as cur:
    old_lb_full_wm = wkt.loads(next(cur)[0])
with arcpy.da.SearchCursor(old_rb_fc, ['SHAPE@WKT']) as cur:
    old_rb_full_wm = wkt.loads(next(cur)[0])

old_lb_full_utm44 = transform(to_utm44_from_wm, old_lb_full_wm)
old_rb_full_utm44 = transform(to_utm44_from_wm, old_rb_full_wm)

def get_transect_utm44(cl, s, half_w=15000.0):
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
    p_l_utm = transform(to_utm44_from_wm, p_left_wm)
    p_r_utm = transform(to_utm44_from_wm, p_right_wm)
    return LineString([p_l_utm, p_r_utm])

def clip_line_to_reach(line, t_s, t_e, s_min, s_max):
    cutter = unary_union([t_s, t_e])
    parts = split(line, cutter)
    reach_parts = []
    for p in parts.geoms:
        mid_pt = p.interpolate(0.5, normalized=True)
        mid_wm = transform(to_wm_from_utm44, mid_pt)
        s = cl_wm.project(mid_wm)
        if s_min - 500.0 <= s <= s_max + 500.0:
            reach_parts.append(p)
    if reach_parts:
        return max(reach_parts, key=lambda x: x.length)
    return parts.geoms[0]

def run_reach_pipeline(reach_id, reach_name, s_start, s_end, fig_filename, zoom_level=12):
    print("=" * 80)
    print(f"PROCESSING {reach_name} ({reach_id}): Station {s_start/1000.0:.1f} to {s_end/1000.0:.1f} km")
    print("=" * 80, flush=True)
    t0 = time.time()
    
    # Normal transects
    t_start_utm = get_transect_utm44(cl_wm, s_start, 15000.0)
    t_end_utm = get_transect_utm44(cl_wm, s_end, 15000.0)
    
    # Centerline subline
    cl_sub_pts = [transform(to_utm44_from_wm, cl_wm.interpolate(s)) for s in np.linspace(s_start, s_end, 300)]
    cl_sub_utm = LineString(cl_sub_pts)
    
    # Bounding box in UTM44 and WGS84
    min_x_utm = min(p.x for p in cl_sub_pts) - 14000.0
    max_x_utm = max(p.x for p in cl_sub_pts) + 14000.0
    min_y_utm = min(p.y for p in cl_sub_pts) - 14000.0
    max_y_utm = max(p.y for p in cl_sub_pts) + 14000.0
    reach_bbox_utm = box(min_x_utm, min_y_utm, max_x_utm, max_y_utm)
    
    # Get geographic bounds for query
    p_bl = transform(to_wm_from_utm44, Point(min_x_utm, min_y_utm))
    p_tr = transform(to_wm_from_utm44, Point(max_x_utm, max_y_utm))
    lon_min, lat_min = to_wgs84(p_bl.x, p_bl.y)
    lon_max, lat_max = to_wgs84(p_tr.x, p_tr.y)
    
    print(f"  Geographic Bounds: Lon [{lon_min:.4f}, {lon_max:.4f}], Lat [{lat_min:.4f}, {lat_max:.4f}]", flush=True)
    
    # Load candidate raw water polygons
    raw_geoms_utm = {}
    raw_geoms_wm = {}
    fields = ['OBJECTID', 'SHAPE@WKT']
    with arcpy.da.SearchCursor(raw_fc, fields) as cur:
        for row in cur:
            oid = row[0]
            g_wm = wkt.loads(row[1])
            c = g_wm.centroid
            lon, lat = to_wgs84(c.x, c.y)
            if (min(lon_min, lon_max) - 0.05 <= lon <= max(lon_min, lon_max) + 0.05 and
                min(lat_min, lat_max) - 0.05 <= lat <= max(lat_min, lat_max) + 0.05):
                g_utm = transform(to_utm44_from_wm, g_wm)
                if g_utm.intersects(reach_bbox_utm):
                    raw_geoms_utm[oid] = g_utm
                    raw_geoms_wm[oid] = g_wm
                    
    print(f"  Loaded {len(raw_geoms_utm)} candidate water features in reach envelope.")
    
    features_data = []
    d1_geoms_utm = []
    num_canal_prescreen = 0
    
    for oid, g_utm in raw_geoms_utm.items():
        match = df_comp[df_comp['source_oids'].astype(str).str.contains(rf'\b{oid}\b', regex=True)]
        if not match.empty:
            r = match.iloc[0]
            domain = int(r['thalweg_50m_domain'])
            subclass = str(r['thalweg_50m_class'])
            subtype = str(r['thalweg_50m_subtype'])
            is_canal = bool(r['is_canal_blacklisted'])
        else:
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
    
    # Construct Active Channel Belt (R = 1,200 m)
    d1_union = unary_union(d1_geoms_utm)
    R = 1200.0
    closed = d1_union.buffer(R, resolution=16).buffer(-R, resolution=16)
    closed_main = max(closed.geoms, key=lambda g: g.area) if isinstance(closed, MultiPolygon) else closed
    
    print(f"  Closed Active Channel Belt Area: {closed_main.area / 1e6:.2f} km2")
    print(f"  Interior Holes (Bars/Islands > 2.4 km not closed): {len(closed_main.interiors)}")
    
    # Slicing and Extracting Banklines
    ext_ring = LineString(closed_main.exterior.coords)
    s_pts = ext_ring.intersection(t_start_utm)
    e_pts = ext_ring.intersection(t_end_utm)
    
    def extract_pts(geom):
        if geom.is_empty: return []
        if isinstance(geom, Point): return [geom]
        if hasattr(geom, 'geoms'): return [g for g in geom.geoms if isinstance(g, Point)]
        return []

    start_list = extract_pts(s_pts)
    end_list = extract_pts(e_pts)
    
    cutter = unary_union([t_start_utm, t_end_utm])
    split_pieces = split(ext_ring, cutter)
    
    is_start = lambda pt: any(pt.distance(sp) < 2.0 for sp in start_list)
    is_end = lambda pt: any(pt.distance(ep) < 2.0 for ep in end_list)
    
    connecting_pieces = []
    for g in split_pieces.geoms:
        p0 = Point(g.coords[0])
        p1 = Point(g.coords[-1])
        if (is_start(p0) and is_end(p1)) or (is_start(p1) and is_end(p0)):
            connecting_pieces.append(g)
            
    def get_start_proj(g):
        p0 = Point(g.coords[0])
        p1 = Point(g.coords[-1])
        start_pt = p0 if is_start(p0) else p1
        return t_start_utm.project(start_pt)
        
    connecting_pieces.sort(key=get_start_proj)
    lb_raw = connecting_pieces[0] # Smaller project dist on t_start = Left Bank
    rb_raw = connecting_pieces[-1] # Larger project dist on t_start = Right Bank
    
    # Orient upstream to downstream (from start to end)
    def orient_upstream(g):
        p0 = Point(g.coords[0])
        if not is_start(p0):
            return LineString(list(g.coords)[::-1])
        return g
        
    lb_raw = orient_upstream(lb_raw)
    rb_raw = orient_upstream(rb_raw)
        
    lb_smooth_utm = lb_raw.simplify(30.0, preserve_topology=True)
    rb_smooth_utm = rb_raw.simplify(30.0, preserve_topology=True)
    
    lb_new_wm = transform(to_wm_from_utm44, lb_smooth_utm)
    rb_new_wm = transform(to_wm_from_utm44, rb_smooth_utm)
    
    print(f"  New Left Bank Length: {lb_smooth_utm.length/1000.0:.2f} km")
    print(f"  New Right Bank Length: {rb_smooth_utm.length/1000.0:.2f} km")
    
    # Clip old banklines
    old_lb_clipped_utm = clip_line_to_reach(old_lb_full_utm44, t_start_utm, t_end_utm, s_start, s_end)
    old_rb_clipped_utm = clip_line_to_reach(old_rb_full_utm44, t_start_utm, t_end_utm, s_start, s_end)
    
    old_lb_clipped_wm = transform(to_wm_from_utm44, old_lb_clipped_utm)
    old_rb_clipped_wm = transform(to_wm_from_utm44, old_rb_clipped_utm)
    
    print(f"  Old Clipped LB Length: {old_lb_clipped_utm.length/1000.0:.2f} km")
    print(f"  Old Clipped RB Length: {old_rb_clipped_utm.length/1000.0:.2f} km")
    
    # Save 5 layers to Ganga.gdb
    arcpy.env.workspace = gdb
    sr_wm = arcpy.SpatialReference(3857)
    
    fc_water_name = f"Test_{reach_id}_Water_Classified"
    fc_lb_new_name = f"Test_{reach_id}_Banklines_New_L"
    fc_rb_new_name = f"Test_{reach_id}_Banklines_New_R"
    fc_lb_old_name = f"Test_{reach_id}_Banklines_Old_L"
    fc_rb_old_name = f"Test_{reach_id}_Banklines_Old_R"
    
    for lyr in [fc_water_name, fc_lb_new_name, fc_rb_new_name, fc_lb_old_name, fc_rb_old_name]:
        if arcpy.Exists(lyr): arcpy.management.Delete(lyr)
        
    fc_water_path = f"{gdb}/{fc_water_name}"
    arcpy.management.CreateFeatureclass(gdb, fc_water_name, "POLYGON", spatial_reference=sr_wm)
    arcpy.management.AddField(fc_water_path, "Source_OID", "LONG")
    arcpy.management.AddField(fc_water_path, "Domain", "SHORT")
    arcpy.management.AddField(fc_water_path, "Class", "TEXT", field_length=30)
    arcpy.management.AddField(fc_water_path, "Subtype", "TEXT", field_length=50)
    arcpy.management.AddField(fc_water_path, "Is_Canal_Blacklisted", "SHORT")
    arcpy.management.AddField(fc_water_path, "Area_ha", "DOUBLE")
    arcpy.management.AddField(fc_water_path, "Area_km2", "DOUBLE")
    
    w_fields = ['SHAPE@WKT', 'Source_OID', 'Domain', 'Class', 'Subtype', 'Is_Canal_Blacklisted', 'Area_ha', 'Area_km2']
    with arcpy.da.InsertCursor(fc_water_path, w_fields) as cur:
        for f in features_data:
            cur.insertRow([f['geom_wm'].wkt, f['OBJECTID'], f['Domain'], f['Class'], f['Subtype'], f['Is_Canal_Blacklisted'], f['Area_ha'], f['Area_km2']])
            
    def save_line_fc(fc_name, line_wm, line_type):
        fc_p = f"{gdb}/{fc_name}"
        arcpy.management.CreateFeatureclass(gdb, fc_name, "POLYLINE", spatial_reference=sr_wm)
        arcpy.management.AddField(fc_p, "Reach_Name", "TEXT", field_length=50)
        arcpy.management.AddField(fc_p, "Bank_Side", "TEXT", field_length=10)
        arcpy.management.AddField(fc_p, "Length_km", "DOUBLE")
        arcpy.management.AddField(fc_p, "Method", "TEXT", field_length=50)
        with arcpy.da.InsertCursor(fc_p, ['SHAPE@WKT', 'Reach_Name', 'Bank_Side', 'Length_km', 'Method']) as cur:
            cur.insertRow([line_wm.wkt, reach_name, "Left" if "_L" in fc_name else "Right", round(line_wm.length/1000.0, 3), line_type])

    save_line_fc(fc_lb_new_name, lb_new_wm, "Active Channel Belt (R=1200m)")
    save_line_fc(fc_rb_new_name, rb_new_wm, "Active Channel Belt (R=1200m)")
    save_line_fc(fc_lb_old_name, old_lb_clipped_wm, "Legacy Bankline")
    save_line_fc(fc_rb_old_name, old_rb_clipped_wm, "Legacy Bankline")
    print(f"  Saved 5 feature classes to Ganga.gdb successfully.")
    
    # Audit Topology
    inter_new = lb_smooth_utm.intersection(rb_smooth_utm)
    num_crossings = 0 if inter_new.is_empty else (1 if isinstance(inter_new, Point) else len(inter_new.geoms))
    
    def audit_uturns(line, cl, name):
        stations = [cl.project(Point(c)) for c in line.coords]
        u_turns = 0
        max_ret = 0.0
        for i in range(len(stations) - 1):
            ds = stations[i+1] - stations[i]
            if ds < -100.0:
                u_turns += 1
                if abs(ds) > max_ret: max_ret = abs(ds)
        return u_turns, max_ret

    lb_uturns, lb_max_ret = audit_uturns(lb_smooth_utm, cl_sub_utm, "New LB")
    rb_uturns, rb_max_ret = audit_uturns(rb_smooth_utm, cl_sub_utm, "New RB")
    
    # Generate 3-panel Figure
    cl_reach_pts_wm = [cl_wm.interpolate(s) for s in np.linspace(s_start, s_end, 100)]
    min_x = min(p.x for p in cl_reach_pts_wm) - 3500.0
    max_x = max(p.x for p in cl_reach_pts_wm) + 3500.0
    min_y = min(p.y for p in cl_reach_pts_wm) - 5500.0
    max_y = max(p.y for p in cl_reach_pts_wm) + 5500.0
    
    print(f"  Fetching basemap imagery for {reach_name}...")
    img, extent = get_basemap_extent(min_x, min_y, max_x, max_y, zoom=zoom_level)
    
    fig, axes = plt.subplots(3, 1, figsize=(18, 22), dpi=200)
    titles = [
        f"{reach_name} - (a) River vs Not-River Water (Thalweg Continuity 50 m Gap)",
        f"{reach_name} - (b) Legacy Banklines (Ganga_2022_Left_Bank & Right_Bank)",
        f"{reach_name} - (c) New Active Channel Belt Banklines (R = 1,200 m) on Imagery"
    ]
    
    for idx, ax in enumerate(axes):
        ax.imshow(img, extent=extent, origin="upper", zorder=1)
        ax.set_xlim(min_x, max_x)
        ax.set_ylim(min_y, max_y)
        ax.set_title(titles[idx], fontsize=13, weight="bold", pad=12)
        ax.set_xticks([])
        ax.set_yticks([])
        
    # Panel A: Water features
    ax_a = axes[0]
    for f in features_data:
        g = f['geom_wm']
        dom = f['Domain']
        is_c = f['Is_Canal_Blacklisted']
        fc_col = '#FF1744' if is_c else ('#00E5FF' if dom == 1 else '#FFB300')
        ec_col = '#D50000' if is_c else ('#00B0FF' if dom == 1 else '#FF8F00')
        z = 5 if is_c else (4 if dom == 1 else 3)
        polys = [g] if isinstance(g, Polygon) else list(g.geoms)
        for p in polys:
            ext_c = np.array(p.exterior.coords)
            ax_a.fill(ext_c[:, 0], ext_c[:, 1], facecolor=fc_col, edgecolor=ec_col, alpha=0.65, linewidth=0.8, zorder=z)
            
    leg_a = [
        mpatches.Patch(facecolor='#00E5FF', edgecolor='#00B0FF', label=f'River Water (Domain 1): {len(d1_geoms_utm)} polys ({sum(f["Area_km2"] for f in features_data if f["Domain"]==1):.1f} km²)'),
        mpatches.Patch(facecolor='#FFB300', edgecolor='#FF8F00', label=f'Not-River Water (Domain 0): {len(features_data)-len(d1_geoms_utm)} polys ({sum(f["Area_km2"] for f in features_data if f["Domain"]==0):.1f} km²)'),
        mpatches.Patch(facecolor='#FF1744', edgecolor='#D50000', label=f'Canal Pre-screen Removed: {num_canal_prescreen} features')
    ]
    ax_a.legend(handles=leg_a, loc='lower right', fontsize=10, framealpha=0.9)
    
    # Panel B: Old Banklines
    ax_b = axes[1]
    for g in [f['geom_wm'] for f in features_data if f['Domain'] == 1]:
        polys = [g] if isinstance(g, Polygon) else list(g.geoms)
        for p in polys:
            ext_c = np.array(p.exterior.coords)
            ax_b.fill(ext_c[:, 0], ext_c[:, 1], facecolor='#00E5FF', edgecolor='none', alpha=0.35, zorder=2)
            
    def plot_ls(ax, line, col, lw, ls, label, z):
        lines = [line] if isinstance(line, LineString) else list(line.geoms)
        first = True
        for l in lines:
            c = np.array(l.coords)
            ax.plot(c[:, 0], c[:, 1], color=col, linewidth=lw, linestyle=ls, label=label if first else "", zorder=z)
            first = False

    plot_ls(ax_b, old_lb_clipped_wm, '#FFD600', 2.8, '--', f'Old Left Bank ({old_lb_clipped_utm.length/1000.0:.1f} km)', 6)
    plot_ls(ax_b, old_rb_clipped_wm, '#FF3D00', 2.8, '--', f'Old Right Bank ({old_rb_clipped_utm.length/1000.0:.1f} km)', 6)
    ax_b.legend(loc='lower right', fontsize=10, framealpha=0.9)
    
    # Panel C: New Banklines
    ax_c = axes[2]
    for g in [f['geom_wm'] for f in features_data if f['Domain'] == 1]:
        polys = [g] if isinstance(g, Polygon) else list(g.geoms)
        for p in polys:
            ext_c = np.array(p.exterior.coords)
            ax_c.fill(ext_c[:, 0], ext_c[:, 1], facecolor='#00E5FF', edgecolor='none', alpha=0.35, zorder=2)
            
    for h in closed_main.interiors:
        hp_utm = Polygon(h)
        hp_wm = transform(to_wm_from_utm44, hp_utm)
        c_h = np.array(hp_wm.exterior.coords)
        ax_c.plot(c_h[:, 0], c_h[:, 1], color='#FFAB00', linewidth=1.5, linestyle=':', zorder=4)
        
    plot_ls(ax_c, lb_new_wm, '#000000', 4.5, '-', None, 6) # shadow
    plot_ls(ax_c, lb_new_wm, '#00E676', 2.8, '-', f'New Left Bank ({lb_smooth_utm.length/1000.0:.1f} km)', 7)
    plot_ls(ax_c, rb_new_wm, '#000000', 4.5, '-', None, 6) # shadow
    plot_ls(ax_c, rb_new_wm, '#D500F9', 2.8, '-', f'New Right Bank ({rb_smooth_utm.length/1000.0:.1f} km)', 7)
    
    leg_c = [
        Line2D([0], [0], color='#00E676', lw=3, label=f'New Left Bank ({lb_smooth_utm.length/1000.0:.1f} km)'),
        Line2D([0], [0], color='#D500F9', lw=3, label=f'New Right Bank ({rb_smooth_utm.length/1000.0:.1f} km)'),
        Line2D([0], [0], color='#FFAB00', lw=1.5, linestyle=':', label='Bars > 2.4 km not closed (Interior Holes)')
    ]
    ax_c.legend(handles=leg_c, loc='lower right', fontsize=10, framealpha=0.9)
    
    # Scale bar
    sbar_len = 10000.0
    x0_sb = min_x + 5000.0
    y0_sb = min_y + 4000.0
    ax_c.plot([x0_sb, x0_sb + sbar_len], [y0_sb, y0_sb], color="black", linewidth=4.0, zorder=20)
    ax_c.plot([x0_sb, x0_sb + sbar_len], [y0_sb, y0_sb], color="white", linewidth=2.0, zorder=21)
    ax_c.text(x0_sb + sbar_len/2.0, y0_sb + 800.0, "10 km", color="white", weight="bold",
              fontsize=10, ha="center", va="bottom", zorder=22,
              bbox=dict(boxstyle="round,pad=0.2", facecolor="black", alpha=0.7, edgecolor="none"))
              
    plt.tight_layout()
    fig_path = os.path.join(out_fig_dir, fig_filename)
    plt.savefig(fig_path, dpi=200, bbox_inches="tight")
    plt.close(fig)
    shutil.copy(fig_path, os.path.join(artifact_dir, fig_filename))
    print(f"  Saved figure to {fig_path} and mirrored to artifact dir!")
    
    run_time = time.time() - t0
    print(f"  {reach_name} completed in {run_time:.2f} seconds.")
    print(f"  Topology Summary: Crossings = {num_crossings}, LB U-turns = {lb_uturns}, RB U-turns = {rb_uturns}, Total U-turns = {lb_uturns + rb_uturns}")
    
    return {
        'reach_id': reach_id,
        'reach_name': reach_name,
        'run_time_s': round(run_time, 2),
        'crossings': num_crossings,
        'u_turns': lb_uturns + rb_uturns,
        'lb_uturns': lb_uturns,
        'rb_uturns': rb_uturns,
        'canal_prescreen_removed': num_canal_prescreen,
        'num_d1_features': len(d1_geoms_utm),
        'num_d0_features': len(features_data) - len(d1_geoms_utm),
        'd1_area_km2': round(sum(f['Area_km2'] for f in features_data if f['Domain']==1), 2),
        'd0_area_km2': round(sum(f['Area_km2'] for f in features_data if f['Domain']==0), 2),
        'lb_length_km': round(lb_smooth_utm.length / 1000.0, 2),
        'rb_length_km': round(rb_smooth_utm.length / 1000.0, 2),
        'num_holes_gt2400m': len(closed_main.interiors)
    }

# -------------------------------------------------------------------------
if __name__ == '__main__':
    # -------------------------------------------------------------------------
    # RUN REACH A: Zamania / Ghazipur (Spot 5)
    # -------------------------------------------------------------------------
    # Spot 5 is at 1,229.90 km. Station window: 1,205.0 km to 1,255.0 km
    res_A = run_reach_pipeline(
        reach_id="ReachA",
        reach_name="Spot 5: Zamania / Ghazipur",
        s_start=1205000.0,
        s_end=1255000.0,
        fig_filename="test_reachA_zamania_ghazipur_banklines_comparison.png",
        zoom_level=12
    )

    # -------------------------------------------------------------------------
    # RUN REACH B: Kachhla Bridge to Fatehgarh (Stations 430.0 km to 480.0 km)
    # -------------------------------------------------------------------------
    res_B = run_reach_pipeline(
        reach_id="ReachB",
        reach_name="Kachhla Bridge to Fatehgarh Reach",
        s_start=430000.0,
        s_end=480000.0,
        fig_filename="test_reachB_kachhla_fatehgarh_banklines_comparison.png",
        zoom_level=12
    )

    print("\n" + "=" * 80)
    print("ALL REACHES COMPLETED SUCCESSFULLY!")
    print("=" * 80)
    print("REACH A METRICS:", res_A)
    print("REACH B METRICS:", res_B)
