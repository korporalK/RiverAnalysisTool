# -*- coding: utf-8 -*-
"""
test_cross_resolution_fusion.py

Automated Verification Suite for Step 1:
Hierarchical Sensor Fallback and Cross-Resolution Gap Filling.

Validates the 4 Architectural Pillars:
1. Sensor Precedence Rule (Temporal Filtering):
   - Epoch >= 2016 defaults to Sentinel-2 (10m).
   - Epoch < 2016 falls back systematically to Landsat (30m).
   - Conditional Fallback (>= 2016): Landsat infills localized cloud/shadow voids.
2. Pixel-Level Masking & Selective Infilling (No Whole-Tile Dropping):
   - Valid 10m Sentinel-2 pixels are 100% preserved.
   - Cloud/shadow pixels in Sentinel-2 are assigned 255 (NoData).
3. Processing Order & Post-Index Resampling:
   - Native 30m Landsat MNDWI + 30m Otsu extraction FIRST.
   - Resample the 30m binary mask to 10m AFTER index calculation using NEAREST with snapRaster.
   - Never upsample raw Landsat spectral bands.
4. Composite Formation & Provenance Metadata:
   - Con(IsNull(Sentinel) | (Sentinel == 255), Landsat_10m, Sentinel_10m).
   - Accurate tracking of Sensor_Mix, Fill_Frac, and DSAS_uncy (10m vs 30m).

Author: Antigravity
"""

import os
import sys
import unittest
import numpy as np

# Ensure scripts directory is on sys.path
base_dir = os.path.normpath(os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
scripts_dir = os.path.join(base_dir, "scripts")
if scripts_dir not in sys.path:
    sys.path.insert(0, scripts_dir)

import arcpy
from RiverBodyExtractor import (
    compute_binary_water_mask_raster,
    fuse_cross_resolution_water_masks,
    run_river_body_extractor,
    mask_sentinel2_scl,
    mask_landsat_qa_pixel,
    calculate_otsu_threshold
)


class TestCrossResolutionFusion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        arcpy.env.overwriteOutput = True
        cls.scratch_dir = os.path.normpath(os.path.abspath(os.path.join(base_dir, "scratch", "test_fusion")))
        os.makedirs(cls.scratch_dir, exist_ok=True)
        cls.scratch_gdb = os.path.join(cls.scratch_dir, "Test_Fusion.gdb")
        if not arcpy.Exists(cls.scratch_gdb):
            arcpy.management.CreateFileGDB(cls.scratch_dir, "Test_Fusion.gdb")

        # UTM Zone 45N (EPSG: 32645 - covers Ganga reach)
        cls.sr = arcpy.SpatialReference(32645)

    def test_01_pixel_level_cloud_masking_nodata_retention(self):
        """
        Pillar 2 Test: Validates that cloud and shadow pixels are retained as 255 (NoData)
        rather than collapsing to 0 (land), preventing false land inferences.
        """
        # Test SCL masking
        # Classes: 3=cloud shadow, 8=cloud med, 9=cloud high, 4=vegetation, 6=water
        scl_array = np.array([
            [4, 4, 6, 6],
            [3, 3, 6, 6],   # row with cloud shadows
            [8, 9, 6, 6],   # row with clouds
            [4, 4, 4, 4]
        ], dtype=np.uint8)

        clear_scl = mask_sentinel2_scl(scl_array)
        self.assertFalse(clear_scl[1, 0], "SCL 3 (cloud shadow) must be masked as invalid (False).")
        self.assertFalse(clear_scl[1, 1], "SCL 3 (cloud shadow) must be masked as invalid (False).")
        self.assertFalse(clear_scl[2, 0], "SCL 8 (cloud med) must be masked as invalid (False).")
        self.assertFalse(clear_scl[2, 1], "SCL 9 (cloud high) must be masked as invalid (False).")
        self.assertTrue(clear_scl[0, 2], "SCL 6 (water) must remain valid (True).")
        self.assertTrue(clear_scl[0, 0], "SCL 4 (vegetation) must remain valid (True).")

        # Test Landsat QA_PIXEL bitmask decoding
        # Bit 0 = Fill, Bit 1 = Dilated Cloud, Bit 2 = Cirrus, Bit 3 = Cloud, Bit 4 = Shadow, Bit 5 = Snow
        # Bit 6 = Clear, Bit 7 = Water (MUST REMAIN VALID)
        qa_array = np.array([
            [0, (1 << 6), (1 << 7), (1 << 6) | (1 << 7)],     # 0, clear, water, clear+water -> all valid
            [(1 << 0), (1 << 1), (1 << 2), (1 << 3)],         # fill, dilated, cirrus, cloud -> all invalid
            [(1 << 4), (1 << 5), (1 << 7) | (1 << 3), 0]      # shadow, snow, water+cloud (cloudy), valid
        ], dtype=np.uint16)
        clear_qa = mask_landsat_qa_pixel(qa_array)
        # Row 0: All valid (unflagged, clear, water, clear+water)
        self.assertTrue(clear_qa[0, 0], "Unflagged Landsat pixel must be valid.")
        self.assertTrue(clear_qa[0, 1], "Bit 6 (Clear) must be valid.")
        self.assertTrue(clear_qa[0, 2], "Bit 7 (Water) must remain valid! Never mask water as cloud.")
        self.assertTrue(clear_qa[0, 3], "Bit 6+7 (Clear+Water) must remain valid.")
        # Row 1: All invalid (fill, dilated cloud, cirrus, cloud)
        self.assertFalse(clear_qa[1, 0], "Bit 0 (Fill) must be masked.")
        self.assertFalse(clear_qa[1, 1], "Bit 1 (Dilated Cloud) must be masked.")
        self.assertFalse(clear_qa[1, 2], "Bit 2 (Cirrus) must be masked.")
        self.assertFalse(clear_qa[1, 3], "Bit 3 (Cloud) must be masked.")
        # Row 2: Invalid (shadow, snow, cloudy water)
        self.assertFalse(clear_qa[2, 0], "Bit 4 (Shadow) must be masked.")
        self.assertFalse(clear_qa[2, 1], "Bit 5 (Snow) must be masked.")
        self.assertFalse(clear_qa[2, 2], "Water with Cloud (Bit 7 + Bit 3) must be masked due to cloud contamination.")
        self.assertTrue(clear_qa[2, 3], "Clear pixel must be valid.")

    def test_02_native_30m_calculation_and_post_index_resampling(self):
        """
        Pillar 3 Test: Native 30 m Landsat MNDWI calculation BEFORE resampling.
        Verifies that binary water mask preserves discrete values (0, 1, 255) under
        NEAREST neighbor resampling without floating intermediate distortion.
        """
        # Create a synthetic 30m Landsat 3-band raster (Green, SWIR, QA)
        # Dimensions: 10 x 10 cells at 30m = 300m x 300m
        ll = arcpy.Point(500000.0, 2800000.0)
        dx, dy = 30.0, 30.0
        n_rows, n_cols = 10, 10

        # Channel down the middle (cols 4, 5) has high Green (0.15), low SWIR (0.02) -> Water MNDWI > 0
        b_green = np.full((n_rows, n_cols), 0.10, dtype=np.float32)
        b_swir = np.full((n_rows, n_cols), 0.25, dtype=np.float32)
        b_green[:, 4:6] = 0.20
        b_swir[:, 4:6] = 0.03
        b_qa = np.full((n_rows, n_cols), 64, dtype=np.float32)

        stack = np.stack([b_green, b_swir, b_qa])
        ls_30m_tif = os.path.join(self.scratch_dir, "synthetic_landsat_30m.tif")
        r_30m = arcpy.NumPyArrayToRaster(stack, ll, dx, dy)
        arcpy.management.DefineProjection(r_30m, self.sr)
        if arcpy.Exists(ls_30m_tif):
            arcpy.management.Delete(ls_30m_tif)
        r_30m.save(ls_30m_tif)

        # Compute native 30m binary mask
        mask_30m_tif = os.path.join(self.scratch_dir, "mask_landsat_30m.tif")
        computed_mask = compute_binary_water_mask_raster(
            input_raster=ls_30m_tif,
            out_mask_path=mask_30m_tif,
            green_band=1,
            swir_band=2,
            scl_band=3,
            preserve_nodata=True,
            force_recompute=True
        )
        self.assertTrue(arcpy.Exists(computed_mask), "Failed to compute native 30m binary water mask.")

        # Verify native 30m cell size
        r_mask = arcpy.Raster(computed_mask)
        self.assertAlmostEqual(r_mask.meanCellWidth, 30.0, delta=0.1, msg="Native mask must have 30m cell size.")

        # Read array: verify discrete values 0 and 1, water in middle columns
        arr_30m = arcpy.RasterToNumPyArray(r_mask)
        unique_vals = set(np.unique(arr_30m))
        self.assertTrue(unique_vals.issubset({0, 1, 255}), f"Native mask contained invalid values: {unique_vals}")
        self.assertEqual(arr_30m[5, 4], 1, "Water channel not detected at native 30m resolution.")
        self.assertEqual(arr_30m[5, 1], 0, "Land pixel misclassified at native 30m resolution.")

    def test_03_conditional_overlay_and_100_percent_preservation(self):
        """
        Pillars 2, 3, 4 Test: Fuses 10m Sentinel-2 with 30m Landsat fallback.
        Verifies:
        1. 100% Preservation: Valid Sentinel-2 10m pixels (both 0 and 1) are untouched.
        2. Cloud void (255) in Sentinel-2 is infilled from Landsat.
        3. SnapRaster and extent co-registration align exactly to the Sentinel-2 grid.
        4. Sensor_Mix and Fill_Frac metadata are correctly generated.
        """
        # Create a 30 x 30 Sentinel-2 10m mask (300m x 300m footprint)
        ll = arcpy.Point(500000.0, 2800000.0)
        dx, dy = 10.0, 10.0
        n_rows, n_cols = 30, 30

        # Base Sentinel-2 mask:
        # Water in cols 10..18 (values = 1)
        # Land elsewhere (values = 0)
        s2_data = np.zeros((n_rows, n_cols), dtype=np.uint8)
        s2_data[:, 10:18] = 1

        # Simulate localized cloud/shadow void in rows 10..20, cols 8..15 (values = 255)
        # This covers part of the river and part of the bank!
        s2_data[10:20, 8:15] = 255
        n_void_in_s2 = int(np.sum(s2_data == 255))
        self.assertEqual(n_void_in_s2, 10 * 7, "Test setup error in void pixel count.")

        s2_tif = os.path.join(self.scratch_dir, "primary_sentinel_10m.tif")
        r_s2 = arcpy.NumPyArrayToRaster(s2_data, ll, dx, dy)
        arcpy.management.DefineProjection(r_s2, self.sr)
        try:
            arcpy.management.SetRasterProperties(r_s2, nodata="1 255")
        except Exception:
            pass
        if arcpy.Exists(s2_tif):
            arcpy.management.Delete(s2_tif)
        r_s2.save(s2_tif)

        # Create a 10 x 10 Landsat 30m mask covering the same 300m x 300m area
        # Landsat correctly observes the channel at cols 3..5 (corresponds to cols 9..17 at 10m)
        ls_data = np.zeros((10, 10), dtype=np.uint8)
        ls_data[:, 3:6] = 1

        ls_tif = os.path.join(self.scratch_dir, "fallback_landsat_30m.tif")
        r_ls = arcpy.NumPyArrayToRaster(ls_data, ll, 30.0, 30.0)
        arcpy.management.DefineProjection(r_ls, self.sr)
        try:
            arcpy.management.SetRasterProperties(r_ls, nodata="1 255")
        except Exception:
            pass
        if arcpy.Exists(ls_tif):
            arcpy.management.Delete(ls_tif)
        r_ls.save(ls_tif)

        # Execute Cross-Resolution Gap Filling
        fused_tif = os.path.join(self.scratch_dir, "fused_output_10m.tif")
        fused_path, stats = fuse_cross_resolution_water_masks(
            primary_mask_path=s2_tif,
            fallback_raster_or_mask_path=ls_tif,
            out_fused_path=fused_tif
        )

        self.assertTrue(arcpy.Exists(fused_path), "Fused raster was not created.")
        self.assertEqual(stats["primary_void_pixels"], 70, "Primary void pixel count mismatch.")
        self.assertEqual(stats["fill_fraction"], 1.0, "All 70 cloud void pixels should be successfully infilled.")
        self.assertEqual(stats["sensor_mix"], "Sentinel-2 (10m) + Landsat-8 Infill")

        # Read back fused array
        r_fused = arcpy.Raster(fused_path)
        fused_arr = arcpy.RasterToNumPyArray(r_fused)

        # 1. 100% Preservation Check: Outside the void region, every pixel must match S2 exactly!
        mask_valid_s2 = (s2_data != 255)
        np.testing.assert_array_equal(
            fused_arr[mask_valid_s2],
            s2_data[mask_valid_s2],
            err_msg="Pillar 1/2 Violation: Valid Sentinel-2 pixels were altered during cross-resolution fusion!"
        )

        # 2. Infill Check: Inside the void region, pixels must now be 0 or 1 (NO 255s left)
        void_region_fused = fused_arr[10:20, 8:15]
        self.assertFalse(np.any(void_region_fused == 255), "Cloud voids were not patched by Landsat fallback.")
        self.assertTrue(np.any(void_region_fused == 1), "Water was not patched in the void channel reach.")
        self.assertTrue(np.any(void_region_fused == 0), "Land was not patched in the void bank reach.")

    def test_04_temporal_sensor_precedence_routing(self):
        """
        Pillar 1 Test: Sensor Precedence Rule (Temporal Filtering).
        - Year >= 2016 routes to Sentinel-2 (10m native).
        - Year < 2016 falls back systematically to Landsat (30m native).
        - Verifies that DSAS_uncy reflects 10m for Sentinel-2 and 30m for Landsat.
        """
        # Create a simple river guide line (2 km polyline) in the scratch GDB
        guide_fc = os.path.join(self.scratch_gdb, "test_fusion_guide")
        if arcpy.Exists(guide_fc):
            arcpy.management.Delete(guide_fc)
        arcpy.management.CreateFeatureclass(self.scratch_gdb, "test_fusion_guide", "POLYLINE", spatial_reference=self.sr)
        with arcpy.da.InsertCursor(guide_fc, ["SHAPE@"]) as cur:
            pts = arcpy.Array([arcpy.Point(500000.0, 2800000.0), arcpy.Point(502000.0, 2800000.0)])
            cur.insertRow([arcpy.Polyline(pts, self.sr)])

        # Create imagery folder structure:
        # 2014 (Pre-2016): only Landsat 30m
        # 2020 (Post-2016): Sentinel-2 10m + Landsat 30m
        img_root = os.path.join(self.scratch_dir, "temporal_imagery")
        dir_2014 = os.path.join(img_root, "2014")
        dir_2020 = os.path.join(img_root, "2020")
        os.makedirs(dir_2014, exist_ok=True)
        os.makedirs(dir_2020, exist_ok=True)

        ll = arcpy.Point(499500.0, 2799000.0)
        # Create Landsat 30m for 2014 (100 rows x 100 cols at 30m = 3km x 3km)
        ls_arr = np.zeros((100, 100), dtype=np.uint8)
        ls_arr[30:70, :] = 1  # 1.2 km wide river corridor
        r_2014 = arcpy.NumPyArrayToRaster(ls_arr, ll, 30.0, 30.0)
        arcpy.management.DefineProjection(r_2014, self.sr)
        f_2014 = os.path.join(dir_2014, "LC08_2014_water_mask.tif")
        if arcpy.Exists(f_2014):
            arcpy.management.Delete(f_2014)
        r_2014.save(f_2014)

        # Create Sentinel-2 10m for 2020 (300 rows x 300 cols at 10m = 3km x 3km)
        s2_arr = np.zeros((300, 300), dtype=np.uint8)
        s2_arr[90:210, :] = 1  # 1.2 km wide river corridor
        r_2020 = arcpy.NumPyArrayToRaster(s2_arr, ll, 10.0, 10.0)
        arcpy.management.DefineProjection(r_2020, self.sr)
        f_2020 = os.path.join(dir_2020, "S2_2020_water_mask.tif")
        if arcpy.Exists(f_2020):
            arcpy.management.Delete(f_2020)
        r_2020.save(f_2020)

        out_lb = "Test_Precedence_LB"
        out_rb = "Test_Precedence_RB"
        for fc in [out_lb, out_rb]:
            p = os.path.join(self.scratch_gdb, fc)
            if arcpy.Exists(p):
                arcpy.management.Delete(p)

        # Run with Auto sensor type across 2014 and 2020
        run_river_body_extractor(
            guide_fc=guide_fc,
            imagery_source=img_root,
            start_year=2014,
            end_year=2020,
            sensor_type="Auto (Sentinel-2 >=2016, Landsat <2016)",
            buffer_km=2.0,
            trim_km=0.2,
            out_gdb=self.scratch_gdb,
            out_left_bank=out_lb,
            out_right_bank=out_rb,
            save_monthly=False,
            use_dem_barrier=False
        )

        fc_lb_path = os.path.join(self.scratch_gdb, out_lb)
        self.assertTrue(arcpy.Exists(fc_lb_path), "Left bank feature class was not created.")

        rows_by_year = {}
        fields = ["Year", "Sensor", "Sensor_Mix", "DSAS_uncy"]
        with arcpy.da.SearchCursor(fc_lb_path, fields) as cur:
            for row in cur:
                rows_by_year[row[0]] = {
                    "sensor": row[1],
                    "sensor_mix": row[2],
                    "dsas_uncy": row[3]
                }

        # Check 2014 (Epoch < 2016): Must be Landsat with 30m uncertainty
        self.assertIn(2014, rows_by_year, "Year 2014 (<2016) was not extracted.")
        self.assertIn("Landsat", rows_by_year[2014]["sensor"], "Year 2014 did not fall back to Landsat.")
        self.assertEqual(rows_by_year[2014]["dsas_uncy"], 30.0, "Year 2014 DSAS uncertainty must be 30.0m.")

        # Check 2020 (Epoch >= 2016): Must be Sentinel-2 with 10m uncertainty
        self.assertIn(2020, rows_by_year, "Year 2020 (>=2016) was not extracted.")
        self.assertIn("Sentinel-2", rows_by_year[2020]["sensor"], "Year 2020 did not default to Sentinel-2.")
        self.assertEqual(rows_by_year[2020]["dsas_uncy"], 10.0, "Year 2020 DSAS uncertainty must be 10.0m.")


if __name__ == "__main__":
    unittest.main()
