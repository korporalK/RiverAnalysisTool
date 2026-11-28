import arcpy
import shapely
from shapely import wkt
from shapely.geometry import box, Point, LineString, MultiLineString, Polygon, MultiPolygon
import matplotlib.pyplot as plt
import os

gdb_inter = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb'
gdb_ganga = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'

sr_wgs84 = arcpy.SpatialReference(4326)
sr_web = arcpy.SpatialReference(3857)

# Mokama (Screenshot 2)
pt_mokama = arcpy.PointGeometry(arcpy.Point(85.736389, 25.530833), sr_wgs84).projectAs(sr_web)
c_mok_x, c_mok_y = pt_mokama.firstPoint.X, pt_mokama.firstPoint.Y
bbox_mokama = box(c_mok_x - 3000, c_mok_y - 2000, c_mok_x + 3000, c_mok_y + 2000)

# Mirzapur (Screenshot 1)
pt_mirz = arcpy.PointGeometry(arcpy.Point(82.247778, 25.220000), sr_wgs84).projectAs(sr_web)
c_mirz_x, c_mirz_y = pt_mirz.firstPoint.X, pt_mirz.firstPoint.Y
bbox_mirz = box(c_mirz_x - 3000, c_mirz_y - 2000, c_mirz_x + 3000, c_mirz_y + 2000)

def load_fc(gdb, fc_name):
    full = os.path.join(gdb, fc_name)
    with arcpy.da.SearchCursor(full, ['SHAPE@WKT']) as cur:
        for row in cur:
            return wkt.loads(row[0])
    return None

s8_lb = load_fc(gdb_inter, 'Step8_Pruned_Left_Bank')
s8_rb = load_fc(gdb_inter, 'Step8_Pruned_Right_Bank')
s9_lb = load_fc(gdb_inter, 'Step9_Final_Smoothed_LB')
s9_rb = load_fc(gdb_inter, 'Step9_Final_Smoothed_RB')
env = load_fc(gdb_inter, 'Step5_Pruned_Channel_Envelope')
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

for spot_name, bbox, cx, cy in [("Mokama", bbox_mokama, c_mok_x, c_mok_y), ("Mirzapur", bbox_mirz, c_mirz_x, c_mirz_y)]:
    water_geoms = []
    with arcpy.da.SearchCursor(water_fc, ['SHAPE@WKT']) as cur:
        for row in cur:
            g = wkt.loads(row[0])
            if g.intersects(bbox):
                inter = g.intersection(bbox)
                if not inter.is_empty:
                    water_geoms.append(inter)
                    
    fig, axes = plt.subplots(1, 2, figsize=(18, 9))
    
    # Left: Step 8 (Before Snapper)
    ax1 = axes[0]
    ax1.set_title(f"{spot_name}: STEP 8 PRUNED BANKLINES (Before Snapper)\nClean Fluvial Continuity", fontsize=12)
    ax1.set_facecolor('#dcd6c8')
    for wg in water_geoms:
        plot_geom(ax1, wg, color='#184e77', alpha=0.8)
    if env:
        plot_geom(ax1, env.intersection(bbox), color='#8ea604', alpha=0.3)
    if s8_lb:
        plot_geom(ax1, s8_lb.intersection(bbox), color='#2ca02c', linewidth=2.5, label='Step8 LB')
    if s8_rb:
        plot_geom(ax1, s8_rb.intersection(bbox), color='#1f77b4', linewidth=2.5, label='Step8 RB')
    ax1.set_xlim(bbox.bounds[0], bbox.bounds[2])
    ax1.set_ylim(bbox.bounds[1], bbox.bounds[3])
    ax1.grid(True, linestyle=':', alpha=0.5)
    ax1.legend(loc='upper right')
    
    # Right: Step 9 (After Snapper)
    ax2 = axes[1]
    ax2.set_title(f"{spot_name}: STEP 9 FINAL BANKLINES (After Snapper)\nSpikes, Comb Oscillations & Knots", fontsize=12)
    ax2.set_facecolor('#dcd6c8')
    for wg in water_geoms:
        plot_geom(ax2, wg, color='#184e77', alpha=0.8)
    if env:
        plot_geom(ax2, env.intersection(bbox), color='#8ea604', alpha=0.3)
    if s9_lb:
        plot_geom(ax2, s9_lb.intersection(bbox), color='#ff7f0e', linewidth=2.5, label='Step9 LB')
    if s9_rb:
        plot_geom(ax2, s9_rb.intersection(bbox), color='#9467bd', linewidth=2.5, label='Step9 RB')
    ax2.set_xlim(bbox.bounds[0], bbox.bounds[2])
    ax2.set_ylim(bbox.bounds[1], bbox.bounds[3])
    ax2.grid(True, linestyle=':', alpha=0.5)
    ax2.legend(loc='upper right')
    
    out_path = rf'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\step8_vs_step9_{spot_name.lower()}.png'
    plt.tight_layout()
    plt.savefig(out_path, dpi=150)
    plt.close()
    print(f"Saved: {out_path}")
