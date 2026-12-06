
import unittest
import sys
import os

# Add the scripts directory to the path so we can import the exact file
BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPTS_DIR = os.path.join(BASE_DIR, 'scripts', 'arcpy_engines')
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)
    sys.path.insert(0, BASE_DIR) # Add root as well

# Mock arcpy only if not available in environment
try:
    import arcpy
except ImportError:
    import types
    mock_arcpy = types.ModuleType("arcpy")
    sys.modules["arcpy"] = mock_arcpy

# Import the exact functions from the script
try:
    import ChannelDynamicsCalculator
except ImportError:
    # Fallback for some IDEs/Specialized environments
    from scripts.arcpy_engines import ChannelDynamicsCalculator

calculate_transect_dynamics = ChannelDynamicsCalculator.calculate_transect_dynamics

class TestExactRiverLogic(unittest.TestCase):
    SD = 10  # Standard Deviation for testing

    def test_01_stable_stable(self):
        # L=1, R=-1 -> Width=-(1-1)=0, Mig=(1-(-1))/2=1. Stable because < 0.25*10 (2.5)
        res = calculate_transect_dynamics(1, -1, self.SD, self.SD, self.SD, 2.5)
        self.assertEqual(res["Process"], "Stable Channel")

    def test_02_asym_widening_right(self):
        # L=0, R=-15 -> Width=-(-15)=15 (Widening), Mig=(0-(-15))/2=7.5 (Right)
        # However, because L=0 (<2.5), it hits the Asymmetrical Widening (Right Bank Erosion) branch
        res = calculate_transect_dynamics(0, -15, self.SD, self.SD, self.SD, 2.5)
        self.assertEqual(res["Process"], "Moderate Asymmetrical Widening (Right Bank Erosion)")

    def test_06_both_eroding_shift_left(self):
        # L=-20, R=-5
        # Width: -(-20-5)=25 (High), Migration: (-20-(-5))/2=-7.5 (Slight Left)
        res = calculate_transect_dynamics(-20, -5, self.SD, self.SD, self.SD, 2.5)
        self.assertEqual(res["Process"], "High Channel Widening with Slight Lateral Migration to the Left")

    def test_07_both_eroding_shift_right(self):
        # L=-5, R=-20
        # Width: 25 (High), Migration: (-5-(-20))/2=7.5 (Slight Right)
        res = calculate_transect_dynamics(-5, -20, self.SD, self.SD, self.SD, 2.5)
        self.assertEqual(res["Process"], "High Channel Widening with Slight Lateral Migration to the Right")

    def test_10_eroding_accreting_narrowing_left(self):
        # L=-5, R=15
        # Width: -(-5+15)=-10 (Moderate), Migration: (-5-15)/2=-10 (Moderate Left)
        res = calculate_transect_dynamics(-5, 15, self.SD, self.SD, self.SD, 2.5)
        self.assertEqual(res["Process"], "Moderate Channel Narrowing with Moderate Lateral Migration to the Left")

if __name__ == "__main__":
    unittest.main()
