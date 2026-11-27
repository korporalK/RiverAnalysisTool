# -*- coding: utf-8 -*-
"""
verify_braid_aware_slice.py

Verifies the braid-aware slice_distributary_mouths on:
1. Haridwar Upper Ganga Canal intake (must be cut)
2. Mirzapur Island active braid channel (must be kept)
"""
import sys, os
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, 'scripts')
import arcpy
from shapely.geometry import shape, Point, LineString, MultiLineString, Polygon, MultiPolygon
from shapely.strtree import STRtree
from RiverBodyExtractor import slice_distributary_mouths

gdb_inter = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb'
gdb_prod = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'

# Load guide line
with arcpy.da.SearchCursor(f'{gdb_prod}/Ganga_Centerline_Simplified', ['SHAPE@']) as cur:
    g = shape(next(cur)[0].__geo_interface__)
    guide = LineString([c for p in g.geoms for c in p.coords]) if isinstance(g, MultiLineString) else g

# Load Step 2 filtered active water
step2_polys = []
with arcpy.da.SearchCursor(f'{gdb_inter}/Step2_Reach_Span_Filtered', ['SHAPE@']) as cur:
    for row in cur:
        g = shape(row[0].__geo_interface__)
        if isinstance(g, Polygon):
            step2_polys.append(g)
        elif isinstance(g, MultiPolygon):
            step2_polys.extend(list(g.geoms))
s2_tree = STRtree(step2_polys)

# Test 1: Haridwar Upper Ganga Canal Intake
haridwar_poly = None
with arcpy.da.SearchCursor(f'{gdb_inter}/Step3_Solid_Bankfull_Polygons', ['SHAPE@']) as cur:
    for row in cur:
        p = shape(row[0].__geo_interface__)
        s = guide.project(p.centroid) / 1000.0
        if 90.0 <= s <= 98.0 and p.area > 1e6:
            haridwar_poly = p
            break

print("=================================================================")
print("TEST 1: HARIDWAR UPPER GANGA CANAL INTAKE")
print("=================================================================")
print(f"Feature: Mayapur Barrage & Canal Intake (Station ~94.7 km)")
print(f"Before Area: {haridwar_poly.area / 1e6:.6f} km2 ({haridwar_poly.area / 1e4:.2f} ha)")
h_after = slice_distributary_mouths(
    haridwar_poly,
    guide,
    primary_water=s2_tree,
    max_mouth_width_m=280.0,
    min_divergence_angle_deg=30.0,
    reconvergence_lookahead_km=15.0,
    min_branch_water_area_sqkm=1.0,
    preserve_holes=True
)
print(f"After Area:  {h_after.area / 1e6:.6f} km2 ({h_after.area / 1e4:.2f} ha)")
h_cut_area = haridwar_poly.area - h_after.area
print(f"Cut Area:    {h_cut_area / 1e6:.6f} km2 ({h_cut_area / 1e4:.2f} ha)")
canal_cut_status = "CUT (SUCCESS)" if h_cut_area > 10000.0 else "NOT CUT (FAILED)"
print(f"Result:      Canal is {canal_cut_status}")

# Test 2: Mirzapur Island Active Braid Channel
mirzapur_polys = []
with arcpy.da.SearchCursor(f'{gdb_inter}/Step3_Solid_Bankfull_Polygons', ['SHAPE@']) as cur:
    for row in cur:
        p = shape(row[0].__geo_interface__)
        s = guide.project(p.centroid) / 1000.0
        if 1055.0 <= s <= 1085.0 and p.area > 1e6:
            mirzapur_polys.append((s, p))

print("\n=================================================================")
print("TEST 2: MIRZAPUR ISLAND ACTIVE BRAID CHANNELS")
print("=================================================================")
for idx, (s, m_poly) in enumerate(mirzapur_polys):
    print(f"\nFeature {idx+1}: Mirzapur Channel at Station {s:.2f} km")
    print(f"Before Area: {m_poly.area / 1e6:.6f} km2 ({m_poly.area / 1e4:.2f} ha)")
    m_after = slice_distributary_mouths(
        m_poly,
        guide,
        primary_water=s2_tree,
        max_mouth_width_m=280.0,
        min_divergence_angle_deg=30.0,
        reconvergence_lookahead_km=15.0,
        min_branch_water_area_sqkm=1.0,
        preserve_holes=True
    )
    print(f"After Area:  {m_after.area / 1e6:.6f} km2 ({m_after.area / 1e4:.2f} ha)")
    m_cut_area = m_poly.area - m_after.area
    print(f"Cut Area:    {m_cut_area / 1e6:.6f} km2 ({m_cut_area / 1e4:.2f} ha)")
    retention_pct = (m_after.area / m_poly.area) * 100.0
    print(f"Retention:   {retention_pct:.2f}%")
    island_status = "KEPT (SUCCESS)" if retention_pct > 99.0 else "CUT (FAILED)"
    print(f"Result:      Island channel is {island_status}")
