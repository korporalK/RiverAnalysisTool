# -*- coding: utf-8 -*-
"""
download_ganga_2014_corridor.py

Asynchronous background downloader for historical October 2014 Landsat 8 Collection 2 Level-2
selective optical bands (SR_B1-B7, QA_PIXEL) covering the 2,010 km Ganga River corridor.
"""

import os
import sys
import time

repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(repo_root, "scripts"))

from satellite_downloader import (
    load_credentials,
    USGSM2MClient,
    get_polyline_bbox_wgs84,
    log_msg
)


def run_full_corridor_download():
    log_msg("=" * 80)
    log_msg("FULL-CORRIDOR HISTORICAL LANDSAT 8 DOWNLOADER: GANGA OCTOBER 2014")
    log_msg("=" * 80)

    creds = load_credentials()
    usgs = USGSM2MClient(creds["usgs_m2m"]["username"], creds["usgs_m2m"]["application_token"])
    if not usgs.login():
        log_msg("Failed to login to USGS M2M API.", "ERROR")
        return

    guide_fc = os.path.join(repo_root, "Ganga.gdb", "Ganga_Centerline_Simplified")
    bbox = get_polyline_bbox_wgs84(guide_fc, buffer_km=10.0)
    log_msg(f"Corridor BBox: {bbox}")

    # Query all matching scenes
    scenes = usgs.search_scenes(bbox, "2014-10-01", "2014-10-31", max_cloud=30)
    log_msg(f"Discovered {len(scenes)} Landsat 8 scenes along Ganga corridor.")

    out_base = os.path.join(repo_root, "scratch", "Landsat_Ganga_2014")
    os.makedirs(out_base, exist_ok=True)

    for idx, s in enumerate(scenes, 1):
        entity_id = s.get("entityId")
        scene_id = s.get("id")
        cloud = s.get("cloudCover", 0)
        log_msg(f"\n[{idx}/{len(scenes)}] Processing Scene: {entity_id} (Cloud: {cloud}%)")

        scene_dest = os.path.join(out_base, entity_id)

        # Dynamic check if already downloaded
        existing_tifs = []
        if os.path.isdir(scene_dest):
            existing_tifs = [f for f in os.listdir(scene_dest) if f.endswith(".TIF") and os.path.getsize(os.path.join(scene_dest, f)) > 1000]
        test_dir = os.path.join(repo_root, "scratch", "test_landsat_download", "2014", "10")
        if os.path.isdir(test_dir) and any(entity_id in f for f in os.listdir(test_dir)):
            log_msg(f"Scene {entity_id} already downloaded in test directory. Skipping.")
            continue

        if len(existing_tifs) >= 5:
            log_msg(f"Scene {entity_id} already has {len(existing_tifs)} downloaded bands. Skipping.")
            continue

        os.makedirs(scene_dest, exist_ok=True)
        downloaded = usgs.download_bands(scene_id=scene_id, entity_id=entity_id, dest_dir=scene_dest)
        log_msg(f"Completed {entity_id}: Downloaded {len(downloaded)} selective bands.")

    usgs.logout()
    log_msg("\nAll full-corridor Landsat 8 scenes processed.")


if __name__ == "__main__":
    run_full_corridor_download()
