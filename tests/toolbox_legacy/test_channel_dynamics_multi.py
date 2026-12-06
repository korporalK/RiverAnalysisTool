# test_channel_dynamics_multi.py
import os
import sys
import unittest
import numpy as np

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from scripts.arcpy_engines.ChannelDynamicsCalculator import (
    parse_available_nbm_periods,
    _parse_period_combinations,
    get_degree,
    get_bank_state,
    classify_process,
    calculate_transect_dynamics
)

class TestChannelDynamicsMulti(unittest.TestCase):
    def test_parse_available_nbm_periods(self):
        fields = [
            'OBJECTID', 'Shape', 'TransectID',
            'NBM_2000_2024_L_m', 'NBM_2000_2024_R_m',
            'NBM_20040328_20060414_L_m', 'NBM_20040328_20060414_R_m',
            'NBM_20060414_20080424_L_m', # unmatched right field
            'EPR_2000_2024_L_m_yr',
            'NBM_Overall_L_m', 'NBM_Overall_R_m'
        ]
        pairs = parse_available_nbm_periods(fields)
        self.assertEqual(len(pairs), 3)
        
        # 2000_2024
        p0 = [p for p in pairs if p[2] == '2000_2024'][0]
        self.assertEqual(p0[0], '2000')
        self.assertEqual(p0[1], '2024')
        self.assertEqual(p0[3], 'NBM_2000_2024_L_m')
        self.assertEqual(p0[4], 'NBM_2000_2024_R_m')

        # 20040328_20060414
        p1 = [p for p in pairs if p[2] == '20040328_20060414'][0]
        self.assertEqual(p1[0], '20040328')
        self.assertEqual(p1[1], '20060414')

        # Overall
        p2 = [p for p in pairs if p[2] == 'Overall'][0]
        self.assertEqual(p2[0], 'Overall')
        self.assertEqual(p2[1], 'Overall')

    def test_parse_period_combinations(self):
        raw_list = [['2000', '2004'], ['2004', '2008']]
        pairs = _parse_period_combinations(raw_list)
        self.assertEqual(pairs, [('2000', '2004'), ('2004', '2008')])

        text = '2000 2004; 2004 2008'
        pairs2 = _parse_period_combinations(None, text)
        self.assertEqual(pairs2, [('2000', '2004'), ('2004', '2008')])

    def test_get_degree_and_bank_state(self):
        self.assertEqual(get_degree(5.0, 10.0), 'Slight')
        self.assertEqual(get_degree(15.0, 10.0), 'Moderate')
        self.assertEqual(get_degree(25.0, 10.0), 'High')
        self.assertEqual(get_degree(0.0, 0.0), 'Stable')

        self.assertEqual(get_bank_state(0.1, 0.5), 'Stable')
        self.assertEqual(get_bank_state(1.5, 0.5), 'Accreting')
        self.assertEqual(get_bank_state(-1.5, 0.5), 'Eroding')

    def test_classify_process(self):
        # Stable
        p_stable = classify_process('Stable', 'Stable', 'Slight', 'Slight', 0, 0, 'Slight', 'Slight')
        self.assertEqual(p_stable, 'Stable Channel')

        # Asymmetrical Widening
        p_widening_r = classify_process('Stable', 'Eroding', 'Slight', 'Moderate', 10, -5, 'Moderate', 'Slight')
        self.assertEqual(p_widening_r, 'Moderate Asymmetrical Widening (Right Bank Erosion)')

        # Symmetrical / General Widening with Lateral Migration
        p_mig = classify_process('Eroding', 'Accreting', 'Moderate', 'Moderate', 0, -20, 'Slight', 'Moderate')
        self.assertIn('Widening', p_mig)
        self.assertIn('Lateral Migration', p_mig)

    def test_calculate_transect_dynamics(self):
        res = calculate_transect_dynamics(
            nbm_l=20.0, nbm_r=-20.0,
            nbm_sd=15.0, width_sd=10.0, mig_sd=10.0,
            stable_threshold=3.75
        )
        self.assertEqual(res['State_L'], 'Accreting')
        self.assertEqual(res['State_R'], 'Eroding')
        self.assertEqual(res['Width_Change'], 0.0) # -(20 + -20) = 0
        self.assertEqual(res['Migration'], 20.0)    # (20 - (-20)) / 2 = 20
        self.assertIn('Lateral Migration to the Right', res['Process'])

    def test_advanced_fluvial_regime_and_hazard(self):
        from scripts.arcpy_engines.ChannelDynamicsCalculator import (
            classify_fluvial_regime,
            classify_stability_hazard,
            classify_migration_mechanism
        )
        # 1. Critical Cut-off Threat
        reg_cutoff = classify_fluvial_regime(
            state_l='Eroding', state_r='Accreting', deg_l='High', deg_r='Moderate',
            width_change=10.0, migration=30.0, deg_w='Moderate', deg_m='High',
            neck_w_ratio=1.1
        )
        self.assertEqual(reg_cutoff, "Critical Meander Cut-off Threat (Imminent Avulsion)")

        # 2. Hickin-Nanson Peak Erosion
        reg_hickin = classify_fluvial_regime(
            state_l='Eroding', state_r='Accreting', deg_l='Moderate', deg_r='Slight',
            width_change=5.0, migration=25.0, deg_w='Slight', deg_m='Moderate',
            hickin_rc_w=2.4
        )
        self.assertIn("Hickin-Nanson Peak Erosion", reg_hickin)

        # 3. Tight Bend Flow Separation Retardation
        reg_tight = classify_fluvial_regime(
            state_l='Stable', state_r='Stable', deg_l='Slight', deg_r='Slight',
            width_change=0.0, migration=2.0, deg_w='Slight', deg_m='Slight',
            hickin_rc_w=1.5, curv=0.0003
        )
        self.assertIn("Tight Bend Retardation", reg_tight)

        # 4. Accelerating Outer-Bank Attack Hotspot
        reg_accel = classify_fluvial_regime(
            state_l='Eroding', state_r='Stable', deg_l='High', deg_r='Slight',
            width_change=15.0, migration=40.0, deg_w='Moderate', deg_m='High',
            accel_c=8.0
        )
        self.assertIn("Accelerating Outer-Bank Attack", reg_accel)

        # 5. Stability Hazard Index
        haz_crit = classify_stability_hazard(deg_w='High', deg_m='High', neck_w_ratio=1.1, accel_c=6.0)
        self.assertEqual(haz_crit, "Critical Hazard")

        haz_stable = classify_stability_hazard(deg_w='Stable', deg_m='Stable')
        self.assertEqual(haz_stable, "Stable")

        # 6. Mechanism
        mech_choke = classify_migration_mechanism('Eroding', 'Accreting', 10.0, 30.0, neck_w_ratio=1.2)
        self.assertEqual(mech_choke, "Meander Neck Choking / Cut-off")

        mech_chute = classify_migration_mechanism('Eroding', 'Accreting', 20.0, 30.0, neck_w_ratio=2.2)
        self.assertEqual(mech_chute, "Chute Cut-off Channeling")

        mech_pinned = classify_migration_mechanism('Eroding', 'Stable', 10.0, 25.0)
        self.assertEqual(mech_pinned, "Pinned Valley Margin Confinement")

        mech_rot = classify_migration_mechanism('Eroding', 'Accreting', 10.0, 30.0, hickin_rc_w=2.5)
        self.assertEqual(mech_rot, "Rotational Bend Expansion")

        # 7. Chute Cut-off Overspill Regime
        reg_chute = classify_fluvial_regime(
            state_l='Eroding', state_r='Accreting', deg_l='High', deg_r='Moderate',
            width_change=25.0, migration=30.0, deg_w='Moderate', deg_m='High',
            neck_w_ratio=2.5
        )
        self.assertIn("Chute Cut-off Overspill Threat", reg_chute)

        # 8. Pinned Valley Margin Confinement Regime
        reg_pinned = classify_fluvial_regime(
            state_l='Eroding', state_r='Stable', deg_l='High', deg_r='Stable',
            width_change=10.0, migration=35.0, deg_w='Slight', deg_m='High'
        )
        self.assertIn("Pinned Valley Margin Confinement", reg_pinned)

if __name__ == '__main__':
    unittest.main()
