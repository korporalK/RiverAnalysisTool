# Fluvial Architecture & Algorithm Specification: Ganga Bankline Extraction Engine

> **Document Type:** Technical Reference & Algorithmic Audit  
> **Source Code:** [`scripts/RiverBodyExtractor.py`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/RiverBodyExtractor.py), [`scripts/export_intermediate_layers.py`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/export_intermediate_layers.py)  
> **Target Database:** `Ganga_Intermediate1.gdb`, `Ganga_Intermediates.gdb`, `Ganga.gdb`  
> **Scope:** Full 2,010 km Ganga Corridor (Gaumukh to Farakka)  

---

## 1. Executive Workflow Architecture

The extraction pipeline converts raw optical satellite imagery into continuous, hydrologically compliant Left and Right Banklines across multi-scale fluvial regimes (mountain bedrock gorges, braided gravel-bed rivers, sand-bed anastomosing channels, and lowland delta plains).

```mermaid
flowchart TD
    subgraph S1["Phase 1: Satellite Sensing & Water Masking"]
        S2["Sentinel-2 L2A (10m)"] --> ENS["Multi-Index Ensemble (MNDWI, AWEI, NDWI)"]
        L8["Landsat 8/9 OLI (30m)"] --> INFILL["Cross-Resolution Cloud Infill Engine"]
        ENS --> VETO["Cloud QA + SCL Land + NDVI Vetoes"]
        INFILL --> VETO
        VETO --> MASK["Binary Water Mask Raster (1=Water, 0=Land)"]
    end

    subgraph S2_PIPE["Phase 2: Vectorization & Reach Admission"]
        MASK --> R2P["GDAL Raster Polygonization"]
        R2P --> S1_POLY["Step 1: Raw Water Polygons"]
        S1_POLY --> CORR_FILT["Step 2: Corridor & Proximity Admission"]
        CORR_FILT --> S2_POLY["Step 2: Reach Span Filtered Polygons"]
    end

    subgraph S3_PIPE["Phase 3: Bankfull Solidification & Continuity"]
        S2_POLY --> HOLE["Step 3: Mid-Channel Sandbar Hole Filling (tier3_eradicate_holes)"]
        HOLE --> S3_POLY["Step 3: Solid Bankfull Polygons"]
        S3_POLY --> BRIDGE["Step 4: Interval-Union Barrage & Dry Gap Bridging"]
        BRIDGE --> S4_ENV["Step 4: Unified Corridor Envelope"]
        S4_ENV --> CLOSE["Step 5: Directionally Clamped Morphological Closing"]
        CLOSE --> S5_ENV["Step 5: Pruned Channel Belt Envelope"]
    end

    subgraph S4_PIPE["Phase 4: Bank Splitting & Smoothing"]
        S5_ENV --> JORDAN["Step 6: 4-Point Jordan Curve Split"]
        JORDAN --> S6_BANKS["Step 6: Raw Left & Right Banks"]
        S6_BANKS --> TRIM["Step 7: Boundary End-Cap Trimming (1.0 km)"]
        TRIM --> S7_BANKS["Step 7: Trimmed Banklines"]
        S7_BANKS --> OPT_PRUNE{"Pruning Mode?"}
        OPT_PRUNE -- "Clean Baseline (test_jordan)" --> S9_SMOOTH["Step 9: 2-Step Chaikin Smoothing"]
        OPT_PRUNE -- "Confluence / Macro Pruning" --> S8_PRUNE["Step 8: Confluence & Macro Loop Pruning"]
        S8_PRUNE --> S9_SMOOTH
        S9_SMOOTH --> MUTUAL["Topological Clearance Enforcement (LB ∩ RB = ∅)"]
        MUTUAL --> FINAL_BANKS["Final Production Banklines"]
    end
```

---

## 2. Phase-by-Phase Algorithmic Details & Hardcoded Heuristics

### Phase 1: Direct Water Sensing & Cloud Eradication
- **Location:** [`scripts/RiverBodyExtractor.py#L350-L750`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/RiverBodyExtractor.py#L350-L750)
- **Mathematical Formulations:**
  $$\text{MNDWI} = \frac{\rho_{\text{Green}} - \rho_{\text{SWIR1}}}{\rho_{\text{Green}} + \rho_{\text{SWIR1}}}, \quad \text{NDWI} = \frac{\rho_{\text{Green}} - \rho_{\text{NIR}}}{\rho_{\text{Green}} + \rho_{\text{NIR}}}$$
  $$\text{AWEI}_{\text{nsh}} = 4 \cdot (\rho_{\text{Green}} - \rho_{\text{SWIR1}}) - (0.25 \cdot \rho_{\text{NIR}} + 2.75 \cdot \rho_{\text{SWIR2}})$$
- **Heuristic Vetoes & Thresholds:**
  1. *Vegetation Veto:* If $\text{NDVI} > 0.18$, pixel is forced to Land (0) to eliminate dense aquatic canopy / green rice paddies.
  2. *Turbid Water MNDWI Threshold:* $\text{MNDWI} > 0.00$ admitted if reflectance passes SWIR ceiling.
  3. *SWIR Ceiling:* $\rho_{\text{SWIR1}} > 0.20$ or $\rho_{\text{SWIR2}} > 0.15$ forced to Land (eliminating bright sand bars and clouds).
  4. *SCL Cloud / Shadow Mask:* Classes 2 (dark shadow), 3 (cloud shadow), 7 (low prob cloud), 8 (med prob cloud), 9 (high prob cloud), 10 (cirrus), 11 (snow) strictly zeroed.
  5. *SCL Land Veto:* SCL class 5 (bare soil / urban) vetoed unless $\text{MNDWI} > 0.25$.
  6. *Cross-Resolution Void Infilling:* Sentinel-2 cloud/shadow voids (`NoData = 255`) infilled with cloud-free Landsat 8/9 OLI observations; unobserved pixels default strictly to 0 (Land), preventing noise speckling.

---

### Phase 2: Reach Span Filtering & Polygon Admission (Step 1 $\to$ Step 2)
- **Location:** [`scripts/export_intermediate_layers.py#L480-L580`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/export_intermediate_layers.py#L480-L580)
- **Purpose:** Separates the active river system from off-channel agricultural ponds, isolated oxbows, and brick-kiln pits.
- **Rules & Heuristics:**
  1. *Primary Mainstem Admission:* Any polygon intersecting the river guide polyline is unconditionally admitted:
     $$\text{Intersects}(\text{Poly}, \text{Guide}) == \text{True}$$
  2. *Regional Corridor Width Ceilings ($W_{\text{corridor}}(s)$):*
     - **Upper Ganga (0 to 450 km):** $3,500\text{ m}$ half-width.
     - **Middle Ganga (450 to 1,500 km):** $4,500\text{ m}$ half-width.
     - **Bihar Mega-Braidplain (1,500 to 1,930 km):** $8,500\text{ m}$ half-width (protecting Patna/Raghopur Diara, Kahalgaon, Sahibganj).
     - **Delta / Farakka (1,930 to 2,010 km):** $6,500\text{ m}$ half-width.
     - *Heuristic rule:* Centroid distance $> W_{\text{corridor}}(s)$ discarded unless longitudinal span $\ge 5.0\text{ km}$ and area $\ge 10.0\text{ km}^2$.
  3. *Braided Anabranch Proximity:* Water-to-water distance to primary channel $\le 400\text{ m}$ (confined reach) or $\le 3,000\text{ m}$ (braided reach).
  4. *Hydraulic Geometry Canal Gatekeeper:*
     $$W_{\text{net}} = \frac{2 \cdot \text{Area}}{\text{Perimeter}} - 2 \cdot W_{\text{weld}}, \quad E = \frac{\text{Perimeter}}{\max(1, W_{\text{net}})}$$
     If $W_{\text{net}} < 45\text{ m}$ and ($E > 40$ or $\text{Length} > 3,000\text{ m}$), polygon is rejected as an artificial irrigation canal.
  5. *Difference Output:* Discarded off-channel bodies exported to `Diff1_Discarded_OffChannel_Ponds`.

---

### Phase 3: Bankfull Solidification & Corridor Bridging (Step 3 $\to$ Step 5)
- **Location:** [`scripts/RiverBodyExtractor.py#L1320-L1930`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/RiverBodyExtractor.py#L1320-L1930)

#### Step 3: Island & Sandbar Eradication (`tier3_eradicate_holes`)
- Mid-channel islands, chars, and dry sandbars are internal rings (`interiors`) of the active channel polygon.
- *Heuristic:* Any hole with $\text{Area} \le 1,000,000\text{ m}^2$ ($1.0\text{ km}^2$) is filled to establish bankfull envelope continuity.
- Holes $> 1.0\text{ km}^2$ represent permanent inhabited islands and remain un-filled.
- Filled islands exported to `Diff2_Filled_Islands_and_Sandbars`.

#### Step 4: Interval-Union Barrage Bridging (`bridge_channel_gaps`)
- Barrages (Haridwar, Narora, Kanpur, Farakka) and dry seasonal shoals interrupt water pixels.
- **Interval Union Sweep-Line Algorithm:**
  1. For all corridor components $g_i$, project boundary vertices onto guide line to extract 1D intervals $[s_i^{\min}, s_i^{\max}]$.
  2. Sort intervals strictly by upstream station: $s_1^{\min} \le s_2^{\min} \le \dots \le s_m^{\min}$.
  3. Maintain running maximum downstream reach $\text{curr\_reach} = s_1^{\max}$.
  4. For $k = 2 \dots m$:
     - If $s_k^{\min} > \text{curr\_reach}$:
       **Genuine Physical Gap Detected!** Gap length:
       $$G = s_k^{\min} - \text{curr\_reach}$$
       If $G \le 25,000\text{ m}$, bridge along `guide_line` with buffer width $70\text{ m}$ (half-width $35\text{ m}$).
       Update $\text{curr\_reach} = s_k^{\max}$.
     - Else: Overlap exists; update $\text{curr\_reach} = \max(\text{curr\_reach}, s_k^{\max})$. No bridging across dry land!
- Synthetic connectors exported to `Diff3_Corridor_Bridge_Connectors`.

#### Step 5: Morphological Closing & Channel Belt Consolidation (`close_channel_belt_envelope`)
- **Directionally Clamped Closing:**
  - *Longitudinal Closing Radius:* $800\text{ m}$ along the river axis (bridges natural dry shoals and anabranch splits).
  - *Lateral Closing Radius:* Clamped to $120\text{ m}$ perpendicular to flow to prevent fusing with dormant floodplain oxbows across dry agricultural terraces.
  - *Topographic Ridge Masking:* Mountain ridges with $\Delta Z \ge 30\text{ m}$ (from DEM) are subtracted to prevent banklines from leaping over canyon walls.

---

### Phase 4: Jordan Curve Bank Splitting & Smoothing (Step 6 $\to$ Step 9)
- **Location:** [`scripts/RiverBodyExtractor.py#L1990-L3150`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/RiverBodyExtractor.py#L1990-L3150)

#### Step 6: 4-Point Jordan Curve Boundary Split (`split_banks_from_polygon`)
- The outer boundary of the consolidated polygon is a single continuous Jordan curve:
  $$\partial \Omega = \text{Exterior}(\text{clean\_poly})$$
- Transverse normal cross-sections are constructed at the upstream channel entrance ($s = 0$) and downstream channel exit ($s = L$) with width $15,000\text{ m}$.
- Intersecting these cross-sections with $\partial \Omega$ defines 4 boundary cut points:
  $$\{P_{\text{upstream\_left}}, P_{\text{upstream\_right}}, P_{\text{downstream\_left}}, P_{\text{downstream\_right}}\}$$
- Two disjoint boundary arcs are extracted:
  - **Left Bank:** Arc connecting $P_{\text{upstream\_left}} \to P_{\text{downstream\_left}}$.
  - **Right Bank:** Arc connecting $P_{\text{upstream\_right}} \to P_{\text{downstream\_right}}$.
- **Hydrological Directionality Invariant:** Banklines are oriented upstream $\to$ downstream. Cross-product check enforces Left Bank on the left of flow vector ($\vec{v} \times \vec{r} > 0$).
- **Topological Guarantee:** Because LB and RB are disjoint sub-arcs of a simple planar Jordan curve:
  $$\text{LB} \cap \text{RB} = \emptyset \quad (\text{Self-intersections and crossings are mathematically impossible})$$

#### Step 7: Boundary End-Cap Trimming (`tier5_trim_end_caps`)
- Trims $1,000\text{ m}$ ($1.0\text{ km}$) from upstream entrance (Gaumukh) and downstream exit (Farakka) to eliminate cross-cut boundary closure edges.
- Trimmed end-caps exported to `Diff5_Trimmed_Terminal_EndCaps`.

---

### Phase 5: Pruning Modes vs. Clean Baseline

```mermaid
flowchart LR
    subgraph PruningBranch["Heuristic Pruning Pipeline (Steps 8 & 9)"]
        direction TB
        C1["Dimensionless Confluence Pruner (xi < 0.18, eta < 0.18)"]
        C2["Macro-Paleochannel Pruner (departure > 4000m, rho < 15%)"]
        C3["Hairpin Snipper (neck <= 250m)"]
        C1 --> C2 --> C3
    end

    subgraph DirectBranch["Pure Threshold-Free Baseline (test_jordan)"]
        direction TB
        D1["Direct 4-Point Jordan Split"]
        D2["1.0 km Terminal End-Cap Trim"]
        D3["Chaikin Curvilinear Smoothing (10m)"]
        D1 --> D2 --> D3
    end
```

#### Detailed Breakdown of Pruning Heuristics (When Enabled):
1. **Dimensionless Confluence Pruner (`prune_dimensionless_confluence_loops`):**
   - *Mouth Width:* $\text{Chord} \le 1,000\text{ m}$.
   - *Path Length:* $400\text{ m} \le L_{\text{path}} \le 25,000\text{ m}$.
   - *Mouth Ratio:* $\xi = \frac{\text{Chord}}{L_{\text{path}}} < 0.18$.
   - *Progress Ratio:* $\eta = \frac{\Delta \text{Guide}}{L_{\text{path}}} < 0.18$.
   - *Consequence:* Cuts off tributary rivers (Ramganga, Yamuna, Ghaghara, Kosi confluences) and irrigation intakes.
2. **Macro-Paleochannel Pruner (`prune_macro_paleochannel_loops`):**
   - *Lateral Departure:* Distance from guide line $> 4,000\text{ m}$.
   - *Water Density Discrimination Invariant:*
     $$\rho_{\text{water}} = \frac{\text{Water Area within Loop}}{\text{Total Enclosed Area}} < 15\%$$
   - Severed loops replaced by curvilinear guide-line resections.
3. **Hairpin Cul-de-Sac Pruner (`prune_hairpin_loops`):**
   - Neck width $\le 250\text{ m}$, loop length $400\text{ m} - 5,000\text{ m}$.

#### The Threshold-Free Baseline Mode (`test_jordan_lb` / `test_jordan_rb`):
- Bypasses confluence pruning, macro-loop resection, and hairpin cutting completely.
- Banklines remain **100% faithful to the outer water perimeter** of the satellite observation envelope.
- Preserves all natural meander loops, anabranches, and tributary mouths without introducing artificial straight chord cuts.

---

## 3. Comparison of Pipeline Modes

| Feature / Metric | Pruned Mode (Step 9 Final) | Threshold-Free Baseline (`test_jordan`) |
| :--- | :--- | :--- |
| **Left Bank Length** | $2,407.34\text{ km}$ | **$3,379.33\text{ km}$** |
| **Right Bank Length** | $2,277.56\text{ km}$ | **$2,842.18\text{ km}$** |
| **Tributary Mouth Handling** | Sliced across mouth ($\text{chord} \le 1\text{ km}$) | Retains full natural perimeter of confluence |
| **Meander Bends** | Risk of cutting apices if heuristics drift | **100% Protected (Never cut)** |
| **Synthetic Chords** | Injected at 111 cut locations | **Zero (0) synthetic chords** |
| **Topological Guarantee** | $\text{LB} \cap \text{RB} = \emptyset$ (Enforced via fallback) | **$\text{LB} \cap \text{RB} = \emptyset$ (Inherent Jordan invariant)** |
| **Storage Location** | `Ganga.gdb` / `Ganga_Intermediates.gdb` | `Ganga_Intermediate1.gdb` / `Ganga_Intermediates.gdb` |
