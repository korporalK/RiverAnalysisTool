# Part 2 — Bank Change, Custom Periods, Morphometrics, Dynamics & Planform Budgets (Tools 2.1–2.5)

All Part 2 tools run in metric coordinates; `EPSG:3857` (Web Mercator) and geographic (`EPSG:4326`) inputs are automatically reprojected internally to a local metric corridor CRS (switching to `corridor_tmerc` beyond 6.5° longitude span) with true local `Scale_Correction_k` applied to distances, widths, radii, rates, and polygon areas.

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
| `--min-dates` | `min_dates` | `2` | Minimum valid epoch dates required per bank regression |
| `--default-uncy-m` | `default_uncy_m` | `10.0` | Fallback positional uncertainty (m) when `Uncy_m` is absent |
| `--auto-orient-banks/--no-auto-orient-banks` | `auto_orient_banks` | `True` | Auto-orient banks upstream-to-downstream |
| `--multi-hit-policy` | `multi_hit_policy` | `continuity` | Crossing rule: `continuity` or `outer_envelope` |
| `--epoch-pair-tolerance-days` | `epoch_pair_tolerance_days` | `30` | Maximum day offset for pairing Left and Right bank epochs |

Key Python kwargs: `offset_w_mult=1.35`, `baseline_smooth_w_mult=4.0`, `length_w_p95_mult=1.45`, `transect_smooth_w_mult=15.0`. Also emits `TheilSen_{L,R}_m_yr`, `SCE_{L,R}_m`, and Newey-West `WLR_{L,R}_HAC_SE`.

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
| `--multi-hit-policy` | `multi_hit_policy` | `continuity` | Crossing rule: `continuity` or `outer_envelope` |
| `--default-uncy-m` | `default_uncy_m` | `10.0` | Fallback positional uncertainty (m) |
| `--epoch-pair-tolerance-days` | `epoch_pair_tolerance_days` | `30` | Maximum day offset for pairing L/R epochs |
| `--lod-multiplier` | `lod_multiplier` | `1.0` | Multiplier applied to LoD significance thresholds |

> Format column limits (pre-validated before mutating input layers): All-Pairwise outputs exceed Shapefile (~250 field) and GeoPackage (~1,950 field) limits quickly when many epochs are supplied (e.g., >=27 epochs in GPKG). Use `Consecutive` or `Custom` periods for long multi-decade records.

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

CLI flags: `--transects` *(req)*, `--intersects` *(req)*, `--baseline`, `--date-field` (`Date`), `--out-transects`, `--left-banks`, `--right-banks`, `--epoch-pair-tolerance-days`. Extra emitted fields include `Normal_Wetted_Width_m`, `Accel_Speed_m_yr2`, `Cross_Bank_Flag`, and `Reach_Planform_Hint`.

## Tool 2.4 — Fluvial Regime & Channel Dynamics (`dynamics`)

CLI: `river-analysis dynamics` | Python: `river_analysis.classify_channel_dynamics(...)` | ArcGIS Pro: `2.4 Fluvial Regime & Channel Dynamics`

Classifies fluvial regimes, stability hazards, and planform mechanisms per period using width- and time-normalized physics and physical Level of Detection (`LoD = hypot(uncy_1, uncy_2)`). Active narrowing (`width_change < 0`) is excluded from erosion-hazard points.

| CLI Flag | Python kwarg | Default | Notes |
| :--- | :--- | :--- | :--- |
| `--transects` *(req)* | `transects` | — | Transects layer with `NBM_<period>_{L,R}_m` fields (from Tool 2.2) |
| `--period-mode` | `period_mode` | `All Available NBM Periods (from layer)` | Period selection mode |
| `--period` | `period_combinations` | `None` | Repeatable explicit `start:end` pair |
| `--intersects` | `intersects` | `None` | Optional intersection points for physical LoD uncertainty |
| `--date-field` | `date_field` | `Date` | Date field in `--intersects` |
| `--out-transects` | `out_transects` | `None` | Optional output path; omits to update in place |

Python-only kwarg: `dynamics_config` (overrides keys in `DEFAULT_DYNAMICS_CONFIG`). Honest planform labels include `Critical Meander Cut-off Geometry (Elevated Cut-off Potential)`, `Chute-Prone Bend Widening (Overbank Channeling Indicator)`, `Tight Bend Retardation (High-Curvature Active Bend)`, and `Planform Quasi-Equilibrium`.

## Tool 2.5 — Planform Budget & Braiding Analyzer (`planform-budget`)

CLI: `river-analysis planform-budget` | Python: `river_analysis.analyze_planform_budget(...)` | ArcGIS Pro: `2.5 Planform Budget & Braiding Analyzer`

Polygon-first planform mass-balance budget directly from multi-epoch wetted river channel polygons with true local areal and linear scale correction: envelope, wetted, and island areas, island-excluded effective width (Yamazaki et al., 2014), Egozi & Ashmore braiding intensity, erosion/accretion/reworked area budgets, lateral mobility, annual turnover rate, and `lod_m` morphological-opening sliver filtering.

| CLI Flag | Python kwarg | Default | Notes |
| :--- | :--- | :--- | :--- |
| `--polygons` *(req)* | `river_polygons` | — | Multi-epoch wetted river polygon layer |
| `--date-field` | `date_field` | `Date` | Date or year attribute field |
| `--period-mode` | `period_mode` | `Consecutive` | `Consecutive`, `To Recent`, `All Pairwise`, or `Custom` |
| `--period` | `period_combinations` | `None` | Repeatable explicit `start:end` pair |
| `--centerlines` | `centerlines` | `None` | Optional multi-epoch centerlines for length/sinuosity |
| `--reach-segments` | `reach_segments` | `None` | Optional reach polygons for sub-reach budgets |
| `--lod-m` | `lod_m` | `15.0` | Morphological-opening sliver filter size (m) |
| `--out-budget-table` | `out_budget_table` | `None` | Optional output `.gpkg`/`.gdb` table path |
| `--out-change-polygons` | `out_change_polygons` | `None` | Optional output change polygon layer path |
| `--out-csv` | `out_csv_path` | `None` | Optional output CSV path |
