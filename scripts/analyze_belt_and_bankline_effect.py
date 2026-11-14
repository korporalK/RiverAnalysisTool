# -*- coding: utf-8 -*-
"""
analyze_belt_and_bankline_effect.py

Analyzes how the morphological closing belt behaves in wide 5-14 km braidplains
(Patna-Raghopur, Mokama, Bhagalpur) and compares envelope area and bankline extent
WITH and WITHOUT Domain 0 features.
"""

import arcpy, pyproj, json
from shapely import wkt
from shapely.geometry import box, Polygon, MultiPolygon
from shapely.ops import unary_union, transform

gdb = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'
raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'
class_fc = f'{gdb}/Ganga_2022_Classified_Water_Features'
centerline_fc = f'{gdb}/Ganga_2022_Centerline'

wm = pyproj.CRS('EPSG:3857')
to_wgs84 = pyproj.Transformer.from_crs(wm, 'EPSG:4326', always_xy=True).transform
to_utm44 = pyproj.Transformer.from_crs(wm, 'EPSG:32644', always_xy=True).transform
to_utm45 = pyproj.Transformer.from_crs(wm, 'EPSG:32645', always_xy=True).transform

# Spots definitions (bounds in WGS84)
spots = {
    'Spot 1 (Chunar)': (82.80, 25.08, 82.95, 25.20),
    'Spot 2 (Mokama)': (85.80, 25.38, 86.00, 25.48),
    'Spot 3 (Sirsa)': (82.02, 25.24, 82.16, 25.33),
    'Spot 4 (Patna Raghopur)': (85.20, 25.55, 85.45, 25.68),
    'Spot 5 (Zamania)': (83.50, 25.35, 83.65, 25.45),
    'Wide Braidplain (Bhagalpur)': (86.85, 25.25, 87.25, 25.45)
}

# Load classified features
print("Loading classified features...")
features_dom1 = []
features_all = []

with arcpy.da.SearchCursor(class_fc, ['Orig_Feature_ID', 'In_Bankline_Domain', 'SHAPE@WKT']) as cur:
    for r in cur:
        oid = r[0]
        dom = r[1]
        geom = wkt.loads(r[2])
        features_all.append((oid, dom, geom))
        if dom == 1:
            features_dom1.append((oid, dom, geom))

print(f"Total features: {len(features_all)}, Domain 1: {len(features_dom1)}")

# Compute envelope areas per spot
print("\n" + "=" * 115)
print("ACTIVE CHANNEL BELT BEHAVIOR: WITH DOMAIN 0 vs. WITHOUT DOMAIN 0 (STRICT DOMAIN 1)")
print("=" * 115)
print(f"{'Region / Validation Spot':<28} | {'Envelope with Dom 1 only (km²)':<32} | {'Envelope with All Water (km²)':<32} | {'Spurious Expansion'}")
print("-" * 115)

to_wm = pyproj.Transformer.from_crs('EPSG:4326', wm, always_xy=True).transform

spot_results = []
for s_name, (min_lon, min_lat, max_lon, max_lat) in spots.items():
    wm_minx, wm_miny = to_wm(min_lon, min_lat)
    wm_maxx, wm_maxy = to_wm(max_lon, max_lat)
    s_box = box(wm_minx, wm_miny, wm_maxx, wm_maxy)
    
    # Clip features in spot
    p_dom1 = [g for oid, dom, g in features_dom1 if g.intersects(s_box)]
    p_all = [g for oid, dom, g in features_all if g.intersects(s_box)]
    
    # Compute closing with R = 1,200m
    if p_dom1:
        u_dom1 = unary_union(p_dom1).intersection(s_box)
        belt_dom1 = u_dom1.buffer(1200.0).buffer(-1200.0)
        area_dom1_wm = belt_dom1.area / 1e6
        # True ground area
        trans = to_utm45 if min_lon >= 84.0 else to_utm44
        belt_dom1_utm = transform(trans, belt_dom1)
        area_dom1_g = belt_dom1_utm.area / 1e6
    else:
        area_dom1_g = 0.0
        
    if p_all:
        u_all = unary_union(p_all).intersection(s_box)
        belt_all = u_all.buffer(1200.0).buffer(-1200.0)
        trans = to_utm45 if min_lon >= 84.0 else to_utm44
        belt_all_utm = transform(trans, belt_all)
        area_all_g = belt_all_utm.area / 1e6
    else:
        area_all_g = 0.0
        
    diff_g = area_all_g - area_dom1_g
    pct_expand = (diff_g / area_dom1_g * 100.0) if area_dom1_g > 0 else 0.0
    
    print(f"{s_name:<28} | {area_dom1_g:<32.2f} | {area_all_g:<32.2f} | +{diff_g:.2f} km² (+{pct_expand:.1f}%)")
    spot_results.append({
        'spot': s_name,
        'envelope_dom1_ground_km2': round(area_dom1_g, 2),
        'envelope_all_ground_km2': round(area_all_g, 2),
        'expansion_km2': round(diff_g, 2),
        'expansion_pct': round(pct_expand, 1)
    })

print("-" * 115)
with open('outputs/tables/belt_behavior_spots_comparison.json', 'w') as f:
    json.dump(spot_results, f, indent=2)
print("Saved outputs/tables/belt_behavior_spots_comparison.json")
