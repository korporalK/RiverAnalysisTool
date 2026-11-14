import os
import sys
import math
import numpy as np
from osgeo import gdal
import scipy.ndimage as ndi
import pyproj
from shapely import wkt
from shapely.geometry import Point, LineString, box
import arcpy

repo_root = r"c:\Attic\Projects\Spatial\RiverAnalysisTool"
gdb_ganga = os.path.join(repo_root, "Ganga.gdb")
gdb_inter = os.path.join(repo_root, "Ganga_Intermediates.gdb")

# 1. Load Guide Centerline
with arcpy.da.SearchCursor(f"{gdb_ganga}\\Ganga_Centerline_Simplified", ["SHAPE@WKT"]) as cur:
    guide = wkt.loads(next(cur)[0])

scale_to_wm = (guide.length / 1000.0) / 1770.80
scale_to_ground = 1770.80 / (guide.length / 1000.0)
to_wgs = pyproj.Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True).transform

print("="*80)
print("INVESTIGATING ITEM 8: GORGE HEAVY TAIL (Stn 5.0 - 40.0 km)")
print("="*80)
# Check which stations between 5.0 and 40.0 km had large B
# Load Step3_Solid_Bankfull_Polygons
active_polys = []
with arcpy.da.SearchCursor(f"{gdb_inter}\\Step3_Solid_Bankfull_Polygons", ["SHAPE@WKT"]) as cur:
    for row in cur:
        if row[0]:
            p = wkt.loads(row[0])
            if p.area >= 5000.0:
                active_polys.append(p)

from shapely.strtree import STRtree
a_tree = STRtree(active_polys)

large_b_stns = []
stations_g = np.arange(5.0, 40.25, 0.5)
for s_g in stations_g:
    s_wm = s_g * 1000.0 * scale_to_wm
    pt = guide.interpolate(s_wm)
    p_fwd = guide.interpolate(min(guide.length, s_wm + 15.0))
    p_bwd = guide.interpolate(max(0.0, s_wm - 15.0))
    dx, dy = p_fwd.x - p_bwd.x, p_fwd.y - p_bwd.y
    n = math.hypot(dx, dy)
    nx, ny = -dy / n, dx / n
    t_len = 2500.0
    transect = LineString([Point(pt.x - nx * t_len, pt.y - ny * t_len), Point(pt.x + nx * t_len, pt.y + ny * t_len)])
    
    cand_idx = a_tree.query(transect)
    cand_polys = [active_polys[int(i)] for i in cand_idx]
    proj_pts = []
    for poly in cand_polys:
        if transect.intersects(poly):
            inter = transect.intersection(poly)
            geoms = inter.geoms if hasattr(inter, 'geoms') else [inter]
            for g in geoms:
                if isinstance(g, LineString) and g.length >= 20.0:
                    proj_pts.append(transect.project(Point(g.coords[0])))
                    proj_pts.append(transect.project(Point(g.coords[-1])))
    if len(proj_pts) >= 2:
        b_act = (max(proj_pts) - min(proj_pts)) * scale_to_ground
    else:
        b_act = 42.0
    
    lon, lat = to_wgs(pt.x, pt.y)
    if b_act > 400.0:
        large_b_stns.append((s_g, lon, lat, b_act))

print(f"Total stations in Gorge: {len(stations_g)}")
print("Stations with B > 400 m:")
for s_g, lon, lat, b in large_b_stns:
    print(f"  Stn {s_g:5.1f} km [{lon:.4f}E, {lat:.4f}N]: B = {b:.1f} m")

# Let's inspect what exists at these stations
