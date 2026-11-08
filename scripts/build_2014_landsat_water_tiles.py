# -*- coding: utf-8 -*-
"""
build_2014_landsat_water_tiles.py

Processes all 14 historical Landsat 8 Collection 2 Level-2 scenes intersecting
the Ganga River corridor (October 2014), extracting the corridor-cropped water mask
(MNDWI > 0.0 with QA_PIXEL cloud/shadow masking) into scratch/Ganga_2014_Water_Tiles/.
"""

import os
import glob
import time
import numpy as np
from osgeo import gdal, osr
import shapely
from shapely import wkt
from shapely.ops import transform
import pyproj
import arcpy

def build_2014_water_tiles():
    t0 = time.time()
    repo_root = r"c:\Attic\Projects\Spatial\RiverAnalysisTool"
    gdb = os.path.join(repo_root, "Ganga.gdb")
    out_dir = os.path.join(repo_root, "scratch", "Ganga_2014_Water_Tiles")
    os.makedirs(out_dir, exist_ok=True)
    
    # 1. Load guide centerline in 3857
    print("Loading Ganga guide centerline...")
    with arcpy.da.SearchCursor(os.path.join(gdb, "Ganga_Centerline_Simplified"), ["SHAPE@"]) as cur:
        for row in cur:
            guide_3857 = wkt.loads(row[0].WKT)
            break
            
    scenes_dir = os.path.join(repo_root, "scratch", "Landsat_Ganga_2014")
    target_scenes = [
        "LC81460392014296LGN01", "LC81460402014296LGN01", "LC81460412014296LGN01",
        "LC81450402014289LGN01", "LC81440422014298LGN01",
        "LC81430422014291LGN01", "LC81430432014291LGN01",
        "LC81420422014300LGN01",
        "LC81410422014293LGN01", "LC81410432014293LGN01",
        "LC81400422014302LGN01", "LC81400432014302LGN01",
        "LC81390422014295LGN01", "LC81390432014295LGN01"
    ]
    
    print(f"Processing {len(target_scenes)} Landsat 8 scenes for October 2014...")
    generated_tiles = []
    
    for idx, s_id in enumerate(target_scenes, 1):
        t_scene = time.time()
        s_path = os.path.join(scenes_dir, s_id)
        f_b3_list = glob.glob(os.path.join(s_path, "*SR_B3.TIF"))
        f_b6_list = glob.glob(os.path.join(s_path, "*SR_B6.TIF"))
        f_qa_list = glob.glob(os.path.join(s_path, "*QA_PIXEL.TIF"))
        
        if not (f_b3_list and f_b6_list and f_qa_list):
            print(f"[{idx}/{len(target_scenes)}] Scene {s_id} missing bands. Skipping.")
            continue
            
        f_b3, f_b6, f_qa = f_b3_list[0], f_b6_list[0], f_qa_list[0]
        ds_b3 = gdal.Open(f_b3)
        ds_b6 = gdal.Open(f_b6)
        ds_qa = gdal.Open(f_qa)
        
        gt = ds_b3.GetGeoTransform()
        proj = ds_b3.GetProjection()
        srs = osr.SpatialReference()
        srs.ImportFromWkt(proj)
        utm_epsg = int(srs.GetAuthorityCode(None))
        
        # Transform centerline to scene UTM and buffer 8 km
        to_utm = pyproj.Transformer.from_crs(3857, utm_epsg, always_xy=True).transform
        guide_utm = transform(to_utm, guide_3857)
        corridor_utm = guide_utm.buffer(8000.0)
        
        cols, rows = ds_b3.RasterXSize, ds_b3.RasterYSize
        minx, maxx = gt[0], gt[0] + cols * gt[1]
        maxy, miny = gt[3], gt[3] + rows * gt[5]
        scene_box = shapely.geometry.box(minx, miny, maxx, maxy)
        
        inter = corridor_utm.intersection(scene_box)
        if inter.is_empty:
            print(f"[{idx}/{len(target_scenes)}] Scene {s_id} does not intersect corridor buffer.")
            continue
            
        b = inter.bounds
        col_start = max(0, int((b[0] - gt[0]) / gt[1]))
        col_end   = min(cols, int((b[2] - gt[0]) / gt[1]) + 1)
        row_start = max(0, int((b[3] - gt[3]) / gt[5]))
        row_end   = min(rows, int((b[1] - gt[3]) / gt[5]) + 1)
        
        w_cols = col_end - col_start
        w_rows = row_end - row_start
        
        b3_sub = ds_b3.GetRasterBand(1).ReadAsArray(col_start, row_start, w_cols, w_rows).astype(np.float32)
        b6_sub = ds_b6.GetRasterBand(1).ReadAsArray(col_start, row_start, w_cols, w_rows).astype(np.float32)
        qa_sub = ds_qa.GetRasterBand(1).ReadAsArray(col_start, row_start, w_cols, w_rows)
        
        denom = b3_sub + b6_sub
        denom[denom == 0] = 1e-5
        mndwi = (b3_sub - b6_sub) / denom
        
        cloud = (qa_sub & (1 << 3)) > 0
        shadow = (qa_sub & (1 << 4)) > 0
        water_bit = (qa_sub & (1 << 7)) > 0
        clear = (~cloud) & (~shadow)
        
        water = (((mndwi > 0.0) & clear) | water_bit).astype(np.uint8)
        water_px = int(np.count_nonzero(water))
        
        # Save output GeoTIFF
        out_tif = os.path.join(out_dir, f"{s_id}_water.tif")
        driver = gdal.GetDriverByName("GTiff")
        out_gt = (gt[0] + col_start * gt[1], gt[1], 0.0, gt[3] + row_start * gt[5], 0.0, gt[5])
        
        out_ds = driver.Create(out_tif, w_cols, w_rows, 1, gdal.GDT_Byte, ["COMPRESS=LZW"])
        out_ds.SetGeoTransform(out_gt)
        out_ds.SetProjection(proj)
        out_ds.GetRasterBand(1).WriteArray(water)
        out_ds = None
        
        generated_tiles.append(out_tif)
        print(f"[{idx}/{len(target_scenes)}] {s_id}: {water_px:,} px ({water_px*900/1e6:.1f} km²) in {time.time()-t_scene:.2f}s -> {os.path.basename(out_tif)}")
        
    print(f"\nAll {len(generated_tiles)} water mask tiles generated in {time.time()-t0:.2f}s.")
    return generated_tiles

if __name__ == "__main__":
    build_2014_water_tiles()
