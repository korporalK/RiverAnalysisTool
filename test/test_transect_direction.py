
import unittest
import math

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

if __name__ == "__main__":
    unittest.main()
