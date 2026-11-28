import unittest
import os
import sys
import numpy as np
import pandas as pd

SCRIPTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

from RiverSummaryStatistics import compute_distribution_metrics

class TestSummaryStatisticsAndPlotter(unittest.TestCase):
    def test_compute_distribution_metrics_normal(self):
        s = pd.Series([10.0, 20.0, 30.0, 40.0, 50.0])
        res = compute_distribution_metrics(s, "TEST_FLD", "Test Label", "Test Cat", "m/yr")
        self.assertEqual(res["Count_N"], 5)
        self.assertAlmostEqual(res["Mean_Val"], 30.0, places=2)
        self.assertAlmostEqual(res["Median_Val"], 30.0, places=2)
        self.assertAlmostEqual(res["Min_Val"], 10.0, places=2)
        self.assertAlmostEqual(res["Max_Val"], 50.0, places=2)
        self.assertAlmostEqual(res["Range_Span"], 40.0, places=2)
        self.assertGreater(res["Std_Dev"], 0)
        self.assertGreater(res["Variance"], 0)

    def test_compute_distribution_metrics_empty(self):
        s = pd.Series([])
        res = compute_distribution_metrics(s, "EMPTY", "Empty", "Cat", "m")
        self.assertEqual(res["Count_N"], 0)
        self.assertEqual(res["Mean_Val"], 0.0)
        self.assertEqual(res["Std_Dev"], 0.0)

    def test_compute_distribution_metrics_single(self):
        s = pd.Series([42.0])
        res = compute_distribution_metrics(s, "SINGLE", "Single", "Cat", "m")
        self.assertEqual(res["Count_N"], 1)
        self.assertEqual(res["Mean_Val"], 42.0)
        self.assertEqual(res["Median_Val"], 42.0)
        self.assertEqual(res["Std_Dev"], 0.0)
        self.assertEqual(res["Range_Span"], 0.0)

    def test_compute_distribution_metrics_with_nans(self):
        s = pd.Series([10.0, None, np.nan, 20.0, 30.0])
        res = compute_distribution_metrics(s, "NANS", "NaNs", "Cat", "m")
        self.assertEqual(res["Count_N"], 3)
        self.assertAlmostEqual(res["Mean_Val"], 20.0, places=2)

if __name__ == "__main__":
    unittest.main()
