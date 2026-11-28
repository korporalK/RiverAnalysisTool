import arcpy
import shapely
from shapely import wkt
from shapely.geometry import box, shape, LineString, MultiLineString, Polygon, MultiPolygon
import matplotlib.pyplot as plt
import os

gdb = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'

# Define spots
spots = [
    {
        'id': 'Spot1_Screenshot1',
        'desc': 'Mirzapur loop / sandbar detour (Screenshot 1)',
        'lon': 82.247778, 'lat': 25.220000, # 82°14'52"E, 25°13'12"N
        'width_m': 10000, 'height_m': 8000
    },
    {
        'id': 'Spot2_Screenshot2',
        'desc': 'Mokama dry land crossing / hairpin loop (Screenshot 2)',
        'lon': 85.736389, 'lat': 25.530833, # 85°44'11"E, 25°31'51"N
        'width_m': 12000, 'height_m': 8000
    },
    {
        'id': 'Spot3_Screenshot3',
        'desc': 'Sirsa / Prayagraj meander gap (Screenshot 3)',
        'lon': 82.218889, 'lat': 25.296667, # 82°13'8"E, 25°17'48"N
        'width_m': 30000, 'height_m': 18000
    }
]

# Convert lon/lat to EPSG:3857 using arcpy PointGeometry
sr_wgs84 = arcpy.SpatialReference(4326)
sr_web = arcpy.SpatialReference(3857)

for spot in spots:
    pt = arcpy.PointGeometry(arcpy.Point(spot['lon'], spot['lat']), sr_wgs84).projectAs(sr_web)
    spot['x'] = pt.firstPoint.X
    spot['y'] = pt.firstPoint.Y
    print(f"{spot['id']}: X={spot['x']:.1f}, Y={spot['y']:.1f}")

# Read layers from Ganga_Intermediate1.gdb
layers = ['test_jordan_lb', 'test_jordan_rb', 'test_jordan_water_envelope', 
          'walkthrough_jordan_lb', 'walkthrough_jordan_rb', 'walkthrough_water_envelope']

geoms = {}
for lyr in layers:
    with arcpy.da.SearchCursor(os.path.join(gdb, lyr), ['SHAPE@WKT']) as cur:
        for row in cur:
            geoms[lyr] = shapely.wkt.loads(row[0])

# Also check raw water from Step2 in Ganga.gdb
water_fcs = [r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb\Ganga_2022_Stage1_Raw_Water_Polygons']

for spot in spots:
    x0 = spot['x'] - spot['width_m'] / 2
    x1 = spot['x'] + spot['width_m'] / 2
    y0 = spot['y'] - spot['height_m'] / 2
    y1 = spot['y'] + spot['height_m'] / 2
    bbox = box(x0, y0, x1, y1)
    
    print(f"\n--- Checking {spot['id']} ({spot['desc']}) ---")
    print(f"BBox: X=[{x0:.1f}, {x1:.1f}], Y=[{y0:.1f}, {y1:.1f}]")
    
    # Check current test_jordan_lb & test_jordan_rb
    for lyr in ['test_jordan_lb', 'test_jordan_rb', 'walkthrough_jordan_lb', 'walkthrough_jordan_rb']:
        g = geoms[lyr]
        inter = g.intersection(bbox)
        if not inter.is_empty:
            print(f"  {lyr} in bbox: length={inter.length:.1f}m, type={inter.geom_type}")
            if inter.geom_type == 'LineString':
                print(f"    Simple: {inter.is_simple}")
            elif inter.geom_type == 'MultiLineString':
                print(f"    Parts: {len(inter.geoms)}, all simple: {all(p.is_simple for p in inter.geoms)}")

print("\nDone inspect.")
