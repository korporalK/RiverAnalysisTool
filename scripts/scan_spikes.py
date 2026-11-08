import arcpy
import math

gdb = r"c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb"
sr_geo = arcpy.SpatialReference(4326)
sr_proj = arcpy.SpatialReference(3857)

def to_geo(x, y):
    pt = arcpy.PointGeometry(arcpy.Point(x, y), sr_proj)
    pt_g = pt.projectAs(sr_geo)
    return pt_g.firstPoint.X, pt_g.firstPoint.Y

def find_acute_spikes_and_u_turns(fc_path):
    spikes = []
    with arcpy.da.SearchCursor(fc_path, ["SHAPE@"]) as cur:
        for row in cur:
            geom = row[0]
            for part_idx, part in enumerate(geom):
                pts = [p for p in part if p is not None]
                n = len(pts)
                print(f"Total vertices in {fc_path}: {n}")
                
                # Check 1: 3-point acute angle (sharp needle spike)
                for i in range(1, n - 1):
                    p0, p1, p2 = pts[i-1], pts[i], pts[i+1]
                    v1x, v1y = p0.X - p1.X, p0.Y - p1.Y
                    v2x, v2y = p2.X - p1.X, p2.Y - p1.Y
                    l1 = math.hypot(v1x, v1y)
                    l2 = math.hypot(v2x, v2y)
                    if l1 > 20 and l2 > 20:
                        dot = (v1x * v2x + v1y * v2y) / (l1 * l2)
                        dot = max(-1.0, min(1.0, dot))
                        angle_deg = math.degrees(math.acos(dot)) # angle between vectors pointing away from apex
                        if angle_deg < 30.0:
                            lon, lat = to_geo(p1.X, p1.Y)
                            spikes.append({
                                "type": "needle",
                                "idx": i,
                                "x": p1.X, "y": p1.Y,
                                "lon": lon, "lat": lat,
                                "angle": angle_deg,
                                "length": (l1 + l2) / 2
                            })
                
                # Check 2: Multi-vertex narrow U-turn / self-retracing loop
                # Check if bankline travels distance L along curve, but start and end are separated by tiny neck < 150m
                step = 10 # sample every 10 vertices
                for i in range(0, n - 50, 5):
                    for span in range(15, 120, 5):
                        j = i + span
                        if j >= n:
                            break
                        pi, pj = pts[i], pts[j]
                        neck_dist = math.hypot(pj.X - pi.X, pj.Y - pi.Y)
                        # curve length
                        curve_len = sum(math.hypot(pts[k+1].X - pts[k].X, pts[k+1].Y - pts[k].Y) for k in range(i, j))
                        if curve_len > 400 and neck_dist < 100 and curve_len / neck_dist > 5.0:
                            # find mid apex
                            mid_k = i + span // 2
                            lon, lat = to_geo(pts[mid_k].X, pts[mid_k].Y)
                            spikes.append({
                                "type": "narrow_loop",
                                "start_idx": i, "end_idx": j,
                                "mid_idx": mid_k,
                                "x": pts[mid_k].X, "y": pts[mid_k].Y,
                                "lon": lon, "lat": lat,
                                "neck": neck_dist,
                                "curve_len": curve_len
                            })
                            break
    return spikes

spikes_rb = find_acute_spikes_and_u_turns(f"{gdb}/test_jordan_rb")
print(f"\nFound {len(spikes_rb)} potential spikes/loops in test_jordan_rb:")
for s in spikes_rb[:20]:
    if s["type"] == "needle":
        print(f"  Needle spike at idx={s['idx']}: angle={s['angle']:.1f}deg, len={s['length']:.1f}m, X={s['x']:.1f}, Y={s['y']:.1f}, Lon={s['lon']:.5f}, Lat={s['lat']:.5f}")
    else:
        print(f"  Narrow loop at idx={s['mid_idx']} ({s['start_idx']}..{s['end_idx']}): neck={s['neck']:.1f}m, len={s['curve_len']:.1f}m, X={s['x']:.1f}, Y={s['y']:.1f}, Lon={s['lon']:.5f}, Lat={s['lat']:.5f}")
