# Google Earth Engine Partner Tier (100,000 EECU-Hours/Month) Formal Application Package

> **How to Use This Document:**  
> Google Earth Engine's April 27, 2026 noncommercial quota structure requires a two-step progression:
> 1. **Immediate Prerequisite (5 minutes):** Upgrade your Google Cloud Project (`mystic-planet-456910-j8`) from **Community Tier (150 EECU-hrs/month)** to **Contributor Tier (1,000 EECU-hrs/month)** by linking an active Google Cloud billing account in the Google Cloud Console (Earth Engine usage remains **100% free / \$0** for verified noncommercial projects).
> 2. **Partner Tier Upgrade Application (100,000 EECU-hrs/month):** Once on Contributor Tier, open the **Earth Engine Quota & Tier Management** form in the Google Cloud Console (`https://console.cloud.google.com/earth-engine/quotas?project=mystic-planet-456910-j8`) using your **official institutional email address** and paste the prepared responses below.  
> *(Note: Manual review by Google takes ~2–4 weeks. During this review window, our local **No-GEE STAC pipeline** handles 100% of production runs with zero quota limits.)*

---

## Section 1: Project & Applicant Metadata

* **Google Cloud Project ID:** `mystic-planet-456910-j8`
* **Project Title:** *Universal Multi-Decadal Fluvial Bankline Extraction, Planform Kinematics, and Erosion Hazard Forecasting Across Morphologically Diverse River Systems*
* **Primary Sustainability / High-Impact Focus Area:** **Climate Adaptation (Climate Change Resilience, Flood & Bank-Erosion Hazard Forecasting)** & **Protection (Watershed, Riparian & Fluvial Ecosystem Management)**
* **Applicant Role & Institutional Email:** *(Enter your full legal name, academic/research title, institution/university name, and official institutional `.edu` / `.ac.in` / `.org` email address)*

---

## Section 2: Project Abstract & Scientific Description (Copy-Paste Ready)

**Abstract / Description of Work:**

Large alluvial, braided, and avulsive river systems across South Asia and globally experience severe climate-amplified hydro-geomorphic instability, driving hundreds of meters per year of lateral bank erosion, catastrophic embankment breaches, agricultural land loss, and population displacement. Existing satellite water-mask datasets (e.g., global 30 m monthly water maps) fail to deliver topologically continuous, bankfull-consistent outer river banklines across complex multi-thread mega-braidplains, bedrock-to-alluvial transitions, and seasonal cloud regimes, limiting rigorous multi-decadal erosion accounting and predictive forecasting.

This project develops and validates an open-source, sensor-agnostic **Polygon-First Whole-Corridor Fluvial Extraction and Migration Forecasting Framework (`RiverAnalysisTool`)** that fuses multi-decadal optical surface reflectance archives—**USGS Landsat 5 TM, Landsat 7 ETM+, Landsat 8 OLI, and Landsat 9 OLI-2 Collection 2 Level-2 (1986–2026, 30 m)** harmonized with **Copernicus Sentinel-2 L2A (2015–2026, 10 m)** and **Copernicus GLO-30 DEM (30 m)** topographic valley confinement constraints. The pipeline implements:
1. Automated post-monsoon/low-flow temporal median compositing with `BOA_ADD_OFFSET` radiometric harmonization, `SCL`/`QA_PIXEL` cloud-shadow-cirrus bitmasking, and cross-sensor optical void-infill;
2. Corridor-seeded 256-bin adaptive Otsu thresholding with two-tier spatial hysteresis to prevent land-dominated histogram skew and capture turbid shallow flows;
3. A 9-step polygon-first whole-corridor topological extraction engine incorporating regime-adaptive island hole eradication, water-carved DEM topographic barriers ($\Delta Z \ge 30\text{ m}$), scale-invariant dimensionless tributary confluence pruning ($\xi, \eta$), water-density-guarded macro-paleochannel resection, and sub-pixel outer wet-boundary snapping; and
4. Fixed-datum $500\text{ m}$ orthogonal transect kinematics quantifying 20–40 year bank erosion/accretion rates ($\text{m/yr}$), channel belt width evolution, braiding intensity, and 5-to-10-year bankline migration forecasts.

The framework is being benchmarked across morphologically contrasting national and international rivers—including the **Ganga** (`2,071 km`), **Brahmaputra–Jamuna** (`939 km`), **Kosi Megafan** (`260 km`), **Kaveri** (`240 km`), **Ucayali (Amazon Basin)**, **Lower Yellow River**, and **Middle Yangtze**—followed by a dense 30–40 year multi-decadal time-series extraction and predictive hazard modeling study.

---

## Section 3: Environmental, Societal & Policy Impact (Copy-Paste Ready)

**Environmental & Policy Impact Statement:**

1. **Climate Adaptation & Flood/Erosion Hazard Mitigation:** In the Ganga–Brahmaputra–Meghna and Kosi basins alone, lateral bank erosion and channel avulsions impact tens of millions of floodplain residents annually. By generating spatially continuous, sub-15 m validated outer banklines and 500 m transect erosion rates across 30–40 years (1986–2026), our project identifies chronic erosion hotspots, embankment-attack zones, and post-avulsion recovery trajectories to directly inform river-training engineering, setback embankment design, and disaster resilience planning.
2. **Open-Access Scientific Benchmarks & Reproducible Tooling:** All extraction algorithms, declarative river regime configurations (`YAML`), 500 m reference datums, and multi-decadal migration transect datasets are being prepared for publication in peer-reviewed open-access journals (*Remote Sensing of Environment* / *Geomorphology* / *Water Resources Research*) alongside an open-source repository enabling water-resource agencies and researchers worldwide to monitor any river corridor.

---

## Section 4: Technical Justification for Partner Tier Compute (100,000 EECU-Hours/Month) (Copy-Paste Ready)

**Why Community (150 EECU-hrs) and Contributor (1,000 EECU-hrs) Quotas Are Insufficient:**

Our workflow performs high-resolution ($10\text{ m}$ Sentinel-2 fused with $30\text{ m}$ Landsat 5/7/8/9 Collection 2 and $30\text{ m}$ Copernicus GLO-30 DEM slope/HAND terrain derivatives) corridor-wide reductions and multi-band tile exports across continental-scale river corridors (`250 km` to `2,100 km` per river) over a **30–40 year multi-decadal historical archive (1986–2026)**:

1. **Per-Corridor Multi-Sensor Spatiotemporal Footprint:**
   * A single epoch across a large mega-braided or alluvial corridor (e.g., Ganga `2,071 km` across 17 overlapping tiles or Brahmaputra–Jamuna `939 km` across 7–22 overlapping tiles with $\pm 20\text{ km}$ corridor width) processes `80–350` Sentinel-2 L2A and Landsat C2 L2 granules per seasonal window.
   * Each tile executes per-pixel cloud/cirrus bitmasking, radiometric offset harmonization, 4-index spectral synthesis (`MNDWI, NDWI, NDVI, BSI`), DEM slope/HAND terrain computation, a 256-bin `ee.Reducer.histogram()` corridor-seeded Otsu reduction at $10\text{ m}$ scale, and 2-tier spatial hysteresis connected-component filtering before exporting a 10-band Float32 GeoTIFF stack.
2. **Multi-Decadal Time-Series Scaling (30–40 Annual Epochs $\times$ Multi-River Benchmark Suite):**
   * Scaling from single-epoch validation to **30–40 annual post-monsoon epochs (1986–2026)** across our flagship national case-study corridor plus cross-continental validation rivers (**Ganga, Brahmaputra–Jamuna, Kosi, Kaveri, Ucayali, Lower Yellow River, Middle Yangtze**) requires processing **$> 250$ river-epoch corridor stacks** ($\sim 2,500–4,000$ high-resolution 10-band tile exports) plus sensitivity runs across seasonal water-level stages and Otsu threshold rails.
   * Iterative batch exports, sub-tile re-mosaicking, and historical reprocessing easily exceed the 1,000 EECU-hour/month Contributor Tier ceiling during active production and peer-review revision cycles. Allocation of the Partner Tier ensures uninterrupted batch execution for our multi-decadal open-science benchmark.
