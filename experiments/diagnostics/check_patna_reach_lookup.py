import arcpy
from shapely.wkt import loads as load_wkt
from shapely.geometry import box

from RiverBodyExtractor import get_reach_config, get_max_braid_gap, get_max_braid_dist_from_guide, REACH_TABLE

guide_line = None
with arcpy.da.SearchCursor(r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb\Step9_Final_Smoothed_Centerline', ['SHAPE@WKT']) as cur:
    for row in cur: guide_line = load_wkt(row[0])

# Patna polygon Poly 10: centroid (9496123.4, 2954834.4)
from shapely.geometry import Point
p10 = Point(9496123.4, 2954834.4)
s10 = guide_line.project(p10)
d10 = guide_line.distance(p10)
rc10 = get_reach_config(s10)

print(f"Poly 10: station={s10/1000.0:.2f} km, dist_to_guide={d10:.1f} m")
print(f"Reach: {rc10.name} [{rc10.station_start_m/1000.0:.1f} - {rc10.station_end_m/1000.0:.1f} km]")
print(f"max_braid_gap_m = {rc10.max_braid_gap_m} m")
print(f"max_braid_dist_from_guide_m = {rc10.max_braid_dist_from_guide_m} m")

# Also check Poly 4: centroid (9493015.6, 2954828.5)
p4 = Point(9493015.6, 2954828.5)
s4 = guide_line.project(p4)
d4 = guide_line.distance(p4)
rc4 = get_reach_config(s4)
print(f"\nPoly 4: station={s4/1000.0:.2f} km, dist_to_guide={d4:.1f} m")
print(f"Reach: {rc4.name} [{rc4.station_start_m/1000.0:.1f} - {rc4.station_end_m/1000.0:.1f} km]")
print(f"max_braid_gap_m = {rc4.max_braid_gap_m} m")
print(f"max_braid_dist_from_guide_m = {rc4.max_braid_dist_from_guide_m} m")
