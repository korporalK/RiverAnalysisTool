# -*- coding: utf-8 -*-
"""
test_end_to_end_extractor.py

End-to-end integration and verification suite executing on authentic geospatial data:
1. Tool 0 (RiverBodyExtractor) extracting banklines from real satellite raster masks (Ganga.gdb).
2. Honesty Gate validation (zero fabrication when imagery is missing).
3. Tool 1 (RiverBankChangeAnalysis) executing on multi-temporal sample data (sample_data/left_bank.shp).
4. Tool 5 (RiverMigrationForecaster) forecasting future planform states from authentic banklines.
"""

import os
import sys
import unittest

# Add scripts directory to path
base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scripts_dir = os.path.join(base_dir, "scripts")
if scripts_dir not in sys.path:
    sys.path.insert(0, scripts_dir)
if base_dir not in sys.path:
    sys.path.insert(0, base_dir)

import arcpy
from RiverBodyExtractor import run_river_body_extractor


class TestEndToEndExtractorRealData(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        arcpy.env.overwriteOutput = True
        cls.scratch_gdb = os.path.normpath(os.path.abspath(os.path.join(base_dir, "scratch.gdb")))
        if not arcpy.Exists(cls.scratch_gdb):
            arcpy.management.CreateFileGDB(os.path.dirname(cls.scratch_gdb), os.path.basename(cls.scratch_gdb))

        # Real data sources
        cls.ganga_gdb = os.path.normpath(os.path.abspath(os.path.join(base_dir, "Ganga.gdb")))
        full_guide = os.path.join(cls.ganga_gdb, "Ganga_Single_Centerline")
        cls.real_water_mask = os.path.join(cls.ganga_gdb, "Ganga_2022_Water_Mask")
        cls.real_guide = os.path.join(cls.scratch_gdb, "test_reach_guide")

        if not arcpy.Exists(cls.real_guide):
            r = arcpy.Raster(cls.real_water_mask)
            ext = r.extent
            poly = arcpy.Polygon(arcpy.Array([arcpy.Point(ext.XMin, ext.YMin), arcpy.Point(ext.XMin, ext.YMax), arcpy.Point(ext.XMax, ext.YMax), arcpy.Point(ext.XMax, ext.YMin)]), r.spatialReference)
            poly_proj = poly.projectAs(arcpy.SpatialReference(3857))
            arcpy.analysis.Clip(full_guide, poly_proj, cls.real_guide)

        cls.sample_lb = os.path.normpath(os.path.abspath(os.path.join(base_dir, "sample_data", "left_bank.shp")))
        cls.sample_rb = os.path.normpath(os.path.abspath(os.path.join(base_dir, "sample_data", "right_bank.shp")))

    def test_01_real_river_body_extraction_and_honesty_gate(self):
        """
        Executes RiverBodyExtractor on real satellite raster data (Ganga 2022)
        and verifies the honesty gate on 2023 (unobserved year).
        """
        self.assertTrue(arcpy.Exists(self.real_guide), f"Real guide line missing: {self.real_guide}")
        self.assertTrue(arcpy.Exists(self.real_water_mask), f"Real water mask raster missing: {self.real_water_mask}")

        out_lb = "Real_Extracted_LB"
        out_rb = "Real_Extracted_RB"

        # Cleanup prior test outputs
        for name in [out_lb, out_rb, "Annual_Centerlines", "Annual_Water_Envelopes"]:
            p = os.path.join(self.scratch_gdb, name)
            if arcpy.Exists(p):
                arcpy.management.Delete(p)

        # Run extractor on real data: 2022 has real raster, 2023 has no data
        run_river_body_extractor(
            guide_fc=self.real_guide,
            imagery_source=self.real_water_mask,
            start_year=2022,
            end_year=2023,
            sensor_type="Sentinel-2 (10m)",
            buffer_km=5.0,
            trim_km=0.5,
            out_gdb=self.scratch_gdb,
            out_left_bank=out_lb,
            out_right_bank=out_rb,
            save_monthly=False
        )

        fc_lb = os.path.join(self.scratch_gdb, out_lb)
        fc_rb = os.path.join(self.scratch_gdb, out_rb)

        self.assertTrue(arcpy.Exists(fc_lb), f"Left bank {fc_lb} was not created.")
        self.assertTrue(arcpy.Exists(fc_rb), f"Right bank {fc_rb} was not created.")

        # Real data validation: 2022 extracted (1 row), 2023 omitted (0 rows, NO synthetic fabrication)
        count_lb = int(arcpy.management.GetCount(fc_lb)[0])
        count_rb = int(arcpy.management.GetCount(fc_rb)[0])
        self.assertEqual(count_lb, 1, "Honesty gate violation: Expected exactly 1 extracted row for observed 2022.")
        self.assertEqual(count_rb, 1, "Honesty gate violation: Expected exactly 1 extracted row for observed 2022.")

        # Verify attributes on extracted real banklines
        with arcpy.da.SearchCursor(fc_lb, ["Year", "Date", "Length_km", "DSAS_date", "DSAS_uncy"]) as cur:
            for row in cur:
                self.assertEqual(row[0], 2022)
                self.assertEqual(row[1], "2022-10-15")
                self.assertGreater(row[2], 5.0, f"Extracted bankline length {row[2]} km is unexpectedly short.")
                self.assertEqual(row[3], "10/15/2022")
                self.assertEqual(row[4], 10.0)

    def test_02_downstream_toolset_interoperability_on_sample_data(self):
        """
        Validates seamless pipeline interoperability:
        Runs Tool 1 (RiverBankChangeAnalysis) on authentic sample banklines (2013-2022),
        followed by Tool 5 (RiverMigrationForecaster) with 6 ML models and 95% CI hazard zones.
        """
        self.assertTrue(arcpy.Exists(self.sample_lb), f"Sample LB missing: {self.sample_lb}")
        self.assertTrue(arcpy.Exists(self.sample_rb), f"Sample RB missing: {self.sample_rb}")

        tb_path = os.path.normpath(os.path.abspath(os.path.join(base_dir, "toolbox", "RiverAnalysisTools.pyt")))
        tb = arcpy.ImportToolbox(tb_path)

        out_baseline = os.path.join(self.scratch_gdb, "test_e2e_baseline")
        out_transects = os.path.join(self.scratch_gdb, "test_e2e_transects")
        out_intersects = os.path.join(self.scratch_gdb, "test_e2e_intersects")

        # 1. Run Tool 1: River Bank Change Analysis
        arcpy.RiverBankChangeAnalysis_RiverAnalysisTools(
            in_left_bank=self.sample_lb,
            in_right_bank=self.sample_rb,
            date_field="DSAS_date",
            transect_spacing="500 Meters",
            out_baseline=out_baseline,
            out_transects=out_transects,
            out_intersects=out_intersects
        )

        self.assertTrue(arcpy.Exists(out_baseline), "Tool 1 failed to create baseline.")
        self.assertTrue(arcpy.Exists(out_transects), "Tool 1 failed to create transects.")
        self.assertTrue(arcpy.Exists(out_intersects), "Tool 1 failed to create intersects.")

        t_count = int(arcpy.management.GetCount(out_transects)[0])
        self.assertGreater(t_count, 50, f"Expected > 50 clean transects, got {t_count}.")

        # 2. Run Tool 5: River Channel Migration Forecaster
        out_fc_bank = os.path.join(self.scratch_gdb, "test_e2e_fc_banklines")
        out_fc_center = os.path.join(self.scratch_gdb, "test_e2e_fc_centerlines")
        out_fc_poly = os.path.join(self.scratch_gdb, "test_e2e_fc_polygons")
        out_fc_corridor = os.path.join(self.scratch_gdb, "test_e2e_fc_hazard_95ci")

        arcpy.RiverMigrationForecaster_RiverAnalysisTools(
            in_transects=out_transects,
            in_intersects=out_intersects,
            in_baseline=out_baseline,
            date_field="DSAS_date",
            forecast_horizons="2026;2030;2050",
            model_family="Gradient Boosting (HistGBR)",
            out_forecast_banklines=out_fc_bank,
            out_forecast_centerlines=out_fc_center,
            out_forecast_polygons=out_fc_poly,
            out_hazard_corridor=out_fc_corridor
        )

        self.assertTrue(arcpy.Exists(out_fc_bank), "Tool 5 failed to create forecast banklines.")
        self.assertTrue(arcpy.Exists(out_fc_center), "Tool 5 failed to create forecast centerlines.")
        self.assertTrue(arcpy.Exists(out_fc_poly), "Tool 5 failed to create forecast polygons.")
        self.assertTrue(arcpy.Exists(out_fc_corridor), "Tool 5 failed to create 95% CI hazard corridor.")

        # Benchmark standalone table validation
        bench_tbl = os.path.join(self.scratch_gdb, "Model_Comparative_Benchmark_Metrics")
        self.assertTrue(arcpy.Exists(bench_tbl), "Model Comparative Benchmark Metrics table was not created.")
        m_count = int(arcpy.management.GetCount(bench_tbl)[0])
        self.assertEqual(m_count, 6, f"Expected 6 benchmarked model architectures, got {m_count}.")


if __name__ == "__main__":
    unittest.main()
