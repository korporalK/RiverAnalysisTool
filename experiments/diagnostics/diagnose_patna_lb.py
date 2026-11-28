import arcpy
import shapely
from shapely import wkt
from shapely.geometry import box, Point, LineString, MultiLineString, Polygon, MultiPolygon
import matplotlib.pyplot as plt
import os

gdb_inter = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb'
gdb_int1 = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
gdb_ganga = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'

# Station 1555 km: Center X=9486000, Y=2953000
cx, cy = 9488000, 2954000
w, h = 14000, 8000
bbox = box(cx - w/2, cy - h/2, cx + w/2, cy + h/2)

def load_fc(gdb, fc_name):
    full = os.path.join(gdb, fc_name)
    if not arcpy.Exists(full):
        return None
    geoms = []
    with arcpy.da.SearchCursor(full, ['SHAPE@WKT']) as cur:
        for row in cur:
            geoms.append(wkt.loads(row[0]))
    if not geoms:
        return None
    return geoms[0] if len(geoms) == 1 else shapely.geometry.GeometryCollection(geoms)

steps = [
    ('Step4_Unified_Corridor_Envelope', gdb_inter),
    ('Step5_Pruned_Channel_Envelope', gdb_inter),
    ('Step6_Raw_Left_Bank', gdb_inter),
    ('Step8_Pruned_Left_Bank', gdb_inter),
    ('test_jordan_lb', gdb_int1),
]

fig, axes = plt.subplots(len(steps), 1, figsize=(16, 5 * len(steps)))

water_fc = os.path.join(gdb_ganga, 'Ganga_2022_Stage1_Raw_Water_Polygons')
water_geoms = []
with arcpy.da.SearchCursor(water_fc, ['SHAPE@WKT']) as cur:
    for row in cur:
        g = wkt.loads(row[0])
        if g.intersects(bbox):
            inter = g.intersection(bbox)
            if not inter.is_empty:
                water_geoms.append(inter)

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
    elif hasattr(g, 'geoms'):
        for sub in g.geoms:
            plot_geom(ax, sub, **kwargs)

for idx, (step_name, gdb_path) in enumerate(steps):
    ax = axes[idx]
    ax.set_title(f"{step_name} at Station 1555 km", fontsize=12)
    ax.set_facecolor('#dcd6c8')
    for wg in water_geoms:
        plot_geom(ax, wg, color='#184e77', alpha=0.5)
    
    geom = load_fc(gdb_path, step_name)
    if geom:
        inter = geom.intersection(bbox)
        if isinstance(inter, (Polygon, MultiPolygon)):
            plot_geom(ax, inter, color='#8ea604', alpha=0.4, label='Polygon')
            # Also plot boundary in red
            if hasattr(inter, 'exterior'):
                ax.plot(*inter.exterior.xy, color='red', linewidth=1.5, label='Boundary')
            elif hasattr(inter, 'geoms'):
                for p in inter.geoms:
                    if hasattr(p, 'exterior'):
                        ax.plot(*p.exterior.xy, color='red', linewidth=1.5)
        else:
            plot_geom(ax, inter, color='#f77f00', linewidth=2.5, label='Bankline')
            
    ax.set_xlim(cx - w/2, cx + w/2)
    ax.set_ylim(cy - h/2, cy + h/2)
    ax.grid(True, linestyle=':', alpha=0.5)
    ax.legend(loc='upper right')

out_png = r'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\diagnose_patna_lb_steps.png'
plt.tight_layout()
plt.savefig(out_png, dpi=150)
plt.close()
print("Saved:", out_png)
