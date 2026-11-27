# -*- coding: utf-8 -*-
"""
test_satellite_downloader.py

Unit tests for selective band satellite downloading logic (USGS M2M & Copernicus CDSE).
"""

import os
import sys
import unittest
import numpy as np

scripts_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "scripts")
if scripts_dir not in sys.path:
    sys.path.insert(0, scripts_dir)

from satellite_downloader import (
    load_credentials,
    USGSM2MClient,
    CopernicusCDSEClient
)


class TestSatelliteDownloader(unittest.TestCase):

    def test_credential_loading(self):
        creds = load_credentials(os.path.join(scripts_dir, "api_credentials.json.example"))
        self.assertIn("usgs_m2m", creds)
        self.assertIn("copernicus_cdse", creds)
        self.assertEqual(creds["usgs_m2m"]["username"], "YOUR_USGS_USERNAME")
        self.assertIn("client_id", creds["copernicus_cdse"])
        self.assertIn("client_secret", creds["copernicus_cdse"])

    def test_usgs_m2m_band_filtering(self):
        """Verify that only SR_B3, SR_B6, and QA_PIXEL are selected from product options."""
        target_suffixes = ["_SR_B3.TIF", "_SR_B6.TIF", "_QA_PIXEL.TIF"]
        sample_options = [
            {"productName": "LC08_L2SP_139045_20210101_02_T1_SR_B1.TIF"},
            {"productName": "LC08_L2SP_139045_20210101_02_T1_SR_B2.TIF"},
            {"productName": "LC08_L2SP_139045_20210101_02_T1_SR_B3.TIF"},  # Green
            {"productName": "LC08_L2SP_139045_20210101_02_T1_SR_B4.TIF"},
            {"productName": "LC08_L2SP_139045_20210101_02_T1_SR_B6.TIF"},  # SWIR-1
            {"productName": "LC08_L2SP_139045_20210101_02_T1_QA_PIXEL.TIF"}, # QA
            {"productName": "LC08_L2SP_139045_20210101_02_T1_ST_B10.TIF"}
        ]
        
        selected = [
            opt["productName"] for opt in sample_options
            if any(opt["productName"].upper().endswith(s.upper()) for s in target_suffixes)
        ]
        
        self.assertEqual(len(selected), 3)
        self.assertTrue(any("SR_B3" in name for name in selected))
        self.assertTrue(any("SR_B6" in name for name in selected))
        self.assertTrue(any("QA_PIXEL" in name for name in selected))

    def test_cdse_band_filtering(self):
        """Verify Sentinel-2 band filtering selects B03 (Green), B11 (SWIR-1), and SCL."""
        s2_filenames = [
            "T44RMV_20210105T045211_B02_10m.jp2",
            "T44RMV_20210105T045211_B03_10m.jp2",  # Green
            "T44RMV_20210105T045211_B04_10m.jp2",
            "T44RMV_20210105T045211_B11_20m.jp2",  # SWIR-1
            "T44RMV_20210105T045211_SCL_20m.jp2",  # SCL
            "T44RMV_20210105T045211_B12_20m.jp2"
        ]
        target_patterns = ["B03_10m", "B11_20m", "SCL_20m"]
        selected = [f for f in s2_filenames if any(p in f for p in target_patterns)]
        self.assertEqual(len(selected), 3)
        self.assertTrue(any("B03" in f for f in selected))
        self.assertTrue(any("B11" in f for f in selected))
        self.assertTrue(any("SCL" in f for f in selected))



    def test_exponential_backoff_and_retry(self):
        """Verify that download_file_with_backoff handles 429/503 errors and successfully resumes/retries."""
        from unittest.mock import MagicMock, patch
        from satellite_downloader import download_file_with_backoff

        mock_session = MagicMock()
        
        # Simulate: Attempt 1 -> 429 (Rate Limit), Attempt 2 -> 503 (Unavailable), Attempt 3 -> 200 (Success)
        resp_429 = MagicMock()
        resp_429.status_code = 429
        resp_429.headers = {"Retry-After": "0.05"}

        resp_503 = MagicMock()
        resp_503.status_code = 503
        resp_503.headers = {}

        resp_200 = MagicMock()
        resp_200.status_code = 200
        resp_200.iter_content = MagicMock(return_value=[b"MNDWI_SAMPLE_GEO_TIFF_DATA"])

        mock_session.get.side_effect = [resp_429, resp_503, resp_200]

        test_out = "scratch/test_backoff_file.tif"
        os.makedirs("scratch", exist_ok=True)
        if os.path.exists(test_out):
            os.remove(test_out)

        success = download_file_with_backoff(
            session=mock_session,
            url="https://m2m.cr.usgs.gov/mock/band.tif",
            out_path=test_out,
            max_attempts=4,
            initial_backoff=0.05
        )

        self.assertTrue(success, "Download should succeed after retries.")
        self.assertEqual(mock_session.get.call_count, 3, "Expected exactly 3 attempts before success.")
        self.assertTrue(os.path.exists(test_out), "Target file was not saved.")
        with open(test_out, "rb") as f:
            self.assertEqual(f.read(), b"MNDWI_SAMPLE_GEO_TIFF_DATA")

        if os.path.exists(test_out):
            os.remove(test_out)


if __name__ == "__main__":
    unittest.main()
