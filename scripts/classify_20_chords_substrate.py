# -*- coding: utf-8 -*-
"""
classify_20_chords_substrate.py

For each of the 20 longest bridge chords (>= 500m):
1. Determines start point, end point, midpoint
2. Checks substrate:
   - Does it cross Open Water (intersects Stage 1 raw water)?
   - Does it cross Dry Sand (within Active Channel Belt)?
   - Does it cross Terrestrial Floodplain Land (outside Active Channel Belt)?
"""

import os
import math
import arcpy
from shapely.geometry import shape, LineString, Point
from shapely.prepared import prep

ganga_gdb = os.path.abspath("Ganga.gdb")
fc_lb = os.path.join(ganga_gdb, "Annual_Left_Banks")
fc_rb = os.path.join(ganga_gdb, "Annual_Right_Banks")
fc_s1 = os.path.join(ganga_gdb, "Ganga_2022_Stage1_Raw_Water_Polygons")
fc_belt = os.path.join(ganga_gdb, "Active_Channel_Belt_Data_Derived")

with arcpy.da.SearchCursor(fc_belt, ["SHAPE@"]) as cur:
    belt = shape(next(cur)[0].__geo_interface__)
prep_belt = prep(belt)

water_polys = [shape(r[0].__geo_interface__) for r in arcpy.da.SearchCursor(fc_s1, ["SHAPE@"])]
from shapely.strtree import STRtree
water_tree = STRtree(water_polys)

sr_geo = arcpy.SpatialReference(4326)
sr_3857 = arcpy.SpatialReference(3857)

chords = []
for fc, bank in [(fc_lb, "Left"), (fc_rb, "Right")]:
    with arcpy.da.SearchCursor(fc, ["OID@", "SHAPE@"]) as cur:
        for oid, geom in cur:
            for part in geom:
                for i in range(len(part) - 1):
                    p1 = part[i]
                    p2 = part[i+1]
                    dist = math.hypot(p2.X - p1.X, p2.Y - p1.Y)
                    if dist >= 500.0:
                        ls = LineString([(p1.X, p1.Y), (p2.X, p2.Y)])
                        mid = ls.interpolate(0.5, normalized=True)
                        pt_geo = arcpy.PointGeometry(arcpy.Point(mid.x, mid.y), sr_3857).projectAs(sr_geo)
                        
                        # Substrate classification:
                        # 1. Does line intersect water?
                        near_indices = water_tree.query(ls)
                        inter_water = any(ls.intersects(water_polys[int(idx)]) for idx in near_indices)
                        
                        # 2. Does midpoint or line lie in belt?
                        in_belt = prep_belt.intersects(ls) or prep_belt.contains(mid)
                        
                        if inter_water and in_belt:
                            substrate = "Open Water & Sand Sill"
                        elif in_belt:
                            substrate = "Dry Braid Sand Bar"
                        else:
                            substrate = "Floodplain Land / Agricultural Margin"
                            
                        chords.append({
                            "bank": bank,
                            "length_m": dist,
                            "lon": pt_geo.firstPoint.X,
                            "lat": pt_geo.firstPoint.Y,
                            "substrate": substrate
                        })

chords.sort(key=lambda c: c["length_m"], reverse=True)

print("=" * 105)
print("SUBSTRATE CLASSIFICATION FOR TOP 20 LONGEST BRIDGE CHORDS")
print("=" * 105)
header = f"{'Rank':<5} | {'Bank':<6} | {'Gap_Length_m':<14} | {'Longitude':<12} | {'Latitude':<12} | {'Substrate Crossed'}"
print(header)
print("-" * 105)

for rk, c in enumerate(chords[:20], 1):
    print(f"{rk:<5} | {c['bank']:<6} | {c['length_m']:<14.1f} | {c['lon']:<12.5f} | {c['lat']:<12.5f} | {c['substrate']}")

print("=" * 105)
