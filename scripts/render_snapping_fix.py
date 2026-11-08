import arcpy
import shapely
from shapely import wkt
from shapely.geometry import box, Point, LineString, MultiLineString, Polygon, MultiPolygon
from shapely.strtree import STRtree
from shapely.ops import nearest_points
import matplotlib.pyplot as plt
import os
import numpy as np
import math

gdb_inter = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb'
gdb_ganga = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'
sr_wgs84 = arcpy.SpatialReference(4326)
sr_web = arcpy.SpatialReference(3857)

def load_fc(gdb, fc_name):
    full = os.path.join(gdb, fc_name)
    with arcpy.da.SearchCursor(full, ['SHAPE@WKT']) as cur:
        for row in cur:
            return wkt.loads(row[0])
    return None

def flatten_line(line):
    if isinstance(line, MultiLineString):
        coords = []
        for g in line.geoms:
            coords.extend(list(g.coords))
        return LineString(coords)
    return line

s8_lb = flatten_line(load_fc(gdb_inter, 'Step8_Pruned_Left_Bank'))
s8_rb = flatten_line(load_fc(gdb_inter, 'Step8_Pruned_Right_Bank'))
s9_lb = load_fc(gdb_inter, 'Step9_Final_Smoothed_LB')
s9_rb = load_fc(gdb_inter, 'Step9_Final_Smoothed_RB')
env = load_fc(gdb_inter, 'Step5_Pruned_Channel_Envelope')

water_fc = os.path.join(gdb_inter, 'Step2_Reach_Span_Filtered')
water_polys = []
with arcpy.da.SearchCursor(water_fc, ['SHAPE@WKT']) as cur:
    for row in cur:
        g = wkt.loads(row[0])
        if isinstance(g, Polygon):
            water_polys.append(g)
        elif isinstance(g, MultiPolygon):
            water_polys.extend(list(g.geoms))

tree = STRtree(water_polys)

def safe_snap_bankline(bankline, opposite_bank, max_snap_dist=40.0, tolerance_m=15.0):
    coords = list(bankline.coords)
    n = len(coords)
    new_coords = []
    for i in range(n):
        p_curr = coords[i]
        pt = Point(p_curr)
        cand_indices = tree.query(pt.buffer(max_snap_dist))
        if len(cand_indices) == 0:
            new_coords.append(p_curr)
            continue
        best_poly, min_d = None, 1e9
        for idx in cand_indices:
            p = water_polys[int(idx)]
            d = p.distance(pt)
            if d < min_d:
                min_d = d
                best_poly = p
        if min_d <= tolerance_m or min_d > max_snap_dist or best_poly is None:
            new_coords.append(p_curr)
            continue
        _, p_near = nearest_points(pt, best_poly.boundary)
        if opposite_bank is not None and opposite_bank.distance(p_near) < 30.0:
            new_coords.append(p_curr)
            continue
        if i > 0 and i < n - 1:
            prev_pt = np.array(new_coords[-1])
            next_pt = np.array(coords[i+1])
            orig_chord = np.hypot(next_pt[0] - prev_pt[0], next_pt[1] - prev_pt[1])
            new_chord = np.hypot(p_near.x - prev_pt[0], p_near.y - prev_pt[1]) + np.hypot(next_pt[0] - p_near.x, next_pt[1] - p_near.y)
            if new_chord > orig_chord + 1.5 * max_snap_dist:
                new_coords.append(p_curr)
                continue
        new_coords.append((p_near.x, p_near.y))
    return LineString(new_coords).simplify(3.0, preserve_topology=True)

clean_lb = safe_snap_bankline(s8_lb, s8_rb)
clean_rb = safe_snap_bankline(s8_rb, clean_lb)

# Define spots to plot
spots = [
    {
        'name': 'Mokama (Screenshot 2)',
        'lon': 85.736389, 'lat': 25.530833,
        'w': 6000, 'h': 3500,
        'out': r'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\verify_fixed_mokama.png'
    },
    {
        'name': 'Mirzapur (Screenshot 1)',
        'lon': 82.247778, 'lat': 25.220000,
        'w': 6000, 'h': 4000,
        'out': r'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\verify_fixed_mirzapur.png'
    }
]

def plot_geom(ax, g, **kwargs):
    if g is None or g.is_empty:
        return
    if isinstance(g, (Polygon, MultiPolygon)):
        polys = [g] if isinstance(g, Polygon) else g.geoms
        for p in polys:
            x, y = p.exterior.xy
            ax.fill(x, y, **kwargs)
    elif isinstance(g, (LineString, MultiLineString)):
        lines = [g] if isinstance(g, LineString) else g.geoms
        for l in lines:
            x, y = l.xy
            ax.plot(x, y, **kwargs)

raw_water_fc = os.path.join(gdb_ganga, 'Ganga_2022_Stage1_Raw_Water_Polygons')

for spot in spots:
    pt = arcpy.PointGeometry(arcpy.Point(spot['lon'], spot['lat']), sr_wgs84).projectAs(sr_web)
    cx, cy = pt.firstPoint.X, pt.firstPoint.Y
    w, h = spot['w'], spot['h']
    bbox = box(cx - w/2, cy - h/2, cx + w/2, cy + h/2)
    
    water_geoms = []
    with arcpy.da.SearchCursor(raw_water_fc, ['SHAPE@WKT']) as cur:
        for row in cur:
            g = wkt.loads(row[0])
            if g.intersects(bbox):
                inter = g.intersection(bbox)
                if not inter.is_empty:
                    water_geoms.append(inter)
                    
    fig, axes = plt.subplots(1, 2, figsize=(20, 10))
    
    # Left: Old Step 9 (Catastrophic comb spikes)
    ax1 = axes[0]
    ax1.set_title(f"{spot['name']}: BEFORE FIX (Step 9 800m Ray Snapper)\nComb Spikes, Oscillations & Knots", fontsize=12)
    ax1.set_facecolor('#dcd6c8')
    for wg in water_geoms:
        plot_geom(ax1, wg, color='#184e77', alpha=0.85)
    if env:
        plot_geom(ax1, env.intersection(bbox), color='#8ea604', alpha=0.35)
    if s9_lb:
        plot_geom(ax1, s9_lb.intersection(bbox), color='#ff7f0e', linewidth=2.5, label='Old LB (Comb Spikes)')
    if s9_rb:
        plot_geom(ax1, s9_rb.intersection(bbox), color='#9467bd', linewidth=2.5, label='Old RB')
    ax1.set_xlim(cx - w/2, cx + w/2)
    ax1.set_ylim(cy - h/2, cy + h/2)
    ax1.grid(True, linestyle=':', alpha=0.5)
    ax1.legend(loc='upper right')
    
    # Right: New Clean Snapping
    ax2 = axes[1]
    ax2.set_title(f"{spot['name']}: AFTER FIX (Safe Local Snapper + Topology Check)\nClean Natural River Banks", fontsize=12)
    ax2.set_facecolor('#dcd6c8')
    for wg in water_geoms:
        plot_geom(ax2, wg, color='#184e77', alpha=0.85)
    if env:
        plot_geom(ax2, env.intersection(bbox), color='#8ea604', alpha=0.35)
    if clean_lb:
        plot_geom(ax2, clean_lb.intersection(bbox), color='#2ca02c', linewidth=2.5, label='Clean LB')
    if clean_rb:
        plot_geom(ax2, clean_rb.intersection(bbox), color='#1f77b4', linewidth=2.5, label='Clean RB')
    ax2.set_xlim(cx - w/2, cx + w/2)
    ax2.set_ylim(cy - h/2, cy + h/2)
    ax2.grid(True, linestyle=':', alpha=0.5)
    ax2.legend(loc='upper right')
    
    plt.tight_layout()
    plt.savefig(spot['out'], dpi=150)
    plt.close()
    print(f"Saved: {spot['out']}")

print("All verification plots created.")
