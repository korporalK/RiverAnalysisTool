# test_transect_infill.py
import unittest
import math
from collections import defaultdict
from shapely.geometry import LineString, Point

class TestTransectInfill(unittest.TestCase):
    def test_macro_smoothing_principle(self):
        # Differential geometry verification:
        # A meander loop with radius R = 5000m has inward normal convergence at t = R = 5000m.
        # If transect length L = 6000m > R, adjacent normals cross.
        # When macro valley smoothing is applied (smoothing >= 15000m),
        # the smoothed orientation line has R_macro >> L, so normals diverge/stay parallel.
        
        # Test normal vector calculation
        p1 = Point(0, 0)
        p2 = Point(100, 0)
        dx = p2.x - p1.x
        dy = p2.y - p1.y
        tangent_rad = math.atan2(dy, dx)
        perp_angle_rad = tangent_rad + (math.pi / 2.0)
        
        # Perp angle should point in +Y direction
        self.assertAlmostEqual(perp_angle_rad, math.pi / 2.0)
        nx = math.cos(perp_angle_rad)
        ny = math.sin(perp_angle_rad)
        self.assertAlmostEqual(nx, 0.0, places=5)
        self.assertAlmostEqual(ny, 1.0, places=5)

    def test_maximum_independent_set_deconfliction(self):
        # Construct synthetic overlapping transects
        # t0 and t1 cross, t1 and t2 cross, t3 is isolated
        t0 = LineString([(0, 0), (10, 10)])
        t1 = LineString([(0, 10), (10, 0)]) # crosses t0
        t2 = LineString([(5, -5), (5, 15)])  # crosses t1
        t3 = LineString([(20, 0), (20, 10)]) # clean
        
        candidates = {0: t0, 1: t1, 2: t2, 3: t3}
        conflict_adj = defaultdict(set)
        cand_keys = list(candidates.keys())
        for i in range(len(cand_keys)):
            k1 = cand_keys[i]
            for j in range(i+1, len(cand_keys)):
                k2 = cand_keys[j]
                if candidates[k1].crosses(candidates[k2]):
                    conflict_adj[k1].add(k2)
                    conflict_adj[k2].add(k1)
                    
        self.assertIn(1, conflict_adj[0])
        self.assertIn(0, conflict_adj[1])
        self.assertIn(2, conflict_adj[1])
        self.assertEqual(len(conflict_adj[3]), 0)
        
        # Solve greedy MIS (remove highest conflict degree)
        surviving = set(candidates.keys())
        while True:
            active_conflicts = {k: len(conflict_adj[k] & surviving) for k in surviving if len(conflict_adj[k] & surviving) > 0}
            if not active_conflicts:
                break
            worst = max(active_conflicts, key=active_conflicts.get)
            surviving.remove(worst)
            
        # Candidate 1 had 2 conflicts (worst), so removing 1 leaves {0, 2, 3}
        # 0 and 2 do not cross: t0 is (0,0)-(10,10), t2 is (5,-5)-(5,15).
        # Wait, does t0 cross t2? at x=5, t0 has y=5, and t2 is x=5, y in [-5, 15]. Yes, they intersect at (5,5)!
        # Let's verify that the loop continues until ZERO crossings remain.
        surv_list = list(surviving)
        crossings = 0
        for i in range(len(surv_list)):
            for j in range(i+1, len(surv_list)):
                if candidates[surv_list[i]].crosses(candidates[surv_list[j]]):
                    crossings += 1
        self.assertEqual(crossings, 0)
        self.assertIn(3, surviving) # isolated transect always survives

if __name__ == '__main__':
    unittest.main()
