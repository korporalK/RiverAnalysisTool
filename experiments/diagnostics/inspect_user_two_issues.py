import arcpy
import shapely
from shapely import wkt
from shapely.geometry import box, Point, LineString, MultiLineString, Polygon, MultiPolygon
import matplotlib.pyplot as plt
import os

sr_wgs84 = arcpy.SpatialReference(4326)
sr_web = arcpy.SpatialReference(3857)

locs = [
    {
        'id': 'LocA_Patna_Screenshot1',
        'desc': 'Screenshot 1: Left bank cutting through middle of river & leaving northern water (Patna)',
        'lon': 85.341111, 'lat': 25.572778, # 85°20'28"E 25°34'22"N
        'w': 18000, 'h': 10000,
        'out': r'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\user_issue_1_patna.png'
    },
    {
        'id': 'LocB_Zamania_Screenshot2',
        'desc': 'Screenshot 2: Deep U-shaped loop on Right Bank (Zamania / Ghazipur)',
        'lon': 83.152778, 'lat': 25.480278, # 83°9'10"E 25°28'49"N
        'w': 12000, 'h': 7000,
        'out': r'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\user_issue_2_zamania.png'
    }
]

guide_fc = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb\Ganga_Centerline_Simplified'
with arcpy.da.SearchCursor(guide_fc, ['SHAPE@WKT']) as cur:
    for row in cur:
        guide = wkt.loads(row[0])

gdb_int1 = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
gdb_inter = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb'
gdb_ganga = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'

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

lb = load_fc(gdb_int1, 'test_jordan_lb')
rb = load_fc(gdb_int1, 'test_jordan_rb')
env = load_fc(gdb_int1, 'test_jordan_water_envelope')
water_fc = os.path.join(gdb_ganga, 'Ganga_2022_Stage1_Raw_Water_Polygons')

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

for loc in locs:
    pt = arcpy.PointGeometry(arcpy.Point(loc['lon'], loc['lat']), sr_wgs84).projectAs(sr_web)
    loc['x'] = pt.firstPoint.X
    loc['y'] = pt.firstPoint.Y
    loc['station_km'] = guide.project(Point(loc['x'], loc['y'])) / 1000.0

for loc in locs:
    cx, cy, w, h = loc['x'], loc['y'], loc['w'], loc['h']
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
    ax.set_title(f"{loc['desc']}\nStation {loc['station_km']:.1f} km", fontsize=12)
    ax.set_facecolor('#dcd6c8')
    for wg in water_geoms:
        plot_geom(ax, wg, color='#184e77', alpha=0.85)
    if env:
        plot_geom(ax, env.intersection(bbox), color='#8ea604', alpha=0.35, label='Envelope')
    if guide:
        plot_geom(ax, guide.intersection(bbox), color='#666666', linestyle='--', linewidth=1.5, label='Guide Line')
    if lb:
        plot_geom(ax, lb.intersection(bbox), color='#f77f00', linewidth=2.5, label='test_jordan_lb')
    if rb:
        plot_geom(ax, rb.intersection(bbox), color='#7209b7', linewidth=2.5, label='test_jordan_rb')

    ax.set_xlim(cx - w/2, cx + w/2)
    ax.set_ylim(cy - h/2, cy + h/2)
    ax.grid(True, linestyle=':', alpha=0.5)
    ax.legend(loc='upper right')
    plt.tight_layout()
    plt.savefig(loc['out'], dpi=150)
    plt.close()
    print(f"Generated: {loc['out']}")

print("Done plotting.")


