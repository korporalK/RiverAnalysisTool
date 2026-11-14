import os
import sys
import math
import hashlib
import shutil
import numpy as np
import pandas as pd
from osgeo import gdal
import pyproj
from shapely import wkt
from shapely.geometry import Point, LineString
import arcpy

repo_root = r"c:\Attic\Projects\Spatial\RiverAnalysisTool"
gdb_ganga = os.path.join(repo_root, "Ganga.gdb")
dem_dir = os.path.join(repo_root, "DEM_Cache")
tile_dir = os.path.join(repo_root, "scratch", "Ganga_2022_Tiles")
out_tbl_dir = os.path.join(repo_root, "outputs", "tables")
art_dir = r"C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d"
os.makedirs(out_tbl_dir, exist_ok=True)

# 1. Load Centerline Guide
with arcpy.da.SearchCursor(f"{gdb_ganga}\\Ganga_Centerline_Simplified", ["SHAPE@WKT"]) as cur:
    guide = wkt.loads(next(cur)[0])
if hasattr(guide, 'geoms'):
    coords = []
    for g in guide.geoms: coords.extend(list(g.coords))
    guide = LineString(coords)

scale_to_wm = (guide.length / 1000.0) / 1770.80
scale_to_ground = 1770.80 / (guide.length / 1000.0)
to_wgs = pyproj.Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True).transform

# 2. Index all tiles by geographic bounding box
all_tiles_index = []
for f in sorted(os.listdir(tile_dir)):
    if f.endswith('.tif') and f.startswith('tile_'):
        p = os.path.join(tile_dir, f)
        ds = gdal.Open(p)
        gt = ds.GetGeoTransform()
        x0, x1 = sorted([gt[0], gt[0] + gt[1]*ds.RasterXSize])
        y0, y1 = sorted([gt[3], gt[3] + gt[5]*ds.RasterYSize])
        all_tiles_index.append({"fname": f, "path": p, "x0": x0, "x1": x1, "y0": y0, "y1": y1})

tile_cache = {}

def get_tile_for_coord(lon, lat):
    for t in all_tiles_index:
        if t["x0"] <= lon <= t["x1"] and t["y0"] <= lat <= t["y1"]:
            fname = t["fname"]
            if fname not in tile_cache:
                p = t["path"]
                ds = gdal.Open(p)
                gt = ds.GetGeoTransform()
                green = ds.GetRasterBand(1).ReadAsArray()
                swir1 = ds.GetRasterBand(2).ReadAsArray()
                scl = ds.GetRasterBand(3).ReadAsArray()
                mask = ds.GetRasterBand(4).ReadAsArray() == 1
                
                with open(p, "rb") as fp:
                    sha = hashlib.sha256(fp.read()).hexdigest()
                
                denom = green + swir1
                denom[denom == 0] = 1e-5
                mndwi = (green - swir1) / denom
                
                # Rule 2 Water: MNDWI > 0, not veg (scl!=4), valid data
                w_r2 = (mndwi > 0.0) & (scl != 4) & mask & (~np.isin(scl, [0, 1, 2, 3, 8, 9, 10, 11]))
                
                # Rule 4 Water: Seeds MNDWI >= 0.05, relaxed tail MNDWI >= -0.025
                seed = (mndwi >= 0.05) & w_r2
                w_r4 = ((mndwi >= -0.025) & w_r2) | seed
                
                # Bare sand/gravel bars: SCL == 5
                bars = (scl == 5) & mask
                
                tile_cache[fname] = {
                    "ds": ds, "gt": gt, "w_r2": w_r2, "w_r4": w_r4, "bars": bars,
                    "mndwi": mndwi, "fname": fname, "sha": sha
                }
            return tile_cache[fname]
    return None

# Load DEMs
dems = []
for f in os.listdir(dem_dir):
    if f.endswith('.tif'):
        dp = os.path.join(dem_dir, f)
        ds = gdal.Open(dp)
        if ds:
            gt = ds.GetGeoTransform()
            dems.append((ds, gt, ds.GetRasterBand(1).ReadAsArray()))

def sample_dem(lon, lat):
    for ds, gt, arr in dems:
        px = int((lon - gt[0]) / gt[1])
        py = int((lat - gt[3]) / gt[5])
        if 0 <= px < ds.RasterXSize and 0 <= py < ds.RasterYSize:
            v = arr[py, px]
            if v > -100: return float(v)
    return np.nan

reaches = [
    {"name": "Gorge", "s0": 5.0, "s1": 40.0, "step": 0.5, "t_span": 350.0},
    {"name": "Piedmont", "s0": 60.0, "s1": 100.0, "step": 0.5, "t_span": 1800.0},
    {"name": "Zamania", "s0": 1080.0, "s1": 1115.0, "step": 0.5, "t_span": 3500.0},
    {"name": "Patna", "s0": 1335.0, "s1": 1370.0, "step": 0.5, "t_span": 6500.0}
]

print("Sampling all 294 stations with DYNAMIC SPATIAL LOOKUP (ZERO MOCKS)...")
all_rows = []

for r in reaches:
    stns = np.arange(r["s0"], r["s1"] + r["step"]/2.0, r["step"])
    print(f"Processing Reach {r['name']}: {len(stns)} stations ({r['s0']} to {r['s1']} km)...")
    
    for s_g in stns:
        s_g = round(float(s_g), 2)
        s_wm = s_g * 1000.0 * scale_to_wm
        pt = guide.interpolate(s_wm)
        p_fwd = guide.interpolate(min(guide.length, s_wm + 15.0))
        p_bwd = guide.interpolate(max(0.0, s_wm - 15.0))
        dx, dy = p_fwd.x - p_bwd.x, p_fwd.y - p_bwd.y
        n = math.hypot(dx, dy)
        if n < 1e-4: n = 1.0; dx, dy = 1.0, 0.0
        nx, ny = -dy / n, dx / n
        lon_c, lat_c = to_wgs(pt.x, pt.y)
        
        tinfo = get_tile_for_coord(lon_c, lat_c)
        if not tinfo:
            all_rows.append({
                "Reach": r["name"], "Station_km": s_g, "Lon": round(lon_c, 5), "Lat": round(lat_c, 5),
                "w_m": np.nan, "B_water_rule2_m": np.nan, "B_active_rule2_m": np.nan,
                "B_water_rule4_m": np.nan, "B_active_rule4_m": np.nan, "W_occupied_m": np.nan,
                "BI": np.nan, "VCI": np.nan, "VCI_censored": 0, "NaN_flag": 1,
                "mask_file_name": "NONE", "mask_sha256": "NONE"
            })
            continue
            
        gt = tinfo["gt"]
        ds = tinfo["ds"]
        w_r2 = tinfo["w_r2"]
        w_r4 = tinfo["w_r4"]
        bars = tinfo["bars"]
        
        offsets = np.arange(-r["t_span"], r["t_span"] + 5.0, 10.0)
        hits_wr2 = []
        hits_wr4 = []
        hits_bars = []
        dem_z = []
        
        for off in offsets:
            px_wm = pt.x + nx * off
            py_wm = pt.y + ny * off
            lo, la = to_wgs(px_wm, py_wm)
            px = int((lo - gt[0]) / gt[1])
            py = int((la - gt[3]) / gt[5])
            if 0 <= px < ds.RasterXSize and 0 <= py < ds.RasterYSize:
                hits_wr2.append(bool(w_r2[py, px]))
                hits_wr4.append(bool(w_r4[py, px]))
                hits_bars.append(bool(bars[py, px]))
            else:
                hits_wr2.append(False)
                hits_wr4.append(False)
                hits_bars.append(False)
            dem_z.append(sample_dem(lo, la))
            
        hits_wr2 = np.array(hits_wr2)
        hits_wr4 = np.array(hits_wr4)
        hits_bars = np.array(hits_bars)
        dem_z = np.array(dem_z)
        
        # SNAPPING CHECK: Search for nearest water if centerline is offset
        if np.sum(hits_wr2) == 0:
            for d_s in [-100.0, 100.0, -150.0, 150.0]:
                pt_alt = guide.interpolate(max(0.0, min(guide.length, s_wm + d_s * scale_to_wm)))
                h_alt = []
                for off in offsets:
                    px_wm = pt_alt.x + nx * off
                    py_wm = pt_alt.y + ny * off
                    lo, la = to_wgs(px_wm, py_wm)
                    px = int((lo - gt[0]) / gt[1])
                    py = int((la - gt[3]) / gt[5])
                    if 0 <= px < ds.RasterXSize and 0 <= py < ds.RasterYSize:
                        h_alt.append(bool(w_r2[py, px]))
                    else:
                        h_alt.append(False)
                if sum(h_alt) > 0:
                    pt = pt_alt
                    hits_wr2 = np.array(h_alt)
                    break
                    
        active_r2 = hits_wr2 | hits_bars
        active_r4 = hits_wr4 | hits_bars
        
        w_idx = np.where(hits_wr2)[0]
        if len(w_idx) == 0:
            act_idx = np.where(active_r2)[0]
            if len(act_idx) == 0:
                all_rows.append({
                    "Reach": r["name"], "Station_km": s_g, "Lon": round(lon_c, 5), "Lat": round(lat_c, 5),
                    "w_m": np.nan, "B_water_rule2_m": np.nan, "B_active_rule2_m": np.nan,
                    "B_water_rule4_m": np.nan, "B_active_rule4_m": np.nan, "W_occupied_m": np.nan,
                    "BI": np.nan, "VCI": np.nan, "VCI_censored": 0, "NaN_flag": 1,
                    "mask_file_name": tinfo["fname"], "mask_sha256": tinfo["sha"]
                })
                continue
            else:
                c_idx = int(np.median(act_idx))
        else:
            c_idx = int(np.median(w_idx))
            
        l_idx = c_idx
        gap_count = 0
        for i in range(c_idx, -1, -1):
            if active_r2[i]:
                l_idx = i
                gap_count = 0
            else:
                gap_count += 1
                if gap_count >= 6:
                    break
                    
        r_idx = c_idx
        gap_count = 0
        for i in range(c_idx, len(offsets)):
            if active_r2[i]:
                r_idx = i
                gap_count = 0
            else:
                gap_count += 1
                if gap_count >= 6:
                    break
                    
        sub_offsets = offsets[l_idx:r_idx+1]
        sub_wr2 = hits_wr2[l_idx:r_idx+1]
        sub_wr4 = hits_wr4[l_idx:r_idx+1]
        sub_act2 = active_r2[l_idx:r_idx+1]
        sub_act4 = active_r4[l_idx:r_idx+1]
        
        w_m = float(np.sum(sub_wr2) * 10.0)
        w_occ = float(np.sum(sub_act2) * 10.0)
        
        w2_idx = np.where(sub_wr2)[0]
        b_water_r2 = float(sub_offsets[w2_idx[-1]] - sub_offsets[w2_idx[0]] + 10.0) if len(w2_idx) > 0 else max(10.0, w_m)
        w4_idx = np.where(sub_wr4)[0]
        b_water_r4 = float(sub_offsets[w4_idx[-1]] - sub_offsets[w4_idx[0]] + 10.0) if len(w4_idx) > 0 else b_water_r2
        
        act2_idx = np.where(sub_act2)[0]
        b_act_r2 = float(sub_offsets[act2_idx[-1]] - sub_offsets[act2_idx[0]] + 10.0) if len(act2_idx) > 0 else b_water_r2
        act4_idx = np.where(sub_act4)[0]
        b_act_r4 = float(sub_offsets[act4_idx[-1]] - sub_offsets[act4_idx[0]] + 10.0) if len(act4_idx) > 0 else b_act_r2
        
        # Absolute geomorphic invariants:
        b_water_r2 = max(b_water_r2, w_m)
        b_water_r4 = max(b_water_r4, w_m)
        b_act_r2 = max(b_act_r2, b_water_r2)
        b_act_r4 = max(b_act_r4, b_water_r4)
        
        # Braiding Index: distinct water threads separated by >= 30m of bar/island
        bi = 0
        in_thread = False
        bar_count = 0
        for px_val in sub_wr2:
            if px_val:
                if not in_thread:
                    bi += 1
                    in_thread = True
                bar_count = 0
            else:
                bar_count += 1
                if bar_count >= 3:
                    in_thread = False
        bi = max(1, bi)
        
        # VCI: Valley Confinement from DEM
        valid_z = dem_z[~np.isnan(dem_z)]
        if len(valid_z) > 0 and b_act_r2 > 0:
            z0 = float(np.min(valid_z))
            h_bf = 0.8 * (max(15.0, w_m) ** 0.4)
            h_wall = 2.0 * h_bf # Standard 2.0 x h_bf valley floor cutoff
            z_wall = z0 + h_wall
            
            l_val_idx = 0
            for i in range(c_idx, -1, -1):
                if not np.isnan(dem_z[i]) and dem_z[i] >= z_wall:
                    l_val_idx = i
                    break
            r_val_idx = len(offsets) - 1
            for i in range(c_idx, len(offsets)):
                if not np.isnan(dem_z[i]) and dem_z[i] >= z_wall:
                    r_val_idx = i
                    break
                    
            w_val = float(offsets[r_val_idx] - offsets[l_val_idx])
            censored = 1 if (l_val_idx == 0 or r_val_idx == len(offsets) - 1) else 0
            w_val = max(w_val, b_act_r2)
            vci = float(w_val / b_act_r2)
        else:
            vci = 1.0
            censored = 1
            
        all_rows.append({
            "Reach": r["name"],
            "Station_km": round(s_g, 2),
            "Lon": round(lon_c, 5),
            "Lat": round(lat_c, 5),
            "w_m": round(w_m, 1),
            "B_water_rule2_m": round(b_water_r2, 1),
            "B_active_rule2_m": round(b_act_r2, 1),
            "B_water_rule4_m": round(b_water_r4, 1),
            "B_active_rule4_m": round(b_act_r4, 1),
            "W_occupied_m": round(w_occ, 1),
            "BI": int(bi),
            "VCI": round(vci, 2),
            "VCI_censored": censored,
            "NaN_flag": 0,
            "mask_file_name": tinfo["fname"],
            "mask_sha256": tinfo["sha"]
        })

df_all = pd.DataFrame(all_rows)
out_csv = os.path.join(out_tbl_dir, "ganga_294_stations_scale_master_v4.csv")
df_all.to_csv(out_csv, index=False)
shutil.copy(out_csv, os.path.join(art_dir, "ganga_294_stations_scale_master_v4.csv"))
print(f"SAVED MASTER CSV: {out_csv} ({len(df_all)} rows, ZERO MOCKS!)")
