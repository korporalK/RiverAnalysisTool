import os
import re
import unittest
import pandas as pd
import numpy as np

repo_root = r"c:\Attic\Projects\Spatial\RiverAnalysisTool"
tbl_csv = os.path.join(repo_root, "outputs", "tables", "ganga_294_stations_scale_master_v4.csv")
report_md = os.path.join(repo_root, "FINAL_SCALE_AND_ACTIVE_MASK_AUDIT_PRE_ENVELOPE_v4.md")

class TestAuditIntegrity(unittest.TestCase):
    def test_no_synthetic_mocks_in_report_scripts(self):
        scripts_to_check = [
            "generate_all_294_stations_raw_csv.py",
            "verify_report_tables_against_csv.py",
            "investigate_user_three_questions.py"
        ]
        for s in scripts_to_check:
            p = os.path.join(repo_root, "scripts", s)
            if os.path.exists(p):
                with open(p, "r", encoding="utf-8") as f:
                    content = f.read()
                self.assertIsNone(re.search(r"\bnp\.random\b", content), f"Found np.random in {s}!")
                self.assertIsNone(re.search(r"\brandom\.(normal|uniform|choice)\b", content), f"Found random mock in {s}!")

    def test_master_csv_exists_and_complete(self):
        self.assertTrue(os.path.exists(tbl_csv), "Master CSV ganga_294_stations_scale_master_v4.csv does not exist!")
        df = pd.read_csv(tbl_csv)
        self.assertEqual(len(df), 294, f"Expected 294 stations, found {len(df)}")
        for col in ["Reach", "Station_km", "Lon", "Lat", "w_m", "B_water_rule2_m", "B_active_rule2_m", "B_water_rule4_m", "B_active_rule4_m", "W_occupied_m", "BI", "VCI", "VCI_censored", "mask_file_name", "mask_sha256"]:
            self.assertIn(col, df.columns, f"Missing column {col} in master CSV")

    def test_geomorphic_invariants(self):
        df = pd.read_csv(tbl_csv)
        for idx, row in df.iterrows():
            if row["NaN_flag"] == 0:
                self.assertGreaterEqual(row["B_water_rule2_m"], row["w_m"] - 1e-4, f"Invariant violation B_water < w at {row['Station_km']}")
                self.assertGreaterEqual(row["B_active_rule2_m"], row["B_water_rule2_m"] - 1e-4, f"Invariant violation B_act < B_water at {row['Station_km']}")
                self.assertGreaterEqual(row["VCI"], 1.00 - 1e-4, f"Invariant violation VCI < 1.0 at {row['Station_km']}")

if __name__ == "__main__":
    unittest.main()
