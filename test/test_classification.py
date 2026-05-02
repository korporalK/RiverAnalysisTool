
import unittest

# Simplified versions of the functions for testing logic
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
    
    # The FIXED formulas
    width_change = -(nbm_l + nbm_r)
    migration = (nbm_l - nbm_r) / 2
    
    # For degree of change, we'd normally have separate std_devs for width and migration
    # but for testing the string logic, we'll use a fixed value.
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

class TestRiverClassification(unittest.TestCase):
    def test_stable_channel(self):
        # Very small movement
        res = classify_process(*get_nbm_stats(0.1, -0.1, 10))
        self.assertEqual(res, "Stable Channel")

    def test_asymmetrical_widening_right(self):
        # L stable, R eroding (-ve)
        res = classify_process(*get_nbm_stats(0, -15, 10))
        self.assertIn("Asymmetrical Widening (Right Bank Erosion)", res)

    def test_both_eroding_widening_left(self):
        # L erodes -20 (moves left), R erodes -5 (moves right)
        # Width change = -(-20 - 5) = 25 (Widening)
        # Migration = (-20 - (-5)) / 2 = -7.5 (Left)
        res = classify_process(*get_nbm_stats(-20, -5, 10))
        self.assertIn("Channel Widening", res)
        self.assertIn("Migration to the Left", res)

    def test_both_eroding_widening_right(self):
        # L erodes -5 (moves left), R erodes -20 (moves right)
        # Width change = -(-5 - 20) = 25 (Widening)
        # Migration = (-5 - (-20)) / 2 = 7.5 (Right)
        res = classify_process(*get_nbm_stats(-5, -20, 10))
        self.assertIn("Channel Widening", res)
        self.assertIn("Migration to the Right", res)

    def test_shift_right_no_width_change(self):
        # L accretes 10 (moves right), R erodes -10 (moves right)
        # Width change = -(10 - 10) = 0
        # Migration = (10 - (-10)) / 2 = 10 (Right)
        res = classify_process(*get_nbm_stats(10, -10, 10))
        self.assertIn("Channel Widening", res) # Note: 0 defaults to Widening in our current >=0 logic
        self.assertIn("Migration to the Right", res)

if __name__ == "__main__":
    unittest.main()
