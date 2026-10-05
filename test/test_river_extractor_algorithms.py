# -*- coding: utf-8 -*-
"""
test_river_extractor_algorithms.py

Comprehensive unit test suite for all algorithmic building blocks in RiverBodyExtractor.py.
"""

import os
import sys
import unittest
import numpy as np
from shapely.geometry import Polygon, LineString, Point

scripts_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
if scripts_dir not in sys.path:
    sys.path.insert(0, scripts_dir)

from RiverBodyExtractor import (
    calculate_mndwi,
    calculate_otsu_threshold,
    mask_sentinel2_scl,
    mask_landsat_qa_pixel,
    compute_temporal_water_persistence,
    raster_first_annual_union,
    tier1_bottleneck_pruning,
    tier2_reach_span_filter,
    tier3_eradicate_holes,
    tier4_prune_tributary_stubs,
    tier5_trim_end_caps,
    derive_medial_axis_centerline,
    split_banks_from_polygon,
    smooth_bankline_two_step,
    detect_dry_reaches_linear_stationing,
    bridge_channel_gaps
)


class TestRiverExtractorAlgorithms(unittest.TestCase):

    def test_mndwi_calculation(self):
        # Water: High Green (0.25), very low SWIR (0.02) -> MNDWI ~ (0.25-0.02)/(0.25+0.02) = +0.85
        # Soil/Built-up: Low Green (0.10), High SWIR (0.35) -> MNDWI ~ (0.10-0.35)/(0.10+0.35) = -0.55
        green = np.array([[0.25, 0.10], [0.30, 0.05]], dtype=np.float32)
        swir = np.array([[0.02, 0.35], [0.03, 0.40]], dtype=np.float32)
        mndwi = calculate_mndwi(green, swir)

        self.assertAlmostEqual(mndwi[0, 0], (0.25 - 0.02) / (0.25 + 0.02), places=3)
        self.assertTrue(mndwi[0, 0] > 0.5)   # Clear water
        self.assertTrue(mndwi[0, 1] < -0.3)  # Dry soil

    def test_otsu_threshold(self):
        # Create bimodal distribution: Land centered at -0.4, Water centered at +0.6
        np.random.seed(42)
        land = np.random.normal(-0.4, 0.1, 1000)
        water = np.random.normal(0.6, 0.1, 500)
        distribution = np.concatenate([land, water])
        threshold = calculate_otsu_threshold(distribution)
        # Optimal threshold should be between -0.1 and 0.3
        self.assertTrue(-0.1 < threshold < 0.3, f"Otsu threshold {threshold} not in expected separation range.")

    def test_cloud_masks(self):
        # Sentinel-2 SCL: 3 (shadow), 4 (veg), 6 (water), 9 (cloud)
        scl = np.array([3, 4, 6, 9, 0], dtype=np.uint8)
        s2_valid = mask_sentinel2_scl(scl)
        # Only 4 and 6 are valid
        np.testing.assert_array_equal(s2_valid, [False, True, True, False, False])

        # Landsat QA: 0 = clear, 8 = cloud (bit 3), 16 = cloud shadow (bit 4)
        qa = np.array([0, 8, 16, 2], dtype=np.uint16)
        l_valid = mask_landsat_qa_pixel(qa)
        np.testing.assert_array_equal(l_valid, [True, False, False, False])

    def test_raster_first_annual_union(self):
        # Month 1 (dry): only downstream reach has water
        # Month 7 (monsoon): whole reach has water
        m1 = np.array([[0, 0], [1, 1]], dtype=np.uint8)
        m7 = np.array([[1, 1], [1, 1]], dtype=np.uint8)
        annual = raster_first_annual_union([m1, m7])
        # Logical OR fills the upstream dry reach
        np.testing.assert_array_equal(annual, [[1, 1], [1, 1]])

    def test_tier1_bottleneck_pruning(self):
        # A 1-pixel narrow bridge connecting two blobs
        grid = np.zeros((15, 15), dtype=np.uint8)
        grid[2:6, 2:6] = 1   # Left blob (River)
        grid[4, 6:9] = 1     # 1-pixel narrow ditch/canal bridge
        grid[2:6, 9:13] = 1  # Right blob (Off-channel pond)

        cleaned = tier1_bottleneck_pruning(grid, kernel_radius=1)
        # The 1-pixel bridge must be severed
        self.assertEqual(cleaned[4, 7], 0, "Narrow 1-pixel ditch was not severed by bottleneck opening!")

    def test_tier2_reach_span_filter(self):
        # Guide line along X axis from 0 to 5000 meters
        guide = LineString([(0, 0), (5000, 0)])
        # Real river polygon: spans from x=100 to x=4900 (span = 4800m)
        river_poly = Polygon([(100, -50), (4900, -50), (4900, 50), (100, 50)])
        # Disconnected off-channel pond: small span from x=1000 to x=1100 (span = 100m)
        pond_poly = Polygon([(1000, -20), (1100, -20), (1100, 20), (1000, 20)])

        kept = tier2_reach_span_filter([river_poly, pond_poly], guide, min_reach_span_m=1000.0)
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0], river_poly)

    def test_tier3_eradicate_holes(self):
        # River polygon with two internal holes:
        # 1. Small sandbar hole (40,000 m2)
        # 2. Large mainland dry terrace hole (2,000,000 m2)
        exterior = [(0, 0), (10000, 0), (10000, 2000), (0, 2000)]
        sandbar_hole = [(1000, 500), (1400, 500), (1400, 600), (1000, 600)] # 40,000 m2
        mainland_hole = [(3000, 500), (5000, 500), (5000, 1500), (3000, 1500)] # 2,000,000 m2
        poly_with_islands = Polygon(exterior, [sandbar_hole, mainland_hole])
        self.assertEqual(len(poly_with_islands.interiors), 2)

        # Eradicate holes with 1 km2 threshold (1,000,000 m2)
        # Sandbar should be filled, mainland terrace should be preserved!
        solid_poly = tier3_eradicate_holes(poly_with_islands, max_island_area_m2=1_000_000.0)
        self.assertEqual(len(solid_poly.interiors), 1, "Large mainland terrace should be preserved!")
        self.assertAlmostEqual(Polygon(solid_poly.interiors[0]).area, 2_000_000.0, places=1)

    def test_bridge_channel_gaps(self):
        # Guide line along X axis from 0 to 5000 meters
        guide = LineString([(0, 0), (5000, 0)])

        # Scenario 1: True physical gap (e.g. Barrage / dry dam):
        # Water upstream from 0 to 2000m, water downstream from 2500 to 5000m.
        # Gap of 500m between 2000 and 2500m.
        p1 = Polygon([(0, -50), (2000, -50), (2000, 50), (0, 50)])
        p2 = Polygon([(2500, -50), (5000, -50), (5000, 50), (2500, 50)])

        unified, connectors = bridge_channel_gaps([p1, p2], guide, bridge_width_m=70.0)
        self.assertEqual(len(connectors), 1, "Expected exactly 1 localized bridge connector at barrage!")
        self.assertTrue(unified.is_valid)
        self.assertTrue(unified.contains(Point(2250, 0)), "Gap must be bridged by connector!")

        # Scenario 2: Parallel dry braid where active water already spans the reach:
        # Water spans from 0 to 5000m offset to the north (y=100 to 200),
        # while guide line at y=0 is uncovered.
        # The parallel braid must NOT be bridged!
        p_active = Polygon([(0, 100), (5000, 100), (5000, 200), (0, 200)])
        unified_braid, connectors_braid = bridge_channel_gaps([p_active], guide, bridge_width_m=70.0)
        self.assertEqual(len(connectors_braid), 0, "Parallel dry braid should NOT receive synthetic connector!")


    def test_tier5_end_cap_trimming(self):
        # 5000m line, trim 1000m from both ends -> 3000m line
        line = LineString([(0, 0), (5000, 0)])
        trimmed = tier5_trim_end_caps(line, trim_distance_m=1000.0)
        self.assertAlmostEqual(trimmed.length, 3000.0, places=1)
        self.assertAlmostEqual(trimmed.coords[0][0], 1000.0, places=1)
        self.assertAlmostEqual(trimmed.coords[-1][0], 4000.0, places=1)

    def test_bankline_splitting_and_smoothing(self):
        # Straight channel polygon from x=0 to 2000, y=-50 to +50
        channel = Polygon([(0, -50), (2000, -50), (2000, 50), (0, 50)])
        guide = LineString([(0, 0), (2000, 0)])

        centerline = derive_medial_axis_centerline(channel, guide)
        self.assertTrue(isinstance(centerline, LineString))
        self.assertAlmostEqual(centerline.length, 2000.0, delta=100.0)

        left_bank, right_bank = split_banks_from_polygon(channel, centerline)
        self.assertTrue(isinstance(left_bank, LineString))
        self.assertTrue(isinstance(right_bank, LineString))

        # Looking downstream (+X), Left is +Y, Right is -Y
        left_mid_y = left_bank.interpolate(0.5, normalized=True).y
        right_mid_y = right_bank.interpolate(0.5, normalized=True).y
        self.assertTrue(left_mid_y > right_mid_y, f"Left bank Y ({left_mid_y}) should be > Right bank Y ({right_mid_y})")

        # Two-step smoothing
        smooth_lb = smooth_bankline_two_step(left_bank, cell_size=10.0)
        self.assertTrue(smooth_lb.is_simple)

    def test_dry_reaches_linear_stationing(self):
        # Guide line 3000m along X
        guide = LineString([(0, 0), (3000, 0)])
        # Raster: 300 rows x 300 cols, cell size = 10m (covers 0 to 3000m in X and -1500 to 1500m in Y)
        mask = np.zeros((300, 300), dtype=np.uint8)
        extent = (0.0, -1500.0, 3000.0, 1500.0)

        # Active water only from x=0 to 1000m (cols 0 to 100) and x=2000 to 3000m (cols 200 to 300)
        # Gap between x=1000 and 2000m (cols 100 to 200) is DRY (gap = 1000m)
        center_row = 150
        mask[center_row-5:center_row+5, 0:100] = 1
        mask[center_row-5:center_row+5, 200:300] = 1

        dry_gaps = detect_dry_reaches_linear_stationing(
            monthly_mask=mask,
            guide_line=guide,
            raster_extent=extent,
            cell_size=10.0,
            station_step_m=50.0,
            min_dry_gap_m=200.0
        )

        self.assertEqual(len(dry_gaps), 1, "Expected exactly 1 dry gap interval.")
        gap = dry_gaps[0]
        self.assertTrue(0.9 <= gap["start_km"] <= 1.1)
        self.assertTrue(1.9 <= gap["end_km"] <= 2.1)
        self.assertTrue(800.0 <= gap["gap_length_m"] <= 1100.0)

    def test_temporal_water_persistence(self):
        # 4 temporal passes across the year:
        # Months: [2 (Feb), 5 (May), 8 (Aug - Monsoon), 11 (Nov)]
        # Pixel (0,0): Permanent channel (water in Feb, May, Aug, Nov) -> Freq = 4/4 = 1.0
        # Pixel (0,1): Ephemeral flood plain (water ONLY in Aug monsoon) -> Freq = 1/4 = 0.25
        # Pixel (1,0): Seasonal channel (water in Feb, Aug, Nov) -> Freq = 3/4 = 0.75
        # Pixel (1,1): Cloud void in Feb & May (255), Land in Aug & Nov (0) -> Freq = 0/2 = 0.0, Valid = 2
        m_feb = np.array([[1, 0], [1, 255]], dtype=np.uint8)
        m_may = np.array([[1, 0], [0, 255]], dtype=np.uint8)
        m_aug = np.array([[1, 1], [1, 0]], dtype=np.uint8)  # Monsoon month
        m_nov = np.array([[1, 0], [1, 0]], dtype=np.uint8)

        masks = [m_feb, m_may, m_aug, m_nov]
        months = [2, 5, 8, 11]

        # Case 1: Standard persistence vote (T = 0.35, include all months)
        p_water, max_inun, freq, n_valid = compute_temporal_water_persistence(
            masks=masks,
            months=months,
            persistence_threshold=0.35,
            min_valid_obs=1,
            exclude_monsoon=False
        )

        # Permanent water (0,0) and seasonal water (1,0) exceed 0.35
        self.assertEqual(p_water[0, 0], 1)
        self.assertEqual(p_water[1, 0], 1)
        # Ephemeral flood pixel (0,1) with freq 0.25 must be EXCLUDED from persistent channel
        self.assertEqual(p_water[0, 1], 0)
        self.assertAlmostEqual(freq[0, 1], 0.25, places=2)
        # Max Inundation QA raster MUST capture the flood pixel (0,1)
        self.assertEqual(max_inun[0, 1], 1)
        self.assertEqual(max_inun[0, 0], 1)
        # Valid observation counts
        self.assertEqual(n_valid[0, 0], 4)
        self.assertEqual(n_valid[1, 1], 2)  # 2 voids, 2 valid

        # Case 2: Monsoon toggle active (exclude August monsoon from persistence vote)
        p_water_nomon, _, freq_nomon, _ = compute_temporal_water_persistence(
            masks=masks,
            months=months,
            persistence_threshold=0.35,
            min_valid_obs=1,
            exclude_monsoon=True
        )
        # Ephemeral flood pixel (0,1) in non-monsoon is 0/3 = 0.0
        self.assertEqual(p_water_nomon[0, 1], 0)
        self.assertEqual(freq_nomon[0, 1], 0.0)
        # Permanent channel (0,0) remains 3/3 = 1.0
        self.assertEqual(p_water_nomon[0, 0], 1)


if __name__ == "__main__":
    unittest.main()
