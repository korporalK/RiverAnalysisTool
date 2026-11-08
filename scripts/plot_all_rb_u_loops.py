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
env = load_fc(gdb_int1, 'test_jordan_water_envelope')
guide = load_fc(gdb_ganga, 'Ganga_Centerline_Simplified')
water_fc = os.path.join(gdb_ganga, 'Ganga_2022_Stage1_Raw_Water_Polygons')

rb_loops = [
    {'stn': 1002.04, 'lon': 81.9237, 'lat': 25.3613, 'name': 'Sirsa / Prayagraj 1'},
    {'stn': 1015.12, 'lon': 82.0339, 'lat': 25.3376, 'name': 'Sirsa / Prayagraj 2'},
    {'stn': 1411.43, 'lon': 84.1470, 'lat': 25.7305, 'name': 'Buxar / Ballia'},
    {'stn': 1461.98, 'lon': 84.5103, 'lat': 25.6659, 'name': 'Chhapra reach'},
    {'stn': 1476.46, 'lon': 84.6286, 'lat': 25.7148, 'name': 'Son / Ganga reach'},
    {'stn': 1509.19, 'lon': 84.8566, 'lat': 25.7101, 'name': 'Digha / Danapur (Screenshot 2 candidate)'},
    {'stn': 1600.68, 'lon': 85.5558, 'lat': 25.4810, 'name': 'Barh / Bakhtiarpur'},
    {'stn': 1720.59, 'lon': 86.4515, 'lat': 25.3906, 'name': 'Munger / Sultanganj'}
]

fig, axes = plt.subplots(4, 2, figsize=(20, 24))
axes = axes.flatten()

for idx, item in enumerate(rb_loops):
    ax = axes[idx]
    pt = arcpy.PointGeometry(arcpy.Point(item['lon'], item['lat']), sr_wgs84).projectAs(sr_web)
    cx, cy = pt.firstPoint.X, pt.firstPoint.Y
    w, h = 8000, 5000
    bbox = box(cx - w/2, cy - h/2, cx + w/2, cy + h/2)
    
    water_geoms = []
    with arcpy.da.SearchCursor(water_fc, ['SHAPE@WKT']) as cur:
        for row in cur:
            g = wkt.loads(row[0])
            if g.intersects(bbox):
                inter = g.intersection(bbox)
                if not inter.is_empty:
                    water_geoms.append(inter)

    ax.set_title(f"[{idx+1}] {item['name']} (Station {item['stn']:.1f} km)\nLon={item['lon']:.4f}, Lat={item['lat']:.4f}", fontsize=11)
    ax.set_facecolor('#dcd6c8')
    for wg in water_geoms:
        if isinstance(wg, (Polygon, MultiPolygon)):
            polys = [wg] if isinstance(wg, Polygon) else wg.geoms
            for p in polys:
                ax.fill(*p.exterior.xy, color='#184e77', alpha=0.85)
    if env:
        inter_env = env.intersection(bbox)
        if not inter_env.is_empty:
            polys = [inter_env] if isinstance(inter_env, Polygon) else inter_env.geoms
            for p in polys:
                ax.fill(*p.exterior.xy, color='#8ea604', alpha=0.35)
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

out_png = r'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\all_rb_u_loops.png'
plt.tight_layout()
plt.savefig(out_png, dpi=150)
plt.close()
print("Saved all RB U-loops:", out_png)
