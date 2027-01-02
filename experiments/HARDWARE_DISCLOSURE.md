# Workstation Hardware & Runtime Environment Disclosure

Canonical machine-readable profile: [`experiments/hardware_profile.json`](hardware_profile.json).  
Shared by **Article 1** (`global_v2` 10-river extraction benchmark) and **Article 2** (`brahmaputra_1996_2025_analysis_v2` 30-year migration & forecasting study).

All experiments run **CPU-only** with zero ArcPy, zero Google Earth Engine, and zero GPU acceleration.

---

## 1. Workstation Hardware Specifications

| Component | Specification |
|---|---|
| **System** | Dell Inc. **Dell G15 5515** (x86_64 laptop workstation) |
| **CPU** | **AMD Ryzen 5 5600H with Radeon Graphics** — 6 physical cores / 12 logical threads, 3.30 GHz base clock (3,301 MHz), 3 MB L2 cache, 16 MB L3 cache |
| **Memory (RAM)** | **24 GB DDR4-3200** asymmetric dual-channel (8 GB `M471A1G44AB0-CWE` + 16 GB `M471A2G43AB2-CWE`; 25,073,807,360 B physical / **23.35 GiB OS-visible**) |
| **Integrated GPU** | AMD Radeon(TM) Graphics (512 MB VRAM, driver `31.0.21925.2001`) — *not used by pipeline* |
| **Discrete GPU** | NVIDIA GeForce RTX 3050 Laptop GPU (~4 GB VRAM; currently under `Microsoft Basic Display Adapter` driver `10.0.26100.6`, NVML/CUDA not loaded) — *not used by pipeline* |
| **Storage** | **KIOXIA `KBG40ZNS512G` 512 GB NVMe SSD** (Healthy; 476.94 GiB formatted; `154.64 GiB` free on `C:\` at `global_v2` launch) |
| **Operating System** | Microsoft Windows 11 Home Insider Preview Single Language, Build `10.0.26320` (64-bit) |

*(Note: Previous logs in `outputs/brahmaputra_1996_2026_v3/PROGRESS.md` and `outputs/brahmaputra_1996_2025_analysis_v1/run_config.json` recorded only runtime durations, GPKG sizes, and free disk space (`275.12 GB` at end of the 30-year extraction), without CPU, RAM, cache, GPU, NVMe model, or OS build metadata.)*

---

## 2. Core Software Stack (`.venv`)

| Package / Runtime | Version |
|---|---|
| Python | `3.13.13` (Anaconda, MSC v.1938 64-bit AMD64) |
| `river_analysis` (live `pyproject.toml` SSoT) | `0.1.0` (pre-release; `v1.0.0` reserved for final archival release) |
| GDAL (`osgeo.gdal`) | `3.12.2` |
| NumPy | `2.5.5` |
| SciPy | `1.18.1` |
| Pandas | `3.0.0` |
| Shapely | `2.2.0` |
| PyProj | `3.8.0` |
| scikit-learn | `1.9.1` |
| PyYAML | `6.0.2` |
| psutil | `7.2.2` |
| Matplotlib / Pillow | `3.10.8` / `13.0.0` |
| Click / Requests / urllib3 / openpyxl | `8.2.1` / `2.34.2` / `2.8.0` / `3.1.5` |

---

## 3. Hardware-Tuned Concurrency Profile (`global_v2`)

Auto-detected by `river_analysis._resources.compute_worker_plan` (at `12.80 GiB` free RAM alongside parallel Brahmaputra v2 analytics):
- **20 m corridors:** `cpu_budget=8`, `ram_cap_workers=3`, `chunk_workers=3`, `tile_workers=6`, `band_workers=4`
- **10 m corridors:** `cpu_budget=8`, `ram_cap_workers=3`, `chunk_workers=1`, `tile_workers=6`, `band_workers=8`

Applied production profile in `experiments/global_v2_full_rivers/scripts/run_global_v2.py`:
- **Sequential river queue** (smallest → largest: `po`, `loire`, `danube`, `murray`, `mississippi`, `ganga`, `brahmaputra`, `yangtze`, `nile`, `amazon`), avoiding duplicate inter-process HTTP 429 contention on the single public IP. Each single-year run (`len(years) == 1`) executes sequentially with static `T/B/C` worker pools, per-host pacing, and `GDAL_CACHEMAX=1024`; the two-stage `PipelinedCorridorOrchestrator` and closed-loop AIMD rate limiter activate only on multi-year runs (`len(years) > 1`).
- **`GDAL_CACHEMAX=1024`** (1,024 MiB block cache per process).
- **20 m rivers (`danube`, `mississippi`, `ganga`, `brahmaputra`, `yangtze`, `nile`, `amazon`):** `max_tile_workers=6`, `max_workers=4`, `max_chunk_workers=2` (estimated peak RSS ~7.1 GB, reserving 1 worker headroom for parallel analytics).
- **10 m rivers (`po`, `loire`, `murray`):** `max_tile_workers=4`, `max_workers=6`, `max_chunk_workers=1` (estimated peak RSS ~5.5 GB, avoiding 4× pixel memory spikes).

Per-river and cumulative wall-clock runtime, peak RSS memory (parent + child worker tree via `psutil`), and disk usage are logged directly into `outputs/global_v2/PROGRESS.json` and each river's `*_meta.json`.
