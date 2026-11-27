import arcpy
import shapely
from shapely import wkt
from shapely.geometry import box, shape, LineString, MultiLineString, Polygon, MultiPolygon
import matplotlib.pyplot as plt
import os

gdb_inter = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
gdb_ganga = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'

sr_wgs84 = arcpy.SpatialReference(4326)
sr_web = arcpy.SpatialReference(3857)

spots = [
    {
        'id': 'Spot1_Mirzapur',
        'desc': 'Screenshot 1: Mirzapur sandbar detour',
        'lon': 82.247778, 'lat': 25.220000,
        'width_m': 14000, 'height_m': 10000,
        'out_png': r'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\spot1_mirzapur_audit.png'
    },
    {
        'id': 'Spot2_Mokama',
        'desc': 'Screenshot 2: Mokama dry land crossing & loop',
        'lon': 85.736389, 'lat': 25.530833,
        'width_m': 16000, 'height_m': 12000,
        'out_png': r'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\spot2_mokama_audit.png'
    },
    {
        'id': 'Spot3_Sirsa',
        'desc': 'Screenshot 3: Sirsa / Prayagraj meander gap',
        'lon': 82.218889, 'lat': 25.296667,
        'width_m': 32000, 'height_m': 20000,
        'out_png': r'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\spot3_sirsa_audit.png'
    }
]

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
    if len(geoms) == 1:
        return geoms[0]
    return shapely.geometry.GeometryCollection(geoms)

water_fc = os.path.join(gdb_ganga, 'Ganga_2022_Stage1_Raw_Water_Polygons')
guide_fc = os.path.join(gdb_ganga, 'Ganga_Centerline_Simplified')

# Load banklines & envelope
print("Loading layers...")
lb = load_layer(gdb_inter, 'test_jordan_lb')
rb = load_layer(gdb_inter, 'test_jordan_rb')
env = load_layer(gdb_inter, 'test_jordan_water_envelope')
w_lb = load_layer(gdb_inter, 'walkthrough_jordan_lb')
w_rb = load_layer(gdb_inter, 'walkthrough_jordan_rb')
w_env = load_layer(gdb_inter, 'walkthrough_water_envelope')
guide = load_layer(gdb_ganga, 'Ganga_Centerline_Simplified')

def plot_geom(ax, g, **kwargs):
    if g is None or g.is_empty:
        return
    if isinstance(g, (Polygon, MultiPolygon)):
        if isinstance(g, Polygon):
            polys = [g]
        else:
            polys = g.geoms
        for p in polys:
            x, y = p.exterior.xy
            ax.fill(x, y, **kwargs)
    elif isinstance(g, (LineString, MultiLineString)):
        if isinstance(g, LineString):
            lines = [g]
        else:
            lines = g.geoms
        for l in lines:
            x, y = l.xy
            ax.plot(x, y, **kwargs)
    elif hasattr(g, 'geoms'):
        for sub in g.geoms:
            plot_geom(ax, sub, **kwargs)

for spot in spots:
    pt = arcpy.PointGeometry(arcpy.Point(spot['lon'], spot['lat']), sr_wgs84).projectAs(sr_web)
    cx, cy = pt.firstPoint.X, pt.firstPoint.Y
    w, h = spot['width_m'], spot['height_m']
    bbox = box(cx - w/2, cy - h/2, cx + w/2, cy + h/2)
    
    # Load raw water inside bbox
    water_geoms = []
    with arcpy.da.SearchCursor(water_fc, ['SHAPE@WKT']) as cur:
        for row in cur:
            g = wkt.loads(row[0])
            if g.intersects(bbox):
                inter = g.intersection(bbox)
                if not inter.is_empty:
                    water_geoms.append(inter)
    
    fig, axes = plt.subplots(1, 2, figsize=(20, 10))
    
    # Left subplot: walkthrough layers (matching user's screenshot)
    ax1 = axes[0]
    ax1.set_title(f"{spot['desc']}\nWALKTHROUGH LAYERS (User Screenshot View)", fontsize=12)
    ax1.set_facecolor('#f0ede6')
    for wg in water_geoms:
        plot_geom(ax1, wg, color='#1f78b4', alpha=0.7)
    if w_env:
        plot_geom(ax1, w_env.intersection(bbox), color='#8ea604', alpha=0.35)
    if guide:
        plot_geom(ax1, guide.intersection(bbox), color='#999999', linestyle='--', linewidth=1.5, label='Centerline')
    if w_lb:
        plot_geom(ax1, w_lb.intersection(bbox), color='#2ca02c', linewidth=2.5, label='walkthrough_jordan_lb')
    if w_rb:
        plot_geom(ax1, w_rb.intersection(bbox), color='#1f77b4', linewidth=2.5, label='walkthrough_jordan_rb')
    ax1.set_xlim(cx - w/2, cx + w/2)
    ax1.set_ylim(cy - h/2, cy + h/2)
    ax1.grid(True, linestyle=':', alpha=0.6)
    ax1.legend(loc='upper right')
    
    # Right subplot: current test_jordan layers
    ax2 = axes[1]
    ax2.set_title(f"{spot['desc']}\nCURRENT TEST_JORDAN LAYERS (Post-Fix)", fontsize=12)
    ax2.set_facecolor('#f0ede6')
    for wg in water_geoms:
        plot_geom(ax2, wg, color='#1f78b4', alpha=0.7)
    if env:
        plot_geom(ax2, env.intersection(bbox), color='#8ea604', alpha=0.35)
    if guide:
        plot_geom(ax2, guide.intersection(bbox), color='#999999', linestyle='--', linewidth=1.5, label='Centerline')
    if lb:
        plot_geom(ax2, lb.intersection(bbox), color='#ff7f0e', linewidth=2.5, label='test_jordan_lb')
    if rb:
        plot_geom(ax2, rb.intersection(bbox), color='#9467bd', linewidth=2.5, label='test_jordan_rb')
    ax2.set_xlim(cx - w/2, cx + w/2)
    ax2.set_ylim(cy - h/2, cy + h/2)
    ax2.grid(True, linestyle=':', alpha=0.6)
    ax2.legend(loc='upper right')
    
    plt.tight_layout()
    plt.savefig(spot['out_png'], dpi=150)
    plt.close()
    print(f"Saved: {spot['out_png']}")

print("All plots generated.")
