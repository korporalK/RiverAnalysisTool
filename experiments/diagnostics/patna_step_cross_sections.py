import arcpy
from shapely.wkt import loads as load_wkt
from shapely.geometry import box

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb'
arcpy.env.workspace = gdb_path

def get_geom(fc):
    with arcpy.da.SearchCursor(fc, ['SHAPE@WKT']) as cur:
        for row in cur:
            if row[0]: return load_wkt(row[0])
    return None

s5 = get_geom('Step5_Pruned_Channel_Envelope')
s6_lb = get_geom('Step6_Raw_Left_Bank')
s7_lb = get_geom('Step7_Trimmed_Left_Bank')
s8_lb = get_geom('Step8_Pruned_Left_Bank')
s9_lb = get_geom('Step9_Final_Smoothed_LB')
t_lb = get_geom('test_jordan_lb')

# In Screenshot 4, the pop-up was at 85°20'28"E, 25°34'22"N (X=9500129.0, Y=2946263.2).
# Let's inspect each step's Left Bank between X=9490000 and X=9505000:
# Specifically, what is the Y coordinate of the Left Bank across these X coordinates?
xs = [9490000, 9492000, 9494000, 9496000, 9498000, 9500000, 9502000, 9504000]

from shapely.geometry import LineString
print(f"{'X':10s} | {'S6_LB_Y':10s} | {'S7_LB_Y':10s} | {'S8_LB_Y':10s} | {'S9_LB_Y':10s} | {'test_LB_Y':10s} | {'S5_Top_Y':10s} | {'S5_Bot_Y':10s}")
print("-" * 85)

for x in xs:
    v_line = LineString([(x, 2935000), (x, 2960000)])
    
    def get_y(geom):
        if not geom: return "None"
        inter = geom.intersection(v_line)
        if inter.is_empty: return "Empty"
        if inter.geom_type == 'Point': return f"{inter.y:.1f}"
        if inter.geom_type == 'MultiPoint': return "/".join([f"{p.y:.1f}" for p in inter.geoms])
        return f"{inter.geom_type}"

    y_s6 = get_y(s6_lb)
    y_s7 = get_y(s7_lb)
    y_s8 = get_y(s8_lb)
    y_s9 = get_y(s9_lb)
    y_t = get_y(t_lb)
    
    # S5 top and bottom
    s5_inter = s5.intersection(v_line)
    if s5_inter.is_empty:
        s5_top, s5_bot = "None", "None"
    elif s5_inter.geom_type == 'LineString':
        s5_bot = f"{s5_inter.coords[0][1]:.1f}"
        s5_top = f"{s5_inter.coords[-1][1]:.1f}"
    elif s5_inter.geom_type == 'MultiLineString':
        s5_bot = f"{s5_inter.geoms[0].coords[0][1]:.1f}"
        s5_top = f"{s5_inter.geoms[-1].coords[-1][1]:.1f}"
    else:
        s5_top, s5_bot = "?", "?"

    print(f"{x:10d} | {y_s6:10s} | {y_s7:10s} | {y_s8:10s} | {y_s9:10s} | {y_t:10s} | {s5_top:10s} | {s5_bot:10s}")
