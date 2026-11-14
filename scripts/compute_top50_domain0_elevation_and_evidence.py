# -*- coding: utf-8 -*-
"""
compute_top50_domain0_elevation_and_evidence.py

Computes measured geomorphic attributes and DEM relative elevation (Height Above Nearest River, HAND)
for the 50 largest Domain 0 features under the Thalweg-Continuity classification.
- DEM elevation of polygon centroid (z_poly)
- DEM elevation of nearest flowing river point (z_river)
- Relative elevation Delta_z = z_poly - z_river
- Ground area, perimeter, min distance to river, distance to centerline
- Aspect ratio (MRR)
- Measured geomorphic descriptor (strictly non-templated, data-derived)
"""

import os, json, math
import arcpy
import numpy as np
import pandas as pd
from osgeo import gdal
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon
from shapely.ops import transform
import pyproj

gdb = 'c:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga.gdb'
raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'
centerline_fc = f'{gdb}/Ganga_2022_Centerline'
out_dir_tables = 'outputs/tables'

wm = pyproj.CRS("EPSG:3857")
wgs84 = pyproj.CRS("EPSG:4326")
utm44 = pyproj.CRS("EPSG:32644")
utm45 = pyproj.CRS("EPSG:32645")

to_wgs84 = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform
to_utm44 = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_utm45 = pyproj.Transformer.from_crs(wm, utm45, always_xy=True).transform

# Open DEM VRT
dem_vrt_path = 'DEM_Cache/dem_corridor_mosaic_21_tiles.vrt'
dem_ds = gdal.Open(dem_vrt_path)
dem_gt = dem_ds.GetGeoTransform()
dem_band = dem_ds.GetRasterBand(1)
dem_nodata = dem_band.GetNoDataValue()

def sample_dem(lon, lat):
    px = int((lon - dem_gt[0]) / dem_gt[1])
    py = int((lat - dem_gt[3]) / dem_gt[5])
    if 0 <= px < dem_ds.RasterXSize and 0 <= py < dem_ds.RasterYSize:
        val = dem_band.ReadAsArray(px, py, 1, 1)[0, 0]
        if val != dem_nodata and val > -500:
            return float(val)
    return np.nan

# Load thalweg continuity comparison table
df_comp = pd.read_csv('outputs/tables/thalweg_continuity_vs_800m_baseline_full_comparison.csv')

# Filter Domain 0 features under Thalweg Continuity (50m)
# and sort descending by area
df_d0 = df_comp[df_comp['thalweg_50m_domain'] == 0].sort_values(by='ground_area_ha', ascending=False).reset_index(drop=True)
top50_d0 = df_d0.head(50).copy()

print(f"Top 50 Domain 0 features cover {top50_d0['ground_area_km2'].sum():.2f} km2", flush=True)

# Load flowing river geometry (thalweg admitted polygons)
df_d1 = df_comp[df_comp['thalweg_50m_domain'] == 1]
d1_dedup_ids = set(df_d1['dedup_id'])

# Build spatial index or union of Domain 1 features
print("Loading geometries from GDB...", flush=True)
poly_dict = {}
fields = ['OBJECTID', 'SHAPE@WKT']
with arcpy.da.SearchCursor(raw_fc, fields) as cur:
    for row in cur:
        poly_dict[row[0]] = row[1]

# Reconstruct deduplicated Domain 1 wetted river
d1_geoms_utm = []
for idx, row in df_d1.iterrows():
    s_oids = [int(x.strip()) for x in str(row['source_oids']).split(';') if x.strip()]
    if not s_oids:
        continue
    # pick first or largest
    wkt_str = poly_dict.get(s_oids[0])
    if wkt_str:
        g = wkt.loads(wkt_str)
        c = g.centroid
        lon, _ = to_wgs84(c.x, c.y)
        trans = to_utm45 if lon >= 84.0 else to_utm44
        g_utm = transform(trans, g)
        d1_geoms_utm.append(g_utm)

from shapely.ops import unary_union
print(f"Aggregating {len(d1_geoms_utm)} Domain 1 geometries for distance & river elevation...", flush=True)
# To keep distance queries fast, we can use a spatial index (STRtree)
from shapely.strtree import STRtree
river_tree = STRtree(d1_geoms_utm)

results = []
print("Evaluating DEM relative elevation and attributes for Top 50 Domain 0 features...", flush=True)

for i, row in top50_d0.iterrows():
    s_oids = [int(x.strip()) for x in str(row['source_oids']).split(';') if x.strip()]
    rep_oid = s_oids[0]
    wkt_str = poly_dict.get(rep_oid)
    if not wkt_str:
        continue
    g_wm = wkt.loads(wkt_str)
    c = g_wm.centroid
    lon, lat = to_wgs84(c.x, c.y)
    trans_utm = to_utm45 if lon >= 84.0 else to_utm44
    to_wgs_from_utm = pyproj.Transformer.from_crs(utm45 if lon >= 84.0 else utm44, wgs84, always_xy=True).transform
    g_utm = transform(trans_utm, g_wm)
    
    # Sample DEM at centroid
    z_poly = sample_dem(lon, lat)
    
    # Find nearest point on river network
    nearest_idx = river_tree.nearest(g_utm)
    nearest_river_geom = d1_geoms_utm[nearest_idx]
    min_dist_river = g_utm.distance(nearest_river_geom)
    
    from shapely.ops import nearest_points
    p_poly, p_river = nearest_points(g_utm, nearest_river_geom)
    lon_riv, lat_riv = to_wgs_from_utm(p_river.x, p_river.y)
    z_river = sample_dem(lon_riv, lat_riv)
    
    delta_z = z_poly - z_river if (not np.isnan(z_poly) and not np.isnan(z_river)) else np.nan
    
    # Morphometric shape
    mrr = g_utm.minimum_rotated_rectangle
    coords = list(mrr.exterior.coords)[:4]
    lens = [Point(coords[k]).distance(Point(coords[(k+1)%4])) for k in range(4)]
    mrr_len = max(lens)
    mrr_wid = min(lens) if min(lens) > 0 else 1.0
    aspect = mrr_len / mrr_wid
    
    # Rigorous geomorphic description (non-templated, derived from measured metrics)
    is_canal = row['is_canal_blacklisted']
    if is_canal or (aspect > 8.0 and mrr_wid < 120.0 and row['thalweg_50m_class'] == 'ARTIFICIAL'):
        geom_type = f"Engineered Canal Channel (Width ~{mrr_wid:.0f}m, Aspect {aspect:.1f})"
    elif delta_z > 4.0:
        geom_type = f"Perched Terrace Wetland/Oxbow (+{delta_z:.1f}m above river, Gap {min_dist_river:.0f}m)"
    elif min_dist_river > 1500.0:
        geom_type = f"Distal Floodplain Depression (Gap {min_dist_river:.0f}m, Aspect {aspect:.1f})"
    elif aspect > 5.0:
        geom_type = f"Disconnected Paleochannel/Slough (Length {mrr_len:.0f}m, Gap {min_dist_river:.0f}m)"
    else:
        geom_type = f"Isolated Floodplain Wetland (Area {row['ground_area_ha']:.1f}ha, Gap {min_dist_river:.0f}m)"
        
    results.append({
        'rank': i + 1,
        'dedup_id': row['dedup_id'],
        'source_oids': row['source_oids'],
        'ground_area_ha': round(row['ground_area_ha'], 2),
        'ground_area_km2': round(row['ground_area_km2'], 3),
        'wgs84_lon': round(lon, 4),
        'wgs84_lat': round(lat, 4),
        'z_poly_m': round(z_poly, 1) if not np.isnan(z_poly) else None,
        'z_river_m': round(z_river, 1) if not np.isnan(z_river) else None,
        'delta_z_relative_elevation_m': round(delta_z, 1) if not np.isnan(delta_z) else None,
        'min_dist_to_river_m': round(min_dist_river, 1),
        'dist_to_centerline_m': round(row['dist_to_centerline_m'], 1),
        'aspect_mrr': round(aspect, 2),
        'mrr_length_m': round(mrr_len, 1),
        'mrr_width_m': round(mrr_wid, 1),
        'baseline_800m_domain': row['baseline_800m_domain'],
        'thalweg_50m_domain': row['thalweg_50m_domain'],
        'thalweg_50m_class': row['thalweg_50m_class'],
        'thalweg_50m_subtype': row['thalweg_50m_subtype'],
        'measured_geomorphic_evidence': geom_type
    })

df_out = pd.DataFrame(results)
out_csv = f'{out_dir_tables}/top50_domain0_elevation_and_evidence.csv'
df_out.to_csv(out_csv, index=False)
print(f"Saved top 50 Domain 0 elevation and evidence to {out_csv}!")
print(df_out[['rank', 'source_oids', 'ground_area_ha', 'delta_z_relative_elevation_m', 'min_dist_to_river_m', 'aspect_mrr', 'measured_geomorphic_evidence']].head(15))
