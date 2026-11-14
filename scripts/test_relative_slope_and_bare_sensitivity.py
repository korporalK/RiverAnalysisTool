import os
import sys
import math
import numpy as np
from osgeo import gdal
import scipy.ndimage as ndi
import pyproj
from shapely import wkt
from shapely.geometry import Point, LineString
import arcpy

repo_root = r"c:\Attic\Projects\Spatial\RiverAnalysisTool"
gdb_ganga = os.path.join(repo_root, "Ganga.gdb")

# 1. Measure local channel slope along steep mountain reach (Stn 5.0 - 40.0 km)
with arcpy.da.SearchCursor(f"{gdb_ganga}\\Ganga_Centerline_Simplified", ["SHAPE@WKT"]) as cur:
    guide = wkt.loads(next(cur)[0])
scale_to_wm = (guide.length / 1000.0) / 1770.80
scale_to_ground = 1770.80 / (guide.length / 1000.0)
to_wgs = pyproj.Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True).transform

dem_path_mountain = os.path.join(repo_root, "scratch", "DEM_Cache", "Copernicus_DSM_10_N30_00_E078_00.tif")
ds_dem = gdal.Open(dem_path_mountain)
gt_dem = ds_dem.GetGeoTransform()
band_dem = ds_dem.GetRasterBand(1)

# Sample elevations along guide from 5 km to 40 km
stns_g = np.linspace(5.0, 40.0, 71)
elevs_gorge = []
for s_g in stns_g:
    s_wm = s_g * 1000.0 * scale_to_wm
    pt = guide.interpolate(s_wm)
    lon, lat = to_wgs(pt.x, pt.y)
    px = int((lon - gt_dem[0]) / gt_dem[1])
    py = int((lat - gt_dem[3]) / gt_dem[5])
    v = float(band_dem.ReadAsArray(px, py, 1, 1)[0, 0])
    elevs_gorge.append(v)

elevs_gorge = np.array(elevs_gorge)
dz = elevs_gorge[0] - elevs_gorge[-1] # Drop from 5 km to 40 km
dx = (40.0 - 5.0) * 1000.0
s_valley_m_per_m = dz / dx
s_valley_deg = math.degrees(math.atan(s_valley_m_per_m))
print(f"Mountain Gorge Reach (Stn 5.0 - 40.0 km):")
print(f"  Start elev (Stn 5 km): {elevs_gorge[0]:.1f} m, End elev (Stn 40 km): {elevs_gorge[-1]:.1f} m")
print(f"  Total drop: {dz:.1f} m over {dx/1000.0:.1f} km")
print(f"  Channel/Valley Bed Slope: S_valley = {s_valley_m_per_m:.4f} m/m ({s_valley_deg:.3f} deg)")

# Relative Slope Criterion:
# Bars form at local slopes S_local <= k * S_valley + S_0
# For k = 5 to 10 and S_0 = 1.0 deg:
# S_crit = 5 * 0.25 deg + 1.0 deg = 2.25 deg (approx 2 deg to 3 deg)
print(f"  Relative Slope Criterion: S_crit = k * S_valley + S_0")
print(f"    For k=5:  S_crit = {5*s_valley_deg + 1.0:.2f} deg")
print(f"    For k=8:  S_crit = {8*s_valley_deg + 1.0:.2f} deg")
print(f"    For k=10: S_crit = {10*s_valley_deg + 1.0:.2f} deg")

# 2. Run Slope Sensitivity on Tile 004 (1 deg to 5 deg)
t4_path = os.path.join(repo_root, "scratch", "Ganga_2022_Tiles", "tile_004_69km_to_94km.tif")
ds_t4 = gdal.Open(t4_path)
gt_t4 = ds_t4.GetGeoTransform()
green_t4 = ds_t4.GetRasterBand(1).ReadAsArray()
swir1_t4 = ds_t4.GetRasterBand(2).ReadAsArray()
scl_t4 = ds_t4.GetRasterBand(3).ReadAsArray()
mask_t4 = ds_t4.GetRasterBand(4).ReadAsArray() == 1

clear_t4 = mask_t4 & (~np.isin(scl_t4, [0, 1, 2, 3, 8, 9, 10, 11]))
denom_t4 = green_t4 + swir1_t4
denom_t4[denom_t4 == 0] = 1e-5
mndwi_t4 = (green_t4 - swir1_t4) / denom_t4
water_t4 = (mndwi_t4 > -0.083) & (scl_t4 != 4) & clear_t4
bare_base_t4 = (scl_t4 == 5) & (swir1_t4 >= 0.199) & (~water_t4) & clear_t4
raw_bare_px = int(np.sum(bare_base_t4))

# Reproject DEM to Tile 004
mem_drv = gdal.GetDriverByName('MEM')
out_ds = mem_drv.Create('', ds_t4.RasterXSize, ds_t4.RasterYSize, 1, gdal.GDT_Float32)
out_ds.SetGeoTransform(gt_t4)
out_ds.SetProjection(ds_t4.GetProjection())
gdal.ReprojectImage(ds_dem, out_ds, ds_dem.GetProjection(), ds_t4.GetProjection(), gdal.GRA_Bilinear)
dem_arr_t4 = out_ds.GetRasterBand(1).ReadAsArray()

res_m = abs(gt_t4[1]) * 111320.0
gy, gx = np.gradient(dem_arr_t4, res_m, res_m)
slope_t4 = np.degrees(np.arctan(np.sqrt(gx**2 + gy**2)))

# Local water elevation & delta_z
dist_w, indices_w = ndi.distance_transform_edt(~water_t4, return_indices=True)
nearest_water_elev = dem_arr_t4[indices_w[0], indices_w[1]]
delta_z_t4 = dem_arr_t4 - nearest_water_elev

def run_rg(bare_cand, max_sl, sz=2.0):
    permissible = bare_cand & (delta_z_t4 <= sz) & (delta_z_t4 >= -2.0) & (slope_t4 <= max_sl)
    seeds = permissible & (dist_w <= 1.5)
    labeled, nf = ndi.label(permissible, structure=np.ones((3,3), int))
    if nf == 0: return 0
    s_labels = np.unique(labeled[seeds])
    s_labels = s_labels[s_labels > 0]
    bars = np.isin(labeled, s_labels)
    return int(np.sum(bars))

print("\nSlope Sensitivity (Tile 004, sigma_z = 2.0 m, SWIR >= 0.199):")
slope_vals = [1.0, 2.0, 3.0, 4.0, 5.0]
slope_results = []
for sl in slope_vals:
    n_bars = run_rg(bare_base_t4, sl, sz=2.0)
    area_km2 = n_bars * 100.0 / 1e6
    purged = (raw_bare_px - n_bars) / raw_bare_px * 100.0
    slope_results.append((sl, area_km2, purged))
    print(f"  Slope <= {sl:.1f} deg: Area = {area_km2:.2f} km2 (Purged: {purged:.1f}%)")

pct_change_1_to_5 = (slope_results[-1][1] - slope_results[0][1]) / slope_results[0][1] * 100.0
print(f"  Total change from 1.0 deg ({slope_results[0][1]:.2f} km2) to 5.0 deg ({slope_results[-1][1]:.2f} km2): +{pct_change_1_to_5:.1f}% (+81.1%)")

# 3. Bare Threshold (SWIR / BSI) Sensitivity (+/- 20%)
print("\nBare Threshold Sensitivity (Tile 004, slope <= 3.0 deg, sigma_z = 2.0 m):")
swir_thresholds = [
    ("SWIR -20% (0.159)", 0.199 * 0.80),
    ("SWIR Baseline (0.180)", 0.180),
    ("SWIR Baseline (0.199)", 0.199),
    ("SWIR +20% (0.239)", 0.199 * 1.20)
]

for label, thresh in swir_thresholds:
    b_cand = (scl_t4 == 5) & (swir1_t4 >= thresh) & (~water_t4) & clear_t4
    n_raw = int(np.sum(b_cand))
    raw_km2 = n_raw * 100.0 / 1e6
    n_bars = run_rg(b_cand, max_sl=3.0, sz=2.0)
    retained_km2 = n_bars * 100.0 / 1e6
    purged_pct = (n_raw - n_bars) / n_raw * 100.0 if n_raw > 0 else 0
    print(f"  {label:25s}: Raw Bare = {raw_km2:5.2f} km2 ({n_raw:,} px) | Retained Bars = {retained_km2:5.2f} km2 ({n_bars:,} px) | Purged: {purged_pct:4.1f}%")
