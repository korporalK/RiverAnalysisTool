import os
import sys
import unittest
import math
import numpy as np
import pandas as pd

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

class TestRiverMigrationForecasting(unittest.TestCase):
    def setUp(self):
        # Synthetic meander bend with 20 transects
        self.n_transects = 20
        self.tids = list(range(1, self.n_transects + 1))
        
        # Origin points along a straight baseline (X = 0, Y = i * 100)
        # Normal vectors pointing in +X direction (ux = 1, uy = 0)
        self.origins = [(0.0, float(i * 100)) for i in range(self.n_transects)]
        self.u_vectors = [(1.0, 0.0) for _ in range(self.n_transects)]
        
        # Left bank at X = 2000 + sin(i)*300, Right bank at X = 1000 + sin(i)*300
        # Width is constant 1000m
        angles = np.linspace(0, np.pi, self.n_transects)
        self.d_left = 2000.0 + 400.0 * np.sin(angles)
        self.d_right = 1000.0 + 400.0 * np.sin(angles)

    def test_centerline_and_width_derivation(self):
        """Verify coupled Centerline + Width formulation and non-inversion."""
        c = (self.d_left + self.d_right) / 2.0
        w = np.abs(self.d_left - self.d_right)
        
        # Check values
        np.testing.assert_allclose(w, 1000.0)
        self.assertTrue(np.all(c > self.d_right))
        self.assertTrue(np.all(c < self.d_left))
        
        # Reconstruct coordinates
        for i in range(self.n_transects):
            ox, oy = self.origins[i]
            ux, uy = self.u_vectors[i]
            
            pc = (ox + c[i] * ux, oy + c[i] * uy)
            pl = (pc[0] + (w[i] / 2.0) * ux, pc[1] + (w[i] / 2.0) * uy)
            pr = (pc[0] - (w[i] / 2.0) * ux, pc[1] - (w[i] / 2.0) * uy)
            
            # Left bank must always be further along the normal than right bank
            self.assertGreater(pl[0], pr[0])
            self.assertAlmostEqual(pl[0] - pr[0], w[i])

    def test_kinematics_velocity_and_acceleration(self):
        """Verify velocity, acceleration, and width expansion rates."""
        c_2020 = np.array([1500.0] * self.n_transects)
        c_2022 = np.array([1550.0] * self.n_transects)  # +25 m/yr
        c_2024 = np.array([1620.0] * self.n_transects)  # +35 m/yr
        
        v_curr = (c_2024 - c_2022) / 2.0  # 35.0 m/yr
        v_prev = (c_2022 - c_2020) / 2.0  # 25.0 m/yr
        accel = (v_curr - v_prev) / 2.0    # +5.0 m/yr^2
        
        np.testing.assert_allclose(v_curr, 35.0)
        np.testing.assert_allclose(v_prev, 25.0)
        np.testing.assert_allclose(accel, 5.0)

    def test_menger_curvature_and_hickin_nanson(self):
        """Verify Menger curvature calculation and Hickin-Nanson ratio."""
        # Circular arc with radius R = 1000m
        angles = np.linspace(0, np.pi / 2, 10)
        R = 1000.0
        x_circle = R * np.cos(angles)
        y_circle = R * np.sin(angles)
        
        # Triangle circumcircle formula for middle points
        p1 = (x_circle[3], y_circle[3])
        p2 = (x_circle[4], y_circle[4])
        p3 = (x_circle[5], y_circle[5])
        
        area2 = abs((p2[0] - p1[0]) * (p3[1] - p1[1]) - (p2[1] - p1[1]) * (p3[0] - p1[0]))
        d12 = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
        d23 = math.hypot(p3[0] - p2[0], p3[1] - p2[1])
        d31 = math.hypot(p1[0] - p3[0], p1[1] - p3[1])
        k = (2.0 * area2) / (d12 * d23 * d31)
        r_calc = 1.0 / k
        
        # Curvature radius should be approximately 1000m
        self.assertAlmostEqual(r_calc, 1000.0, delta=15.0)
        
        # Hickin-Nanson ratio with channel width W = 400m -> Rc / W = 2.5 (optimal migration)
        w = 400.0
        ratio = r_calc / w
        self.assertTrue(2.0 <= ratio <= 3.0)

    def test_spatial_phase_lags(self):
        """Verify upstream lag extraction and boundary padding."""
        curv = np.arange(10, dtype=float)  # [0, 1, 2, ..., 9]
        lag_up1 = np.roll(curv, 1)
        lag_up1[0] = curv[0]  # replicate edge padding
        
        self.assertEqual(lag_up1[0], 0.0)
        self.assertEqual(lag_up1[1], 0.0)
        self.assertEqual(lag_up1[5], 4.0)  # transect 5 gets transect 4's value

    def test_local_sinuosity(self):
        """Verify local sinuosity index calculation."""
        # Straight reach
        x_straight = np.linspace(0, 1000, 11)
        y_straight = np.zeros(11)
        channel_len = sum(math.hypot(x_straight[j+1] - x_straight[j], y_straight[j+1] - y_straight[j]) for j in range(10))
        chord_len = math.hypot(x_straight[-1] - x_straight[0], y_straight[-1] - y_straight[0])
        si_straight = channel_len / chord_len
        self.assertAlmostEqual(si_straight, 1.0)
        
        # Sinuous reach (semicircle)
        angles = np.linspace(0, np.pi, 11)
        x_sin = 500.0 * np.cos(angles)
        y_sin = 500.0 * np.sin(angles)
        channel_len_sin = sum(math.hypot(x_sin[j+1] - x_sin[j], y_sin[j+1] - y_sin[j]) for j in range(10))
        chord_len_sin = math.hypot(x_sin[-1] - x_sin[0], y_sin[-1] - y_sin[0])
        si_curved = channel_len_sin / chord_len_sin
        self.assertGreater(si_curved, 1.5)

    def test_neck_proximity_detection(self):
        """Verify meander neck distance and neck-to-width ratio."""
        # U-shaped hairpin loop: points 0..10 go north, 10..20 loop, 20..30 go south parallel at X=300m
        pts = np.zeros((30, 2))
        for i in range(10):
            pts[i] = [0.0, i * 100.0]
        for i in range(10, 20):
            pts[i] = [(i - 10) * 30.0, 1000.0]
        for i in range(20, 30):
            pts[i] = [300.0, 1000.0 - (i - 20) * 100.0]
            
        # Distance from pt 5 (0, 500) to pt 25 (300, 500) where |5 - 25| = 20 > 15
        diff = pts[25] - pts[5]
        neck_d = np.hypot(diff[0], diff[1])
        self.assertAlmostEqual(neck_d, 300.0)
        
        # If channel width W = 400m, neck_width_ratio = 300 / 400 = 0.75 (< 1.0 critical avulsion threat)
        w = 400.0
        ratio = neck_d / w
        self.assertLess(ratio, 1.0)

    def test_kalman_filter_state_update(self):
        """Verify 1D Kinematic Kalman Filter converges and tracks position."""
        from scripts.arcpy_engines.RiverMigrationForecaster import KinematicKalmanFilter
        kf = KinematicKalmanFilter(q_var=2.0, r_var=400.0)
        times = [2000, 2004, 2008, 2012, 2016, 2020]
        true_pos = [1000.0 + 10.0 * (t - 2000) for t in times]
        noisy_meas = [p + (5.0 if i % 2 == 0 else -5.0) for i, p in enumerate(true_pos)]
        pred_pos, pred_vel, pred_std = kf.filter_and_forecast(times, noisy_meas, 4.0)
        self.assertAlmostEqual(pred_pos, 1240.0, delta=15.0)
        self.assertAlmostEqual(pred_vel, 10.0, delta=3.0)
        self.assertGreater(pred_std, 0.0)

if __name__ == '__main__':
    unittest.main()
