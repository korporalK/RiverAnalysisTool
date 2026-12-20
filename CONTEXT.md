# RiverAnalysisTool

Domain glossary for river bankline extraction, historical channel migration kinematics, and probabilistic river forecasting.

## Language

### Extraction Geometry

**Guide Polyline**:
A user-supplied upstream-to-downstream centerline approximation defining the reach extent for extraction.
_Avoid_: Axis, guide_line, trackline

**Corridor**:
The lateral buffer polygon centered on the Guide Polyline bounding all image ingestion, terrain constraints, and extraction topology.
_Avoid_: AOI box, tile window

**Channel Polygon**:
A cleaned polygon of the river's surface water from a seasonal median satellite composite (not hydraulic bankfull stage or bare-bar active channel). Small mid-channel sandbars and noise holes (`<= max_island_area_m2`) are filled, while larger islands stay as interior holes.
_Avoid_: Bankfull polygon, water mask, blob

**Bankline**:
A continuous, simple polyline tracing the **outer** left or right wetted edge of a Channel Polygon in upstream-to-downstream flow order (following the fluvial right-hand rule), ignoring interior island shorelines.
_Avoid_: Bankfull line, edge line, shoreline, bank boundary

**Medial Centerline**:
A continuous, simple polyline running equidistantly between paired Left and Right Banklines with zero cross-bank intersections.
_Avoid_: Skeleton, thalweg line

**Negative Control**:
A user-supplied exclusion polygon masking off-channel lakes, canals, reservoirs, or aquaculture ponds before extraction.
_Avoid_: Mask-out polygon, hole override

### Kinematics & Change

**Epoch**:
A river observation snapshot—typically one seasonal median composite labeled by year (e.g., `2020`, with `Date` recording the median scene acquisition date or effective season-window midpoint fallback) or a single sub-annual survey date—pairing Left and Right Banklines.
_Avoid_: Layer date, timestamp bin

**Baseline**:
A smooth, width-scaled reference polyline offset from the river corridor from which orthogonal measurement rays originate.
_Avoid_: Reference datum, anchor line

**Transect**:
An ordered, non-crossing measurement line cast orthogonal to the Baseline across the multi-epoch Banklines, indexed upstream-to-downstream by `TransectID` and `Station_m`.
_Avoid_: Cross-section, profile ray

**Survey Date**:
The canonical `Date` attribute recording when a Bankline was observed or imaged.
_Avoid_: `DSAS_date`, `Year_str`

**Positional Uncertainty**:
The canonical `Uncy_m` attribute measuring bankline mapping uncertainty in meters for a Survey Date.
_Avoid_: `DSAS_uncy`, error bar

**Level of Detection (`LoD`)**:
The minimum physical migration displacement exceeding combined positional uncertainty between two Epochs, defined as $\sqrt{u_1^2 + u_2^2}$.
_Avoid_: Noise floor, static threshold

### Morphodynamics & Forecasting

**Bank-to-Bank Wetted Width (`Normal_Wetted_Width_m`)**:
The perpendicular distance between the outer Left and Right Banklines at a Transect, measured straight across the contemporary centerline (not along an angled transect ray). It reflects the seasonal median-composite wetted envelope including enclosed mid-channel bars and islands—it is **not** hydraulic bankfull width (Leopold et al., 1964; Williams, 1978) and **not** island-excluded effective flow width (Yamazaki et al., 2014).
_Avoid_: Bankfull width, effective width, apparent width, oblique width

**Effective Width** *(reference distinction — not currently output)*:
Total water-surface width actively conveying flow with enclosed mid-channel islands and bars subtracted (Yamazaki et al., 2014).

**Bankfull Width** *(reference distinction — not currently output)*:
Channel width when water fills the channel to top-of-bank just before spilling onto the active floodplain. Requires topographic or field indicators rather than optical water masks alone (Leopold et al., 1964; Williams, 1978).

**Fluvial Regime**:
The physical process class (e.g., bend migration, widening, symmetrical narrowing, stable channel) assigned per Transect over an interval after screening against `LoD`.
_Avoid_: Land cover change, erosion class

**Migration Forecast**:
Projected future Left/Right Banklines, Medial Centerlines, and Channel Polygons for a target horizon predicted via coupled Centerline + Log-Width ($C \pm W/2$) dynamics.
_Avoid_: Uncoupled bank extrapolation

**Setback Corridor**:
The calibrated anisotropic uncertainty envelope (68% and 95% confidence bounds) enclosing future channel migration risk zones.
_Avoid_: Uniform buffer, static hazard band
