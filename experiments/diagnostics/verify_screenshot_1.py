import arcpy
import shapely
from shapely import wkt
from shapely.geometry import box, Point, LineString, MultiLineString, Polygon, MultiPolygon
import matplotlib.pyplot as plt
import os

gdb_inter = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
gdb_ganga = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'

sr_wgs84 = arcpy.SpatialReference(4326)
sr_web = arcpy.SpatialReference(3857)

# 82°14'52"E 25°13'12"N
pt = arcpy.PointGeometry(arcpy.Point(82.247778, 25.220000), sr_wgs84).projectAs(sr_web)
cx, cy = pt.firstPoint.X, pt.firstPoint.Y

# Scale 1:56,006 in ArcGIS Pro on standard 1080p monitor displays ~5,500m width x ~3,500m height
w, h = 6000, 4000
bbox = box(cx - w/2, cy - h/2, cx + w/2, cy + h/2)

water_fc = os.path.join(gdb_ganga, 'Ganga_2022_Stage1_Raw_Water_Polygons')

def load_layer(gdb_path, fc_name):
    full_path = os.path.join(gdb_path, fc_name)
    if not arcpy.Exists(full_path):
        return None
    geoms = []
    with arcpy.da.SearchCursor(full_path, ['SHAPE@WKT']) as cur:
        for row in cur:
            geoms.append(wkt.loads(row[0]))
    if not geoms:
        return None
    return geoms[0] if len(geoms) == 1 else shapely.geometry.GeometryCollection(geoms)

w_lb = load_layer(gdb_inter, 'walkthrough_jordan_lb')
w_rb = load_layer(gdb_inter, 'walkthrough_jordan_rb')
w_env = load_layer(gdb_inter, 'walkthrough_water_envelope')

t_lb = load_layer(gdb_inter, 'test_jordan_lb')
t_rb = load_layer(gdb_inter, 'test_jordan_rb')
t_env = load_layer(gdb_inter, 'test_jordan_water_envelope')

water_geoms = []
with arcpy.da.SearchCursor(water_fc, ['SHAPE@WKT']) as cur:
    for row in cur:
        g = wkt.loads(row[0])
        if g.intersects(bbox):
            inter = g.intersection(bbox)
            if not inter.is_empty:
                water_geoms.append(inter)

fig, axes = plt.subplots(1, 2, figsize=(18, 9))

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

for idx, (ax, lb, rb, env, title) in enumerate([
    (axes[0], w_lb, w_rb, w_env, "WALKTHROUGH (Screenshot 1 View)"),
    (axes[1], t_lb, t_rb, t_env, "TEST_JORDAN (Post-Fix GDB)")
]):
    ax.set_title(title, fontsize=12)
    ax.set_facecolor('#dcd6c8')
    for wg in water_geoms:
        plot_geom(ax, wg, color='#184e77', alpha=0.85)
    if env:
        plot_geom(ax, env.intersection(bbox), color='#8ea604', alpha=0.4)
    if lb:
        plot_geom(ax, lb.intersection(bbox), color='#52b788' if idx==0 else '#f77f00', linewidth=2.5, label='Left Bank')
    if rb:
        plot_geom(ax, rb.intersection(bbox), color='#4361ee' if idx==0 else '#7209b7', linewidth=2.5, label='Right Bank')
    ax.set_xlim(cx - w/2, cx + w/2)
    ax.set_ylim(cy - h/2, cy + h/2)
    ax.grid(True, linestyle=':', alpha=0.5)
    ax.legend(loc='upper right')

out_png = r'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\verify_screenshot_1_exact.png'
plt.tight_layout()
plt.savefig(out_png, dpi=150)
plt.close()
print("Saved:", out_png)
