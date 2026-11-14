import arcpy, pyproj, math, numpy as np
from shapely import wkt
from shapely.geometry import Point

gdb_clean = 'C:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga_Current_Banklines.gdb'
tf_3857_to_4326 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:4326', always_xy=True).transform
tf_3857_to_utm44 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:32644', always_xy=True).transform
tf_3857_to_utm45 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:32645', always_xy=True).transform
tf_4326_to_3857 = pyproj.Transformer.from_crs('EPSG:4326', 'EPSG:3857', always_xy=True).transform

with arcpy.da.SearchCursor(f'{gdb_clean}/Ganga_2022_Left_Bank_Stage3', ['SHAPE@WKT']) as cur:
    lb_s3 = wkt.loads(next(cur)[0])
if lb_s3.geom_type == 'MultiLineString': lb_s3 = max(lb_s3.geoms, key=lambda g: g.length)
lb_coords = list(lb_s3.coords)

with arcpy.da.SearchCursor(f'{gdb_clean}/Ganga_2022_Right_Bank_Stage3', ['SHAPE@WKT']) as cur:
    rb_s3 = wkt.loads(next(cur)[0])
if rb_s3.geom_type == 'MultiLineString': rb_s3 = max(rb_s3.geoms, key=lambda g: g.length)
rb_coords = list(rb_s3.coords)

print(f"LB coords count: {len(lb_coords)} | RB coords count: {len(rb_coords)}")

# Let's inspect features:
features = [
    ('Budaun Arrow Ditch', lb_coords, (78.97160206, 27.83553295), (78.97442660, 27.84227181), 44),
    ('Budaun Macro-Meander', lb_coords, (78.50507060, 28.09017702), (78.53608594, 28.05456978), 44),
    ('Kannauj Tributary Hook', lb_coords, (80.07212450, 26.90421890), (80.07551820, 26.90381040), 44),
    ('Kannauj Meander Loop', lb_coords, (79.94095671, 27.14194557), (79.97162535, 27.09899638), 44),
    ('Kanpur North', lb_coords, (80.34751280, 26.50812940), (80.35418290, 26.50541920), 44),
    ('Case 1 Mirzapur RB', rb_coords, (82.07525426, 25.27601730), (82.07620787, 25.27402221), 44),
    ('Mirzapur LB Loop', lb_coords, (82.08147079, 25.30466491), (82.12099671, 25.28452096), 44),
    ('Case 2 Chapra', lb_coords, (84.64710549, 25.76199884), (84.65340915, 25.75961541), 45),
    ('Case 3 Danapur', rb_coords, (84.73351920, 25.69812940), (84.73691820, 25.69618290), 45),
    ('Case 4 Patna Digha', rb_coords, (85.06412840, 25.63819280), (85.06631920, 25.63718290), 45),
    ('Munger North', lb_coords, (86.46812840, 25.38519280), (86.48831920, 25.37818290), 45),
    ('Reach B Outer Arc', lb_coords, (78.96922094, 27.83736614), (78.97490530, 27.83440346), 44)
]

for name, coords, p1_ll, p2_ll, zone in features:
    tf_u = tf_3857_to_utm44 if zone == 44 else tf_3857_to_utm45
    p1_wm = tf_4326_to_3857(*p1_ll)
    p2_wm = tf_4326_to_3857(*p2_ll)
    i1 = min(range(len(coords)), key=lambda k: Point(coords[k]).distance(Point(p1_wm)))
    i2 = min(range(len(coords)), key=lambda k: Point(coords[k]).distance(Point(p2_wm)))
    if i1 > i2: i1, i2 = i2, i1
    c1 = coords[i1]; c2 = coords[i2]
    c1_ll = tf_3857_to_4326(c1[0], c1[1]); c2_ll = tf_3857_to_4326(c2[0], c2[1])
    p1_u = tf_u(c1[0], c1[1]); p2_u = tf_u(c2[0], c2[1])
    chord_u = math.hypot(p2_u[0]-p1_u[0], p2_u[1]-p1_u[1])
    # Path length
    pts_u = [tf_u(coords[k][0], coords[k][1]) for k in range(i1, i2+1)]
    path_len_u = sum(math.hypot(pts_u[k+1][0]-pts_u[k][0], pts_u[k+1][1]-pts_u[k][1]) for k in range(len(pts_u)-1))
    print(f"{name:25s}: i=({i1:5d}, {i2:5d}) | Chord={chord_u:8.2f} m | L={path_len_u:8.2f} m | Net={chord_u - path_len_u:8.2f} m")
    print(f"   Start: ({c1_ll[0]:.8f}, {c1_ll[1]:.8f}) -> End: ({c2_ll[0]:.8f}, {c2_ll[1]:.8f})")
