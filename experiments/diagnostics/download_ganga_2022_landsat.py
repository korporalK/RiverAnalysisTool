# -*- coding: utf-8 -*-
"""
download_ganga_2022_landsat.py

Downloads pristine, 0% cloud cover Landsat 8 scenes for the Middle Ganga (Patna reach)
for November 2022 to enable cross-resolution fusion infilling where Sentinel-2 has clouds/shadows.
"""

import os
import sys

repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(repo_root, "scripts"))

from satellite_downloader import USGSM2MClient, load_credentials, log_msg

def download_patna_2022_landsat():
    creds = load_credentials()
    username = creds["usgs_m2m"]["username"]
    token = creds["usgs_m2m"]["application_token"]

    client = USGSM2MClient(username, token)
    if not client.login():
        log_msg("USGS Login failed.", "ERROR")
        return

    out_base = os.path.join(repo_root, "scratch", "Landsat_Ganga_2022")
    os.makedirs(out_base, exist_ok=True)

    targets = [
        ("LC08_L2SP_141042_20221111_20221121_02_T1", "LC81410422022315LGN00"),
        ("LC08_L2SP_140042_20221104_20221114_02_T1", "LC81400422022308LGN00")
    ]

    for did, entity_id in targets:
        scene_out_dir = os.path.join(out_base, did)
        os.makedirs(scene_out_dir, exist_ok=True)
        log_msg(f"Starting download for {did} (entityId: {entity_id})...")

        downloaded = client.download_bands(
            scene_id=did,
            entity_id=entity_id,
            dest_dir=scene_out_dir,
            dataset_name="landsat_ot_c2_l2"
        )
        log_msg(f"Successfully downloaded {len(downloaded)} bands for {did} to {scene_out_dir}.")

if __name__ == "__main__":
    download_patna_2022_landsat()
