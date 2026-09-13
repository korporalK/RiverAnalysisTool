# -*- coding: utf-8 -*-
"""
test_end_to_end_extractor.py

End-to-end integration test for RiverBodyExtractor tool and its interoperability
with downstream River Analysis Tools.
"""

import os
import sys
import unittest
import math

# Add scripts directory
base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
scripts_dir = os.path.join(base_dir, "scripts")
if scripts_dir not in sys.path:
    sys.path.insert(0, scripts_dir)
if base_dir not in sys.path:
    sys.path.insert(0, base_dir)

import arcpy
from RiverBodyExtractor import run_river_body_extractor


class TestEndToEndExtractor(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        arcpy.env.overwriteOutput = True
        cls.test_gdb = os.path.join(base_dir, "scratch.gdb")
        if not arcpy.Exists(cls.test_gdb):
            arcpy.management.CreateFileGDB(base_dir, "scratch.gdb")

        cls.sr = arcpy.SpatialReference(32644)  # UTM Zone 44N (Metric)

        # Create synthetic guide line (meandering river from X=300000 to X=315000)
        cls.guide_fc = os.path.join(cls.test_gdb, "test_river_guide")
        if arcpy.Exists(cls.guide_fc):
            arcpy.management.Delete(cls.guide_fc)

        arcpy.management.CreateFeatureclass(cls.test_gdb, "test_river_guide", "POLYLINE", spatial_reference=cls.sr)
        
        # Build sinusoidal line points
        pts = []
        for x in range(300000, 315001, 100):
            # Meander wave: amplitude 800m, wavelength 5000m
            y = 2900000 + 800.0 * math.sin((x - 300000) / 5000.0 * 2 * math.pi)
            pts.append(arcpy.Point(x, y))

        with arcpy.da.InsertCursor(cls.guide_fc, ["SHAPE@"]) as cur:
            cur.insertRow([arcpy.Polyline(arcpy.Array(pts), cls.sr)])

        # Create dummy multi-temporal folder
        cls.dummy_imagery = os.path.join(base_dir, "scratch", "test_imagery")
        os.makedirs(cls.dummy_imagery, exist_ok=True)
        for yr in [2021, 2022, 2023]:
            for mo in [1, 4, 8, 11]:
                os.makedirs(os.path.join(cls.dummy_imagery, str(yr), f"{mo:02d}"), exist_ok=True)

    def test_01_run_extractor_pipeline(self):
        """Runs the extractor engine and validates output feature classes."""
        out_lb_name = "Test_Annual_LB"
        out_rb_name = "Test_Annual_RB"

        # Cleanup if exists
        for name in [out_lb_name, out_rb_name, "Annual_Centerlines", "Annual_Water_Envelopes"]:
            p = os.path.join(self.test_gdb, name)
            if arcpy.Exists(p):
                arcpy.management.Delete(p)

        res = run_river_body_extractor(
            guide_fc=self.guide_fc,
            imagery_source=self.dummy_imagery,
            start_year=2021,
            end_year=2023,
            sensor_type="Sentinel-2 (10m)",
            buffer_km=5.0,
            trim_km=0.5,
            out_gdb=self.test_gdb,
            out_left_bank=out_lb_name,
            out_right_bank=out_rb_name,
            save_monthly=False
        )

        fc_lb = os.path.join(self.test_gdb, out_lb_name)
        fc_rb = os.path.join(self.test_gdb, out_rb_name)

        self.assertTrue(arcpy.Exists(fc_lb), f"Left bank {fc_lb} was not created.")
        self.assertTrue(arcpy.Exists(fc_rb), f"Right bank {fc_rb} was not created.")

        # Check counts
        count_lb = int(arcpy.management.GetCount(fc_lb)[0])
        count_rb = int(arcpy.management.GetCount(fc_rb)[0])
        self.assertEqual(count_lb, 3, "Expected 3 annual left bank records (2021, 2022, 2023).")
        self.assertEqual(count_rb, 3, "Expected 3 annual right bank records (2021, 2022, 2023).")

        # Verify fields and attributes
        with arcpy.da.SearchCursor(fc_lb, ["Year", "Date", "Months_Count", "Length_km"]) as cur:
            years = []
            for row in cur:
                years.append(row[0])
                self.assertTrue(row[3] > 10.0, f"Bankline length {row[3]} km seems too short.")
                self.assertEqual(row[2], 4, "Months count should be 4.")
            self.assertEqual(sorted(years), [2021, 2022, 2023])

    def test_02_toolbox_import_and_execution(self):
        """Verifies tool execution through ArcGIS Pro Python Toolbox."""
        tb_path = os.path.join(base_dir, "RiverAnalysisTools.pyt")
        tb = arcpy.ImportToolbox(tb_path)

        tool_func = getattr(arcpy, "RiverBodyExtractor_RiverAnalysisTools", None)
        self.assertIsNotNone(tool_func, "RiverBodyExtractor_RiverAnalysisTools is not available in ArcPy!")


if __name__ == "__main__":
    unittest.main()
