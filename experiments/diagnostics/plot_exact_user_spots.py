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

# Inspect Spot 1: Patna (Screenshot 1)
# 85°20'28"E 25°34'22"N -> lon=85.341111, lat=25.572778
pt1 = arcpy.PointGeometry(arcpy.Point(85.341111, 25.572778), sr_wgs84).projectAs(sr_web)
c1_x, c1_y = pt1.firstPoint.X, pt1.firstPoint.Y

# Inspect Spot 2: Ghazipur / Zamania (Screenshot 2)
# 83°9'10"E 25°28'49"N -> lon=83.152778, lat=25.480278
pt2 = arcpy.PointGeometry(arcpy.Point(83.152778, 25.480278), sr_wgs84).projectAs(sr_web)
c2_x, c2_y = pt2.firstPoint.X, pt2.firstPoint.Y

def plot_area(cx, cy, w, h, title, out_png):
    bbox = box(cx - w/2, cy - h/2, cx + w/2, cy + h/2)
    water_geoms = []
    with arcpy.da.SearchCursor(water_fc, ['SHAPE@WKT']) as cur:
        for row in cur:
            g = wkt.loads(row[0])
            if g.intersects(bbox):
                inter = g.intersection(bbox)
                if not inter.is_empty:
                    water_geoms.append(inter)

    fig, ax = plt.subplots(figsize=(16, 9))
    ax.set_title(title, fontsize=12)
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
                ax.fill(*p.exterior.xy, color='#8ea604', alpha=0.35, label='Envelope')
    if guide:
        inter_g = guide.intersection(bbox)
        if not inter_g.is_empty:
            lines = [inter_g] if isinstance(inter_g, LineString) else inter_g.geoms
            for l in lines:
                ax.plot(*l.xy, color='#666666', linestyle='--', linewidth=1.5, label='Guide Centerline')
    if lb:
        inter_lb = lb.intersection(bbox)
        if not inter_lb.is_empty:
            lines = [inter_lb] if isinstance(inter_lb, LineString) else inter_lb.geoms
            for l in lines:
                ax.plot(*l.xy, color='#f77f00', linewidth=2.5, label='test_jordan_lb (orange)')
    if rb:
        inter_rb = rb.intersection(bbox)
        if not inter_rb.is_empty:
            lines = [inter_rb] if isinstance(inter_rb, LineString) else inter_rb.geoms
            for l in lines:
                ax.plot(*l.xy, color='#7209b7', linewidth=2.5, label='test_jordan_rb (purple)')

    ax.set_xlim(cx - w/2, cx + w/2)
    ax.set_ylim(cy - h/2, cy + h/2)
    ax.grid(True, linestyle=':', alpha=0.5)
    ax.legend(loc='upper right')
    plt.tight_layout()
    plt.savefig(out_png, dpi=150)
    plt.close()
    print(f"Saved: {out_png}")

# Spot 1: Patna, width 25 km, height 12 km
plot_area(c1_x, c1_y, 25000, 12000, "Spot 1: Patna / Raghopur (Screenshot 1)", r'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\spot1_patna_full.png')

# Spot 2: Ghazipur / Zamania, width 10 km, height 6 km
plot_area(c2_x, c2_y, 10000, 6000, "Spot 2: Ghazipur / Zamania (Screenshot 2)", r'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\spot2_zamania_full.png')
