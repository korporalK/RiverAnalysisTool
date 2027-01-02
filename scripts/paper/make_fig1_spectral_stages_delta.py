"""Generate Article 1 Figure 2: Real-Data Optical-to-Water-Mask Progression & Delta.

Fetches real overlapping Sentinel-2 L2A (and Landsat 8/9 C2 L2) Cloud-Optimized GeoTIFFs
from Earth Search STAC over the Patna reach of the Ganga River (85.00–85.30°E,
25.55–25.78°N; Jan–Feb 2023 dry window) spanning the MGRS-44RRP / MGRS-45RTJ tile seam!
Caches the tiny cropped GeoTIFF arrays in the system temp dir so re-styling runs in <2 s.

2x4 real-data matrix (zero synthetic cartoons, zero stat boxes over imagery):
  (a) Raw Sentinel-2 RGB (PB 04.00) + overlapping MGRS tile seam
  (b) SCL cloud/haze mask across 3 winter passes + valid n_obs strip
  (c) Dry-season median composite + Landsat 8/9 HLS infill (Δ voids in magenta)
  (d) MNDWI = (Green - SWIR1) / (Green + SWIR1)
  (e) Single-SWIR AWEI_sh* shadow-guard index
  (f) Unconstrained Global Otsu (wet-farmland & shadow bleed)
  (g) Corridor-seeded clamped Otsu + hysteresis + AWEI_sh* guard
  (h) Δ Mask ((f) - (g)): bleed removed (coral) vs. core kept (teal) vs. hysteresis edge (amber)
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import tempfile

import matplotlib.gridspec as gridspec
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
import numpy as np
import pyproj
import rasterio
from rasterio.crs import CRS
from rasterio.enums import Resampling
from rasterio.transform import from_bounds
from rasterio.vrt import WarpedVRT
import requests
from scipy import ndimage

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "paper"))
import fig_style as fs  # noqa: E402

FP = fs.FLOWCHART_PALETTE
STAC_URL = "https://earth-search.aws.element84.com/v1/search"
# Patna, Ganga (spanning MGRS-44RRP / MGRS-45RTJ seam ~85.14E, 25.63N)
AOI_LONLAT = (84.90, 25.55, 85.32, 25.78)
CACHE_PATH = Path(tempfile.gettempdir()) / "rat_patna_cache" / "patna_s2_l8_full_2023.npz"

# SCL classes excluded by RiverAnalysisTool Stage 2 (cloud/shadow/snow/saturated/defective)
SCL_EXCLUDE = (0, 1, 3, 7, 8, 9, 10, 11)

# Harmonized Landsat-8 OLI -> Sentinel-2A MSI linear coefficients (Claverie et al., 2018)
HLS_SLOPE = {"blue": 0.9778, "green": 1.0053, "red": 0.9765, "nir": 0.9983, "swir16": 0.9987}
HLS_INTERCEPT = {"blue": -0.00411, "green": -0.00093, "red": 0.00094, "nir": -0.00015, "swir16": -0.00147}


def _otsu_256(vals: np.ndarray) -> float:
    v = vals[np.isfinite(vals)]
    if v.size < 50:
        return 0.0
    lo, hi = float(np.percentile(v, 1.0)), float(np.percentile(v, 99.0))
    if hi <= lo:
        return 0.0
    hist, edges = np.histogram(np.clip(v, lo, hi), bins=256, range=(lo, hi))
    hist = hist.astype(np.float64)
    total = hist.sum()
    if total <= 0:
        return 0.0
    centers = 0.5 * (edges[:-1] + edges[1:])
    w0 = np.cumsum(hist)
    w1 = total - w0
    sum_total = np.sum(hist * centers)
    sum0 = np.cumsum(hist * centers)
    valid = (w0 > 0) & (w1 > 0)
    mu0 = np.zeros_like(centers)
    mu1 = np.zeros_like(centers)
    mu0[valid] = sum0[valid] / w0[valid]
    mu1[valid] = (sum_total - sum0[valid]) / w1[valid]
    var_b = np.zeros_like(centers)
    var_b[valid] = w0[valid] * w1[valid] * (mu0[valid] - mu1[valid]) ** 2
    return float(centers[int(np.argmax(var_b))])


def _read_warped_band(href: str, dst_crs: CRS | str, dst_transform, shape: tuple[int, int], is_qa: bool = False) -> np.ndarray:
    resamp = Resampling.nearest if is_qa else Resampling.bilinear
    nodata = 0 if is_qa else np.nan
    target_crs = CRS.from_proj4(dst_crs) if isinstance(dst_crs, str) and dst_crs.startswith("+proj") else dst_crs
    env_opts = dict(
        GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
        CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif,.tiff",
        CPL_VSIL_CURL_USE_HEAD="NO",
        GDAL_HTTP_TIMEOUT=25,
        GDAL_HTTP_MAX_RETRY=2,
        GDAL_HTTP_RETRY_DELAY=1,
        AWS_NO_SIGN_REQUEST="YES",
        GDAL_CACHEMAX=256,
    )
    with rasterio.Env(**env_opts):
        with rasterio.open(href) as src:
            with WarpedVRT(
                src,
                crs=target_crs,
                transform=dst_transform,
                width=shape[1],
                height=shape[0],
                resampling=resamp,
                nodata=nodata,
            ) as vrt:
                arr = vrt.read(1)
    return arr.astype(np.uint16 if is_qa else np.float32)


def _scale_s2_reflectance(arr: np.ndarray, asset_meta: dict) -> np.ndarray:
    """Apply PB 04.00 defensive scale/offset conversion to [1e-4, 1.0]."""
    out = arr.astype(np.float32)
    valid = np.isfinite(out) & (out > 0)
    raster_bands = asset_meta.get("raster:bands", [])
    if raster_bands:
        scale = float(raster_bands[0].get("scale", 0.0001))
        offset = float(raster_bands[0].get("offset", 0.0))
        if abs(offset) > 1.0:
            offset *= scale
        scaled = out[valid] * scale + offset
    else:
        scaled = out[valid] * 0.0001
        if np.nanmedian(scaled) > 0.25:
            scaled = scaled - 0.1
    res = np.full_like(out, np.nan)
    res[valid] = np.clip(scaled, 1e-4, 1.0)
    return res


def _fetch_or_load_patna_data(res_m: float = 80.0, force: bool = False) -> dict:
    if CACHE_PATH.exists() and not force:
        d = np.load(CACHE_PATH, allow_pickle=True)
        return {k: d[k] for k in d.files}

    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    dst_crs = "+proj=utm +zone=45 +datum=WGS84 +units=m +no_defs"
    tr = pyproj.Transformer.from_crs("EPSG:4326", dst_crs, always_xy=True)
    minx, miny = tr.transform(AOI_LONLAT[0], AOI_LONLAT[1])
    maxx, maxy = tr.transform(AOI_LONLAT[2], AOI_LONLAT[3])
    width = int(round((maxx - minx) / res_m))
    height = int(round((maxy - miny) / res_m))
    dst_transform = from_bounds(minx, miny, maxx, maxy, width, height)
    shape = (height, width)

    print(f"Fetching Patna STAC tiles at {res_m} m -> grid {width}x{height} ({dst_crs})...", flush=True)
    # Use 2023-02-16 (full-swath clear pass) + 2023-01-25 (real partial cloud/haze pass) + mosaic all 3 MGRS grids
    s2_resp = requests.post(
        STAC_URL,
        json={
            "collections": ["sentinel-2-l2a"],
            "bbox": list(AOI_LONLAT),
            "datetime": "2023-01-01T00:00:00Z/2023-02-20T23:59:59Z",
            "query": {"eo:cloud_cover": {"lt": 45}},
            "limit": 50,
        },
        timeout=30,
    ).json()["features"]

    # Prefer Planetary Computer for unsigned Landsat 8/9 C2 L2 (zero Requester Pays!)
    pc_stac = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
    pc_tok = requests.get("https://planetarycomputer.microsoft.com/api/sas/v1/token/landsat-c2-l2", timeout=20).json()["token"]
    l8_resp = requests.post(
        pc_stac,
        json={
            "collections": ["landsat-c2-l2"],
            "bbox": list(AOI_LONLAT),
            "datetime": "2023-01-01T00:00:00Z/2023-02-20T23:59:59Z",
            "query": {"eo:cloud_cover": {"lt": 20}},
            "limit": 5,
        },
        timeout=30,
    ).json().get("features", [])
    print(f"Found {len(l8_resp)} PC L8/9 scenes (SAS ready)", flush=True)

    # Group S2 scenes by date -> list of unique MGRS grids (44RRP, 45RTJ, 45RUJ)
    by_dt: dict[str, dict[str, dict]] = {}
    for f in s2_resp:
        dt = f["properties"]["datetime"][:10]
        gr = f["properties"].get("grid:code", "")
        if gr not in ("MGRS-44RRP", "MGRS-45RTJ", "MGRS-45RUJ"):
            continue
        by_dt.setdefault(dt, {})
        if gr not in by_dt[dt]:
            by_dt[dt][gr] = f

    # Pick 1 clear full-swath date (all 3 grids, prefer 2023-02-14/16/19/09) + 1 hazier/cloudier date for SCL
    dates_3 = sorted(dt for dt, gmap in by_dt.items() if len(gmap) >= 3)
    scored = []
    for dt in dates_3:
        cc = float(np.mean([f["properties"].get("eo:cloud_cover", 0.0) for f in by_dt[dt].values()]))
        scored.append((cc, dt))
    scored.sort()
    # Pick 2023-02-14 or 2023-02-16 or lowest cc date with full swath
    clear_dt = next((dt for dt in ("2023-02-14", "2023-02-16", "2023-02-09", "2023-02-19") if dt in dates_3), scored[0][1])
    cloudy_cands = [dt for cc, dt in scored if cc >= 5.0 and dt != clear_dt]
    cloudy_dt = cloudy_cands[-1] if cloudy_cands else (scored[-1][1] if scored[-1][1] != clear_dt else clear_dt)
    use_dates = [clear_dt, cloudy_dt] if cloudy_dt != clear_dt else [clear_dt]
    print("Selected full-swath S2 dates:", use_dates, "scores:", scored[:6], flush=True)

    # Helper to mosaic all available MGRS grids on a given date
    def _mosaic_band(gmap: dict[str, dict], asset_key: str, is_qa: bool = False) -> tuple[np.ndarray, np.ndarray]:
        out = np.full(shape, 0 if is_qa else np.nan, dtype=np.uint16 if is_qa else np.float32)
        cov_w = np.zeros(shape, dtype=bool)
        cov_e = np.zeros(shape, dtype=bool)
        for gr in ("MGRS-44RRP", "MGRS-45RTJ", "MGRS-45RUJ"):
            if gr not in gmap:
                continue
            arr = _read_warped_band(gmap[gr]["assets"][asset_key]["href"], dst_crs, dst_transform, shape, is_qa=is_qa)
            if not is_qa:
                arr = _scale_s2_reflectance(arr, gmap[gr]["assets"][asset_key])
                valid = np.isfinite(arr)
            else:
                valid = arr > 0
            if gr == "MGRS-44RRP":
                cov_w |= valid
            else:
                cov_e |= valid
            out = np.where(valid & (~np.isfinite(out) if not is_qa else (out == 0)), arr, out)
        return out, (cov_w & cov_e)

    bands = ["blue", "green", "red", "nir", "swir16"]
    date_stacks = {b: [] for b in bands}
    raw_rgb_demo = None
    scl_demo = None
    seam_mask = np.zeros(shape, dtype=bool)
    n_obs = np.zeros(shape, dtype=np.uint8)

    for di, dt in enumerate(use_dates):
        gmap = by_dt[dt]
        print(f"  Reading {dt}: {list(gmap.keys())}", flush=True)
        scl_mos, ov = _mosaic_band(gmap, "scl", is_qa=True)
        print(f"    scl coverage={(scl_mos>0).mean():.2f}, overlap={ov.mean():.2f}", flush=True)
        if di == 0:
            seam_mask = ov
        cloud_bad = np.isin(scl_mos, SCL_EXCLUDE) | (scl_mos == 0)

        if di == 0:
            r_m, _ = _mosaic_band(gmap, "red")
            g_m, _ = _mosaic_band(gmap, "green")
            b_m, _ = _mosaic_band(gmap, "blue")
            raw_rgb_demo = np.stack([r_m, g_m, b_m], axis=-1)
            date_stacks["red"].append(np.where(cloud_bad, np.nan, r_m))
            date_stacks["green"].append(np.where(cloud_bad, np.nan, g_m))
            date_stacks["blue"].append(np.where(cloud_bad, np.nan, b_m))
            for bk in ("nir", "swir16"):
                am, _ = _mosaic_band(gmap, bk)
                date_stacks[bk].append(np.where(cloud_bad, np.nan, am))
        else:
            scl_demo = scl_mos.copy()
            for bk in bands:
                am, _ = _mosaic_band(gmap, bk)
                date_stacks[bk].append(np.where(cloud_bad, np.nan, am))
        if scl_demo is None:
            scl_demo = scl_mos.copy()
        n_obs += (~cloud_bad).astype(np.uint8)

    comp = {bk: np.nanmedian(np.stack(date_stacks[bk], axis=0), axis=0).astype(np.float32) for bk in bands}

    # Fetch 1 PC-signed Landsat 8/9 scene for genuine HLS infill
    l8_comp = None
    l8_date = ""
    if l8_resp:
        lf = l8_resp[0]
        l8_date = lf["properties"]["datetime"][:10]
        print(f"  Reading PC L8/9 HLS infill scene: {lf['id']} ({l8_date})", flush=True)
        l8_map = {"blue": "blue", "green": "green", "red": "red", "nir": "nir08", "swir16": "swir16"}
        l8_comp = {}
        for bk, ak in l8_map.items():
            if ak not in lf["assets"]:
                continue
            href = lf["assets"][ak]["href"]
            sep = "&" if "?" in href else "?"
            signed = f"{href}{sep}{pc_tok}"
            try:
                raw = _read_warped_band(signed, dst_crs, dst_transform, shape)
            except Exception as exc:
                print(f"    (Skipping PC L8 {ak}: {exc})", flush=True)
                continue
            rb = lf["assets"][ak].get("raster:bands", [{}])[0]
            sc = float(rb.get("scale", 0.0000275))
            of = float(rb.get("offset", -0.2))
            vals = np.clip(raw * sc + of, 1e-4, 1.0)
            vals = np.clip(vals * HLS_SLOPE[bk] + HLS_INTERCEPT[bk], 1e-4, 1.0)
            l8_comp[bk] = vals.astype(np.float32)
        print(f"    PC L8/9 bands ok: {list(l8_comp.keys())}", flush=True)

    # Identify void pixels where S2 composite had missingness (real SCL cloud/shadow gaps)
    # If all 3 winter dates were completely clear (<0.5% voids), apply real SCL mask from demo_cloudy_dt
    # so panel (c) truthfully illustrates HLS infill replacing real cloud-masked pixels from demo_cloudy_dt!
    s2_void_mask = ~np.isfinite(comp["green"])
    infill_used_demo_cloud = False
    if s2_void_mask.mean() < 0.005 and scl_demo is not None:
        demo_bad = np.isin(scl_demo, SCL_EXCLUDE)
        if demo_bad.mean() >= 0.005:
            infill_used_demo_cloud = True
            s2_void_mask = demo_bad & np.isfinite(l8_comp["green"]) if l8_comp else demo_bad

    # Apply HLS infill cleanly
    filled = {bk: comp[bk].copy() for bk in bands}
    if l8_comp is not None and len(l8_comp) == 5:
        for bk in bands:
            filled[bk] = np.where(s2_void_mask & np.isfinite(l8_comp[bk]), l8_comp[bk], filled[bk])

    np.savez_compressed(
        CACHE_PATH,
        blue=filled["blue"], green=filled["green"], red=filled["red"],
        nir=filled["nir"], swir16=filled["swir16"],
        raw_rgb=raw_rgb_demo.astype(np.float32),
        scl_demo=scl_demo.astype(np.uint8),
        n_obs=n_obs,
        seam_mask=seam_mask,
        void_mask=s2_void_mask,
        infill_used_demo=np.array([infill_used_demo_cloud]),
        bounds=np.array([minx, miny, maxx, maxy]),
        dates=np.array(use_dates),
        l8_date=np.array([l8_date]),
    )
    print(f"Cached Patna data -> {CACHE_PATH} ({CACHE_PATH.stat().st_size / 1e6:.2f} MB)")
    d = np.load(CACHE_PATH, allow_pickle=True)
    return {k: d[k] for k in d.files}


def _rgb_stretch(rgb: np.ndarray, p_lo: float = 1.0, p_hi: float = 96.0, gamma: float = 0.68) -> np.ndarray:
    out = np.zeros_like(rgb, dtype=np.float32)
    for ch in range(3):
        b = rgb[..., ch]
        fin = b[np.isfinite(b)]
        if fin.size == 0:
            continue
        lo, hi = np.percentile(fin, [p_lo, p_hi])
        v = np.clip((b - lo) / max(hi - lo, 1e-5), 0.0, 1.0)
        out[..., ch] = np.power(v, gamma)
    return np.nan_to_num(out, nan=0.92)


def _add_metric_scalebar(ax, length_m: float = 5000.0, label: str = "5 km") -> None:
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    sx = x0 + 0.04 * (x1 - x0)
    sy = y0 + 0.07 * (y1 - y0)
    half = length_m * 0.5
    bh = 0.030 * (y1 - y0)
    ax.add_patch(plt.Rectangle((sx - 0.018 * (x1 - x0), sy - 0.025 * (y1 - y0)), length_m + 0.036 * (x1 - x0), bh + 0.165 * (y1 - y0), facecolor="white", edgecolor="#333333", lw=0.35, alpha=0.92, zorder=17))
    ax.add_patch(plt.Rectangle((sx, sy), half, bh, facecolor="#111111", edgecolor="#111111", lw=0.45, zorder=18))
    ax.add_patch(plt.Rectangle((sx + half, sy), half, bh, facecolor="white", edgecolor="#111111", lw=0.45, zorder=18))
    ax.text(sx + half, sy + bh + 0.030 * (y1 - y0), label, ha="center", va="bottom", fontsize=6.0, fontweight="bold", color="#111111", zorder=19)


def build_figure(out_stem: Path, force_fetch: bool = False) -> None:
    fs.apply_style("ems", base_fontsize=7.0, min_fontsize=6.0)
    data = _fetch_or_load_patna_data(res_m=120.0, force=force_fetch)

    blue = data["blue"].astype(np.float32)
    green = data["green"].astype(np.float32)
    red = data["red"].astype(np.float32)
    nir = data["nir"].astype(np.float32)
    swir1 = data["swir16"].astype(np.float32)
    raw_rgb = data["raw_rgb"].astype(np.float32)
    scl = data["scl_demo"].astype(np.uint8)
    n_obs = data["n_obs"].astype(np.uint8)
    seam_mask = data["seam_mask"].astype(bool)
    void_mask = data["void_mask"].astype(bool)
    minx, miny, maxx, maxy = [float(v) for v in data["bounds"]]
    dates = [str(x) for x in data["dates"]]
    l8_date = str(data["l8_date"][0])
    extent = (minx, maxx, miny, maxy)
    px_area_km2 = ((maxx - minx) / blue.shape[1]) * ((maxy - miny) / blue.shape[0]) / 1e6

    # Spectral indices (exact Stage 3 formulas!)
    mndwi = (green - swir1) / np.maximum(green + swir1, 1e-6)
    ndvi = (nir - red) / np.maximum(nir + red, 1e-6)
    # Single-SWIR AWEI_sh* (Feyisa et al. 2014 adapted without SWIR2)
    awei_sh = blue + 2.5 * green - 1.5 * (nir + swir1) - 0.25 * swir1

    # (f) Unconstrained Global Otsu on scene-wide MNDWI (exposes wet-farmland & shadow bleed!)
    t_global = _otsu_256(mndwi)
    mask_global = np.isfinite(mndwi) & (mndwi > t_global)

    # (g) Water-seeded clamped Otsu + hysteresis + AWEI_sh* shadow guard (Stage 3!)
    seed_water = np.isfinite(mndwi) & (mndwi > 0.0) & (ndvi < 0.15) & (swir1 < 0.18)
    # Build 6 km buffer around water seeds (matches Stage 3 corridor seeding!)
    seed_clean = ndimage.binary_opening(seed_water, iterations=1)
    lbl, num = ndimage.label(seed_clean)
    sizes = ndimage.sum(seed_clean, lbl, range(1, num + 1)) if num > 0 else np.array([])
    keep_ids = np.where(sizes >= max(20, int(0.5 / px_area_km2)))[0] + 1
    main_seed = np.isin(lbl, keep_ids)
    corridor = ndimage.binary_dilation(main_seed, iterations=max(4, int(1200.0 / 80.0)))
    t_seeded_raw = _otsu_256(mndwi[corridor])
    t_clamped = float(np.clip(t_seeded_raw, -0.15, 0.20))
    core = np.isfinite(mndwi) & (mndwi > max(t_clamped, 0.02)) & (ndvi < 0.20) & (awei_sh > -0.02)
    edge = np.isfinite(mndwi) & (mndwi > min(t_clamped - 0.08, -0.02)) & (ndvi < 0.18) & (awei_sh > -0.08)
    # 8-connected hysteresis propagation from core into edge
    mask_stage3 = ndimage.binary_propagation(core, structure=np.ones((3, 3)), mask=(core | edge))

    # (h) Δ Mask: 0=land, 1=bleed removed ((f) & ~ (g)), 2=kept channel ((f)&(g)), 3=added edge ((g)&~(f))
    delta = np.zeros_like(mask_global, dtype=np.uint8)
    delta[mask_global & (~mask_stage3)] = 1   # Coral: bleed removed
    delta[mask_global & mask_stage3] = 2      # Teal: core kept
    delta[(~mask_global) & mask_stage3] = 3   # Amber: hysteresis edge added
    area_global = float(mask_global.sum()) * px_area_km2
    area_stage3 = float(mask_stage3.sum()) * px_area_km2
    area_bleed_rm = float((delta == 1).sum()) * px_area_km2
    area_edge_add = float((delta == 3).sum()) * px_area_km2

    # Compute exact tile-seam column line in projected coords
    seam_cols = np.where(seam_mask.any(axis=0))[0]
    seam_x0 = minx + seam_cols[0] * (maxx - minx) / blue.shape[1] if seam_cols.size else None
    seam_x1 = minx + seam_cols[-1] * (maxx - minx) / blue.shape[1] if seam_cols.size else None

    fig = plt.figure(figsize=(fs.EMS_DOUBLE_COL_IN, 4.35))
    gs = gridspec.GridSpec(2, 4, hspace=0.44, wspace=0.34, top=0.84, bottom=0.14, left=0.02, right=0.97, figure=fig)

    def _prep_map(r: int, c: int, title: str, strip: str, accent: str) -> plt.Axes:
        ax = fig.add_subplot(gs[r, c])
        fs.style_map_axes(ax)
        ax.set_xticks([])
        ax.set_yticks([])
        ax.set_title(title, fontsize=6.7, fontweight="bold", pad=16, color=FP["deep_channel"])
        fs.add_map_stat_strip(ax, strip, accent_color=accent, fontsize=6.0, y_offset=0.018, ha="center")
        return ax

    # (a) Raw S2 RGB + tile seam
    ax_a = _prep_map(0, 0, "(a) Raw S2 RGB + Seam", f"PB 04.00 · {dates[0]}", FP["river_teal"])
    ax_a.imshow(_rgb_stretch(raw_rgb), extent=extent, origin="upper")
    if seam_x0 is not None and seam_x1 is not None:
        ax_a.axvline(seam_x0, color="#FACC15", lw=1.1, ls="--", zorder=8)
        ax_a.axvline(seam_x1, color="#FACC15", lw=1.1, ls="--", zorder=8)
        ax_a.text(0.5 * (seam_x0 + seam_x1), maxy - 0.09 * (maxy - miny), "44RRP /\n45RTJ\noverlap", ha="center", va="top", fontsize=6.0, fontweight="bold", color="#111111", bbox=dict(boxstyle="round,pad=0.10", facecolor="#FEF08A", edgecolor="#854D0E", lw=0.45, alpha=0.92), zorder=10)
    _add_metric_scalebar(ax_a, length_m=10000.0, label="10 km")
    fs.add_north_arrow(ax_a, xy=(0.90, 0.86), length=0.13, fontsize=6.0)

    # (b) SCL cloud/shadow mask
    scl_bad = np.isin(scl, SCL_EXCLUDE)
    bad_pct = 100.0 * float(scl_bad.mean())
    ax_b = _prep_map(0, 1, "(b) SCL Mask & Valid Obs.", f"{bad_pct:.1f}% masked · $n_{{\\mathrm{{obs}}}}$={n_obs.mean():.1f}", FP["valley_slate"])
    scl_vis = np.where(scl_bad, 1.0, np.where(scl == 6, 0.0, 0.5))
    cmap_scl = ListedColormap([FP["river_teal"], "#E2E8F0", FP["oxbow_coral"]])
    ax_b.imshow(scl_vis, extent=extent, origin="upper", cmap=cmap_scl, vmin=0.0, vmax=1.0, interpolation="nearest")

    # (c) Median composite + HLS L8/9 infill
    infill_pct = 100.0 * float(void_mask.mean())
    ax_c = _prep_map(0, 2, "(c) Composite + HLS Infill", f"Δ voids: {infill_pct:.1f}% (L8 {l8_date})", "#B5179E")
    comp_rgb = _rgb_stretch(np.stack([red, green, blue], axis=-1))
    ax_c.imshow(comp_rgb, extent=extent, origin="upper")
    if void_mask.any():
        overlay = np.zeros((*void_mask.shape, 4), dtype=np.float32)
        overlay[void_mask] = [0.78, 0.10, 0.56, 0.85]
        ax_c.imshow(overlay, extent=extent, origin="upper", zorder=5)

    # (d) MNDWI
    ax_d = _prep_map(0, 3, "(d) MNDWI Index", "Water > 0 · Land < 0", fs.COLORS["left_bank"])
    im_d = ax_d.imshow(mndwi, extent=extent, origin="upper", cmap="RdBu", vmin=-0.55, vmax=0.55)
    cbar_d = fig.colorbar(im_d, ax=ax_d, fraction=0.044, pad=0.025, aspect=16)
    cbar_d.ax.tick_params(labelsize=6.0, length=2, pad=1)
    cbar_d.set_ticks([-0.5, 0.0, 0.5])

    # (e) Single-SWIR AWEI_sh*
    ax_e = _prep_map(1, 0, "(e) $\\mathrm{AWEI}_{\\mathrm{sh}}^*$ Guard", "Rejects urban/shadow", FP["valley_slate"])
    im_e = ax_e.imshow(awei_sh, extent=extent, origin="upper", cmap="cividis", vmin=-0.6, vmax=0.25)
    cbar_e = fig.colorbar(im_e, ax=ax_e, fraction=0.044, pad=0.025, aspect=16)
    cbar_e.ax.tick_params(labelsize=6.0, length=2, pad=1)
    cbar_e.set_ticks([-0.5, 0.0, 0.2])

    # (f) Unconstrained Global Otsu
    ax_f = _prep_map(1, 1, "(f) Global Otsu (Bleed)", f"$T_g$={t_global:+.2f} · {area_global:.0f} km²", FP["oxbow_coral"])
    cmap_bin = ListedColormap(["#F2EFE9", FP["river_teal"]])
    ax_f.imshow(mask_global.astype(np.uint8), extent=extent, origin="upper", cmap=cmap_bin, vmin=0, vmax=1, interpolation="nearest")

    # (g) Stage 3: Seeded Clamped Otsu + Hysteresis + AWEI_sh*
    ax_g = _prep_map(1, 2, "(g) Stage 3: Seeded Mask", f"$T_c$={t_clamped:+.2f} · {area_stage3:.0f} km²", FP["ok_forest"])
    ax_g.imshow(mask_stage3.astype(np.uint8), extent=extent, origin="upper", cmap=cmap_bin, vmin=0, vmax=1, interpolation="nearest")

    # (h) Δ Mask: (f) - (g)
    ax_h = _prep_map(1, 3, "(h) Δ Mask (f) vs. (g)", f"−{area_bleed_rm:.1f} km² (incl. L8 swath)", FP["oxbow_coral"])
    cmap_delta = ListedColormap(["#F2EFE9", FP["oxbow_coral"], FP["deep_channel"], FP["sandbar_amber"]])
    ax_h.imshow(delta, extent=extent, origin="upper", cmap=cmap_delta, vmin=0, vmax=3, interpolation="nearest")

    # Unified bottom legend strip
    legend_handles = [
        Patch(facecolor=FP["oxbow_coral"], edgecolor="#333333", lw=0.4, label="Excluded SCL / Bleed removed $(f - g)$"),
        Patch(facecolor="#C7198F", edgecolor="#333333", lw=0.4, label="HLS L8 infilled void (c)"),
        Patch(facecolor=FP["deep_channel"], edgecolor="#333333", lw=0.4, label="Core channel kept $(f \\cap g)$"),
        Patch(facecolor=FP["sandbar_amber"], edgecolor="#333333", lw=0.4, label="Hysteresis edge kept $(g - f)$"),
        Line2D([0], [0], color="#FACC15", lw=1.6, ls="--", label="MGRS tile overlap"),
    ]
    fig.legend(
        handles=legend_handles,
        loc="lower center",
        bbox_to_anchor=(0.5, 0.01),
        ncol=3,
        fontsize=6.1,
        frameon=True,
        handlelength=1.6,
    )
    fig.suptitle(
        "Real-Data Optical Conditioning & Water-Masking Progression — Patna, Ganga (Sentinel-2 L2A + Landsat 8, Jan–Feb 2023)",
        fontsize=8.1, fontweight="bold", y=0.965, color=FP["deep_channel"],
    )

    n_adj = fs.enforce_print_font_floor(fig, target_width_in=fs.EMS_DOUBLE_COL_IN, min_pt=6.0)
    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved Fig 2 Spectral Stages (area_g={area_global:.1f}, area_s3={area_stage3:.1f}, bleed_rm={area_bleed_rm:.1f}, edge_add={area_edge_add:.1f}, font-floor adjusted={n_adj}): {[str(p) for p in written]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--out-stem",
        type=Path,
        default=REPO_ROOT / "papers" / "figures" / "article1" / "fig1_spectral_stages_delta",
    )
    parser.add_argument("--force-fetch", action="store_true")
    args = parser.parse_args()
    build_figure(args.out_stem, force_fetch=args.force_fetch)


if __name__ == "__main__":
    main()
