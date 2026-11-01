import arcpy
from shapely.wkt import loads as load_wkt
from shapely.geometry import box, Polygon, MultiPolygon
from shapely.strtree import STRtree

from RiverBodyExtractor import slice_distributary_mouths

gdbi = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb'
arcpy.env.workspace = gdbi

guide_line = None
with arcpy.da.SearchCursor('Step9_Final_Smoothed_Centerline', ['SHAPE@WKT']) as cur:
    for row in cur: guide_line = load_wkt(row[0])

step2_geoms = []
with arcpy.da.SearchCursor("Step2_Reach_Span_Filtered", ['SHAPE@WKT']) as cur:
    for row in cur:
        if row[0]: step2_geoms.append(load_wkt(row[0]))

s2_water_tree = STRtree(step2_geoms)

b_patna = box(9480000, 2935000, 9510000, 2960000)

with arcpy.da.SearchCursor('Step3_Solid_Bankfull_Polygons', ['SHAPE@WKT']) as cur:
    for row in cur:
        if row[0]:
            g = load_wkt(row[0])
            if g.area >= 500_000.0 and g.intersects(b_patna):
                print(f"\nTesting polygon area={g.area/1e6:.2f} km2 in Patna box...")
                g_sliced = slice_distributary_mouths(
                    g,
                    guide_line,
                    primary_water=s2_water_tree,
                    max_mouth_width_m=280.0,
                    min_divergence_angle_deg=30.0,
                    reconvergence_lookahead_km=15.0,
                    min_branch_water_area_sqkm=1.0,
                    preserve_holes=True
                )
                print(f"Original type={g.geom_type}, area={g.area/1e6:.2f} km2")
                print(f"Sliced type={g_sliced.geom_type}, area={g_sliced.area/1e6:.2f} km2")
                if g_sliced.geom_type == 'MultiPolygon':
                    print(f"Number of parts after slice: {len(g_sliced.geoms)}")
                    for idx, p in enumerate(g_sliced.geoms):
                        print(f"  Part {idx}: area={p.area/1e6:.2f} km2, centroid=({p.centroid.x:.1f}, {p.centroid.y:.1f})")
