import arcpy
import shapely
from shapely import wkt
from shapely.geometry import box, Point, LineString, MultiLineString, Polygon, MultiPolygon
import matplotlib.pyplot as plt
import os

gdb_int1 = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
gdb_ganga = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'

sr_wgs84 = arcpy.SpatialReference(4326)
sr_web = arcpy.SpatialReference(3857)

def load_fc(gdb, fc_name):
    full = os.path.join(gdb, fc_name)
    with arcpy.da.SearchCursor(full, ['SHAPE@WKT']) as cur:
        for row in cur:
            return wkt.loads(row[0])
    return None

lb = load_fc(gdb_int1, 'test_jordan_lb')
rb = load_fc(gdb_int1, 'test_jordan_rb')
water_fc = os.path.join(gdb_ganga, 'Ganga_2022_Stage1_Raw_Water_Polygons')

# User popup clicked at Lon=85.3411, Lat=25.5728
# But let's check what coordinates are visible in that view.
# In Screenshot 1, the river flows from bottom-left to top-right.
# Let's slice the river between stations 1530 km and 1580 km in 10 km chunks.
guide = load_fc(gdb_ganga, 'Ganga_Centerline_Simplified')

stations = [1535.0, 1545.0, 1555.0, 1565.0, 1575.0]

fig, axes = plt.subplots(len(stations), 1, figsize=(18, 5 * len(stations)))

for idx, s_km in enumerate(stations):
    ax = axes[idx]
    pt = guide.interpolate(s_km * 1000.0)
    cx, cy = pt.x, pt.y
    w, h = 18000, 10000
    bbox = box(cx - w/2, cy - h/2, cx + w/2, cy + h/2)
    
    water_geoms = []
    with arcpy.da.SearchCursor(water_fc, ['SHAPE@WKT']) as cur:
        for row in cur:
            g = wkt.loads(row[0])
            if g.intersects(bbox):
                inter = g.intersection(bbox)
                if not inter.is_empty:
                    water_geoms.append(inter)

    ax.set_title(f"Ganga Reach Station {s_km:.1f} km (Center: X={cx:.0f}, Y={cy:.0f})", fontsize=12)
    ax.set_facecolor('#dcd6c8')
    for wg in water_geoms:
        if isinstance(wg, (Polygon, MultiPolygon)):
            polys = [wg] if isinstance(wg, Polygon) else wg.geoms
            for p in polys:
                ax.fill(*p.exterior.xy, color='#184e77', alpha=0.85)
    if lb:
        inter_lb = lb.intersection(bbox)
        if not inter_lb.is_empty:
            lines = [inter_lb] if isinstance(inter_lb, LineString) else inter_lb.geoms
            for l in lines:
                ax.plot(*l.xy, color='#f77f00', linewidth=2.5, label='LB')
    if rb:
        inter_rb = rb.intersection(bbox)
        if not inter_rb.is_empty:
            lines = [inter_rb] if isinstance(inter_rb, LineString) else inter_rb.geoms
            for l in lines:
                ax.plot(*l.xy, color='#7209b7', linewidth=2.5, label='RB')

    ax.set_xlim(cx - w/2, cx + w/2)
    ax.set_ylim(cy - h/2, cy + h/2)
    ax.grid(True, linestyle=':', alpha=0.5)

out_png = r'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\patna_reach_scan.png'
plt.tight_layout()
plt.savefig(out_png, dpi=150)
plt.close()
print("Saved:", out_png)
