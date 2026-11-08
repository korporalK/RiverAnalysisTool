import arcpy
from shapely.wkt import loads as load_wkt

for gdb in [r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb',
            r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb']:
    fc = f"{gdb}\\test_jordan_lb"
    print(f"\n=== {fc} ===")
    fields = [f.name for f in arcpy.ListFields(fc)]
    print(f"Fields: {fields}")
    with arcpy.da.SearchCursor(fc, ['OID@', 'SHAPE@WKT'] + ([f for f in ['Name', 'Length_km', 'Shape_Length'] if f in fields])) as cur:
        for row in cur:
            geom = load_wkt(row[1])
            print(f"  OID {row[0]}: type={geom.geom_type}, length={geom.length/1000.0:.2f} km, other={row[2:]}")
            # Check Y at X=9498000
            from shapely.geometry import LineString
            v = LineString([(9498000, 2935000), (9498000, 2960000)])
            inter = geom.intersection(v)
            print(f"    Intersection at X=9498000: {inter}")
