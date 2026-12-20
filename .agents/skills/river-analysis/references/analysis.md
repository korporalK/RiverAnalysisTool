# Part 2 — Bank Change, Custom Periods, Morphometrics & Dynamics (Tools 2.1–2.4)

All Part 2 tools require a Projected Coordinate System (PCS); `EPSG:3857` (Web Mercator) inputs are automatically reprojected to local UTM via `DynamicUTMTransformer` (`Scale_Correction_k = 1.0`).

## Tool 2.1 — River Bank Change Analysis (`change`)

CLI: `river-analysis change` | Python: `river_analysis.analyze_bank_change(...)` | ArcGIS Pro: `2.1 River Bank Change Analysis`

Generates a width-scaled smoothed baseline, orthogonal transects, bankline intersection points, and transect change statistics (`NBM`, `EPR`, `LRR`, `LRR_R2`, `WLR`, `WLR_R2`, `WLR_SE`, `Width_<epoch>_m`, `Mean_Width_m`, `Station_m`, `Mean_Uncy_m`).

| CLI Flag | Python kwarg | Default | Notes |
| :--- | :--- | :--- | :--- |
| `--left-bank` *(req)* | `left_bank` | — | Multi-year Left Bank vector path (e.g. `river.gpkg/Annual_Left_Banks`) |
| `--right-bank` *(req)* | `right_bank` | — | Multi-year Right Bank vector path |
| `--date-field` | `date_field` | `Date` | Date or year attribute field |
| `--spacing` | `transect_spacing` | `100.0` | Numeric meters or linear unit string (e.g. `"100 Meters"`) |
| `--out-transects` *(req)* | `out_transects` | — | Output transects path (`.gpkg/layer`, `.gdb/layer`, `.shp`) |
| `--out-baseline` | `out_baseline` | `None` | Output smoothed baseline path |
| `--out-intersects` | `out_intersects` | `None` | Output bank-transect intersection points path (required by Tools 2.2, 2.3, 3.1) |

Key Python kwargs: `offset_w_mult=1.35`, `baseline_smooth_w_mult=4.0`, `length_w_p95_mult=1.45`, `transect_smooth_w_mult=15.0`, `default_uncy_m=10.0`, `auto_orient_banks=True`, `multi_hit_policy="continuity"`, `epoch_pair_tolerance_days=30`.

```bash
river-analysis change \
  --left-bank outputs/river.gpkg/Annual_Left_Banks \
  --right-bank outputs/river.gpkg/Annual_Right_Banks \
  --spacing 100.0 \
  --out-transects outputs/river.gpkg/transects \
  --out-baseline outputs/river.gpkg/baseline \
  --out-intersects outputs/river.gpkg/intersects
```

## Tool 2.2 — Custom Period Change Calculator (`custom-period`)

CLI: `river-analysis custom-period` | Python: `river_analysis.calculate_custom_period_change(...)` | ArcGIS Pro: `2.2 Custom Period Change Calculator`

Appends `NBM_<y1>_<y2>_{L,R}_m`, `EPR_<y1>_<y2>_{L,R}_m_yr`, `LoD_<y1>_<y2>_m`, and `EPR_<y1>_<y2>_unc_m_yr` to `transects` (in-place unless `--out-transects` is given).

| CLI Flag | Python kwarg | Default | Notes |
| :--- | :--- | :--- | :--- |
| `--transects` *(req)* | `transects` | — | Transects layer from Tool 2.1 |
| `--intersects` *(req)* | `intersects` | — | Intersects layer from Tool 2.1 |
| `--baseline` *(req)* | `baseline` | — | Baseline layer from Tool 2.1 |
| `--date-field` | `date_field` | `Date` | Date field in `intersects` |
| `--period-mode` | `period_mode` | `All Possible Pairwise Combinations` | Accepts `consecutive`, `to_recent`, `all_pairwise`, or full ArcGIS label |
| `--period` | `period_combinations` | `None` | Repeatable explicit `start:end` pair (e.g. `--period 2020:2024 --period 2022:2024`) |
| `--out-transects` | `out_transects` | `None` | Optional output path; omits to update `--transects` in place |

## Tool 2.3 — Bankline Morphometrics & Kinematics (`morphometrics`)

CLI: `river-analysis morphometrics` | Python: `river_analysis.compute_morphometrics(...)` | ArcGIS Pro: `2.3 Bankline Morphometrics & Kinematics`

Appends all **29 canonical morphodynamic & kinematic fields** (`MORPHOMETRIC_FIELDS`) plus `Normal_Wetted_Width_m` (orthogonal bank-to-bank wetted width including enclosed mid-channel islands/bars; **not** hydraulic bankfull width [Leopold et al., 1964; Williams, 1978] and **not** island-excluded effective flow width [Yamazaki et al., 2014]):

- **Kinematics & Geometry (5):** `C_curr_m`, `W_curr_m`, `Vel_C_m_yr`, `Accel_C_m_yr2`, `Vel_W_m_yr`
- **Curvature & Hydrodynamics (5):** `Curv_Center_1_m`, `Radius_Rc_m`, `Hickin_Rc_W`, `Curv_LB_1_m`, `Curv_RB_1_m`
- **Upstream Momentum Lags & Gradient (6):** `Curv_Lag_Up1`..`Curv_Lag_Up5`, `Curv_Grad`
- **Bend Planform & Geometry (5):** `Sinuosity_Local`, `Deflect_Angle_deg`, `Bend_Rel_Pos`, `Norm_Width`, `Asymmetry_Ratio`
- **Cutoff & Neck Proximity (2):** `Neck_Dist_m`, `Neck_Width_Ratio`
- **Temporal & Spatial Variance / Regression (6):** `Disp_Volatility`, `Historical_LRR_R2`, `Spatial_Var_Disp`, `WLR_C_m_yr`, `WLR_C_R2`, `Scale_Correction_k`

> `Accel_C_m_yr2` and `Historical_LRR_R2` are `None`/`NaN` when fewer than 3 survey epochs exist.

CLI flags: `--transects` *(req)*, `--intersects` *(req)*, `--baseline`, `--date-field` (`Date`), `--out-transects`.

## Tool 2.4 — Fluvial Regime & Channel Dynamics (`dynamics`)

CLI: `river-analysis dynamics` | Python: `river_analysis.classify_channel_dynamics(...)` | ArcGIS Pro: `2.4 Fluvial Regime & Channel Dynamics`

Classifies fluvial regimes, stability hazards, and planform mechanisms per period using width- and time-normalized physics and physical Level of Detection (`LoD = hypot(uncy_1, uncy_2)`). Active narrowing (`width_change < 0`) is excluded from erosion-hazard points.

| CLI Flag | Python kwarg | Default | Notes |
| :--- | :--- | :--- | :--- |
| `--transects` *(req)* | `transects` | — | Transects layer with `NBM_<period>_{L,R}_m` fields (from Tool 2.2) |
| `--period-mode` | `period_mode` | `All Available NBM Periods (from layer)` | Period selection mode |
| `--out-transects` | `out_transects` | `None` | Optional output path; omits to update in place |

Python-only kwargs: `intersects`, `date_field="Date"`, `period_combinations`, `dynamics_config` (overrides keys in `DEFAULT_DYNAMICS_CONFIG`, e.g. `default_uncy_m`, `lod_m`, `hickin_lower`, `hickin_upper`, `neck_critical`).
