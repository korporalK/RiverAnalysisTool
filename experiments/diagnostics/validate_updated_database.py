import arcpy
import shapely
from shapely import wkt
from shapely.geometry import box, Point, LineString, MultiLineString, Polygon, MultiPolygon
from shapely.strtree import STRtree
import matplotlib.pyplot as plt
import os
import numpy as np
import math

gdb_int1 = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
gdb_inter = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb'
gdb_ganga = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'

sr_wgs84 = arcpy.SpatialReference(4326)
sr_web = arcpy.SpatialReference(3857)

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

def flatten_line(line):
    if isinstance(line, MultiLineString):
        coords = []
        for g in line.geoms:
            coords.extend(list(g.coords))
        return LineString(coords)
    return line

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

def run_full_validation():
    print("=" * 80)
    print("AUDIT & VERIFICATION OF GANGA_INTERMEDIATE1.GDB")
    print("=" * 80)

    # 1. Inspect Feature Classes
    layers = [
        'test_jordan_lb', 'test_jordan_rb', 'test_jordan_water_envelope',
        'walkthrough_jordan_lb', 'walkthrough_jordan_rb', 'walkthrough_water_envelope'
    ]
    
    geoms = {}
    for lyr in layers:
        fc = os.path.join(gdb_int1, lyr)
        if not arcpy.Exists(fc):
            print(f"ERROR: {lyr} does not exist in {gdb_int1}!")
            return
        cnt = int(arcpy.management.GetCount(fc)[0])
        desc = arcpy.Describe(fc)
        if desc.shapeType == 'Polygon':
            fields = ['OID@', 'Name', 'Area_km2', 'SHAPE@AREA', 'SHAPE@WKT']
            with arcpy.da.SearchCursor(fc, fields) as cur:
                for row in cur:
                    g = wkt.loads(row[4])
                    geoms[lyr] = g
                    print(f"{lyr} (OID {row[0]}): Name={row[1]}, Area={row[2]} km2 (Shape_Area={row[3]/1e6:.3f} km2), Type={g.geom_type}")
        else:
            fields = ['OID@', 'Name', 'Length_km', 'SHAPE@LENGTH', 'SHAPE@WKT']
            with arcpy.da.SearchCursor(fc, fields) as cur:
                for row in cur:
                    g = wkt.loads(row[4])
                    geoms[lyr] = g
                    print(f"{lyr} (OID {row[0]}): Name={row[1]}, Length={row[2]} km (Shape_Length={row[3]/1000.0:.3f} km), Type={g.geom_type}")

    lb = geoms['test_jordan_lb']
    rb = geoms['test_jordan_rb']
    env = geoms['test_jordan_water_envelope']
    w_lb = geoms['walkthrough_jordan_lb']
    w_rb = geoms['walkthrough_jordan_rb']
    w_env = geoms['walkthrough_water_envelope']

    # 2. Topological Invariant Checks
    print("\n--- Topological Invariant Verification ---")
    print(f"1. test_jordan_lb is_simple:        {lb.is_simple}")
    print(f"2. test_jordan_rb is_simple:        {rb.is_simple}")
    print(f"3. test_jordan_lb crosses rb:       {lb.crosses(rb)}")
    print(f"4. test_jordan_lb distance to rb:   {lb.distance(rb):.2f} m (threshold >= 30m)")
    print(f"5. walkthrough_lb is_simple:        {w_lb.is_simple}")
    print(f"6. walkthrough_rb is_simple:        {w_rb.is_simple}")
    print(f"7. walkthrough_lb crosses rb:       {w_lb.crosses(w_rb)}")
    print(f"8. walkthrough_lb distance to rb:   {w_lb.distance(w_rb):.2f} m (threshold >= 30m)")
    print(f"9. Envelope area (test):            {env.area/1e6:.2f} km2")
    print(f"10. Envelope area (walkthrough):    {w_env.area/1e6:.2f} km2")

    # 3. Specific Spot Audits
    spots = [
        {
            'name': 'Spot 1: Mirzapur Sandbar Detour (Screenshot 1)',
            'lon': 82.247778, 'lat': 25.220000,
            'w': 6000, 'h': 4000,
            'out': r'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\final_audit_spot1_mirzapur.png'
        },
        {
            'name': 'Spot 2: Mokama Dry Land Excursion & Comb Spikes (Screenshot 2)',
            'lon': 85.736389, 'lat': 25.530833,
            'w': 6000, 'h': 3500,
            'out': r'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\final_audit_spot2_mokama.png'
        },
        {
            'name': 'Spot 3: Sirsa / Prayagraj Meander Gap (Screenshot 3)',
            'lon': 82.218889, 'lat': 25.296667,
            'w': 28000, 'h': 16000,
            'out': r'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\final_audit_spot3_sirsa.png'
        }
    ]

    water_fc = os.path.join(gdb_ganga, 'Ganga_2022_Stage1_Raw_Water_Polygons')
    guide = load_layer(gdb_ganga, 'Ganga_Centerline_Simplified')

    print("\n--- Spot-Specific Metrics & Rendering ---")
    for spot in spots:
        pt = arcpy.PointGeometry(arcpy.Point(spot['lon'], spot['lat']), sr_wgs84).projectAs(sr_web)
        cx, cy = pt.firstPoint.X, pt.firstPoint.Y
        w, h = spot['w'], spot['h']
        bbox = box(cx - w/2, cy - h/2, cx + w/2, cy + h/2)

        sub_lb = lb.intersection(bbox)
        sub_rb = rb.intersection(bbox)
        sub_w_lb = w_lb.intersection(bbox)
        sub_w_rb = w_rb.intersection(bbox)

        print(f"\n{spot['name']}:")
        print(f"  test_jordan_lb in bbox: length={sub_lb.length/1000.0:.2f} km, is_simple={sub_lb.is_simple}")
        print(f"  test_jordan_rb in bbox: length={sub_rb.length/1000.0:.2f} km, is_simple={sub_rb.is_simple}")
        print(f"  walkthrough_lb in bbox: length={sub_w_lb.length/1000.0:.2f} km, is_simple={sub_w_lb.is_simple}")
        print(f"  walkthrough_rb in bbox: length={sub_w_rb.length/1000.0:.2f} km, is_simple={sub_w_rb.is_simple}")

        # Render high-res map
        water_geoms = []
        with arcpy.da.SearchCursor(water_fc, ['SHAPE@WKT']) as cur:
            for row in cur:
                g = wkt.loads(row[0])
                if g.intersects(bbox):
                    inter = g.intersection(bbox)
                    if not inter.is_empty:
                        water_geoms.append(inter)

        fig, ax = plt.subplots(figsize=(12, 8))
        ax.set_title(f"{spot['name']}\nValidated Final Post-Fix State in Ganga_Intermediate1.gdb", fontsize=12)
        ax.set_facecolor('#dcd6c8')
        for wg in water_geoms:
            plot_geom(ax, wg, color='#184e77', alpha=0.85)
        if env:
            plot_geom(ax, env.intersection(bbox), color='#8ea604', alpha=0.35)
        if guide:
            plot_geom(ax, guide.intersection(bbox), color='#666666', linestyle='--', linewidth=1.5, label='Guide Centerline')
        plot_geom(ax, sub_lb, color='#f77f00', linewidth=2.5, label='test_jordan_lb (orange)')
        plot_geom(ax, sub_rb, color='#7209b7', linewidth=2.5, label='test_jordan_rb (purple)')
        plot_geom(ax, sub_w_lb, color='#2ca02c', linestyle=':', linewidth=2.0, label='walkthrough_jordan_lb (green dotted)')
        plot_geom(ax, sub_w_rb, color='#4361ee', linestyle=':', linewidth=2.0, label='walkthrough_jordan_rb (blue dotted)')

        ax.set_xlim(cx - w/2, cx + w/2)
        ax.set_ylim(cy - h/2, cy + h/2)
        ax.grid(True, linestyle=':', alpha=0.5)
        ax.legend(loc='upper right')
        plt.tight_layout()
        plt.savefig(spot['out'], dpi=150)
        plt.close()
        print(f"  Rendered: {spot['out']}")

    print("\nValidation complete.")

if __name__ == '__main__':
    run_full_validation()

