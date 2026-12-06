import arcpy
import os
from shapely.geometry import shape, Point, box, LineString, MultiLineString, Polygon, MultiPolygon
from shapely.ops import substring
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from RiverBodyExtractor import bridge_channel_gaps

gdb_prod = r"c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb"
gdb_inter = r"c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb"

raw_guide = shape(next(arcpy.da.SearchCursor(os.path.join(gdb_prod, "Ganga_Centerline_Simplified"), ["SHAPE@"]))[0].__geo_interface__)
guide = LineString([c for g in raw_guide.geoms for c in g.coords]) if isinstance(raw_guide, MultiLineString) else raw_guide
sub_guide = substring(guide, 990_000, 1035_000)

minx, miny, maxx, maxy = sub_guide.bounds
margin = 6000
bbox = box(minx - margin, miny - margin, maxx + margin, maxy + margin)

s2_fc = os.path.join(gdb_inter, "Step2_Reach_Span_Filtered")
polys = []
with arcpy.da.SearchCursor(s2_fc, ["SHAPE@"]) as cur:
    for row in cur:
        g = shape(row[0].__geo_interface__)
        if g.intersects(bbox):
            polys.append(g)

print(f"Polys in reach 990-1035km: {len(polys)}")

# Test with max_braid_gap_m = 2000.0, max_braid_dist_from_guide_m = 4000.0
solid, conns, records = bridge_channel_gaps(
    channel_polygons=polys,
    guide_line=sub_guide,
    bridge_width_m=600.0,
    welding_buffer_m=15.0,
    max_bridge_gap_m=35000.0,
    max_island_area_m2=1_000_000.0,
    max_braid_gap_m=2000.0,
    min_braid_area_m2=30_000.0,
    min_braid_char_width_m=25.0,
    max_braid_dist_from_guide_m=4000.0,
    return_records=True
)

print(f"Connectors injected: {len(records)}")
for r in records:
    c_type = r["connector_type"]
    gap = r["gap_length_m"]
    st0 = r["station_start_m"] / 1000.0
    st1 = r["station_end_m"] / 1000.0
    print(f"  Type: {c_type}, gap: {gap}m, stn: {st0:.1f}-{st1:.1f}km")
