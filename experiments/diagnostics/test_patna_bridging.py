import arcpy
from shapely.wkt import loads as load_wkt
from shapely.geometry import box
import os

from RiverBodyExtractor import bridge_channel_gaps, REACH_TABLE, ReachDefinition

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb'
arcpy.env.workspace = gdb_path

s3_geoms = []
with arcpy.da.SearchCursor('Step3_Solid_Bankfull_Polygons', ['SHAPE@WKT']) as cur:
    for row in cur:
        if row[0]: s3_geoms.append(load_wkt(row[0]))

guide_line = None
with arcpy.da.SearchCursor('Step9_Final_Smoothed_Centerline', ['SHAPE@WKT']) as cur:
    for row in cur:
        if row[0]: guide_line = load_wkt(row[0])

# Patna reach: Station 1500 to 1600 km
# Filter s3_geoms to Patna region
b_patna_wide = box(9460000, 2930000, 9520000, 2965000)
patna_s3 = [g for g in s3_geoms if g.intersects(b_patna_wide)]
print(f"Patna S3 polygons: {len(patna_s3)}")

# Function for max_braid_gap:
def test_max_braid_gap(station_m: float) -> float:
    if 1500_000 <= station_m <= 1930_000:
        return 5000.0
    return 2500.0

def test_max_braid_dist(station_m: float) -> float:
    if 1500_000 <= station_m <= 1930_000:
        return 8000.0
    return 4500.0

def test_bridge_width(station_m: float) -> float:
    return 800.0

print("Running bridge_channel_gaps with enhanced braid gap & dist...")
solid_channel, gap_conn, conn_recs = bridge_channel_gaps(
    channel_polygons=patna_s3,
    guide_line=guide_line,
    bridge_width_m=test_bridge_width,
    welding_buffer_m=15.0,
    max_bridge_gap_m=35000.0,
    max_island_area_m2=1_000_000.0,
    max_braid_gap_m=test_max_braid_gap,
    min_braid_area_m2=30_000.0,
    min_braid_char_width_m=25.0,
    max_braid_dist_from_guide_m=test_max_braid_dist,
    return_records=True
)

print(f"Resulting solid_channel area: {solid_channel.area/1e6:.2f} km2, type: {solid_channel.geom_type}")
print(f"Injected connectors: {len(gap_conn)}")

# Check how much of water in Patna box is enclosed:
step2_geoms = []
with arcpy.da.SearchCursor('Step2_Reach_Span_Filtered', ['SHAPE@WKT']) as cur:
    for row in cur:
        if row[0]: step2_geoms.append(load_wkt(row[0]))

b_check = box(9480000, 2938000, 9510000, 2958000)
w_tot = 0
w_out = 0
for wg in step2_geoms:
    if wg.intersects(b_check):
        c = wg.intersection(b_check)
        w_tot += c.area
        out = c.difference(solid_channel)
        w_out += out.area

print(f"Patna box: water total={w_tot/1e6:.2f} km2, water outside new solid envelope={w_out/1e6:.2f} km2 ({w_out/max(w_tot,1)*100:.2f}%)")
