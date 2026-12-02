# Global Version 1 (20 m) — Failure & Limitation Taxonomy

This taxonomy classifies every failure, coverage-gap, width-inflation, and runtime resilience mode observed across the 10-river global Version 1 benchmark (`34,201.31 km`, `764` 50 km tiles, `20 m` Sentinel-2 STAC + Copernicus GLO-30 HAND DEM, `2022`), citing verified per-river and 50 km reach measurements from `analysis/global_v1_summary.csv` and `analysis/global_v1_50km_reaches.csv`.

---

## 1. Geomorphic & Extraction Failure Modes

### Mode A — Narrow Headwater / Sub-Pixel Truncation (`< 3–4 px` at 20 m)
- **Mechanism:** At `20 m` pixel resolution (`400 m²/px`), channels narrower than `40–80 m` (`2–4` mixed pixels) fall below the `min_area_ha = 1.5` (`15,000 m²`) connected-component filter and `Step 2` reach-span continuity filter. `Step 5` drops the disconnected headwater fragments, shifting the extracted bankline origin downstream.
- **Verified Evidence:**
  - `murray` (`0–1018 km`): `hw_trunc = 1018.0 km` (`cov = 48.2%`), narrow semi-arid upper Murray (`SW = 63–80 m`); `murray [950–1000 km]` had `S1 = 4.81 km² -> S2 = 2.12 km² -> Env = 0.00 km²`.
  - `nile` (`0–870.5 km`): `hw_trunc = 870.5 km` (`cov = 83.7%`), narrow Kagera / Victoria Nile headwaters.
  - `amazon` (`0–301.5 km`): `hw_trunc = 301.5 km` (`cov = 80.3%`), narrow Andean headwaters.
  - `loire` (`0–181.5 km`): `hw_trunc = 181.5 km` (`cov = 67.1%`); `loire [0–50 km]` had `S1 = 4.11 km² -> S2 = 2.78 km² -> Env = 0.00 km²` (`SW = 42–171 m`).
  - `mississippi` (`0–91.0 km`): `hw_trunc = 91.0 km` (`cov = 92.2%`); `mississippi [0–50 km]` had `S1 = 2.52 km² -> S2 = 0.23 km² -> Env = 0.00 km²` (`SW = 36–42 m`).
  - `ganga` (`0–40.0 km`): `hw_trunc = 40.0 km`; `ganga [0–50 km]` had `S1 = 0.03 km² -> S2 = 0.03 km²` (`SW = 63–75 m`, Himalayan gorge shadow/snow).
- **V2 Remediation:** Run `10 m` (or `5 m` Planet/S2 super-resolved) tiles selectively where SWORD `width_m < 100 m`, and lower `min_area_ha` in headwater regimes.

### Mode B — Braided Barbelt & Anabranching Floodplain Enclosing
- **Mechanism:** V1's `Step 3/4` morphological closing and `Step 5` channel-envelope bridge-building enclose mid-channel sandbars, vegetated islands, and parallel anabranches into a single bankfull corridor polygon. While topologically clean, `LB–RB` bankfull width exceeds SWORD's single-thread/active-water width by `2×` on mega-braided and anabranching systems.
- **Verified Evidence:**
  - `amazon` (`n = 8,638` covered `lakeflag = 0` stations): `SW P50 = 2,216.0 m` vs `Step2 = 4,474.1 m` (`95.4%`) vs `Bankfull = 4,468.9 m` (`99.0%`, `bias = +1,978.2 m`, `islands = 7,231`, `area = 41,058.8 km²`). Worst `5900–5950 km` (`4,195.0%` near Amazon delta/estuary mouth).
  - `ganga [1750–1800 km]`: `S1 = 68.81 km²`, `S2 = 68.30 km²`, `Env = 140.49 km²` (`2.06×` S2 water area; `SW = 1,683–2,555 m`), driving overall `ganga` `Bankfull bias = +107.2 m` (`53.8%`).
  - `brahmaputra` (`n = 5,241`): `SW P50 = 234.0 m` vs `Step2 = 412.1 m` (`34.9%`) vs `Bankfull = 259.9 m` (`53.6%`, `bias = +65.0 m`); worst `2700–2750 km` (`247.1%` Jamuna braidplain).
  - `danube [1450–1500 km]`: `S1 = 28.35 km²`, `S2 = 28.26 km²`, `Env = 37.89 km²` (`1.34×` S2 area; `80.1%` worst Danube reach due to side-channel/oxbow inclusion).
- **Note:** On single-thread alluvial rivers, V1 Bankfull **improves** upon raw Step 2 open-water width by bridging minor bars/noise: `danube` (`17.0%` vs `23.3%`), `po` (`22.6%` vs `36.6%`), `mississippi` (`24.7%` vs `28.5%`), `loire` (`39.0%` vs `56.7%`).

### Mode C — Lateral Channel Migration & Sandbar Holes vs Static SWORD Centerline
- **Mechanism:** Static SWORD v17c centerlines (derived from 2015–2020 Landsat) can lie `> 25 m` outside the 2022 active channel in rapidly migrating rivers, or fall on mid-channel sandbars (`Annual_River_Polygons` interior holes).
- **Verified Evidence (`ganga` forensic, `task-766` & `task-807`):**
  - All 16 alluvial `< 50%` coverage reaches (`300–1850 km`) contained `10.6–60.0 km²` of Step 2 water and `17.8–80.5 km²` of Step 5 envelope.
  - Separating `in_wetted_channel_pct` (`64.32%`) from hole-filled `Step5` corridor coverage (`66.85%`) proved `2.53%` was mid-channel island holes and `30.6%` (`798.5 km`) was lateral braided channel migration (`clOff P50 = 107.2 m` on Ganga; `268.2 m` on Amazon).

### Mode D — Reservoir / Dam Embayment & Estuarine Widening
- **Mechanism:** Even when filtering to `lakeflag == 0` in SWORD, reaches immediately adjacent to mega-dams or tidal mouths pull in inundated tributary embayments within `corridor_half_width_m`.
- **Verified Evidence:**
  - `yangtze [2950–3000 km]` (`572.2%` worst reach, Three Gorges Dam reservoir / tributary embayment).
  - `nile [2900–2950 km]` (`543.4%` worst reach, Sudd wetland / overflow).
  - `amazon [5900–5950 km]` (`4,195.0%` worst reach, delta distributary mouth).

---

## 2. Five Generalizable Engineering Fixes Verified Live During Global V1

1. **GDAL `/vsicurl/` Total-Transfer Timeout Fix (`5fa5a0c`, `src/river_analysis/_stac_ingest.py:238-251`):**
   - *Bug:* `GDAL_HTTP_TIMEOUT=30` (libcurl `CURLOPT_TIMEOUT` total-transfer cap) aborted active 1.5–4.6 MB S2 COG reads at 30,015 ms on a ~400–540 KB/s link, causing an infinite `response_code=206` retry loop with 0 completed tiles.
   - *Fix:* `GDAL_HTTP_TIMEOUT=180`, `GDAL_HTTP_LOW_SPEED_LIMIT=1024`, `GDAL_HTTP_LOW_SPEED_TIME=30`, `GDAL_HTTP_MERGE_CONSECUTIVE_RANGES=YES`, `GDAL_HTTP_MULTIPLEX=NO`, `CPL_VSIL_CURL_CHUNK_SIZE=262144`, plus `target_resolution_m=20.0` (native `B11`/`SCL` + `5490x5490` S2 overviews) and `min_scenes_early_stop=1`. Result: `764/764` tiles completed with `0` timeout hangs.
2. **`auto_vsicurl` Path Resolution Guard (`3cc40e7`, `src/river_analysis/extraction.py:1240-1261`):**
   - *Bug:* `cfg.resolve_path("auto_vsicurl")` mangled the sentinel keyword into `<repo_root>/auto_vsicurl` when `dem_path=None`.
   - *Fix:* Bypass `cfg.resolve_path(...)` for `auto_vsicurl` and remote/virtual prefixes (`/vsimem/`, `/vsicurl/`, `http(s)://`), routing `auto_vsicurl` to `build_copernicus_vsicurl_vrt`.
3. **Remote Copernicus DEM Retry & Safe Barrier Union (`c76ead3` & `5da255b`, `src/river_analysis/_terrain.py:136-146, 370-445, 825-895`):**
   - *Bugs:* Unretried `ReadAsArray` failed on transient truncated `/vsicurl/` reads (`IReadBlock failed` on `mississippi`), and `unary_union(barrier_geoms)` threw `GEOSException: TopologyException` on polygonized slivers (`brahmaputra` Chunk 3).
   - *Fixes:* `_read_dem_window_with_retry` (4 attempts, exponential backoff, `VSICurlClearCache()`, fresh `gdal.Open` reopen) + `_safe_union_polygons` (`make_valid`, `buffer(0)`, `set_precision` grid fallback). Verified live on `mississippi` and `brahmaputra`.
4. **Local-Window Side-Matched Seam Crossing Repair (`96818d0`, `src/river_analysis/_polygon_engine.py:4656-4779`):**
   - *Bug:* `splice_corridor_chunks` passed `lb_raw=None, rb_raw=None` to `enforce_non_crossing_banks` (leaving `brahmaputra` `1939.92/1979.67 km` crossing), and global `offset_curve` on 6,894 km `nile` self-intersected at tight bends (`866.74 km`, `2896.50 km`).
   - *Fix:* `_repair_crossings_with_local_guide` using `shapely.dwithin` (`O(N log N)`), local `±1.5 km` `guide_line` substrings, side-matching (`d_direct` vs `d_swap`), and `merge_gap_m` escalation up to `45 km`. Eliminated all crossings (`cross == 0` on all 10 rivers).
5. **Atomic Per-Chunk WKB Disk Checkpointing (`3216e6c`, `src/river_analysis/extraction.py:1155-1193, 1344-1399`):**
   - *Need:* Mega-corridors (`amazon`, `nile`, `brahmaputra`, `yangtze` — 4–7 chunks each) take 2–14 hours to assemble; process restarts previously restarted at Chunk 1.
   - *Fix:* Atomic `.tmp.<pid>` + `os.replace` WKB hex JSON checkpoints at `<tiles_dir>/chunks/chunk_<idx>.json` with parameter fingerprinting, enabling `<1s` resume per completed chunk.
