# -*- coding: utf-8 -*-
"""
audit_test_reach_banklines.py

Audits the extracted Left and Right Banklines:
- Verifies orientation (upstream to downstream)
- Measures station monotonicity and detects any retrograde U-turns
- Verifies non-intersection between LB and RB (crossings = 0)
- Verifies self-intersection = 0
- Checks distance from centerline
- Compares with old banklines
"""

import math
import numpy as np
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon
from shapely.ops import transform, unary_union, split
import pyproj

# Let's import the extraction logic or run the audit directly
from test_slice_and_trace_banklines import lb_line, rb_line, cl_sub, start_lb_pt, end_lb_pt, start_rb_pt, end_rb_pt

print("--- AUDITING BANKLINE TOPOLOGY & MONOTONICITY ---")

# 1. Check orientation: should start near start_pt and end near end_pt
lb_p0 = Point(lb_line.coords[0])
lb_p1 = Point(lb_line.coords[-1])
if lb_p0.distance(start_lb_pt) > lb_p1.distance(start_lb_pt):
    lb_line = LineString(list(lb_line.coords)[::-1])
    print("Reversed LB line to orient upstream -> downstream")

rb_p0 = Point(rb_line.coords[0])
rb_p1 = Point(rb_line.coords[-1])
if rb_p0.distance(start_rb_pt) > rb_p1.distance(start_rb_pt):
    rb_line = LineString(list(rb_line.coords)[::-1])
    print("Reversed RB line to orient upstream -> downstream")

# 2. Check intersections
inter = lb_line.intersection(rb_line)
print(f"Intersection LB and RB: {inter.geom_type} (is_empty: {inter.is_empty})")
num_crossings = 0
if not inter.is_empty:
    if isinstance(inter, Point): num_crossings = 1
    elif hasattr(inter, 'geoms'): num_crossings = len(inter.geoms)
print(f"Number of crossings between LB and RB: {num_crossings}")

# Check self intersections
print(f"LB is_simple (no self-intersection): {lb_line.is_simple}")
print(f"RB is_simple (no self-intersection): {rb_line.is_simple}")

# 3. Check U-turns (station monotonicity along centerline)
def audit_uturns(line, cl, name):
    coords = list(line.coords)
    stations = [cl.project(Point(c)) for c in coords]
    
    # Check for significant backward movement (e.g. > 100 m retrograde)
    retrograde_events = []
    max_retrograde = 0.0
    for i in range(len(stations) - 1):
        ds = stations[i+1] - stations[i]
        if ds < -50.0: # moves backward by > 50 m
            retrograde_events.append((i, stations[i], stations[i+1], ds))
            if abs(ds) > max_retrograde:
                max_retrograde = abs(ds)
                
    print(f"\n{name} Monotonicity Audit:")
    print(f"  Total vertices: {len(coords)}")
    print(f"  Start station: {stations[0]/1000.0:.2f} km, End station: {stations[-1]/1000.0:.2f} km")
    print(f"  Retrograde segments (< -50 m): {len(retrograde_events)}")
    print(f"  Max single retrograde step: {max_retrograde:.1f} m")
    return len(retrograde_events)

lb_uturns = audit_uturns(lb_line, cl_sub, "Left Bank")
rb_uturns = audit_uturns(rb_line, cl_sub, "Right Bank")

print(f"\nTotal U-turns remaining: {lb_uturns + rb_uturns}")
