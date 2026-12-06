
import unittest
from shapely.geometry import LineString
import math

def parallel_offset_logic(geom, distance):
    """Simplified version of the tool's offset logic."""
    return geom.offset_curve(distance, quad_segs=8, join_style=1, mitre_limit=2.0)

class TestOffsetIntegrity(unittest.TestCase):
    def test_straight_line_offset(self):
        # 10km straight line
        line = LineString([(0, 0), (10000, 0)])
        offset_line = parallel_offset_logic(line, -2000)
        self.assertAlmostEqual(line.length, offset_line.length)

    def test_sharp_bend_offset_inside(self):
        # 90 degree bend with 5000m segments
        # Bend at (5000, 0). Line goes (0,0) -> (5000,0) -> (5000, 5000)
        # Offset -2000 (Right).
        # Looking from start to end, turning left at (5000,0).
        # So Right is the OUTSIDE of the bend. Length should increase.
        line = LineString([(0, 0), (5000, 0), (5000, 5000)])
        offset_line = parallel_offset_logic(line, -2000)
        # Original length 10000.
        # Outside bend adds length.
        self.assertGreater(offset_line.length, 10000)

    def test_sharp_bend_offset_outside(self):
        # Bend at (5000, 0). Line goes (0,0) -> (5000,0) -> (5000, -5000)
        # Turning Right at (5000,0).
        # Offset -2000 (Right) is the INSIDE of the bend. Length should decrease.
        line = LineString([(0, 0), (5000, 0), (5000, -5000)])
        offset_line = parallel_offset_logic(line, -2000)
        # Original length 10000.
        # Inside bend removes length at the corner.
        self.assertLess(offset_line.length, 10000)

    def test_extreme_wiggle(self):
        # Create a series of meanders where radius is smaller than offset
        # Offset is 2000. Let's make meanders with 1000m amplitude.
        coords = []
        for i in range(20):
            x = i * 1000
            y = 1000 * (i % 2)
            coords.append((x, y))
        line = LineString(coords)
        offset_line = parallel_offset_logic(line, -2000)
        
        print(f"Original length: {line.length:.2f}")
        print(f"Offset length: {offset_line.length:.2f}")
        # If it collapses significantly, this is our culprit.
        self.assertGreater(offset_line.length, 0)

if __name__ == "__main__":
    unittest.main()
