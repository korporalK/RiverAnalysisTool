# Unified Fluvial Geomorphic Architecture: Complete Toolbox & Production Pipeline Specification

> **Status:** Unified Baseline Specification (Zero-Divergence Contract)  
> **Target Systems:** `RiverAnalysisTools.pyt` (Tool 0), `scripts/RiverBodyExtractor.py`, `scripts/export_intermediate_layers.py`  
> **Governing Standards:** Four Universal Fluvial Pillars + Pekel Occurrence Standard + Non-Crossing Topology Guarantee  
> **Date:** September 2026

---

## 1. Executive Summary & Convergence Rationale

### 1.1 The Divergence Problem
During rapid research and development on the 2,010 km Ganga river system, major spatial geometry breakthroughs were achieved and proven in `scripts/export_intermediate_layers.py`:
- Eliminating bedrock gorge severing via **Pillar 1 (3D Topographic Barrier)**.
- Eliminating narrow artificial canal ingestion via **Pillar 2 (Hydraulic Geometry Gatekeeper)**.
- Protecting the mainstem flowline via **Pillar 3 (Mainstem Energy Axis Invariant)**.
- Eliminating canal stubs and straight chords via **Pillar 4 (Root-Snapping Departure Invariant)**.

However, the generic ArcGIS Pro toolbox tool (`RiverBodyExtractor.py` and `RiverAnalysisTools.pyt`) lagged behind, retaining:
1. **Mock Scaffolding**: Synthetic modulo buffer arithmetic (`guide.buffer(120 + (year % 5) * 15)`) when imagery was missing, and a monthly worker returning `np.zeros`.
2. **Hidden Failures**: Missing `import pyproj` at the top of `RiverBodyExtractor.py`, causing the DEM 3D Barrier to silently fail into `mountain_barrier = None`.
3. **Parameter Discrepancies**: Disagreeing bridge widths (60 m vs. 70 m), corridor split search widths (8,000 m vs. 15,000 m), and unexposed DEM parameters in `.pyt`.
4. **Physical Inaccuracy**: Annual unweighted logical OR (`MAXIMUM` mosaic) equating peak flood overbank spills to the "annual bankfull" channel.

### 1.2 The Unified Contract
This document defines the **single canonical architecture** for automated river bankline extraction. Both the production intermediate generator (`export_intermediate_layers.py`) and the ArcGIS Pro Toolbox (`RiverBodyExtractor.py` / `RiverAnalysisTools.pyt`) adhere to the exact same 9-phase sequence, identical physical laws, identical parameters, and identical topological invariants.

---

## 2. The Four Universal Fluvial Pillars

```mermaid
flowchart TD
    subgraph P1["Pillar 1: 3D Topographic Barrier Law"]
        DEM["DEM Terrain Surface (GLO-30 / Local)"] --> RELIEF["Relative Relief Calculation Delta Z = Z_surface - Z_thalweg"]
        RELIEF --> BARRIER{"Delta Z >= 30m?"}
        BARRIER -- Yes --> ROCK["Impassable Bedrock Ridge (Pruning & Bridging Strictly Rejected)"]
        BARRIER -- No --> FLOOD["Active Fluvial Corridor"]
    end

    subgraph P2["Pillar 2: Hydraulic Geometry Gatekeeper"]
        POLY["Candidate Secondary Water Polygon"] --> HYDR["Compute Net Characteristic Width: W_net = (2 * Area / Perimeter) - 2 * W_buffer"]
        HYDR --> GATE{"W_net >= 75.0m AND Dist_Guide <= 2000.0m?"}
        GATE -- False --> DROP["EXCLUDE AT SOURCE (Canals, Agricultural Ditches, Road Ponds)"]
        GATE -- True --> KEEP["Admit to Primary Corridor Welding"]
    end

    subgraph P3["Pillar 3: Mainstem Energy Axis Invariant"]
        CHORD["Candidate Cut Chord between (P_i, P_j)"] --> AXIS{"Chord crosses between Channel and Energy Axis (Guide/Thalweg)?"}
        AXIS -- Yes --> INVERSION["REJECT CUT (Mainstem Inversion Hazard)"]
        AXIS -- No --> VALID["Permit Evaluation"]
    end

    subgraph P4["Pillar 4: Root-Snapping Departure Invariant"]
        OFFSTEM{"Candidate Loop Endpoints Dist_to_Centerline > 600m?"}
        OFFSTEM -- Yes --> TRACE["Gradient Trace along Bankline upstream/downstream to Channel Margin"]
        TRACE --> SNAP["Snap Cut Strictly to Bifurcation/Confluence Root on River Bank"]
        OFFSTEM -- No --> NORMAL["Cut at Local Neck"]
    end
```

### Pillar 1: Topographic 3D Barrier Law (Bedrock Preservation)
In mountainous or canyon reaches (relief $> 60\text{ m}$), bedrock meanders are permanent geomorphic features governed by rock incision. Any 2D geometric algorithm (Euclidean distance, Voronoi, Chaikin) will attempt to cut across narrow necks through solid rock.
- **Law**: Candidate chords $(P_i, P_j)$ and bridging ribbons must never penetrate the relative relief barrier polygon:
  $$\text{Barrier} = \left\{ (x, y) \;\middle|\; Z(x, y) - Z_{\text{thalweg}}(s) \ge \Delta Z_{\text{crit}} = 30.0\text{ m} \right\}$$
- **Invariant**: If $\text{Chord}(P_i, P_j) \cap \text{Barrier} \ne \emptyset$, the cut is **strictly rejected**. Bedrock meander loops are 100% preserved.

### Pillar 2: Hydraulic Geometry Gatekeeper (Canal & Ditch Exclusion)
Irrigation canals and roadside drainage ditches often touch the primary river channel at a single 0-dimensional pixel corner in binary rasters. A standard morphological dilation/buffer (e.g. 15 m) will weld a 70 km narrow canal into the river envelope.
- **Law**: Before any secondary water polygon is welded into the river envelope, it must satisfy the Hydraulic Characteristic Width threshold:
  $$W_{\text{char}} = \left(\frac{2 \cdot \text{Area}}{\text{Perimeter}}\right) - 2 \cdot w_{\text{buffer}} \ge 75.0\text{ m} \quad \land \quad D_{\text{guide}} \le 2,000.0\text{ m}$$
- **Invariant**: Polygons with $W_{\text{char}} < 75\text{ m}$ are excluded at the source, eliminating 100% of narrow agricultural canals without manual editing.

### Pillar 3: Mainstem Energy Axis Invariant (Thalweg Protection)
Pruning algorithms searching for loops can inadvertently treat the primary river channel as a loop and sever the main flowline if an off-channel pond or oxbow offers a false shortcut.
- **Law**: The primary guide centerline represents the central energy axis. No candidate shortcut chord can lie between the river channel and its energy axis.
- **Invariant**: If $\text{Distance}(\text{Chord}, \text{Guide}) < \text{Distance}(\text{Channel}, \text{Guide})$ while severing the mainstem, the cut is **strictly rejected**.

### Pillar 4: Root-Snapping Departure Invariant (Zero Residual Stubs)
When an off-stem branch or canal loop is identified, enforcing a static mouth ceiling ($\le 2,500\text{ m}$) causes the algorithm to reject the true bifurcation root (where outgoing and returning channels are far apart on the river bank) and cut several hundred meters down the branch at a distal neck.
- **Law**: When a loop $(P_i, P_j)$ has endpoints off-stem ($D(P, \text{Centerline}) > 600\text{ m}$):
  $$R_{\text{bifurc}} = \arg\min_{s \in [s_i - \Delta s, s_i]} D(\text{Bank}(s), \text{Centerline})$$
  $$R_{\text{confl}} = \arg\min_{s \in [s_j, s_j + \Delta s]} D(\text{Bank}(s), \text{Centerline})$$
- **Invariant**: The cut is snapped directly to $(R_{\text{bifurc}}, R_{\text{confl}})$ on the river bank, leaving **0 m canal stubs and 0 cross-country straight chords**.

---

## 3. Parameter Alignment & Canonical Constants

All scripts and tools are locked to these unified constants and the canonical `REACH_TABLE`:

| Parameter | Canonical Value | Physical Justification |
| :--- | :--- | :--- |
| `kernel_radius` | $\max(1, \text{int}(20.0 / \text{cell\_size}))$ | Removes sub-40 m ditches and single-pixel raster noise |
| `reach_span_corridor` | $1,200.0\text{ m} - 8,500.0\text{ m}$ (Reach Table) | Dynamic reach-adaptive corridor bounding active channels |
| `min_reach_span_ratio` | $0.10$ | Retains continuous river branches spanning $\ge 10\%$ of reach |
| `min_reach_span_m` | $1,000.0\text{ m}$ | Absolute floor for retaining valid river segments |
| `max_island_area_m2` | $1,000,000.0\text{ m}^2$ ($1.0\text{ km}^2$) | Fills interior sandbars and braid islands for bankfull envelope |
| `bridge_width_m` | $80.0\text{ m} - 800.0\text{ m}$ (Reach Table) | Connective ribbon width spanning barrages, bridges, and shoals |
| `welding_buffer_m` | $15.0\text{ m}$ | Welds adjacent water polygons into continuous channel belt |
| `min_braid_char_width_m` | $25.0\text{ m} - 75.0\text{ m}$ | Gatekeeper floor: admits natural anabranches, excludes canals |
| `max_braid_gap_m` | $400.0\text{ m} - 5,000.0\text{ m}$ (Reach Table) | Lateral braid bridging gap ceiling (5.0 km in mega-braidplains) |
| `max_braid_dist_from_guide_m`| $600.0\text{ m} - 8,000.0\text{ m}$ (Reach Table) | Lateral distance for anabranch admittance (8.0 km in Patna/Sahibganj) |
| `closing_radius_m` | $120.0\text{ m} - 250.0\text{ m}$ (Reach Table) | Directionally clamped morphological closing along river axis |
| `closing_lateral_m` | $20.0\text{ m} - 50.0\text{ m}$ (Reach Table) | Clamped lateral growth preventing fusion with dormant oxbows |
| `max_corridor_width_m` | $2,400.0\text{ m} - 17,000.0\text{ m}$ | Caps lateral expansion beyond the active meander belt |
| `split_corridor_width_m` | $\max(15000.0, \text{buffer\_km} \times 1500)$ | Ensures complete Jordan curve boundary separation |
| `trim_dist_m` | $1,000.0\text{ m}$ (or user `trim_km * 1000`) | Eliminates artificial entrance and exit corridor clipping caps |
| `distributary_slicing_stations` | $< 80\text{ km}$ & $> 1,930\text{ km}$ | Slices canals and delta distributaries; protects alluvial braids |
| `topological_untangling` | C-GEOS `shapely.node` + Dijkstra | Mathematically guarantees knot-free lines (`is_simple == True`) |
| `min_bank_clearance_m` | $\ge 30.0\text{ m}$ | Hard constraint preventing Left and Right banks from touching |
| `date_str` | `f"{year}-10-15"` | Unified post-monsoon bankfull date proxy across all feature classes |

---

## 4. End-to-End Pipeline Dataflow (Canonical 9 Phases)

```mermaid
flowchart TD
    A["Input Imagery (GeoTIFFs / CDSE Process API)"] --> B["Phase 1: Multi-Temporal Water Masking (MNDWI + Otsu + SCL)"]
    B --> C["Phase 2: Temporal Persistence Voting (>= 30% Occurrence Count)"]
    C --> D["Phase 3: Single-Pass Vectorization & Tier 1 Opening (20m / cell)"]
    D --> E["Phase 4: Tier 2 Reach Span (0.10) & Tier 3 Island Hole Filling (1 km2)"]
    E --> F["Phase 5: Step 4 Hydraulic Gatekeeper (75m) & Gap Bridging (70m)"]
    F --> G["Phase 6: Step 5 Topographic 3D Barrier (Delta Z >= 30m) & 800m Closing"]
    G --> H["Phase 7: Step 6 Jordan Curve Boundary Split (LB, RB, Centerline)"]
    H --> I["Phase 8: Step 7 1.0 km End-Cap Trim + Step 8 Root-Snapping Loop Pruning"]
    I --> J["Phase 9: Step 9 Single-Pass Smoothing + LB Int RB = Empty Check"]
    J --> K["Export to Geodatabase (Annual_Left_Banks, Annual_Right_Banks, Dry_Segments)"]
```

### Detailed Phase Specifications

#### Phase 1: Multi-Temporal Water Masking
- Computes Modified Normalized Difference Water Index (MNDWI):
  $$\text{MNDWI} = \frac{\rho_{\text{Green}} - \rho_{\text{SWIR1}}}{\rho_{\text{Green}} + \rho_{\text{SWIR1}}}$$
- Evaluates Otsu dynamic thresholding on valid data. Computes between-class variance efficiency $\eta = \sigma_B^2 / \sigma_T^2$. If $\eta < 0.60$ (unimodal scene), clamps to corridor-wide prior $\mu_{\text{prior}}$ rather than collapsing to `0.00`.
- Applies Scene Classification Layer (SCL) mask: excludes cloud (8, 9), shadow (3), and cirrus (10).

#### Phase 2: Temporal Persistence Voting (Bankfull Invariant)
- **Eliminates Maximum Inundation Overestimation**:
  Binary logical OR (`MAXIMUM`) is replaced by occurrence counting across all valid cloud-free months $N_{\text{valid}}$:
  $$\text{Water}_{\text{annual}}(x, y) = 1 \iff \frac{\sum_{m=1}^{N_{\text{valid}}} \text{Mask}_m(x, y)}{N_{\text{valid}}} \ge 0.30 \quad (\text{min } 2 \text{ months})$$
- Retains seasonal active anabranches while eradicating single-month monsoon flash flood leaks.
- Exports `Annual_Max_Inundation` as an optional diagnostic raster.

#### Phase 3: Single-Pass Vectorization & Tier 1 Opening
- Vectorizes raster using morphological opening with kernel radius $\max(1, \text{int}(20.0 / \text{cell\_size}))$.
- Filters out micro-polygons with $\text{Area} < \text{min\_area\_m2}$ ($2.0\text{ ha} = 20,000\text{ m}^2$).

#### Phase 4: Tier 2 Reach Span & Tier 3 Hole Elimination
- Filters polygons by longitudinal reach span: projects polygon onto guide centerline. If $\Delta s_{\text{span}} / L_{\text{reach}} < 0.10$ and $\Delta s_{\text{span}} < 1,000\text{ m}$, polygon is discarded as an off-channel pond.
- Eliminates interior holes (sandbars and mid-channel islands) up to $1,000,000\text{ m}^2$ ($1.0\text{ km}^2$), forming solid water bodies.

#### Phase 5: Step 4 Hydraulic Gatekeeper & Gap Bridging
- Identifies mainstem anchor polygons (intersecting or $\le 500\text{ m}$ from guide).
- Applies **Pillar 2 Hydraulic Geometry Gatekeeper**: any lateral secondary polygon sharing a point contact or neck $\le 30\text{ m}$ must satisfy $W_{\text{char}} \ge 75.0\text{ m}$ and $D_{\text{guide}} \le 2,000.0\text{ m}$. Narrow ditches and canals are discarded.
- Injects 70.0 m wide connective ribbons across dry shoals, sandbars, and barrages up to $25.0\text{ km}$.
- Records bridge connectors as `gap_connectors` for provenance tracking.

#### Phase 6: Step 5 Topographic 3D Barrier & Channel Closing
- Computes the 3D DEM barrier ($\Delta Z \ge 30.0\text{ m}$).
- Applies morphological closing with radius $800.0\text{ m}$, capped at $6,500.0\text{ m}$ corridor width.
- Under **Pillar 1**, bedrock ridges act as impenetrable boundary walls, preventing rock tunneling.

#### Phase 7: Step 6 Jordan Curve Boundary Split
- Splits the outer solid channel envelope into Left Bank and Right Bank using the 4-point Jordan curve intersection method.
- Evaluates the normal cross-product along flow direction ($s = 0 \to L$) to strictly guarantee that Left Bank is on the left side of downstream flow.

#### Phase 8: Step 7 Trimming & Step 8 Root-Snapping Loop Pruning
- Trims $1.0\text{ km}$ terminal end-caps to eliminate corridor boundary artifacts.
- In Bedrock Gorges, loop pruning is **completely bypassed** (bedrock meanders are sacred).
- In Alluvial Reaches, applies dimensionless loop pruning ($\xi < 0.18, \eta < 0.18$). Under **Pillar 4**, loops are snapped to their true bifurcation roots on the river bank.
- Prunes dead-end cul-de-sac chutes across necks $\le 250.0\text{ m}$ (length $400 - 5000\text{ m}$).

#### Phase 9: Step 9 Curvilinear Smoothing & Invariant Enforcement
- Applies single-iteration Chaikin smoothing (or PAEK) with tolerance $= 1 \times \text{cell\_size}$, removing pixel staircasing while preserving meander apex amplitude.
- Enforces strict topological non-crossing invariant:
  $$\text{Left\_Bank} \cap \text{Right\_Bank} = \emptyset$$
  If an intersection occurs, the banklines are automatically repaired to maintain spatial disjointness.

---

## 5. Strict Honesty Contract (Zero Fabrication Guarantee)

### 5.1 Deletion of Modulo Buffering
The legacy fallback:
```python
# DELETED FOREVER:
raw_river_poly = guide_geom.buffer(120.0 + (year % 5) * 15.0)
```
is completely purged from the codebase.

### 5.2 Graduated Failure Protocol
When an input year folder contains no valid GeoTIFFs, or when cloud cover leaves $N_{\text{valid}} = 0$:
1. Log an explicit error: `[ERROR] No valid water mask observations found for Year {year}. Skipping bankline generation.`
2. Compute linear stationing of dry reaches and insert records into `Dry_Segments` table.
3. Write **zero bankline rows** to `Annual_Left_Banks` and `Annual_Right_Banks` for that year.
4. Downstream Tool 1 will detect the missing year honestly without computing fake erosion/migration rates.

---

## 6. ArcGIS Pro Toolbox GUI (`RiverAnalysisTools.pyt`) Specification

The Toolbox definition is updated to expose all geomorphic parameters:

```python
# Parameters Exposed in Tool 0:
# 0: in_guide_polyline (Required GPFeatureLayer - Polyline, PCS verified)
# 1: imagery_source    (Required DEFolder / GPRasterLayer)
# 2: start_year        (Required GPLong, default 2020)
# 3: end_year          (Required GPLong, default 2023)
# 4: sensor_type       (Required GPString, filter: S2, Landsat, Auto-Detect)
# 5: buffer_km         (Required GPDouble, default 10.0, > 0)
# 6: trim_km           (Required GPDouble, default 1.0, >= 0)
# 7: water_offset      (Optional GPDouble, default 0.0)
# 8: min_area_ha       (Optional GPDouble, default 2.0)
# 9: out_gdb           (Optional DEWorkspace)
# 10: out_lb           (Optional GPString, default 'Annual_Left_Banks')
# 11: out_rb           (Optional GPString, default 'Annual_Right_Banks')
# 12: save_monthly     (Optional GPBoolean, default False)
# 13: parallel_cores   (Optional GPLong, default -1)
# 14: dem_path         (Optional DEFile / GPRasterLayer - Topographic Constraints)
# 15: use_dem_barrier  (Optional GPBoolean, default True - Topographic Constraints)
# 16: barrier_relief_m (Optional GPDouble, default 30.0 - Topographic Constraints)
```

### Validation Invariant:
In `updateMessages(self, parameters)`:
- If `parameters[0].value`:
  - Verify `arcpy.Describe(parameters[0].value).spatialReference.type == "Projected"`.
  - If "Geographic", set error: `"Input River Guide Polyline must be in a Projected Coordinate System (Metric units) for accurate linear buffering."`
- If `parameters[5].value <= 0`:
  - Set error: `"Corridor Buffer Distance must be greater than 0 km."`
- If `parameters[2].value > parameters[3].value`:
  - Set error: `"Start Year must be less than or equal to End Year."`

---

## 7. Execution Parity Verification

Execution parity between `export_intermediate_layers.py` and `RiverBodyExtractor.py` is verified via spatial tolerance:
$$\max_{s} \text{Distance}\left(\text{LB}_{\text{toolbox}}(s), \text{LB}_{\text{production}}(s)\right) \le 0.10\text{ m}$$
$$\max_{s} \text{Distance}\left(\text{RB}_{\text{toolbox}}(s), \text{RB}_{\text{production}}(s)\right) \le 0.10\text{ m}$$

When executed on the same water mask inputs, both pipelines produce mathematically and spatially identical banklines.
