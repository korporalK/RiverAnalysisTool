
import unittest

def get_nbm_stats(nbm_l, nbm_r, std_dev):
    stable_threshold = 0.25 * std_dev
    
    def get_state(val):
        if abs(val) < stable_threshold: return "Stable"
        return "Accreting" if val > 0 else "Eroding"

    def get_degree(val, sd):
        if sd == 0: return "Stable"
        abs_val = abs(val)
        if abs_val < (1 * sd): return "Slight"
        elif abs_val < (2 * sd): return "Moderate"
        else: return "High"

    state_l = get_state(nbm_l)
    state_r = get_state(nbm_r)
    deg_l = get_degree(nbm_l, std_dev)
    deg_r = get_degree(nbm_r, std_dev)
    
    width_change = -(nbm_l + nbm_r)
    migration = (nbm_l - nbm_r) / 2
    
    deg_w = get_degree(width_change, std_dev)
    deg_m = get_degree(migration, std_dev)
    
    return state_l, state_r, deg_l, deg_r, width_change, migration, deg_w, deg_m

def classify_process(state_l, state_r, deg_l, deg_r, width_change, migration, deg_w, deg_m):
    if state_l == "Stable" and state_r == "Stable":
        return "Stable Channel"
    elif state_l == "Stable" and state_r == "Eroding":
        return f"{deg_r} Asymmetrical Widening (Right Bank Erosion)"
    elif state_l == "Stable" and state_r == "Accreting":
        return f"{deg_r} Asymmetrical Narrowing (Right Bank Accretion)"
    elif state_l == "Eroding" and state_r == "Stable":
        return f"{deg_l} Asymmetrical Widening (Left Bank Erosion)"
    elif state_l == "Accreting" and state_r == "Stable":
        return f"{deg_l} Asymmetrical Narrowing (Left Bank Accretion)"
    else:
        width_str = "Widening" if width_change >= 0 else "Narrowing"
        mig_dir = "Right" if migration >= 0 else "Left"
        return f"{deg_w} Channel {width_str} with {deg_m} Lateral Migration to the {mig_dir}"

class TestAllRiverScenarios(unittest.TestCase):
    SD = 10  # Standard Deviation for testing

    def test_01_stable_stable(self):
        # Both within 2.5m (0.25 * 10)
        res = classify_process(*get_nbm_stats(1, -1, self.SD))
        self.assertEqual(res, "Stable Channel")

    def test_02_asym_widening_right(self):
        # L stable (0m), R eroding (-15m)
        # Degree: 15 / 10 = 1.5 -> Moderate
        res = classify_process(*get_nbm_stats(0, -15, self.SD))
        self.assertEqual(res, "Moderate Asymmetrical Widening (Right Bank Erosion)")

    def test_03_asym_narrowing_right(self):
        # L stable (0m), R accreting (15m)
        res = classify_process(*get_nbm_stats(0, 15, self.SD))
        self.assertEqual(res, "Moderate Asymmetrical Narrowing (Right Bank Accretion)")

    def test_04_asym_widening_left(self):
        # L eroding (-15m), R stable (0m)
        res = classify_process(*get_nbm_stats(-15, 0, self.SD))
        self.assertEqual(res, "Moderate Asymmetrical Widening (Left Bank Erosion)")

    def test_05_asym_narrowing_left(self):
        # L accreting (15m), R stable (0m)
        res = classify_process(*get_nbm_stats(15, 0, self.SD))
        self.assertEqual(res, "Moderate Asymmetrical Narrowing (Left Bank Accretion)")

    def test_06_both_eroding_shift_left(self):
        # L eroding -20, R eroding -5
        # Width: -(-20 - 5) = 25. Degree: 25/10 = 2.5 -> High
        # Migration: (-20 - (-5))/2 = -7.5. Degree: 7.5/10 = 0.75 -> Slight
        res = classify_process(*get_nbm_stats(-20, -5, self.SD))
        self.assertEqual(res, "High Channel Widening with Slight Lateral Migration to the Left")

    def test_07_both_eroding_shift_right(self):
        # L eroding -5, R eroding -20
        # Width: 25 -> High. Migration: (-5 - (-20))/2 = 7.5 -> Slight
        res = classify_process(*get_nbm_stats(-5, -20, self.SD))
        self.assertEqual(res, "High Channel Widening with Slight Lateral Migration to the Right")

    def test_08_both_accreting_shift_left(self):
        # L accreting 5, R accreting 20
        # Width: -(5+20) = -25 -> High. Migration: (5-20)/2 = -7.5 -> Slight
        res = classify_process(*get_nbm_stats(5, 20, self.SD))
        self.assertEqual(res, "High Channel Narrowing with Slight Lateral Migration to the Left")

    def test_09_both_accreting_shift_right(self):
        # L accreting 20, R accreting 5
        # Width: -25 -> High. Migration: (20-5)/2 = 7.5 -> Slight
        res = classify_process(*get_nbm_stats(20, 5, self.SD))
        self.assertEqual(res, "High Channel Narrowing with Slight Lateral Migration to the Right")

    def test_10_eroding_accreting_narrowing_left(self):
        # L eroding -5, R accreting 15
        # Width: -(-5+15) = -10. Degree: 10/10 = 1.0 -> Moderate (because 1.0 is not < 1*SD)
        # Migration: (-5-15)/2 = -10. Degree: 10/10 = 1.0 -> Moderate
        res = classify_process(*get_nbm_stats(-5, 15, self.SD))
        self.assertEqual(res, "Moderate Channel Narrowing with Moderate Lateral Migration to the Left")

    def test_11_eroding_accreting_widening_left(self):
        # L eroding -15, R accreting 5
        # Width: -(-15+5) = 10 -> Moderate. Migration: (-15-5)/2 = -10 -> Moderate
        res = classify_process(*get_nbm_stats(-15, 5, self.SD))
        self.assertEqual(res, "Moderate Channel Widening with Moderate Lateral Migration to the Left")

    def test_12_accreting_eroding_narrowing_right(self):
        # L accreting 15, R eroding -5
        # Width: -(15-5) = -10 -> Moderate. Migration: (15-(-5))/2 = 10 -> Moderate
        res = classify_process(*get_nbm_stats(15, -5, self.SD))
        self.assertEqual(res, "Moderate Channel Narrowing with Moderate Lateral Migration to the Right")

    def test_13_accreting_eroding_widening_right(self):
        # L accreting 5, R eroding -15
        # Width: -(5-15) = 10 -> Moderate. Migration: (5-(-15))/2 = 10 -> Moderate
        res = classify_process(*get_nbm_stats(5, -15, self.SD))
        self.assertEqual(res, "Moderate Channel Widening with Moderate Lateral Migration to the Right")

if __name__ == "__main__":
    unittest.main()
