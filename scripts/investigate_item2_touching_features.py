# -*- coding: utf-8 -*-
"""
investigate_item2_touching_features.py

Investigates Item 2:
1. Detailed audit of OIDs 4169, 1938, 1955, 4303, 1841, 3672:
   - Distance to primary river, distance to Domain 1
   - Why in_belt was False
   - Geomorphic and topological relationship to mainstem
2. Exact definition and mathematical behavior of in_belt:
   - Analysis of morphological closing on straight vs concave banks
3. Corridor-wide count and area of Domain 0 features touching (0 m)
   or within 100 m of Domain 1 polygons.
"""

import os, json, math
import arcpy
import numpy as np
import pandas as pd
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon, box
from shapely.ops import unary_union, transform
from shapely.strtree import STRtree
import pyproj

gdb = 'c:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga.gdb'
raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'
centerline_fc = f'{gdb}/Ganga_2022_Centerline'

wm = pyproj.CRS("EPSG:3857")
wgs84 = pyproj.CRS("EPSG:4326")
utm44 = pyproj.CRS("EPSG:32644")
utm45 = pyproj.CRS("EPSG:32645")

to_wgs84 = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform
to_utm44 = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_utm45 = pyproj.Transformer.from_crs(wm, utm45, always_xy=True).transform

# Load classified features from frozen baseline
df_classified = pd.read_csv('outputs/tables/frozen_baseline_classified_water_features.csv')
print(f"Loaded {len(df_classified)} classified features.", flush=True)

# 1. Audit the 6 specific features
target_oids = [4169, 1938, 1955, 4303, 1841, 3672]
print("\n=== AUDIT OF OIDs 4169, 1938, 1955, 4303, 1841, 3672 ===", flush=True)

audit_records = []
for toid in target_oids:
    match = df_classified[df_classified['source_oids'].str.contains(f'\\b{toid}\\b')]
    if len(match) > 0:
        r = match.iloc[0]
        audit_records.append({
            'oid': toid,
            'dedup_id': r['dedup_id'],
            'source_oids': r['source_oids'],
            'ground_area_ha': r['area_ha'],
            'ground_area_km2': r['area_ground_km2'],
            'lon': r['wgs84_lon'],
            'lat': r['wgs84_lat'],
            'in_active_belt': r['in_active_belt'],
            'min_dist_river_m': r['min_dist_river_m'],
            'class': r['class'],
            'subtype': r['subtype'],
            'domain': r['in_bankline_domain'],
            'rule_path': r['rule_path']
        })
    else:
        print(f"OID {toid} not found in df_classified!")

df_audit6 = pd.DataFrame(audit_records)
print(df_audit6[['oid', 'ground_area_ha', 'in_active_belt', 'min_dist_river_m', 'class', 'subtype', 'domain', 'rule_path']])

# 2. Corridor-wide check: Domain 0 features that touch (0 m) or lie within 100 m of Domain 1
print("\n=== AUDIT OF DOMAIN 0 FEATURES TOUCHING OR WITHIN 100 M OF DOMAIN 1 ===", flush=True)

# We need the geometries of Domain 1 and Domain 0
# Query from raw_fc
d1_dids = set(df_classified[df_classified['in_bankline_domain'] == 1]['dedup_id'])
d0_dids = set(df_classified[df_classified['in_bankline_domain'] == 0]['dedup_id'])

# Build mapping of dedup_id to geometry
poly_geoms_utm = {}
poly_zones = {}
fields = ['OBJECTID', 'Shape_Area', 'SHAPE@WKT']
with arcpy.da.SearchCursor(raw_fc, fields) as cur:
    for r in cur:
        oid = r[0]
        # Match to dedup_id
        # Let's see if oid is in df_classified directly
        match = df_classified[df_classified['dedup_id'] == oid]
        if len(match) > 0:
            g_wm = wkt.loads(r[2])
            c = g_wm.centroid
            lon, lat = to_wgs84(c.x, c.y)
            trans = to_utm45 if lon >= 84.0 else to_utm44
            utm_zone = "UTM 45N" if lon >= 84.0 else "UTM 44N"
            g_utm = transform(trans, g_wm)
            poly_geoms_utm[oid] = g_utm
            poly_zones[oid] = utm_zone

print(f"Mapped {len(poly_geoms_utm)} geometries for spatial distance audit.", flush=True)

# Separate Domain 1 into UTM44 and UTM45
d1_utm44 = [poly_geoms_utm[oid] for oid in d1_dids if oid in poly_geoms_utm and poly_zones[oid] == 'UTM 44N']
d1_utm45 = [poly_geoms_utm[oid] for oid in d1_dids if oid in poly_geoms_utm and poly_zones[oid] == 'UTM 45N']

tree_d1_44 = STRtree(d1_utm44) if d1_utm44 else None
tree_d1_45 = STRtree(d1_utm45) if d1_utm45 else None

touching_d0 = []
within_100m_d0 = []
between_100_300m_d0 = []

for oid in d0_dids:
    if oid not in poly_geoms_utm: continue
    g = poly_geoms_utm[oid]
    zone = poly_zones[oid]
    tree = tree_d1_45 if zone == 'UTM 45N' else tree_d1_44
    geoms = d1_utm45 if zone == 'UTM 45N' else d1_utm44
    
    if tree and len(geoms) > 0:
        n_idx = tree.nearest(g)
        d = float(g.distance(geoms[n_idx]))
    else:
        d = 99999.0
        
    r_meta = df_classified[df_classified['dedup_id'] == oid].iloc[0]
    rec = {
        'dedup_id': oid,
        'source_oids': r_meta['source_oids'],
        'ground_area_ha': r_meta['area_ha'],
        'ground_area_km2': r_meta['area_ground_km2'],
        'wgs84_lon': r_meta['wgs84_lon'],
        'wgs84_lat': r_meta['wgs84_lat'],
        'dist_to_domain1_m': round(d, 2),
        'in_active_belt': r_meta['in_active_belt'],
        'min_dist_river_m': round(r_meta['min_dist_river_m'], 1),
        'class': r_meta['class'],
        'subtype': r_meta['subtype']
    }
    
    if d == 0.0:
        touching_d0.append(rec)
    elif d <= 100.0:
        within_100m_d0.append(rec)
    elif d <= 300.0:
        between_100_300m_d0.append(rec)

df_touching = pd.DataFrame(touching_d0).sort_values('ground_area_km2', ascending=False)
df_w100 = pd.DataFrame(within_100m_d0).sort_values('ground_area_km2', ascending=False)

print(f"\n1. Domain 0 features TOUCHING (0.0 m) Domain 1:")
print(f"   Count: {len(df_touching)}, Ground Area: {df_touching['ground_area_km2'].sum():.2f} km2")
if len(df_touching) > 0:
    print(df_touching.head(10)[['dedup_id', 'source_oids', 'ground_area_ha', 'wgs84_lon', 'wgs84_lat', 'subtype']])

print(f"\n2. Domain 0 features WITHIN 100 m (0 < dist <= 100 m) of Domain 1:")
print(f"   Count: {len(df_w100)}, Ground Area: {df_w100['ground_area_km2'].sum():.2f} km2")
if len(df_w100) > 0:
    print(df_w100.head(10)[['dedup_id', 'source_oids', 'ground_area_ha', 'dist_to_domain1_m', 'wgs84_lon', 'wgs84_lat', 'subtype']])

# Export tables
df_touching.to_csv('outputs/tables/domain0_features_touching_domain1_0m.csv', index=False)
df_w100.to_csv('outputs/tables/domain0_features_within_100m_domain1.csv', index=False)

print("\nAudit of touching features complete!", flush=True)
