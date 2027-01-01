#!/usr/bin/env python3
"""Generate and validate all 10 tailored Global v2 river YAML configs and run_manifest.json."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
V1_ROOT = REPO_ROOT / "experiments" / "global_v1_full_rivers"
V2_ROOT = REPO_ROOT / "experiments" / "global_v2_full_rivers"
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from river_analysis.config import load_river_config
from river_analysis.extraction import compute_season_window, split_date_window_excluding_months

EXECUTION_ORDER: List[str] = [
    "po",
    "loire",
    "danube",
    "murray",
    "mississippi",
    "ganga",
    "brahmaputra",
    "yangtze",
    "nile",
    "amazon",
]

# River-specific geomorphological & hydrological overrides over global_v1 baseline.
# Every parameter is tied to either (a) narrowing monsoon recession windows against
# early_stop stage bias, (b) resolving <100 m narrow channels at 10 m S2, (c) matching
# external validation windows (Mississippi 2022 USGS), or (d) tuning HAND relief /
# min_area_ha to basin topography.
RIVER_OVERRIDES: Dict[str, Dict[str, Any]] = {
    "po": {
        "season_start_mm_dd": "07-01",
        "season_end_mm_dd": "10-15",
        "exclude_months": [],
        "max_cloud_cover_pct": 50.0,
        "target_resolution_m": 10.0,
        "min_area_ha": 0.8,
        "barrier_relief_m": 30.0,
        "min_scenes_early_stop": 2,
        "early_stop_coverage_pct": 99.0,
        "max_dates": 5,
        "tile_length_km": 50.0,
        "overlap_km": 5.0,
        "corridor_chunk_km": 1000.0,
        "max_tile_workers": 4,
        "max_workers": 6,
        "max_chunk_workers": 1,
        "rationale": (
            "Temperate Alpine-fed alluvial/wandering river (588 km, P50 width 213 m). "
            "Preserve clean summer/early-autumn low-flow window (07-01..10-15). "
            "Upgrade 20 m -> 10 m S2 and lower min_area_ha 1.5 -> 0.8 ha (80 px @ 10 m) "
            "to sharply resolve narrow upper Po and Turin-Piacenza braided transitions."
        ),
    },
    "loire": {
        "season_start_mm_dd": "07-01",
        "season_end_mm_dd": "10-15",
        "exclude_months": [],
        "max_cloud_cover_pct": 50.0,
        "target_resolution_m": 10.0,
        "min_area_ha": 0.8,
        "barrier_relief_m": 25.0,
        "min_scenes_early_stop": 2,
        "early_stop_coverage_pct": 99.0,
        "max_dates": 5,
        "tile_length_km": 50.0,
        "overlap_km": 5.0,
        "corridor_chunk_km": 1000.0,
        "max_tile_workers": 4,
        "max_workers": 6,
        "max_chunk_workers": 1,
        "rationale": (
            "Sandy wandering temperate river (835 km, P50 226 m). Global v1 suffered 181.5 km "
            "headwater truncation and Wet P90 = 618 m at 20 m. Upgrade to 10 m S2, lower "
            "min_area_ha 1.5 -> 0.8 ha (80 px), and tighten HAND barrier relief 30 -> 25 m "
            "for the incised Massif Central upper valley while keeping summer 07-01..10-15."
        ),
    },
    "danube": {
        "season_start_mm_dd": "07-01",
        "season_end_mm_dd": "10-15",
        "exclude_months": [],
        "max_cloud_cover_pct": 50.0,
        "target_resolution_m": 20.0,
        "min_area_ha": 1.5,
        "barrier_relief_m": 30.0,
        "min_scenes_early_stop": 2,
        "early_stop_coverage_pct": 99.0,
        "max_dates": 5,
        "tile_length_km": 50.0,
        "overlap_km": 5.0,
        "corridor_chunk_km": 1000.0,
        "max_tile_workers": 6,
        "max_workers": 4,
        "max_chunk_workers": 2,
        "rationale": (
            "Best-performing river in global_v1 (2,604 km, P50 520 m, 95.83% cov, 17.0% rel err). "
            "Retain proven 20 m S2 (26 px median width), 07-01..10-15 summer low-flow window, "
            "1.5 ha filter, and 30 m HAND relief (cleanly frames Iron Gates and Wachau gorges); "
            "enforce min_scenes_early_stop=2 and full 9-Step intermediate outputs on HEAD."
        ),
    },
    "murray": {
        "season_start_mm_dd": "06-01",
        "season_end_mm_dd": "09-30",
        "exclude_months": [],
        "max_cloud_cover_pct": 50.0,
        "target_resolution_m": 10.0,
        "min_area_ha": 0.6,
        "barrier_relief_m": 20.0,
        "min_scenes_early_stop": 2,
        "early_stop_coverage_pct": 99.0,
        "max_dates": 5,
        "tile_length_km": 50.0,
        "overlap_km": 5.0,
        "corridor_chunk_km": 1000.0,
        "max_tile_workers": 4,
        "max_workers": 6,
        "max_chunk_workers": 1,
        "rationale": (
            "Narrowest semi-arid river in set (2,217 km, P50 125 m; global_v1 1,018 km hw_trunc "
            "and Wet P90 = 1,230 m at 20 m). Upgrade to 10 m S2, lower min_area_ha 1.5 -> 0.6 ha "
            "(60 px @ 10 m), keep min_channel_clearance_m=10.0, tighten HAND relief 30 -> 20 m "
            "for modest Riverland limestone bluffs, and trim season end 10-15 -> 09-30 to avoid "
            "the Oct 2022 La Nina Murray-Darling spring flood peak."
        ),
    },
    "mississippi": {
        "season_start_mm_dd": "07-01",
        "season_end_mm_dd": "10-15",
        "exclude_months": [],
        "max_cloud_cover_pct": 50.0,
        "target_resolution_m": 20.0,
        "min_area_ha": 1.5,
        "barrier_relief_m": 30.0,
        "min_scenes_early_stop": 2,
        "early_stop_coverage_pct": 99.0,
        "max_dates": 5,
        "tile_length_km": 50.0,
        "overlap_km": 5.0,
        "corridor_chunk_km": 1000.0,
        "max_tile_workers": 6,
        "max_workers": 4,
        "max_chunk_workers": 2,
        "rationale": (
            "Engineered lock-and-dam + meandering alluvial CONUS benchmark (3,277 km, P50 780 m). "
            "Strictly preserve 07-01..10-15 and 20 m S2 to match the independent 2022 USGS OGC "
            "API ADCP validation cohort (usgs_validation_report.md) apples-to-apples, with "
            "min_scenes_early_stop=2 and full 9-Step intermediate layers."
        ),
    },
    "ganga": {
        "season_start_mm_dd": "11-01",
        "season_end_mm_dd": "02-20",
        "exclude_months": [11, 12],
        "max_cloud_cover_pct": 60.0,
        "target_resolution_m": 20.0,
        "min_area_ha": 1.5,
        "barrier_relief_m": 30.0,
        "min_scenes_early_stop": 2,
        "early_stop_coverage_pct": 99.0,
        "max_dates": 5,
        "tile_length_km": 50.0,
        "overlap_km": 5.0,
        "corridor_chunk_km": 1000.0,
        "max_tile_workers": 6,
        "max_workers": 4,
        "max_chunk_workers": 2,
        "rationale": (
            "Himalayan-to-delta monsoon river (2,529 km, P50 765 m, P95 3,097 m). Use PR #26 "
            "exclude_months=[11, 12] on 11-01..02-20 -> effective 2023-01-01..2023-02-20 "
            "post-monsoon baseflow window, eliminating Nov recession-stage early_stop bias "
            "discovered in N2 while preserving 20 m S2, 30 m HAND (Haridwar/Siwalik walls), "
            "and 60% cloud allowance for Gangetic winter fog."
        ),
    },
    "brahmaputra": {
        "season_start_mm_dd": "11-01",
        "season_end_mm_dd": "02-20",
        "exclude_months": [11, 12],
        "max_cloud_cover_pct": 60.0,
        "target_resolution_m": 20.0,
        "min_area_ha": 1.5,
        "barrier_relief_m": 35.0,
        "min_scenes_early_stop": 2,
        "early_stop_coverage_pct": 99.0,
        "max_dates": 5,
        "tile_length_km": 50.0,
        "overlap_km": 5.0,
        "corridor_chunk_km": 1000.0,
        "max_tile_workers": 6,
        "max_workers": 4,
        "max_chunk_workers": 2,
        "rationale": (
            "Trans-Himalayan plateau-gorge-mega-braidplain river (3,093 km, P50 254 m / P95 7,750 m). "
            "Global v1 had 19.3/19.5 km chord seam jumps (fixed on HEAD). Use exclude_months=[11, 12] "
            "on 11-01..02-20 -> effective 2023-01-01..2023-02-20 baseflow window to eliminate the "
            "+57.13% Nov post-flood stage jump proven in N2; raise HAND relief 30 -> 35 m for steep "
            "Tsangpo-Siang gorge shadow margins; retain Segment_5b_guwahati_narrows and Segment_4_gorge."
        ),
    },
    "yangtze": {
        "season_start_mm_dd": "11-01",
        "season_end_mm_dd": "02-28",
        "exclude_months": [11],
        "max_cloud_cover_pct": 65.0,
        "target_resolution_m": 20.0,
        "min_area_ha": 1.5,
        "barrier_relief_m": 35.0,
        "min_scenes_early_stop": 2,
        "early_stop_coverage_pct": 99.0,
        "max_dates": 5,
        "tile_length_km": 50.0,
        "overlap_km": 5.0,
        "corridor_chunk_km": 1000.0,
        "max_tile_workers": 6,
        "max_workers": 4,
        "max_chunk_workers": 2,
        "rationale": (
            "Tibetan plateau, Jinsha canyons, Three Gorges, and wide alluvial plain (6,103 km). "
            "Exclude Nov post-flood recession (exclude_months=[11] -> effective 2022-12-01..2023-02-28) "
            "while keeping Dec for persistent Sichuan Basin / Middle Yangtze winter stratus clouds; "
            "raise max_cloud_cover_pct 60 -> 65% and HAND relief 30 -> 35 m for deep Jinsha/Three Gorges walls."
        ),
    },
    "nile": {
        "season_start_mm_dd": "11-01",
        "season_end_mm_dd": "02-20",
        "exclude_months": [11],
        "max_cloud_cover_pct": 60.0,
        "target_resolution_m": 20.0,
        "min_area_ha": 1.2,
        "barrier_relief_m": 30.0,
        "min_scenes_early_stop": 2,
        "early_stop_coverage_pct": 99.0,
        "max_dates": 5,
        "tile_length_km": 50.0,
        "overlap_km": 5.0,
        "corridor_chunk_km": 1000.0,
        "max_tile_workers": 6,
        "max_workers": 4,
        "max_chunk_workers": 2,
        "rationale": (
            "Longest river in set (6,895 km, 154 tiles; equatorial Kagera -> Sudd -> desert Nile). "
            "Exclude Nov post-Blue-Nile recession (exclude_months=[11] -> effective 2022-12-01..2023-02-20) "
            "while keeping Dec-Feb for equatorial headwater cloud clearance; gently lower min_area_ha "
            "1.5 -> 1.2 ha to retain narrow Kagera/Victoria Nile threads without inflating Sudd wetland noise."
        ),
    },
    "amazon": {
        "season_start_mm_dd": "07-01",
        "season_end_mm_dd": "10-31",
        "exclude_months": [],
        "max_cloud_cover_pct": 65.0,
        "target_resolution_m": 20.0,
        "min_area_ha": 1.5,
        "barrier_relief_m": 30.0,
        "min_scenes_early_stop": 2,
        "early_stop_coverage_pct": 99.0,
        "max_dates": 5,
        "tile_length_km": 50.0,
        "overlap_km": 5.0,
        "corridor_chunk_km": 1000.0,
        "max_tile_workers": 6,
        "max_workers": 4,
        "max_chunk_workers": 2,
        "rationale": (
            "Andean headwaters + massive anastomosing lowland floodplain (6,061 km, P50 1,783 m, "
            "7,231 islands in v1). Preserve 07-01..10-31 equatorial/southern dry falling-to-low-water "
            "season (NOT Asian winter monsoon), 65% cloud allowance, 20 m S2 (89 px median width), "
            "and 30 m HAND relief; enforce min_scenes_early_stop=2 and valley-following HEAD splicing."
        ),
    },
}


def main() -> int:
    v1_manifest = json.loads((V1_ROOT / "MANIFEST.json").read_text(encoding="utf-8"))
    cfg_dir = V2_ROOT / "configs"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    target_year = 2022

    manifest_rivers: Dict[str, Any] = {}
    for rid in EXECUTION_ORDER:
        ov = RIVER_OVERRIDES[rid]
        v1_cfg_path = V1_ROOT / "configs" / f"{rid}.yaml"
        raw = yaml.safe_load(v1_cfg_path.read_text(encoding="utf-8"))

        # Update year_defaults with river-specific low-flow window & exclude_months
        yd = raw.setdefault("year_defaults", {})
        yd["season_start_mm_dd"] = ov["season_start_mm_dd"]
        yd["season_end_mm_dd"] = ov["season_end_mm_dd"]
        yd["max_cloud_cover_pct"] = float(ov["max_cloud_cover_pct"])
        if ov["exclude_months"]:
            yd["exclude_months"] = list(ov["exclude_months"])
        else:
            yd.pop("exclude_months", None)

        out_yaml = cfg_dir / f"{rid}.yaml"
        header = (
            f"# Global v2 RiverConfig for {raw['river']['name']} (target year {target_year})\n"
            f"# Base SWORD v17c regimes inherited from experiments/global_v1_full_rivers/configs/{rid}.yaml\n"
            f"# River-specific tuning documented in experiments/global_v2_full_rivers/CONFIG_DECISIONS_LOG.md\n"
        )
        out_yaml.write_text(header + yaml.safe_dump(raw, sort_keys=False, allow_unicode=True), encoding="utf-8")

        # Validate strictly with live river_analysis loader
        loaded = load_river_config(str(out_yaml))
        w_start, w_end = compute_season_window(
            target_year, loaded.year_defaults.season_start_mm_dd, loaded.year_defaults.season_end_mm_dd
        )
        eff_segments = split_date_window_excluding_months(
            w_start, w_end, loaded.year_defaults.exclude_months
        )

        v1_meta = v1_manifest["rivers"][rid]
        cli_args = {
            "source_mode": "nogee_stac",
            "year": target_year,
            "target_resolution_m": float(ov["target_resolution_m"]),
            "min_area_ha": float(ov["min_area_ha"]),
            "use_dem_barrier": True,
            "relief_mode": "hand",
            "barrier_relief_m": float(ov["barrier_relief_m"]),
            "tile_length_km": float(ov["tile_length_km"]),
            "overlap_km": float(ov["overlap_km"]),
            "corridor_chunk_km": float(ov["corridor_chunk_km"]),
            "max_dates": int(ov["max_dates"]),
            "early_stop_coverage_pct": float(ov["early_stop_coverage_pct"]),
            "min_scenes_early_stop": int(ov["min_scenes_early_stop"]),
            "raster_storage_mode": "stream_cleanup",
            "write_intermediate_layers": True,
            "metric_crs_mode": "dynamic_utm",
            "max_tile_workers": int(ov["max_tile_workers"]),
            "max_workers": int(ov["max_workers"]),
            "max_chunk_workers": int(ov["max_chunk_workers"]),
            "gdal_cachemax_mb": 1024,
        }

        manifest_rivers[rid] = {
            "river_id": rid,
            "name": v1_meta["name"],
            "continent": v1_meta["continent"],
            "geod_km": v1_meta["geod_km"],
            "sword_p50_width_m": v1_meta["p50_width_m"],
            "sword_p95_width_m": v1_meta["p95_width_m"],
            "tiles_50km": v1_meta["tiles_50km"],
            "execution_rank": EXECUTION_ORDER.index(rid) + 1,
            "config_yaml": f"experiments/global_v2_full_rivers/configs/{rid}.yaml",
            "v1_config_yaml": f"experiments/global_v1_full_rivers/configs/{rid}.yaml",
            "raw_season_window": [ov["season_start_mm_dd"], ov["season_end_mm_dd"]],
            "exclude_months": list(ov["exclude_months"]),
            "effective_date_segments_2022": [list(seg) for seg in eff_segments],
            "max_cloud_cover_pct": float(ov["max_cloud_cover_pct"]),
            "min_channel_clearance_m": float(loaded.spatial_filters.min_channel_clearance_m),
            "extraction_params": cli_args,
            "rationale": ov["rationale"],
            "expected_outputs": {
                "gpkg": f"outputs/global_v2/{rid}/{target_year}/{rid}_{target_year}_v2.gpkg",
                "meta_json": f"outputs/global_v2/{rid}/{target_year}/{rid}_{target_year}_meta.json",
                "tiles_dir": f"outputs/global_v2/{rid}/{target_year}/tiles",
                "intermediate_policy": (
                    "Retain all 9-Step intermediate GPKG layers plus per-tile "
                    "*_nogee_stats.json, *_nogee_config.csv, *_nogee_polys.geojson, "
                    "and chunks/chunk_*.json checkpoints (only transient raw GeoTIFFs removed)."
                ),
            },
        }
        print(
            f"[VALID] {rid:12s} | res={ov['target_resolution_m']:4.1f}m | "
            f"min_area={ov['min_area_ha']:.1f}ha | HAND={ov['barrier_relief_m']:.0f}m | "
            f"window={ov['season_start_mm_dd']}..{ov['season_end_mm_dd']} excl={ov['exclude_months']} "
            f"-> {eff_segments}"
        )

    manifest = {
        "experiment_id": "global_v2_full_rivers",
        "target_year": target_year,
        "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "hardware_profile_json": "experiments/hardware_profile.json",
        "config_decisions_log": "experiments/global_v2_full_rivers/CONFIG_DECISIONS_LOG.md",
        "runner_script": "experiments/global_v2_full_rivers/scripts/run_global_v2.py",
        "output_root": "outputs/global_v2",
        "v1_preserved_root": "outputs/global_v1",
        "source_dataset": v1_manifest["source_dataset"],
        "total_rivers": len(EXECUTION_ORDER),
        "total_geodesic_km": v1_manifest["total_geodesic_km"],
        "total_estimated_50km_tiles": v1_manifest["total_estimated_50km_tiles"],
        "execution_order": EXECUTION_ORDER,
        "rivers": manifest_rivers,
    }
    manifest_path = V2_ROOT / "run_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nWrote {manifest_path} ({len(manifest_rivers)} rivers validated).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
