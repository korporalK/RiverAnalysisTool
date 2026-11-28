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

# Status bar from Screenshot 1: 82°25'E, 25°13'49"N (Scale 1:56,006)
# Map window is roughly 9 km wide by 5 km tall
pt1 = arcpy.PointGeometry(arcpy.Point(82.416667, 25.230278), sr_wgs84).projectAs(sr_web)
c1_x, c1_y = pt1.firstPoint.X, pt1.firstPoint.Y

# Status bar from Screenshot 2: 85°44'11"E, 25°31'51"N (Scale 1:35,844)
# Map window is roughly 6 km wide by 3.5 km tall
pt2 = arcpy.PointGeometry(arcpy.Point(85.736389, 25.530833), sr_wgs84).projectAs(sr_web)
c2_x, c2_y = pt2.firstPoint.X, pt2.firstPoint.Y

# Status bar from Screenshot 3: 81°57'50"E, 25°19'7"N (Scale 1:87,509)
pt3 = arcpy.PointGeometry(arcpy.Point(81.963889, 25.318611), sr_wgs84).projectAs(sr_web)
c3_x, c3_y = pt3.firstPoint.X, pt3.firstPoint.Y

views = [
    {
        'id': 'User_Screenshot_1_Mirzapur',
        'cx': c1_x, 'cy': c1_y, 'w': 9000, 'h': 5500,
        'title': 'Screenshot 1 (82°25\'E, 25°13\'49"N - Mirzapur, Scale 1:56,006)',
        'out': r'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\match_screenshot_1_mirzapur.png'
    },
    {
        'id': 'User_Screenshot_2_Mokama',
        'cx': c2_x, 'cy': c2_y, 'w': 6000, 'h': 3500,
        'title': 'Screenshot 2 (85°44\'11"E, 25°31\'51"N - Mokama, Scale 1:35,844)',
        'out': r'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\match_screenshot_2_mokama.png'
    },
    {
        'id': 'User_Screenshot_3_Sirsa',
        'cx': c3_x, 'cy': c3_y, 'w': 22000, 'h': 12000,
        'title': 'Screenshot 3 (81°57\'50"E, 25°19\'7"N - Sirsa/Prayagraj, Scale 1:87,509)',
        'out': r'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\match_screenshot_3_sirsa.png'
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

w_lb = load_layer(gdb_inter, 'walkthrough_jordan_lb')
w_rb = load_layer(gdb_inter, 'walkthrough_jordan_rb')
w_env = load_layer(gdb_inter, 'walkthrough_water_envelope')

t_lb = load_layer(gdb_inter, 'test_jordan_lb')
t_rb = load_layer(gdb_inter, 'test_jordan_rb')
t_env = load_layer(gdb_inter, 'test_jordan_water_envelope')

guide = load_layer(gdb_ganga, 'Ganga_Centerline_Simplified')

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

for v in views:
    cx, cy, w, h = v['cx'], v['cy'], v['w'], v['h']
    bbox = box(cx - w/2, cy - h/2, cx + w/2, cy + h/2)
    
    water_geoms = []
    with arcpy.da.SearchCursor(water_fc, ['SHAPE@WKT']) as cur:
        for row in cur:
            g = wkt.loads(row[0])
            if g.intersects(bbox):
                inter = g.intersection(bbox)
                if not inter.is_empty:
                    water_geoms.append(inter)
                    
    fig, axes = plt.subplots(1, 2, figsize=(20, 10))
    
    # Left subplot: Walkthrough layers (exactly as user sees in ArcGIS Pro)
    ax1 = axes[0]
    ax1.set_title(f"{v['title']}\nWALKTHROUGH LAYERS (User Screen)", fontsize=11)
    ax1.set_facecolor('#dcd6c8')
    for wg in water_geoms:
        plot_geom(ax1, wg, color='#184e77', alpha=0.8)
    if w_env:
        plot_geom(ax1, w_env.intersection(bbox), color='#8ea604', alpha=0.4)
    if guide:
        plot_geom(ax1, guide.intersection(bbox), color='#666666', linestyle='--', linewidth=1.5)
    if w_lb:
        plot_geom(ax1, w_lb.intersection(bbox), color='#52b788', linewidth=2.5, label='walkthrough_jordan_lb')
    if w_rb:
        plot_geom(ax1, w_rb.intersection(bbox), color='#4361ee', linewidth=2.5, label='walkthrough_jordan_rb')
    ax1.set_xlim(cx - w/2, cx + w/2)
    ax1.set_ylim(cy - h/2, cy + h/2)
    ax1.grid(True, linestyle=':', alpha=0.5)
    ax1.legend(loc='upper right')
    
    # Right subplot: test_jordan layers
    ax2 = axes[1]
    ax2.set_title(f"{v['title']}\nTEST_JORDAN LAYERS (GDB Current)", fontsize=11)
    ax2.set_facecolor('#dcd6c8')
    for wg in water_geoms:
        plot_geom(ax2, wg, color='#184e77', alpha=0.8)
    if t_env:
        plot_geom(ax2, t_env.intersection(bbox), color='#8ea604', alpha=0.4)
    if guide:
        plot_geom(ax2, guide.intersection(bbox), color='#666666', linestyle='--', linewidth=1.5)
    if t_lb:
        plot_geom(ax2, t_lb.intersection(bbox), color='#f77f00', linewidth=2.5, label='test_jordan_lb')
    if t_rb:
        plot_geom(ax2, t_rb.intersection(bbox), color='#7209b7', linewidth=2.5, label='test_jordan_rb')
    ax2.set_xlim(cx - w/2, cx + w/2)
    ax2.set_ylim(cy - h/2, cy + h/2)
    ax2.grid(True, linestyle=':', alpha=0.5)
    ax2.legend(loc='upper right')
    
    plt.tight_layout()
    plt.savefig(v['out'], dpi=150)
    plt.close()
    print(f"Generated: {v['out']}")

print("All exact match views completed.")
