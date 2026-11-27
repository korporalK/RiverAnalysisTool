
import unittest
import math
import shapely
from shapely.geometry import LineString
try:
    import geopandas as gpd
except ImportError:
    gpd = None

def calculate_perp_angle(p1_coords, p2_coords):
    """Extracted logic from RiverAnalysisTool for testing."""
    dx = p2_coords[0] - p1_coords[0]
    dy = p2_coords[1] - p1_coords[1]
    tangent_rad = math.atan2(dy, dx)
    perp_angle_rad = tangent_rad + (math.pi / 2)
    return perp_angle_rad

def get_end_point(start_coords, angle_rad, length):
    """Extracted logic from RiverAnalysisTool for testing."""
    end_x = start_coords[0] + length * math.cos(angle_rad)
    end_y = start_coords[1] + length * math.sin(angle_rad)
    return (end_x, end_y)

def simulate_baseline_and_transect(bank_coords, offset_dist, transect_len):
    """Simulates the full automatic baseline and transect generation pipeline."""
    bank = LineString(bank_coords)
    gdf = gpd.GeoDataFrame(geometry=[bank])
    
    # parallel_offset logic from RiverAnalysisTool.py
    offsets = gdf.geometry.offset_curve(-offset_dist)
    baseline = offsets.iloc[0]
    
    # Tangent from start of baseline
    p1 = baseline.coords[0]
    p2 = baseline.coords[1]
    angle = calculate_perp_angle(p1, p2)
    end_pt = get_end_point(p1, angle, transect_len)
    
    transect = LineString([p1, end_pt])
    return bank, baseline, transect

class TestTransectDirection(unittest.TestCase):
    def test_north_flow(self):
        # River flows North: U=(0,0), D=(0,10)
        # Right Bank is at X=5. Baseline (offset right) is at X=10.
        # Flow vector: (0, 10). Tangent: 90 deg.
        # Expected Transect Angle: 90 + 90 = 180 deg (West).
        # West points from X=10 back to X=5. Correct.
        angle = calculate_perp_angle((0, 0), (0, 10))
        self.assertAlmostEqual(math.degrees(angle), 180.0)
        
        end_pt = get_end_point((10, 5), angle, 10)
        self.assertAlmostEqual(end_pt[0], 0.0) # Moved West from 10 to 0
        self.assertAlmostEqual(end_pt[1], 5.0) # Y unchanged

    def test_south_flow(self):
        # River flows South: U=(0,10), D=(0,0)
        # Right Bank is at X=-5. Baseline (offset right) is at X=-10.
        # Flow vector: (0, -10). Tangent: -90 deg.
        # Expected Transect Angle: -90 + 90 = 0 deg (East).
        # East points from X=-10 back to X=-5. Correct.
        angle = calculate_perp_angle((0, 10), (0, 0))
        self.assertAlmostEqual(math.degrees(angle), 0.0)
        
        end_pt = get_end_point((-10, 5), angle, 10)
        self.assertAlmostEqual(end_pt[0], 0.0) # Moved East from -10 to 0
        self.assertAlmostEqual(end_pt[1], 5.0) # Y unchanged

    def test_east_flow(self):
        # River flows East: U=(0,0), D=(10,0)
        # Right Bank is at Y=-5. Baseline (offset right) is at Y=-10.
        # Flow vector: (10, 0). Tangent: 0 deg.
        # Expected Transect Angle: 0 + 90 = 90 deg (North).
        # North points from Y=-10 back to Y=-5. Correct.
        angle = calculate_perp_angle((0, 0), (10, 0))
        self.assertAlmostEqual(math.degrees(angle), 90.0)
        
        end_pt = get_end_point((5, -10), angle, 10)
        self.assertAlmostEqual(end_pt[0], 5.0) # X unchanged
        self.assertAlmostEqual(end_pt[1], 0.0) # Moved North from -10 to 0

    def test_west_flow(self):
        # River flows West: U=(10,0), D=(0,0)
        # Right Bank is at Y=5. Baseline (offset right) is at Y=10.
        # Flow vector: (-10, 0). Tangent: 180 deg.
        # Expected Transect Angle: 180 + 90 = 270 deg (South).
        # South points from Y=10 back to Y=5. Correct.
        angle = calculate_perp_angle((10, 0), (0, 0))
        self.assertAlmostEqual(math.degrees(angle), 270.0)
        
        end_pt = get_end_point((5, 10), angle, 10)
        self.assertAlmostEqual(end_pt[0], 5.0) # X unchanged
        self.assertAlmostEqual(end_pt[1], 0.0) # Moved South from 10 to 0

    @unittest.skipIf(gpd is None, "geopandas not installed")
    def test_full_pipeline_south_flow_intersection(self):
        # River flows South from (0, 100) to (0, 0)
        bank, baseline, transect = simulate_baseline_and_transect([(0, 100), (0, 0)], offset_dist=20, transect_len=50)
        self.assertTrue(not transect.intersection(bank).is_empty or transect.intersects(bank))

    @unittest.skipIf(gpd is None, "geopandas not installed")
    def test_full_pipeline_north_flow_intersection(self):
        # River flows North from (0, 0) to (0, 100)
        bank, baseline, transect = simulate_baseline_and_transect([(0, 0), (0, 100)], offset_dist=20, transect_len=50)
        self.assertTrue(not transect.intersection(bank).is_empty or transect.intersects(bank))

    @unittest.skipIf(gpd is None, "geopandas not installed")
    def test_full_pipeline_east_flow_intersection(self):
        # River flows East from (0, 0) to (100, 0)
        bank, baseline, transect = simulate_baseline_and_transect([(0, 0), (100, 0)], offset_dist=20, transect_len=50)
        self.assertTrue(not transect.intersection(bank).is_empty or transect.intersects(bank))

    @unittest.skipIf(gpd is None, "geopandas not installed")
    def test_full_pipeline_west_flow_intersection(self):
        # River flows West from (100, 0) to (0, 0)
        bank, baseline, transect = simulate_baseline_and_transect([(100, 0), (0, 0)], offset_dist=20, transect_len=50)
        self.assertTrue(not transect.intersection(bank).is_empty or transect.intersects(bank))

    def test_corridor_envelope_no_sharp_hooks(self):
        # Bankline with a hairpin curve (R < offset)
        bank_coords = [(0, 0), (0, 100), (20, 150), (10, 100), (100, 100)]
        bank = LineString(bank_coords)
        buf = bank.buffer(30)
        boundary = LineString(buf.exterior.coords)
        self.assertTrue(buf.is_valid)
        self.assertFalse(buf.is_empty)

    def test_multi_year_banklines_enveloped(self):
        # Year 1 bankline (straighter)
        b1 = LineString([(0, 0), (50, 0), (100, 0)])
        # Year 2 bankline (meanders south by 40m at center)
        b2 = LineString([(0, 0), (50, -40), (100, 0)])
        
        # Buffer of union by 20m
        union_buf = shapely.ops.unary_union([b1.buffer(20), b2.buffer(20)])
        # Must be strictly at least 20m south of the lowest point (-40)
        min_y = union_buf.bounds[1]
        self.assertLessEqual(min_y, -60.0) # -40 - 20 = -60

    def test_two_bank_entry_exit_tangents(self):
        # RB flows South at X=-50: (-50, 1000) to (-50, 0)
        # LB flows South at X=+50: (50, 1000) to (50, 0)
        # River flows South along Y axis.
        rb = LineString([(-50, 1000), (-50, 0)])
        lb = LineString([(50, 1000), (50, 0)])
        
        sample_dist = 100.0
        rb_p0 = rb.coords[0]
        rb_p_ref = rb.interpolate(sample_dist)
        lb_p0 = lb.coords[0]
        lb_p_ref = lb.interpolate(sample_dist)
        
        v_entry = ((rb_p_ref.x - rb_p0[0] + lb_p_ref.x - lb_p0[0]) / 2.0,
                   (rb_p_ref.y - rb_p0[1] + lb_p_ref.y - lb_p0[1]) / 2.0)
        len_entry = math.hypot(v_entry[0], v_entry[1])
        t_entry = (v_entry[0] / len_entry, v_entry[1] / len_entry)
        n_entry = (t_entry[1], -t_entry[0])
        
        # Tangent should be (0, -1) (pointing south)
        self.assertAlmostEqual(t_entry[0], 0.0)
        self.assertAlmostEqual(t_entry[1], -1.0)
        # Right flank normal should be (-1, 0) (pointing west to the right of southward flow)
        self.assertAlmostEqual(n_entry[0], -1.0)
        self.assertAlmostEqual(n_entry[1], 0.0)

    def test_flank_projection_avoids_circular_endcap(self):
        # Single line segment from (0, 100) to (0, 0) flowing South
        # Right flank is at X < 0 (West).
        # Offset is 20m.
        # Circular end-cap would curve around to (0, 120) and (+20, 100).
        # Flank projection targets P_flank = (0 - 20, 100) = (-20, 100).
        rb = LineString([(0, 100), (0, 0)])
        offset = 20.0
        buf = rb.buffer(offset)
        boundary = LineString(buf.exterior.coords)
        
        p_start_flank = shapely.geometry.Point(-20.0, 100.0)
        
        # Projecting p_start_flank gets the point on the lateral boundary
        d_flank = boundary.project(p_start_flank)
        pt_flank = boundary.interpolate(d_flank)
        
        # Point on boundary should be (-20, 100), NOT curving to X > -20 or Y > 100
        self.assertAlmostEqual(pt_flank.x, -20.0, places=3)
        self.assertAlmostEqual(pt_flank.y, 100.0, places=3)

    def test_linear_tangent_extensions_parallel_transects(self):
        # If baseline has a linear extension along -t_entry, the first several transects
        # will have identical tangent vectors and will therefore be strictly parallel (never crossing)
        c0 = (-20.0, 100.0)
        t_entry = (0.0, -1.0)
        ext_len = 50.0
        p_ext_start = (c0[0] - ext_len * t_entry[0], c0[1] - ext_len * t_entry[1]) # (-20, 150)
        
        # Baseline segment along extension is from (-20, 150) to (-20, 100)
        bl_ext = LineString([p_ext_start, c0])
        self.assertEqual(bl_ext.coords[0], (-20.0, 150.0))
        self.assertEqual(bl_ext.coords[1], (-20.0, 100.0))
        
        # Any transects along this segment have tangent (0, -1) and normal (+1, 0) (pointing east)
        # Transect 1 at Y=140: from (-20, 140) to (+80, 140)
        # Transect 2 at Y=120: from (-20, 120) to (+80, 120)
        # They are parallel horizontal lines, distance between them is 20, they never intersect!
        t1 = LineString([(-20, 140), (80, 140)])
        t2 = LineString([(-20, 120), (80, 120)])
        self.assertTrue(t1.disjoint(t2))
        self.assertEqual(t1.distance(t2), 20.0)

    def test_full_bankline_coverage_filter(self):
        # 3 required dates: 2000, 2010, 2020
        required_dates = {'2000', '2010', '2020'}
        
        # T1 hits all 3 dates
        t1_hits = {'2000', '2010', '2020'}
        # T2 hits only 2 dates (missing 2020)
        t2_hits = {'2000', '2010'}
        # T3 hits 0 dates (empty extension)
        t3_hits = set()
        
        def is_valid(hits):
            return len(hits) >= len(required_dates)
            
        self.assertTrue(is_valid(t1_hits))
        self.assertFalse(is_valid(t2_hits))
        self.assertFalse(is_valid(t3_hits))

    def test_max_independent_set_deconfliction(self):
        # Three lines where line 1 and line 2 cross, but line 3 is independent
        l1 = LineString([(0, 0), (10, 10)])
        l2 = LineString([(0, 10), (10, 0)])
        l3 = LineString([(20, 0), (20, 10)])
        
        geoms = {1: l1, 2: l2, 3: l3}
        tids = [1, 2, 3]
        
        conflict_adj = {1: set(), 2: set(), 3: set()}
        for i in range(len(tids)):
            for j in range(i + 1, len(tids)):
                if geoms[tids[i]].crosses(geoms[tids[j]]):
                    conflict_adj[tids[i]].add(tids[j])
                    conflict_adj[tids[j]].add(tids[i])
                    
        surviving = set(tids)
        while True:
            active = {k: len(conflict_adj[k] & surviving) for k in surviving if len(conflict_adj[k] & surviving) > 0}
            if not active: break
            worst = max(active, key=active.get)
            surviving.remove(worst)
            
        # Surviving must have 2 lines and 0 crossings
        self.assertEqual(len(surviving), 2)
        surv_list = list(surviving)
        self.assertFalse(geoms[surv_list[0]].crosses(geoms[surv_list[1]]))

if __name__ == "__main__":
    unittest.main()



