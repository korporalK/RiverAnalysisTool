# RiverAnalysisTool

Domain glossary for the unified 3-part fluvial geomorphology platform covering bankline extraction, historical channel migration kinematics, and probabilistic river forecasting.

## Language

### Extraction Geometry

**Guide Polyline**:
A user-supplied upstream-to-downstream centerline approximation defining the reach extent for extraction.
_Avoid_: Axis, guide_line, trackline

**Corridor**:
The lateral buffer polygon centered on the Guide Polyline bounding all image ingestion, terrain constraints, and extraction topology.
_Avoid_: AOI box, tile window

**Channel Polygon**:
A clean polygon representing active surface water in one Epoch with small noise filled and large permanent islands preserved as interior holes.
_Avoid_: Water mask, blob

**Bankline**:
A continuous, simple polyline tracing either the left or right wetted edge of a Channel Polygon in upstream-to-downstream flow order (following the fluvial right-hand rule).
_Avoid_: Edge line, shoreline, bank boundary

**Medial Centerline**:
A continuous, simple polyline running equidistantly between paired Left and Right Banklines with zero cross-bank intersections.
_Avoid_: Skeleton, thalweg line

**Negative Control**:
A user-supplied exclusion polygon masking off-channel lakes, canals, reservoirs, or aquaculture ponds before extraction.
_Avoid_: Mask-out polygon, hole override

### Kinematics & Change

**Epoch**:
A distinct river observation date (integer year or sub-annual survey date) pairing Left and Right Banklines into a synchronous channel snapshot.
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

**Normal Width (`Normal_Width_m`)**:
The perpendicular river channel width at a Transect orthogonal to the contemporary centerline rather than along the raw transect ray.
_Avoid_: Apparent width, oblique width

**Fluvial Regime**:
The physical process class (e.g., bend migration, widening, symmetrical narrowing, stable channel) assigned per Transect over an interval after screening against `LoD`.
_Avoid_: Land cover change, erosion class

**Migration Forecast**:
Projected future Left/Right Banklines, Medial Centerlines, and Channel Polygons for a target horizon predicted via coupled Centerline + Log-Width ($C \pm W/2$) dynamics.
_Avoid_: Uncoupled bank extrapolation

**Setback Corridor**:
The calibrated anisotropic uncertainty envelope (68% and 95% confidence bounds) enclosing future channel migration risk zones.
_Avoid_: Uniform buffer, static hazard band
