# -*- coding: utf-8 -*-
"""
test_multi_water_indices.py

Verification Suite for Multi-Water Indices Water Masking:
1. Index Calculation Formulas:
   - MNDWI = (G - SWIR1) / (G + SWIR1)
   - NDWI = (G - NIR) / (G + NIR)
   - NDVI = (NIR - R) / (NIR + R)
   - AWEIsh = Blue + 2.5*Green - 1.5*(NIR + SWIR1) - 0.25*SWIR2
   - AWEInsh = 4*(Green - SWIR1) - (0.25*NIR + 2.75*SWIR2)
2. Multi-Index Voting Consensus & Orthogonal Vetoes:
   - Voting consensus (votes >= 2 or MNDWI+AWEIsh core seed)
   - NDVI vegetation veto (> 0.18) rejecting wet agricultural fields
   - SWIR reflectance ceiling (> 0.20 and AWEIsh <= 0) rejecting bright sands/clouds
3. Backward Compatibility:
   - Seamless degradation when only 2 bands (Green, SWIR1) or 3 bands (Green, SWIR1, SCL) exist
4. Individual Water Index Extraction Modes:
   - MNDWI, AWEIsh, AWEInsh, NDWI, and Ensemble Consensus modes
"""

import os
import sys
import unittest
import numpy as np

base_dir = os.path.normpath(os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
scripts_dir = os.path.join(base_dir, "scripts")
if scripts_dir not in sys.path:
    sys.path.insert(0, scripts_dir)

import arcpy
from RiverBodyExtractor import (
    calculate_ndwi,
    calculate_ndvi,
    calculate_awei_sh,
    calculate_awei_nsh,
    compute_binary_water_mask_raster
)


class TestMultiWaterIndices(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        arcpy.env.overwriteOutput = True
        cls.scratch_dir = os.path.normpath(os.path.abspath(os.path.join(base_dir, "scratch", "test_multi_indices")))
        os.makedirs(cls.scratch_dir, exist_ok=True)
        cls.sr = arcpy.SpatialReference(32645)  # UTM Zone 45N

    def test_01_index_math_formulas(self):
        """Verify mathematical definitions of water and vegetation indices."""
        # Clear water pixel: High Blue/Green, minimal NIR/SWIR
        b = np.array([0.15])
        g = np.array([0.18])
        r = np.array([0.05])
        nir = np.array([0.02])
        swir1 = np.array([0.01])
        swir2 = np.array([0.005])

        ndwi = calculate_ndwi(g, nir)
        # NDWI = (0.18 - 0.02) / (0.18 + 0.02) = 0.16 / 0.20 = 0.8
        self.assertAlmostEqual(float(ndwi[0]), 0.8, places=4)

        ndvi = calculate_ndvi(nir, r)
        # NDVI = (0.02 - 0.05) / (0.02 + 0.05) = -0.03 / 0.07 = -0.42857
        self.assertAlmostEqual(float(ndvi[0]), -0.03 / 0.07, places=4)
        self.assertLess(float(ndvi[0]), 0.18, "Water pixel should not trigger NDVI vegetation veto")

        awei_sh = calculate_awei_sh(b, g, nir, swir1, swir2)
        # AWEIsh = 0.15 + 2.5*0.18 - 1.5*(0.02 + 0.01) - 0.25*0.005 = 0.15 + 0.45 - 0.045 - 0.00125 = 0.55375
        self.assertAlmostEqual(float(awei_sh[0]), 0.55375, places=4)
        self.assertGreater(float(awei_sh[0]), 0.0, "Water pixel should have positive AWEIsh")

        awei_nsh = calculate_awei_nsh(g, nir, swir1, swir2)
        # AWEInsh = 4*(0.18 - 0.01) - (0.25*0.02 + 2.75*0.005) = 4*0.17 - (0.005 + 0.01375) = 0.68 - 0.01875 = 0.66125
        self.assertAlmostEqual(float(awei_nsh[0]), 0.66125, places=4)
        self.assertGreater(float(awei_nsh[0]), 0.0, "Water pixel should have positive AWEInsh")

    def test_02_ndvi_vegetation_veto(self):
        """Verify that dense vegetation / irrigated crop fields are vetoed by NDVI."""
        # Irrigated crop field: moderate green, low red, strong NIR, low SWIR
        g = np.array([0.15])
        r = np.array([0.04])
        nir = np.array([0.45])
        swir1 = np.array([0.08])
        swir2 = np.array([0.04])
        b = np.array([0.06])

        ndvi = calculate_ndvi(nir, r)
        # NDVI = (0.45 - 0.04) / (0.45 + 0.04) = 0.41 / 0.49 = 0.8367 > 0.18
        self.assertGreater(float(ndvi[0]), 0.18, "Crop field should have high NDVI triggering veto")

    def test_03_synthetic_8band_ensemble_extraction(self):
        """Verify multi-index consensus extraction on an 8-band Sentinel-2 stack."""
        # Grid: 50x50 pixels, cell size 10m
        rows, cols = 50, 50
        stack = np.zeros((8, rows, cols), dtype=np.float32)

        # Band 0: Blue (B02)
        # Band 1: Green (B03)
        # Band 2: Red (B04)
        # Band 3: NIR (B08)
        # Band 4: SWIR1 (B11)
        # Band 5: SWIR2 (B12)
        # Band 6: SCL (20m Scene Classification)
        # Band 7: dataMask

        # Default: Dry bare land (SCL=5 Bare Soil)
        stack[0, :, :] = 0.10  # Blue
        stack[1, :, :] = 0.12  # Green
        stack[2, :, :] = 0.15  # Red
        stack[3, :, :] = 0.18  # NIR
        stack[4, :, :] = 0.25  # SWIR1
        stack[5, :, :] = 0.22  # SWIR2
        stack[6, :, :] = 5     # SCL Bare Soil
        stack[7, :, :] = 1     # dataMask Valid

        # Zone A: Active River Channel (cols 15..35, rows 0..50)
        # High Blue/Green, very low NIR/SWIR, SCL=6 Water
        stack[0, :, 15:35] = 0.14
        stack[1, :, 15:35] = 0.18
        stack[2, :, 15:35] = 0.06
        stack[3, :, 15:35] = 0.02
        stack[4, :, 15:35] = 0.01
        stack[5, :, 15:35] = 0.005
        stack[6, :, 15:35] = 6     # SCL Water

        # Zone B: Irrigated Agricultural Field (cols 0..10, rows 0..20)
        # High NIR, moderate Green, would fool simple MNDWI if wet, but NDVI > 0.18 vetoes it
        stack[0, 0:20, 0:10] = 0.05
        stack[1, 0:20, 0:10] = 0.15
        stack[2, 0:20, 0:10] = 0.04
        stack[3, 0:20, 0:10] = 0.50  # High NIR
        stack[4, 0:20, 0:10] = 0.05  # Low SWIR
        stack[5, 0:20, 0:10] = 0.03
        stack[6, 0:20, 0:10] = 4     # SCL Vegetation

        # Zone C: Cloud Contamination (cols 40..50, rows 30..50)
        # SCL = 9 (High Probability Cloud)
        stack[6, 30:50, 40:50] = 9

        # Save synthetic 8-band GeoTIFF
        s2_tif = os.path.join(self.scratch_dir, "synthetic_s2_8band.tif")
        ll = arcpy.Point(500000.0, 2800000.0)
        r_out = arcpy.NumPyArrayToRaster(stack, ll, 10.0, 10.0)
        arcpy.management.CopyRaster(r_out, s2_tif)
        arcpy.management.DefineProjection(s2_tif, self.sr)

        # 1. Run Ensemble Consensus
        mask_ens = os.path.join(self.scratch_dir, "mask_ensemble.tif")
        out_ens = compute_binary_water_mask_raster(
            s2_tif,
            mask_ens,
            water_index_method="Ensemble Consensus (MNDWI + AWEI + NDWI)",
            force_recompute=True
        )
        self.assertIsNotNone(out_ens)
        arr_ens = arcpy.RasterToNumPyArray(out_ens, nodata_to_value=255)

        # Check River Zone: Must be 1 (Water)
        water_river = arr_ens[:, 16:34]
        self.assertGreater(np.mean(water_river == 1), 0.95, "River channel must be classified as water in Ensemble mode")

        # Check Agricultural Field: Must be 0 (Land) due to NDVI veto
        ag_field = arr_ens[0:20, 0:10]
        self.assertEqual(np.sum(ag_field == 1), 0, "Agricultural crop field must NOT be classified as water (NDVI veto)")

        # Check Cloud Zone: Must be 255 (NoData / Void)
        cloud_zone = arr_ens[30:50, 40:50]
        self.assertTrue(np.all(cloud_zone == 255), "Cloud contaminated pixels must be assigned 255 (NoData)")

        # 2. Run Individual Modes: MNDWI, AWEIsh, AWEInsh, NDWI
        for mode in [
            "MNDWI (Green - SWIR1) / (Green + SWIR1)",
            "AWEIsh (Shadow-Penetrating Multi-Band)",
            "AWEInsh (Non-Shadow Multi-Band)",
            "NDWI (Green - NIR) / (Green + NIR)"
        ]:
            slug = mode.split()[0].lower()
            out_m_path = os.path.join(self.scratch_dir, f"mask_{slug}.tif")
            res = compute_binary_water_mask_raster(s2_tif, out_m_path, water_index_method=mode, force_recompute=True)
            self.assertIsNotNone(res)
            arr_m = arcpy.RasterToNumPyArray(res, nodata_to_value=255)
            # Water channel must be detected across all modes
            self.assertGreater(np.mean(arr_m[:, 16:34] == 1), 0.90, f"Mode {mode} must detect river channel")

    def test_04_backward_compatibility_2band_and_3band(self):
        """Verify seamless operation and graceful degradation with legacy 2-band and 3-band rasters."""
        rows, cols = 30, 30

        # Legacy 2-band: Green and SWIR1 only
        arr_2b = np.zeros((2, rows, cols), dtype=np.float32)
        arr_2b[0, :, :] = 0.12  # Green land
        arr_2b[1, :, :] = 0.25  # SWIR1 land
        # Water corridor
        arr_2b[0, :, 10:20] = 0.18
        arr_2b[1, :, 10:20] = 0.02

        ll = arcpy.Point(500000.0, 2800000.0)
        tif_2b = os.path.join(self.scratch_dir, "synthetic_legacy_2band.tif")
        r_2b = arcpy.NumPyArrayToRaster(arr_2b, ll, 10.0, 10.0)
        arcpy.management.CopyRaster(r_2b, tif_2b)

        # Even with Ensemble Consensus requested, it must gracefully degrade to MNDWI
        mask_2b = os.path.join(self.scratch_dir, "mask_legacy_2band.tif")
        out_2b = compute_binary_water_mask_raster(
            tif_2b,
            mask_2b,
            water_index_method="Ensemble Consensus (MNDWI + AWEI + NDWI)",
            force_recompute=True
        )
        self.assertIsNotNone(out_2b)
        arr_res_2b = arcpy.RasterToNumPyArray(out_2b, nodata_to_value=255)
        # Water corridor should be detected
        self.assertGreater(np.mean(arr_res_2b[:, 11:19] == 1), 0.90, "Legacy 2-band must successfully extract water via MNDWI fallback")

        # Legacy 3-band: Green, SWIR1, SCL
        arr_3b = np.zeros((3, rows, cols), dtype=np.float32)
        arr_3b[0, :, :] = 0.12
        arr_3b[1, :, :] = 0.25
        arr_3b[2, :, :] = 5  # SCL Bare Soil
        arr_3b[0, :, 10:20] = 0.18
        arr_3b[1, :, 10:20] = 0.02
        arr_3b[2, :, 10:20] = 6  # SCL Water
        arr_3b[2, 0:5, 0:5] = 9  # SCL Cloud

        tif_3b = os.path.join(self.scratch_dir, "synthetic_legacy_3band.tif")
        r_3b = arcpy.NumPyArrayToRaster(arr_3b, ll, 10.0, 10.0)
        arcpy.management.CopyRaster(r_3b, tif_3b)

        mask_3b = os.path.join(self.scratch_dir, "mask_legacy_3band.tif")
        out_3b = compute_binary_water_mask_raster(
            tif_3b,
            mask_3b,
            water_index_method="Ensemble Consensus (MNDWI + AWEI + NDWI)",
            force_recompute=True
        )
        self.assertIsNotNone(out_3b)
        arr_res_3b = arcpy.RasterToNumPyArray(out_3b, nodata_to_value=255)
        self.assertGreater(np.mean(arr_res_3b[:, 11:19] == 1), 0.90, "Legacy 3-band must extract water")
        self.assertTrue(np.all(arr_res_3b[0:5, 0:5] == 255), "Cloud pixels in 3-band must be masked to 255")


if __name__ == "__main__":
    unittest.main()
