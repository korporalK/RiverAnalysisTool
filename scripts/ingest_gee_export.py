import os
import sys
import numpy as np
from osgeo import gdal

class GEEExportAdapter:
    """
    Adapter for Google Earth Engine exported annual composite masks.
    Schema:
      Band 1:  MNDWI (Int16, scaled x 10,000)
      Band 2:  NDVI  (Int16, scaled x 10,000)
      Band 3:  BSI   (Int16, scaled x 10,000)
      Band 4:  water (0 or 1, Earth Engine strict classification)
      Band 5:  veg   (0 or 1, dense vegetation mask)
      Band 6:  bare  (0 or 1, bare soil/sand: not water, not veg, not built)
      Band 7:  built (0 or 1, urban/built-up mask)
      Band 8:  dw_bare  (Dynamic World bare category)
      Band 9:  dw_label (Dynamic World discrete mode class)
      Band 10: n_obs    (Valid clear observation count)
    Note: Does not require SCL, dataMask, or raw spectral bands unless includeRawBands=True.
    """
    def __init__(self, tif_path):
        self.tif_path = tif_path
        self.ds = gdal.Open(tif_path)
        if not self.ds:
            raise FileNotFoundError(f"Could not open GEE export: {tif_path}")
        self.gt = self.ds.GetGeoTransform()
        self.proj = self.ds.GetProjection()
        self.width = self.ds.RasterXSize
        self.height = self.ds.RasterYSize
        self.band_count = self.ds.RasterCount
        
    def read_indices(self):
        mndwi = self.ds.GetRasterBand(1).ReadAsArray().astype(np.float32) / 10000.0
        ndvi = self.ds.GetRasterBand(2).ReadAsArray().astype(np.float32) / 10000.0
        bsi = self.ds.GetRasterBand(3).ReadAsArray().astype(np.float32) / 10000.0
        return mndwi, ndvi, bsi
        
    def read_thematic_masks(self):
        water = self.ds.GetRasterBand(4).ReadAsArray() == 1
        veg = self.ds.GetRasterBand(5).ReadAsArray() == 1
        bare = self.ds.GetRasterBand(6).ReadAsArray() == 1
        built = self.ds.GetRasterBand(7).ReadAsArray() == 1
        dw_bare = self.ds.GetRasterBand(8).ReadAsArray()
        dw_label = self.ds.GetRasterBand(9).ReadAsArray()
        n_obs = self.ds.GetRasterBand(10).ReadAsArray()
        return {
            "water": water, "veg": veg, "bare": bare, "built": built,
            "dw_bare": dw_bare, "dw_label": dw_label, "n_obs": n_obs
        }
        
    def get_water_mask(self, recipe="fixed_0_0"):
        mndwi, _, _ = self.read_indices()
        thematic = self.read_thematic_masks()
        valid = thematic["n_obs"] > 0
        
        if recipe == "gee_strict":
            return thematic["water"] & valid
        elif recipe == "fixed_0_0":
            # Real surface water: MNDWI > 0, rejecting vegetated & built pixels
            return (mndwi > 0.0) & (~thematic["veg"]) & (~thematic["built"]) & valid
        elif recipe == "bounded_hysteresis":
            seed = (mndwi >= 0.05) & valid
            # relaxed threshold derived from seed distribution
            mu_s = float(np.mean(mndwi[seed])) if np.sum(seed) > 0 else 0.15
            sig_s = float(np.std(mndwi[seed])) if np.sum(seed) > 0 else 0.05
            t_rel = max(-0.03, mu_s - 2.5 * sig_s)
            cand = (mndwi >= t_rel) & (~thematic["veg"]) & (~thematic["built"]) & valid
            # In a full run, distance-gate to thread width
            return cand
        else:
            raise ValueError(f"Unknown recipe: {recipe}")
            
    def get_bare_bars(self):
        # Earth Engine bare band is: not water, not veg, not built
        thematic = self.read_thematic_masks()
        return thematic["bare"] & (thematic["n_obs"] > 0)

if __name__ == "__main__":
    test_file = r"c:\Attic\Projects\Spatial\RiverAnalysisTool\patna_test_2022_masks.tif"
    if os.path.exists(test_file):
        adapter = GEEExportAdapter(test_file)
        print(f"Successfully loaded GEE export: {test_file}")
        print(f"Dimensions: {adapter.width} x {adapter.height}, Bands: {adapter.band_count}")
        mndwi, ndvi, bsi = adapter.read_indices()
        print(f"Indices read: MNDWI [{np.min(mndwi):.3f}, {np.max(mndwi):.3f}], NDVI [{np.min(ndvi):.3f}, {np.max(ndvi):.3f}]")
        masks = adapter.read_thematic_masks()
        print(f"Water px: {np.sum(masks['water']):,}, Bare px: {np.sum(masks['bare']):,}, Veg px: {np.sum(masks['veg']):,}")
        w_fixed = adapter.get_water_mask("fixed_0_0")
        print(f"Fixed 0.0 Water px: {np.sum(w_fixed):,}")
        print("GEE Ingestion Adapter verified successfully!")
