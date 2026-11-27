# -*- coding: utf-8 -*-
import sys, os
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, 'scripts')
import arcpy
from shapely.geometry import shape, Point, LineString, MultiLineString, Polygon, MultiPolygon
from RiverBodyExtractor import close_channel_belt_envelope

poly = Polygon([(0, -100), (5000, -100), (5000, 100), (0, 100)])
guide = LineString([(0, 0), (5000, 0)])

print("Testing close_channel_belt_envelope behavior:")
# Test 1: Explicit small closing radius (150 m)
res_150 = close_channel_belt_envelope(poly, guide, closing_radius_m=150.0, lateral_closing_radius_m=30.0)
print(f"  Explicit 150m radius: valid={res_150.is_valid}, area={res_150.area/1e6:.4f} km2")

# Test 2: Explicit radius 600 m (previously broken by < 700 check)
res_600 = close_channel_belt_envelope(poly, guide, closing_radius_m=600.0, lateral_closing_radius_m=100.0)
print(f"  Explicit 600m radius: valid={res_600.is_valid}, area={res_600.area/1e6:.4f} km2")

# Test 3: Adaptive closing
res_adapt = close_channel_belt_envelope(poly, guide, closing_radius_m="adaptive")
print(f"  Adaptive radius:     valid={res_adapt.is_valid}, area={res_adapt.area/1e6:.4f} km2")
