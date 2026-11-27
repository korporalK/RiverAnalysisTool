# -*- coding: utf-8 -*-
"""
test_river_extractor_algorithms.py

Comprehensive unit test suite for all algorithmic building blocks in RiverBodyExtractor.py.
"""

import os
import sys
import unittest
import numpy as np
from shapely.geometry import Polygon, LineString, Point, MultiPolygon
from shapely.ops import unary_union

scripts_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "scripts")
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
    bridge_channel_gaps,
    close_channel_belt_envelope,
    get_corridor_half_width,
    get_max_braid_proximity,
    get_max_braid_gap,
    get_max_braid_dist_from_guide,
    get_macro_loop_departure_ceiling,
    build_adaptive_corridor_polygon,
    prune_macro_paleochannel_loops,
    prune_dimensionless_confluence_loops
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

    def test_tier1_bottleneck_pruning_with_min_neck_width(self):
        # 2-pixel neck (20m) between 60m channel and 60m pond
        grid = np.zeros((20, 20), dtype=np.uint8)
        grid[2:18, 0:6] = 1   # Main channel (60m wide)
        grid[8:10, 6:12] = 1  # 2-pixel neck (20m)
        grid[5:15, 12:18] = 1 # Off-channel pond (60m wide)

        # Radius 2 (min_neck_width = 40.0m with cell_size=10.0m) severs the 20m neck
        cleaned = tier1_bottleneck_pruning(grid, min_neck_width_m=40.0, cell_size_m=10.0)
        self.assertEqual(cleaned[8, 8], 0, "20m ditch neck should be severed with min_neck_width_m=40.0!")
        self.assertEqual(cleaned[10, 3], 1, "Main channel interior must remain intact!")

    def test_directional_modulated_closing(self):
        # Channel along X from 0 to 5000, Y from -100 to +100
        # Off-channel oxbow lake at Y=600 (distance = 500m from bank)
        channel = Polygon([(0, -100), (5000, -100), (5000, 100), (0, 100)])
        oxbow = Polygon([(2000, 500), (3000, 500), (3000, 700), (2000, 700)])
        multi_poly = unary_union([channel, oxbow])
        guide = LineString([(0, 0), (5000, 0)])

        # With lateral_closing_radius_m=180.0, the oxbow 500m away MUST NOT fuse with channel
        closed_poly = close_channel_belt_envelope(
            poly=multi_poly,
            guide_line=guide,
            closing_radius_m=800.0,
            lateral_closing_radius_m=180.0
        )
        # Verify the closed envelope does NOT span all the way to Y=500
        self.assertTrue(closed_poly.is_valid)
        self.assertTrue(not closed_poly.contains(Point(2500, 450)), "Lateral closing must not bridge across 400m+ floodplain gap!")

    def test_macro_paleochannel_pruner_pruning_and_clearance(self):
        # Guide line along X axis from 0 to 30,000 m
        guide = LineString([(0, 0), (30000, 0)])
        rb = LineString([(0, -500), (30000, -500)]) # Opposite right bank

        # Left bank starts at Y=500, departs into a huge 10km northern loop between X=10,000 and X=20,000
        loop_coords = [(0, 500), (10000, 500)]
        # Northern loop reaching Y=7000 (departure = 7000m > 4000m)
        loop_coords.extend([(12000, 4500), (15000, 7000), (18000, 4500)])
        loop_coords.extend([(20000, 500), (30000, 500)])
        lb = LineString(loop_coords)

        # Enclosed area is ~50 km2. Pass sparse water (only 1 km2 water inside -> water density ~2% < 15%)
        sparse_water = [Polygon([(14500, 6500), (15500, 6500), (15500, 6800), (14500, 6800)])]

        cleaned_lb, pruned_records = prune_macro_paleochannel_loops(
            bankline=lb,
            guide_line=guide,
            opposite_bank=rb,
            step1_water=sparse_water,
            max_departure_m=4000.0,
            min_water_density=0.15,
            clearance_m=150.0,
            bank_side="left"
        )

        self.assertEqual(len(pruned_records), 1, "Expected exactly 1 pruned macro-loop!")
        self.assertLess(cleaned_lb.length, lb.length, "Pruned bankline should be substantially shorter!")
        # Max departure of cleaned_lb should now be around 500m (normal channel bounds)
        max_cleaned_dep = max(guide.distance(Point(pt)) for pt in cleaned_lb.coords)
        self.assertLess(max_cleaned_dep, 2000.0, "Pruned bankline lateral departure should be within normal corridor bounds!")
        # Non-crossing invariant: LB does not cross RB
        self.assertFalse(cleaned_lb.crosses(rb), "LB must not cross RB!")
        self.assertGreaterEqual(rb.distance(cleaned_lb), 150.0, "LB must maintain >= 150m clearance from RB!")

    def test_macro_paleochannel_pruner_braidplain_protection(self):
        # Similar geometry but inside the loop we have dense water (water density >= 15%)
        guide = LineString([(0, 0), (30000, 0)])
        rb = LineString([(0, -500), (30000, -500)])

        loop_coords = [(0, 500), (10000, 500)]
        loop_coords.extend([(12000, 4500), (15000, 6000), (18000, 4500)])
        loop_coords.extend([(20000, 500), (30000, 500)])
        lb = LineString(loop_coords)

        # Dense water (30% water density)
        dense_water = [
            Polygon([(11000, 1000), (19000, 1000), (19000, 4000), (11000, 4000)]) # ~24 km2 of active braid water
        ]

        cleaned_lb, pruned_records = prune_macro_paleochannel_loops(
            bankline=lb,
            guide_line=guide,
            opposite_bank=rb,
            step1_water=dense_water,
            max_departure_m=4000.0,
            min_water_density=0.15,
            clearance_m=150.0,
            bank_side="left"
        )

        self.assertEqual(len(pruned_records), 0, "Braidplain with >= 15% water density must be STRICTLY PROTECTED!")
        self.assertAlmostEqual(cleaned_lb.length, lb.length, places=1)

    def test_geomorphic_corridor_reaches(self):
        # Upper Ganga (0 - 450 km): 3,500 m
        self.assertEqual(get_corridor_half_width(100_000.0), 3500.0)
        self.assertEqual(get_corridor_half_width(449_000.0), 3500.0)
        # Middle Ganga (450 - 1500 km): 4,500 m
        self.assertEqual(get_corridor_half_width(451_000.0), 4500.0)
        self.assertEqual(get_corridor_half_width(1_499_000.0), 4500.0)
        # Patna Mega-Braidplain (1500 - 1650 km): 8,500 m
        self.assertEqual(get_corridor_half_width(1_501_000.0), 8500.0)
        self.assertEqual(get_corridor_half_width(1_649_000.0), 8500.0)
        # Munger–Sultanganj Geomorphic Narrows (1650 - 1765 km): 4,500 m
        self.assertEqual(get_corridor_half_width(1_651_000.0), 4500.0)
        self.assertEqual(get_corridor_half_width(1_732_000.0), 4500.0)
        self.assertEqual(get_corridor_half_width(1_764_000.0), 4500.0)
        # Kahalgaon/Sahibganj Mega-Braidplain (1765 - 1930 km): 8,500 m
        self.assertEqual(get_corridor_half_width(1_766_000.0), 8500.0)
        self.assertEqual(get_corridor_half_width(1_929_000.0), 8500.0)
        # Delta/Farakka (1930 - 2010 km): 6,500 m
        self.assertEqual(get_corridor_half_width(1_931_000.0), 6500.0)
        self.assertEqual(get_corridor_half_width(2_000_000.0), 6500.0)

    def test_corridor_ceiling_violation_pruned(self):
        # Guide line representing a 150 km reach in Bihar (stations 1,650,000 to 1,800,000)
        guide = LineString([(1_650_000, 0), (1_800_000, 0)])
        rb = LineString([(1_650_000, -500), (1_800_000, -500)])

        # Loop at station 1,730,000 departs to Y=10,900m (> 8500 + 500 = 9000m corridor ceiling)
        loop_coords = [(1_650_000, 500), (1_720_000, 500)]
        loop_coords.extend([(1_725_000, 5000), (1_732_000, 10900), (1_740_000, 5000)])
        loop_coords.extend([(1_745_000, 500), (1_800_000, 500)])
        lb = LineString(loop_coords)

        # Loop with wetland water inside (even with 20% water density)
        # Since it departs 10.9 km (> corridor ceiling of 8.5 km + 500m), it must be PRUNED!
        dense_wetland = [
            Polygon([(1_726_000, 6000), (1_738_000, 6000), (1_738_000, 9000), (1_726_000, 9000)])
        ]

        cleaned_lb, pruned_records = prune_macro_paleochannel_loops(
            bankline=lb,
            guide_line=guide,
            opposite_bank=rb,
            step1_water=dense_wetland,
            max_departure_m=4000.0,
            min_water_density=0.15,
            clearance_m=150.0,
            bank_side="left"
        )

        self.assertEqual(len(pruned_records), 1, "Loop exceeding corridor ceiling (10.9 km > 9.0 km) must be PRUNED!")
        max_cleaned_dep = max(guide.distance(Point(pt)) for pt in cleaned_lb.coords)
        self.assertLess(max_cleaned_dep, 2500.0, "Pruned bankline departure must be back within normal corridor bounds!")

    def test_reach_adaptive_braid_and_departure_functions(self):
        # 1. Braid proximity
        self.assertEqual(get_max_braid_proximity(100_000.0), 400.0)
        self.assertEqual(get_max_braid_proximity(449_000.0), 400.0)
        self.assertEqual(get_max_braid_proximity(451_000.0), 700.0)
        self.assertEqual(get_max_braid_proximity(1_499_000.0), 700.0)
        self.assertEqual(get_max_braid_proximity(1_501_000.0), 2500.0)
        self.assertEqual(get_max_braid_proximity(1_929_000.0), 2500.0)
        self.assertEqual(get_max_braid_proximity(1_931_000.0), 1200.0)

        # 2. Macro-loop departure ceiling
        self.assertEqual(get_macro_loop_departure_ceiling(100_000.0), 1000.0)
        self.assertEqual(get_macro_loop_departure_ceiling(449_000.0), 1000.0)
        self.assertEqual(get_macro_loop_departure_ceiling(451_000.0), 1500.0)
        self.assertEqual(get_macro_loop_departure_ceiling(1_499_000.0), 1500.0)
        self.assertEqual(get_macro_loop_departure_ceiling(1_501_000.0), 4000.0)
        self.assertEqual(get_macro_loop_departure_ceiling(1_929_000.0), 4000.0)
        self.assertEqual(get_macro_loop_departure_ceiling(1_931_000.0), 2500.0)

        # 3. Braid gap and guide distance
        self.assertEqual(get_max_braid_gap(200_000.0), 600.0)
        self.assertEqual(get_max_braid_gap(1_600_000.0), 2000.0)
        self.assertEqual(get_max_braid_dist_from_guide(200_000.0), 1200.0)
        self.assertEqual(get_max_braid_dist_from_guide(1_600_000.0), 4000.0)

    def test_macro_paleochannel_loop_pruning(self):
        # Paleochannel loop departing 5,000 m with low water density (rho = 5% < 15%)
        guide = LineString([(220_000, 0), (240_000, 0)])
        lb = LineString([(220_000, 300), (240_000, 300)])

        # Right bank with 5,000 m paleochannel departure at station 228 km
        rb_coords = [(220_000, -300), (225_000, -300)]
        rb_coords.extend([(226_500, -2500), (228_000, -5000), (229_500, -2500)])
        rb_coords.extend([(231_000, -300), (240_000, -300)])
        rb = LineString(rb_coords)

        # Paleochannel with sparse/low water density (e.g. 5%)
        sparse_water = [
            Polygon([(227_500, -4500), (228_500, -4500), (228_500, -4300), (227_500, -4300)])
        ]

        # With default max_departure_m=4000.0:
        # 5,000m departure with rho < 15% MUST be pruned!
        cleaned_rb, pruned_records = prune_macro_paleochannel_loops(
            bankline=rb,
            guide_line=guide,
            opposite_bank=lb,
            step1_water=sparse_water,
            max_departure_m=4000.0,
            min_water_density=0.15,
            clearance_m=150.0,
            bank_side="right"
        )
        self.assertEqual(len(pruned_records), 1, "5.0 km paleochannel loop with low water density must be PRUNED!")
        max_cleaned_dep = max(guide.distance(Point(pt)) for pt in cleaned_rb.coords)
        self.assertLess(max_cleaned_dep, 2000.0, "Pruned bankline must return to normal corridor bounds!")

    def test_bridge_channel_gaps_reach_adaptive(self):
        # Station 200 km: Upper Ganga
        guide = LineString([(190_000, 0), (210_000, 0)])
        mainstem = Polygon([(190_000, -200), (210_000, -200), (210_000, 200), (190_000, 200)])

        # Off-channel waterbody at lateral distance 1,500m (beyond Upper Ganga ceiling of 1,200m)
        off_channel = Polygon([(198_000, 1500), (202_000, 1500), (202_000, 1700), (198_000, 1700)])

        unified, connectors = bridge_channel_gaps(
            channel_polygons=[mainstem, off_channel],
            guide_line=guide,
            bridge_width_m=70.0,
            max_bridge_gap_m=3000.0,
            max_braid_gap_m=get_max_braid_gap,
            min_braid_area_m2=250_000.0,
            min_braid_char_width_m=75.0,
            max_braid_dist_from_guide_m=get_max_braid_dist_from_guide,
            return_records=False
        )
        # In Upper Ganga, lateral connector must NOT be created to 1,500m off-channel body
        lateral_conn = [c for c in connectors if c.intersects(off_channel.buffer(10.0))]
        self.assertEqual(len(lateral_conn), 0, "Off-channel waterbody at 1500m in Upper Ganga must NOT be bridged!")

    def test_residual_guide_bridge_length_cap(self):
        # Centerline with a 6.0 km dry gap between two channels
        guide = LineString([(0, 0), (20_000, 0)])
        c1 = Polygon([(0, -100), (5000, -100), (5000, 100), (0, 100)])
        c2 = Polygon([(11_000, -100), (20_000, -100), (20_000, 100), (11_000, 100)])
        # Gap is from 5,000 to 11,000 m = 6,000 m (> max_bridge_gap_m of 3,000 m)

        unified, connectors, records = bridge_channel_gaps(
            channel_polygons=[c1, c2],
            guide_line=guide,
            bridge_width_m=70.0,
            max_bridge_gap_m=3000.0,
            return_records=True
        )
        # Verify that NO 6.0 km synthetic ribbon was injected
        long_connectors = [r for r in records if r.get("gap_length_m", 0) > 3000.0]
        self.assertEqual(len(long_connectors), 0, "Residual guide bridge MUST NOT bridge gaps > 3000m through dry land!")

    def test_close_channel_belt_envelope_distant_components(self):
        # Two distant water bodies separated by 10 km along guide line
        guide = LineString([(0, 0), (30_000, 0)])
        c1 = Polygon([(2000, -200), (5000, -200), (5000, 200), (2000, 200)])
        c2 = Polygon([(15_000, -200), (18_000, -200), (18_000, 200), (15_000, 200)])

        unified = MultiPolygon([c1, c2])
        clean_env = close_channel_belt_envelope(
            poly=unified,
            guide_line=guide,
            closing_radius_m=800.0,
            lateral_closing_radius_m=120.0,
            simplify_tol=15.0
        )
        # Kasganj-like point at (10,000, 50) in between the two components
        mid_point = Point(10_000, 50)
        self.assertFalse(clean_env.contains(mid_point), "Step 5 envelope MUST NOT bridge across 10 km dry gap to swallow midpoint!")

    def test_confluence_pruner_active_meander_preservation(self):
        # 1. Active River Meander: 5.0 km loop with 660 m mouth (xi = 0.13, eta = 0.05) and high water density (rho = 75%)
        guide = LineString([(0, 0), (30_000, 0)])
        lb = LineString([(0, 400), (30_000, 400)])
        
        # Right bank with 5.0 km meander loop departing laterally
        rb_coords = [(0, -400), (10_000, -400)]
        rb_coords.extend([(10_100, -1500), (10_300, -2500), (10_500, -1500)])
        rb_coords.extend([(10_660, -400), (30_000, -400)])
        rb = LineString(rb_coords)
        
        # Water polygons filling the meander channel (high water density)
        active_water = [
            Polygon([(10_050, -1600), (10_550, -1600), (10_550, -1400), (10_050, -1400)])
        ]
        
        # Confluence pruner MUST NOT sever this 660m active river meander
        cleaned_rb, pruned_loops = prune_dimensionless_confluence_loops(
            bankline=rb,
            guide_line=guide,
            opposite_bank=lb,
            max_mouth_width_m=500.0,
            step1_water=active_water
        )
        self.assertEqual(len(pruned_loops), 0, "Active river meander with wide mouth or water density MUST NOT be severed!")

        # 2. Narrow Canal: 3.0 km canal with 200 m mouth (xi = 0.06, eta = 0.01) and zero water density
        rb_canal_raw = LineString([(0, -400), (10_000, -400), (10_050, -1500), (10_100, -2000), (10_150, -1500), (10_200, -400), (30_000, -400)])
        # Densify along canal to realistic 25m vertex spacing
        d_samples = np.linspace(0, rb_canal_raw.length, int(rb_canal_raw.length / 25.0))
        rb_canal = LineString([rb_canal_raw.interpolate(d) for d in d_samples])

        cleaned_canal, canal_loops = prune_dimensionless_confluence_loops(
            bankline=rb_canal,
            guide_line=guide,
            opposite_bank=lb,
            max_mouth_width_m=500.0,
            step1_water=[]
        )
        self.assertEqual(len(canal_loops), 1, "Narrow dry canal loop (mouth=200m) MUST be pruned!")


if __name__ == "__main__":
    unittest.main()


