# Research Articles Index & Publication Split

**Publication Plan:** RiverAnalysisTool is organized into **3 connected Toolbox Parts** mapped cleanly onto **2 focused research articles**. Both articles share one unified software suite (`RiverAnalysisTools.pyt` + zero-ArcPy `river_analysis` Python library) while separating global bankline extraction methodology from single-river multi-decadal change detection and ML forecasting.

![3-Part / 7-Tool Architecture & 2-Article Map](../figures/doc_00_3part_2article_architecture.png)

---

## Two-Article Blueprint Overview

| Article | Toolbox Scope Covered | Core Research Question & Empirics | Blueprint Document |
| :--- | :--- | :--- | :--- |
| **Article 1** | **Part 1** (Tool `1.1` `RiverBodyExtractor` / `river_analysis.extraction`) | How to automatically extract topologically clean **River Polygons, Left Banks, Right Banks, and Centerlines** from a user-supplied guide polyline + Sentinel-2/Landsat imagery, justifying every step, comparing alternatives (`No-GEE STAC` vs `GEE`, bounded hysteresis vs global Otsu, polygon-first vs tile-polyline splice), detailing user hyperparameters, and proving cross-continental robustness (`Ganga`, `Brahmaputra–Jamuna`, `Yangtze`, `Ucayali`, plus expansion reaches). | [`PAPER_1_BANKLINE_EXTRACTION.md`](./PAPER_1_BANKLINE_EXTRACTION.md) |
| **Article 2** | **Part 2 + Part 3** (Tools `2.1`–`2.4` Change & Morphometrics + Tools `3.1`–`3.2` ML Forecasting & Reporting) | Using multi-year banklines produced by Part 1 on a **single river over a long historical span**, how the channel shifted/widened over time, how measured anomalies align with documented historical floods and engineering events, and how coupled Centerline + Width ($C \pm W/2$) ML models (under strict causal evaluation and extended model benchmarks) forecast future channel hazard corridors. | [`PAPER_2_CHANGE_AND_FORECASTING.md`](./PAPER_2_CHANGE_AND_FORECASTING.md) |
