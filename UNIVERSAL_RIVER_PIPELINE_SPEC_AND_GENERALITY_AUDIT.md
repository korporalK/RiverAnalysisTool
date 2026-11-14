# Universal River Bankline Extraction Engine: Generality Audit & Pipeline Specification

## 1. Generality Audit Summary

The legacy `41bf493` pipeline and subsequent `_experimental_v3` scripts contain **23 distinct hard-coded parameters, thresholds, and geographic constructs** that tie execution specifically to the Ganga River 2022 dataset. These items fall into four categories:
1. **Geographic Hard-Codes**: `REACH_TABLE` (6 fixed reaches with station bounds from 0 to 2,050 km), `s < 80 km` (Upper Ganga Canal intake rule), `s > 1,930 km` (Farakka delta distributary cutoff), barrage chords (e.g. 11.4 km Bhimgoda cutoff), and specific feature OID target lists (`2509`, `2323`, `2097`, `2040`, `1538`, `1182`, `1199`).
2. **Physical Metric Scales**: Fixed metric distances applied regardless of river width, such as morphological closing radius ($R = 120\text{ to }1,200\text{ m}$), island hole eradication ($A \le 1.0\text{ to }2.0\text{ km}^2$), corridor half-widths ($3.5\text{ to }15.0\text{ km}$), bridge width ($70\text{ to }800\text{ m}$), maximum bridge gaps ($25\text{ to }75\text{ km}$), and end-cap trimming ($1.0\text{ km}$).
3. **Pixel- and Sensor-Dependent Thresholds**: Fixed pixel/meter thresholds tied to Sentinel-2 10 m resolution, including minimum vectorization area ($20,000\text{ to }30,000\text{ m}^2$), morphological opening kernel ($r = 2\text{ px}$), raster smoothing cell size ($10\text{ m}$), and vector simplification tolerance ($15\text{ m}$).
4. **Arbitrary Heuristics**: River length checks (`guide_line.length >= 500 km`), and arbitrary area thresholds for massive meanders (`w_area >= 3.0 km²`).

All 23 audited parameters are inventoried in [`GENERALITY_AUDIT.csv`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/GENERALITY_AUDIT.csv).

---

## 2. Objective Measurement of Local Channel Width $W(s)$

To eliminate circular dependence where banklines require width while width requires banklines, $W(s)$ is computed directly from the raw water mask and river centerline:

1. **Euclidean Distance Transform (EDT)**:
   Given binary water mask $M(x,y) \in \{0,1\}$, compute the Euclidean distance from every water pixel to the nearest dry land boundary:
   $$D(x,y) = \min_{(x',y') \in M^c} \sqrt{(x - x')^2 + (y - y')^2}$$
2. **Medial Axis Radius Extraction**:
   For each station $s$ along the river centerline $\mathbf{C}(s)$, evaluate the normal cross-sectional profile $T(s, \eta)$ spanning lateral distance $\eta \in [-\eta_{max}, +\eta_{max}]$.
   The local wetted channel half-width is the maximum distance transform value along the medial channel axis:
   $$R_{medial}(s) = \max_{\eta \in \text{Channel}(s)} D(\mathbf{C}(s) + \eta \mathbf{n}(s))$$
   The local wetted channel width is:
   $$W_{wetted}(s) = 2 \cdot R_{medial}(s)$$
3. **Multi-Thread Braided Envelope Width $B(s)$**:
   In braided rivers with $N$ active channels across transect $T(s)$, let the outermost left water pixel be at lateral coordinate $\eta_{min}$ and the outermost right water pixel be at $\eta_{max}$.
   - Summed wetted width: $W_{sum}(s) = \int_{T(s)} M(s, \eta) \, d\eta$
   - Braided belt span: $B(s) = \eta_{max}(s) - \eta_{min}(s)$
   - Active channel width $W(s)$ is defined as $W_{wetted}(s)$ for single-thread reaches and $B(s)$ for braided braidplains, smoothed longitudinally using a moving average window of $10 \cdot W(s)$.

---

## 3. Replacement of Ganga-Only Items

| Ganga-Specific Legacy Item | Legacy Parameter / Mechanism | Universal Dimensionless Replacement |
| :--- | :--- | :--- |
| **REACH_TABLE** | 6 named reaches with static station breakpoints (0, 450, 1500, 1650, 1765, 1930 km) | **Continuous $W(s)$ Profile**: Operators adapt locally at every station $s$ as a function of $W(s)$ and valley confinement $VCI(s)$. |
| **Canal Intakes ($s < 80\text{ km}$)** | Station check preventing Upper Ganga Canal loop cuts | **Momentum Divergence Filter**: Any branch diverging at angle $\theta > 45^\circ$ with conveyance ratio $< 0.10 \cdot Q_{main}$ is severed regardless of location. |
| **Delta Distributaries ($s > 1,930\text{ km}$)** | Station check enabling Farakka distributary slicing | **Topological Sink Detection**: A bifurcation that discharges into an open waterbody/sea without reconverging within $50 \cdot W(s)$ is classified as a distributary. |
| **Barrage Chords** | 11.4 km Bhimgoda chord & fixed barrage cutoffs | **Morphological Medial Bridge**: Maximum hydraulic gap $G_{max} = 3 \cdot W(s)$. Bridges follow the lowest-elevation DEM path through weir structures. |
| **Canal Seed OIDs** | Hardcoded target OIDs (`2509`, `2323`, `1182`, etc.) | **Graph-Theoretic Flow Network**: Retains all water bodies having topological connectivity to the mainstem or area $A \ge 0.5 \cdot W(s) \cdot L_{reach}$. |
| **Corridor Half-Width** | Fixed $3.5\text{ to }15.0\text{ km}$ buffers | **Geomorphic Valley/Floodplain Envelope**: $W_{corridor}(s) = \min(5 \cdot W(s), \text{DEM Valley Wall})$. |

---

## 4. Universal Pipeline Specification

### 4.1 System Inputs
1. **Primary Input (Required)**: Cloud-free optical satellite imagery (or pre-computed binary water mask) for the target epoch.
2. **Topographic Input (Optional)**: Global 30 m DEM (Copernicus GLO-30 or FABDEM). If omitted, the engine executes in planar morphologic mode.
3. **Guide Centerline (Optional)**: Multi-year invariant guide polyline. If omitted, automatically generated from the distance transform medial axis of the multi-temporal water composite.

### 4.2 Bankline Definition Modes (User Selectable)
- **Mode 1: Wetted Channel Boundary**: The immediate boundary of continuous surface water. Valid for low-flow navigability and stage monitoring.
- **Mode 2: Active Channel Belt / Bankfull (Standard)**: The outer boundary encompassing active anabranches, wetted threads, and unvegetated active sand/gravel bars, bounded by permanent vegetation or valley walls.
- **Mode 3: Valley Floor / Meander Belt**: The macro-envelope enclosing the active channel belt plus oxbow lakes, abandoned meander loops, and scroll bar topography.

### 4.3 Scale-Adaptive Processing Steps
- **Step 1: Sensor-Normalized Vectorization**: Minimum feature area $A_{min} = 100 \cdot P^2$ (where $P$ is pixel size; 1.0 ha for 10m Sentinel-2, 9.0 ha for 30m Landsat).
- **Step 2: Local Width & Confinement Profiling**: Compute $W(s)$ and valley confinement ratio $VCI(s) = W_{valley}(s) / W(s)$ from DEM.
- **Step 3: Geomorphic Island Enclosure**: Fill interior holes only if water contact perimeter $\ge 70\%$ and hole area $\le 50 \cdot W(s)^2$. Open horseshoe bends (perimeter contact $< 50\%$) are strictly preserved.
- **Step 4: Scale-Adaptive Envelope Closing**: Morphological closing radius $R_{close}(s) = \text{clamp}(1.2 \cdot W(s), 2.0 \cdot P, 3.0 \cdot W(s))$.
- **Step 5: Topographic Valley Wall Snapping**: In confined reaches ($VCI < 3.0$), clip envelope against valley walls defined by relative relief $\Delta H \ge 2 \cdot \sigma_z$ above channel bed.
- **Step 6: Jordan Curve Boundary Splitting**: Split outer closed perimeter into Left and Right Banks at upstream entrance and downstream exit cross-sections.
- **Step 7: Dimensionless Pruning**: Prune off-stem dead-end channels where neck width $W_{neck} \le 0.5 \cdot W(s)$ and momentum alignment $\eta < 0.15$.
- **Step 8: Temporal Multi-Year Consistency**: Project all annual banklines onto the invariant stationing grid $s \in [0, L_{guide}]$, enforcing identical station bins across decades.

### 4.4 River-Independent QA Invariant Gates
1. **Zero Bank Crossings**: Left and Right Banks must have zero mutual intersections ($\text{Clearance} > 0.0\text{ m}$).
2. **Zero Retrograde Reversals**: Tangent vectors must satisfy $\vec{t}_{bank} \cdot \vec{t}_{guide} \ge 0$ (no upstream-directed U-turns).
3. **Lateral Proximity Gate**: Every bankline vertex must be within $D_{max} = 1.0 \cdot W(s)$ of mapped water or active bare bar sand.
4. **Sinuosity Bound**: Bankline sinuosity ratio $S = L_{bank} / L_{guide}$ must exceed $1.02$ and remain within $\pm 10\%$ of historical river morphology.
5. **Cross-Sectional Step Discontinuity**: Lateral jump between consecutive 100 m cross-sections must not exceed $0.5 \cdot W(s)$.

---

## 5. Global Validation Test Set (Leave-One-River-Out)

To ensure the universal engine operates without river-specific overfitting, five globally diverse test reaches (30–50 km each) are established:

1. **Columbia River Gorge (USA / Canada)**:
   - *Morphology*: Bedrock-confined mountain canyon, high relief ($> 500\text{ m}$), steep rocky margins, single thread.
   - *Data*: Sentinel-2 (10 m), Copernicus GLO-30 DEM.
   - *Test Focus*: Topographic boundary adherence; zero cross-ridge chord bridging.
2. **Brahmaputra River (Assam, India - Kaziranga Reach)**:
   - *Morphology*: Mega-braided sand-bed river, belt width 12–18 km, massive mobile sandbars, extreme monsoon stage variation.
   - *Data*: Sentinel-2 dry season (Jan) and post-monsoon (Nov) pairs, Copernicus GLO-30 DEM.
   - *Test Focus*: Multi-thread braidplain envelope capture without omitting outer anabranches.
3. **Rio Ucayali (Peruvian Amazon)**:
   - *Morphology*: Freely meandering tropical alluvial river, high sinuosity ($S > 1.8$), active scroll bars, neck cutoffs, oxbow lakes.
   - *Data*: Multi-temporal Sentinel-2 (2019, 2021, 2023), SRTM/FABDEM 30m.
   - *Test Focus*: Sinuous meander preservation; zero cross-neck shortcuts; oxbow lake exclusion.
4. **Tagliamento River (Friuli, Italy)**:
   - *Morphology*: Unconfined piedmont gravel-bed braided river, extensive bare gravel bars, seasonal dry threads.
   - *Data*: Sentinel-2 multi-season imagery, Copernicus 30m DEM.
   - *Test Focus*: Gravel braidplain boundary capture; dry channel sill bridging.
5. **Yukon River Delta (Alaska, USA)**:
   - *Morphology*: Subarctic anastomosing deltaic network, low gradient, permafrost banks, multiple distributary branches.
   - *Data*: Summer ice-free Sentinel-2, Copernicus GLO-30 DEM.
   - *Test Focus*: Topological distributary divergence detection without station hard-coding.

### Evaluation Protocol
- **Frozen Parameters**: All scaling constants ($k_{close}=1.2$, $W_{corridor}=5\cdot W$, $G_{max}=5\cdot W$, etc.) remain strictly frozen across all rivers.
- **Leave-One-River-Out Cross-Validation**: Calibration is validated across $N-1$ rivers and evaluated blindly on the held-out river. Success requires passing all 5 QA Invariant Gates with zero manual tuning.
