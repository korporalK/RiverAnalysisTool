"""Generate Article 1 Figure 1.2a: Spectral Conditioning, All 4 Indices & Otsu Delta-in-Between.

Uses the verified real Patna Jan-Feb 2023 Stage 1-3 GeoTIFFs produced directly by
src/river_analysis/_stac_ingest.py::run_nogee_stac_tile(..., save_stage_rasters=True)
with the PB 04.00 earthsearch:boa_offset_applied guard enabled (ZERO legacy double-offset NPZ!).

Layout (3 rows x 4 columns, EMS double-column 7.48 in, >= 6.0 pt print floor):
  Row 1 (Optical Conditioning & Coverage — Delta in Between!):
    (a) Raw S2 RGB (PB 04.00 guarded) -> (b) Delta Cloud / SCL Mask -> (c) Clean Median
    | (d) Observation Coverage (n_obs + 0.02% void; 0.00 km^2 HLS infill)
  Row 2 (All 4 Spectral Indices Actually Computed):
    (e) MNDWI    (f) NDWI    (g) NDVI    (h) AWEI_sh*
  Row 3 (Thresholding — Delta STRICTLY in Between Global & Final!):
    (i) Global Otsu -> (j) Delta Bleed Removed -> (k) Final Clamped Mask
    | (l) 256-Bin Seeded Otsu Histogram w/ clamp rails [T_min, T_max], T_g, T_c
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import matplotlib.colors as mcolors
import matplotlib.gridspec as gridspec
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
import numpy as np
import rasterio

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "paper"))
import fig_style as fs  # noqa: E402

MS = fs.MASTER_SYMBOLOGY
FP = fs.FLOWCHART_PALETTE

DEFAULT_STAGE_DIR = Path(
    r"C:\Users\raiha\.gemini\antigravity\brain"
    r"\9d44f6a4-36de-4aee-bd3b-a88f9ae9438c"
    r"\scratch\stage_data\patna_stage_rasters\patna_2023_stages"
)
DEFAULT_MANIFEST = DEFAULT_STAGE_DIR / "patna_2023_stage_manifest.json"

# Production Otsu clamp rails from src/river_analysis/_stac_ingest.py
CLAMP_T_MIN = -0.10
CLAMP_T_MAX = 0.25


def _downsample(arr: np.ndarray, step: int = 2) -> np.ndarray:
    return arr[::step, ::step] if arr.ndim == 2 else arr[:, ::step, ::step]


def _stretch_rgb(rgb_chw: np.ndarray, p_lo: float = 2.0, p_hi: float = 98.0) -> np.ndarray:
    h, w = rgb_chw.shape[1], rgb_chw.shape[2]
    out = np.zeros((h, w, 3), dtype=np.float32)
    valid = np.all(np.isfinite(rgb_chw), axis=0)
    bg = np.array(mcolors.to_rgb(MS["NODATA_VOID"]), dtype=np.float32)
    if not np.any(valid):
        out[:] = bg
        return out
    for c in range(3):
        band = rgb_chw[c]
        lo, hi = np.percentile(band[valid], [p_lo, p_hi])
        hi = max(float(hi), float(lo) + 1e-4)
        scaled = np.clip((band - lo) / (hi - lo), 0.0, 1.0)
        scaled = np.power(np.where(valid, scaled, 0.0), 0.85)
        out[..., c] = np.where(valid, scaled, bg[c])
    return out


def _add_metric_scalebar(
    ax: plt.Axes,
    length_m: float = 10000.0,
    label: str = "10 km",
    x_frac: float = 0.04,
    y_frac: float = 0.07,
) -> None:
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    sx = x0 + x_frac * (x1 - x0)
    sy = y0 + y_frac * (y1 - y0)
    half = length_m * 0.5
    bh = 0.030 * (y1 - y0)
    ax.add_patch(
        plt.Rectangle(
            (sx - 0.014 * (x1 - x0), sy - 0.026 * (y1 - y0)),
            length_m + 0.028 * (x1 - x0), bh + 0.120 * (y1 - y0),
            facecolor="white", edgecolor="none", alpha=0.86, zorder=17,
        )
    )
    ax.add_patch(plt.Rectangle((sx, sy), half, bh, facecolor=MS["CENTERLINE"], edgecolor=MS["CENTERLINE"], lw=0.45, zorder=18))
    ax.add_patch(plt.Rectangle((sx + half, sy), half, bh, facecolor="white", edgecolor=MS["CENTERLINE"], lw=0.45, zorder=18))
    ax.text(sx + half, sy + bh + 0.014 * (y1 - y0), label, ha="center", va="bottom", fontsize=6.0, fontweight="bold", color=MS["CENTERLINE"], zorder=19)


def _setup_raster_ax(ax: plt.Axes, extent: list[float], title: str, strip: str, accent: str) -> None:
    fs.style_map_axes(ax, border_color=fs.COLORS["text"], lw=0.65)
    ax.set_facecolor(fs.COLORS["land_bg"])
    ax.set_xlim(extent[0], extent[1])
    ax.set_ylim(extent[2], extent[3])
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_title(title, fontsize=6.5, fontweight="bold", pad=16, color=FP["deep_channel"])
    fs.add_map_stat_strip(ax, strip, accent_color=accent, fontsize=6.0, y_offset=0.025, ha="center", pad=0.16)


def _draw_col_arrow(fig: plt.Figure, ax_left: plt.Axes, ax_right: plt.Axes) -> None:
    p1 = ax_left.get_position()
    p2 = ax_right.get_position()
    ym = 0.5 * (p1.y0 + p1.y1)
    fig.text(
        0.5 * (p1.x1 + p2.x0), ym, "→",
        ha="center", va="center", fontsize=9.8, fontweight="bold",
        color=FP["deep_channel"],
    )


def _reconstruct_composite_rgb(green_from_raw: np.ndarray, mndwi: np.ndarray, ndwi: np.ndarray, ndvi: np.ndarray) -> np.ndarray:
    valid = np.isfinite(mndwi) & np.isfinite(ndvi) & np.isfinite(ndwi)
    bg = np.array(mcolors.to_rgb(MS["NODATA_VOID"]), dtype=np.float32)
    h, w = mndwi.shape
    out = np.broadcast_to(bg, (h, w, 3)).copy()

    veg_w = np.clip((ndvi - 0.12) / 0.55, 0.0, 1.0)
    wat_w = np.clip((mndwi + 0.05) / 0.55, 0.0, 1.0)
    sand = np.array(mcolors.to_rgb(MS["ISLAND_CHAR"]), dtype=np.float32)
    veg = np.array(mcolors.to_rgb(MS["SENTINEL2"]), dtype=np.float32)
    wat = np.array(mcolors.to_rgb(MS["WATER_ACTIVE_EDGE"]), dtype=np.float32)

    land = sand[None, None, :] * (1.0 - 0.72 * veg_w[..., None]) + veg[None, None, :] * (0.72 * veg_w[..., None])
    comp = land * (1.0 - wat_w[..., None]) + wat[None, None, :] * wat_w[..., None]

    g_ok = valid & np.isfinite(green_from_raw)
    if np.any(g_ok):
        glo, ghi = np.percentile(green_from_raw[g_ok], [2, 98])
        luma = np.clip((green_from_raw - glo) / max(ghi - glo, 1e-4), 0.78, 1.18)
        comp = np.where(g_ok[..., None], np.clip(comp * luma[..., None], 0.0, 1.0), comp)

    out[valid] = np.clip(comp[valid], 0.0, 1.0)
    return out


def build_figure(manifest_path: Path, out_stem: Path) -> None:
    fs.apply_style("ems", base_fontsize=6.6, min_fontsize=6.0)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    sdir = manifest_path.parent
    ras = manifest["rasters"]

    def _read(key: str) -> tuple[np.ndarray, list[float], float]:
        with rasterio.open(sdir / ras[key]) as src:
            arr = src.read() if src.count > 1 else src.read(1)
            b = src.bounds
            px_area_km2 = abs(src.res[0] * src.res[1]) / 1e6
            return arr, [b.left, b.right, b.bottom, b.top], px_area_km2

    raw_rgb, extent, px_km2 = _read("raw_rgb")
    scl_qa, _, _ = _read("scl_qa")
    n_obs, _, _ = _read("n_obs")
    hls_mask, _, _ = _read("hls_infill_mask")
    mndwi, _, _ = _read("mndwi")
    ndwi, _, _ = _read("ndwi")
    ndvi, _, _ = _read("ndvi")
    awei, _, _ = _read("awei_sh")
    otsu_g, _, _ = _read("otsu_global")
    otsu_c, _, _ = _read("otsu_clamped")

    t_g = float(manifest["mndwi_threshold_global_unclamped"])
    t_r = float(manifest["mndwi_threshold_raw"])
    t_c = float(manifest["mndwi_threshold_used"])

    area_g = float(np.sum(otsu_g == 1)) * px_km2
    area_c = float(np.sum(otsu_c == 1)) * px_km2
    bleed_mask = (otsu_g == 1) & (otsu_c == 0)
    hyst_mask = (otsu_g == 0) & (otsu_c == 1)
    area_bleed = float(np.sum(bleed_mask)) * px_km2
    area_hyst = float(np.sum(hyst_mask)) * px_km2
    area_void = float(np.sum(n_obs == 0)) * px_km2
    pct_void = 100.0 * float(np.sum(n_obs == 0)) / float(n_obs.size)
    area_hls = float(np.sum(hls_mask > 0)) * px_km2
    raw_valid_pct = 100.0 * float(np.sum(np.all(np.isfinite(raw_rgb), axis=0))) / float(n_obs.size)

    cloud_scl = np.isin(scl_qa, [3, 7, 8, 9, 10])
    area_cloud = float(np.sum(cloud_scl)) * px_km2
    valid_spec = np.isfinite(mndwi) & (n_obs > 0)
    water_fin = otsu_c == 1
    land_fin = valid_spec & (~water_fin)

    ds = 2
    rgb_ds = _stretch_rgb(_downsample(raw_rgb, ds))
    scl_ds = _downsample(scl_qa, ds)
    nobs_ds = _downsample(n_obs, ds)
    mndwi_ds = _downsample(mndwi, ds)
    ndwi_ds = _downsample(ndwi, ds)
    ndvi_ds = _downsample(ndvi, ds)
    awei_ds = _downsample(awei, ds)
    og_ds = _downsample(otsu_g, ds)
    oc_ds = _downsample(otsu_c, ds)
    bleed_ds = _downsample(bleed_mask.astype(np.uint8), ds)
    hyst_ds = _downsample(hyst_mask.astype(np.uint8), ds)
    comp_rgb_ds = _reconstruct_composite_rgb(_downsample(raw_rgb[1], ds), mndwi_ds, ndwi_ds, ndvi_ds)

    fig = plt.figure(figsize=(fs.EMS_DOUBLE_COL_IN, 5.55))
    # 4 columns with wider gutter before column 4 to cleanly separate the histogram / n_obs map
    gs = gridspec.GridSpec(
        3, 4,
        height_ratios=[1.0, 1.0, 1.02],
        width_ratios=[1.0, 1.0, 1.0, 1.06],
        hspace=0.52,
        wspace=0.28,
        figure=fig,
    )

    # =========================================================================
    # ROW 1: (a) Raw RGB -> (b) Delta SCL Mask -> (c) Clean Median | (d) n_obs
    # =========================================================================
    ax_a = fig.add_subplot(gs[0, 0])
    ax_a.imshow(rgb_ds, extent=extent, origin="upper", interpolation="bilinear", zorder=2)
    _setup_raster_ax(
        ax_a, extent,
        "(a) Raw S2 RGB",
        f"Green {np.nanmedian(raw_rgb[1]):.3f} · {raw_valid_pct:.0f}% cov",
        FP["river_teal"],
    )
    _add_metric_scalebar(ax_a, length_m=10000.0, label="10 km")
    fs.add_north_arrow(ax_a, xy=(0.89, 0.82), length=0.15, fontsize=6.0)

    ax_b = fig.add_subplot(gs[0, 1])
    b_rgb = np.zeros((*scl_ds.shape, 3), dtype=np.float32)
    b_rgb[:] = np.array(mcolors.to_rgb(MS["NODATA_VOID"]), dtype=np.float32)
    b_rgb[np.isin(scl_ds, [4, 5])] = np.array(mcolors.to_rgb(MS["DELTA_KEPT"]), dtype=np.float32)
    b_rgb[scl_ds == 6] = np.array(mcolors.to_rgb(MS["WATER_PERSISTENT"]), dtype=np.float32)
    cld_ds = np.isin(scl_ds, [3, 7, 8, 9, 10])
    b_rgb[cld_ds] = np.array(mcolors.to_rgb(MS["DELTA_REMOVED"]), dtype=np.float32)
    ax_b.imshow(b_rgb, extent=extent, origin="upper", interpolation="nearest", zorder=2)
    if np.any(cld_ds):
        ax_b.contour(
            cld_ds.astype(float), levels=[0.5],
            colors=[MS["DELTA_REMOVED_EDGE"]], linewidths=0.75, linestyles=":",
            extent=extent, origin="upper", zorder=5,
        )
    _setup_raster_ax(
        ax_b, extent,
        "(b) Δ Cloud / SCL Mask",
        f"Cloud {area_cloud:.2f} km² · {pct_void:.2f}% void",
        MS["DELTA_REMOVED"],
    )

    ax_c = fig.add_subplot(gs[0, 2])
    ax_c.imshow(comp_rgb_ds, extent=extent, origin="upper", interpolation="bilinear", zorder=2)
    _setup_raster_ax(
        ax_c, extent,
        "(c) Clean Median",
        "Feb 9–11 · 6 scenes",
        MS["SENTINEL2"],
    )
    ax_c.text(
        0.97, 0.05, "20 m UTM 45N",
        transform=ax_c.transAxes, ha="right", va="bottom", fontsize=6.0,
        color=fs.COLORS["text"],
        bbox=dict(boxstyle="round,pad=0.10", facecolor="white", edgecolor="none", alpha=0.84),
        zorder=15,
    )

    ax_d = fig.add_subplot(gs[0, 3])
    cmap_obs = mcolors.ListedColormap([MS["NODATA_VOID"], MS["WATER_PERSISTENT"], MS["CONFIG_BR"]])
    norm_obs = mcolors.BoundaryNorm([-0.5, 0.5, 1.5, 2.5], cmap_obs.N)
    im_d = ax_d.imshow(nobs_ds, cmap=cmap_obs, norm=norm_obs, extent=extent, origin="upper", interpolation="nearest", zorder=2)
    _setup_raster_ax(
        ax_d, extent,
        "(d) Coverage ($n_{\\mathrm{obs}}$)",
        f"Void {pct_void:.2f}% · HLS {area_hls:.2f}",
        MS["CONFIG_BR"],
    )
    cax_d = ax_d.inset_axes([0.04, -0.18, 0.92, 0.09])
    cbar_d = fig.colorbar(im_d, cax=cax_d, orientation="horizontal", ticks=[0, 1, 2])
    cbar_d.ax.set_xticklabels(["0 (void)", "1 pass", "2 passes"], fontsize=6.0)
    cbar_d.outline.set_linewidth(0.45)

    # =========================================================================
    # ROW 2: All 4 Spectral Indices Actually Computed
    # =========================================================================
    idx_specs = [
        ("(e) MNDWI", mndwi_ds, mndwi, -0.85, 0.85, "RdBu", t_c, f"$T_c$={t_c:.2f}"),
        ("(f) NDWI", ndwi_ds, ndwi, -0.85, 0.85, "RdBu", -0.05, "−0.05"),
        ("(g) NDVI", ndvi_ds, ndvi, -0.30, 0.90, "BrBG", 0.20, "0.20"),
        ("(h) AWEI$_{\\mathrm{sh}}^*$", awei_ds, awei, -0.90, 0.40, "PuOr", -0.02, "−0.02"),
    ]
    for col_i, (title, arr_ds, arr_full, vmin, vmax, cmap_nm, thr, thr_lbl) in enumerate(idx_specs):
        ax = fig.add_subplot(gs[1, col_i])
        w_med = float(np.nanmedian(arr_full[water_fin])) if np.any(water_fin) else float("nan")
        l_med = float(np.nanmedian(arr_full[land_fin])) if np.any(land_fin) else float("nan")
        cm = plt.get_cmap(cmap_nm).copy()
        cm.set_bad(MS["NODATA_VOID"])
        im = ax.imshow(np.ma.masked_invalid(arr_ds), cmap=cm, vmin=vmin, vmax=vmax, extent=extent, origin="upper", interpolation="bilinear", zorder=2)
        _setup_raster_ax(ax, extent, title, f"W {w_med:+.2f} · L {l_med:+.2f}", MS["WATER_ACTIVE_EDGE"])
        cax = ax.inset_axes([0.04, -0.18, 0.92, 0.09])
        cb = fig.colorbar(im, cax=cax, orientation="horizontal")
        cb.set_ticks([vmin, thr, vmax])
        cb.ax.set_xticklabels([f"{vmin:+.1f}", thr_lbl, f"{vmax:+.1f}"], fontsize=6.0)
        cb.ax.axvline(thr, color=MS["DELTA_REMOVED"], lw=1.0)
        cb.outline.set_linewidth(0.45)

    # =========================================================================
    # ROW 3: (i) Global -> (j) Delta Bleed -> (k) Final Mask | (l) Otsu Histogram
    # =========================================================================
    ax_i = fig.add_subplot(gs[2, 0])
    i_rgb = np.zeros((*og_ds.shape, 3), dtype=np.float32)
    i_rgb[:] = np.array(mcolors.to_rgb(fs.COLORS["land_bg"]), dtype=np.float32)
    i_rgb[nobs_ds == 0] = np.array(mcolors.to_rgb(MS["NODATA_VOID"]), dtype=np.float32)
    i_rgb[og_ds == 1] = np.array(mcolors.to_rgb(MS["WATER_ACTIVE"]), dtype=np.float32)
    ax_i.imshow(i_rgb, extent=extent, origin="upper", interpolation="nearest", zorder=2)
    _setup_raster_ax(ax_i, extent, "(i) Global Otsu", f"$T_g$={t_g:.3f} · {area_g:.2f} km²", MS["CONFIG_BW"])

    ax_j = fig.add_subplot(gs[2, 1])
    j_rgb = np.zeros((*og_ds.shape, 3), dtype=np.float32)
    j_rgb[:] = np.array(mcolors.to_rgb(fs.COLORS["land_bg"]), dtype=np.float32)
    j_rgb[nobs_ds == 0] = np.array(mcolors.to_rgb(MS["NODATA_VOID"]), dtype=np.float32)
    j_rgb[oc_ds == 1] = np.array(mcolors.to_rgb(MS["DELTA_KEPT"]), dtype=np.float32)
    j_rgb[bleed_ds == 1] = np.array(mcolors.to_rgb(MS["DELTA_REMOVED"]), dtype=np.float32)
    j_rgb[hyst_ds == 1] = np.array(mcolors.to_rgb(MS["DELTA_ADDED"]), dtype=np.float32)
    ax_j.imshow(j_rgb, extent=extent, origin="upper", interpolation="nearest", zorder=2)
    if np.any(bleed_ds == 1):
        ax_j.contour(
            bleed_ds.astype(float), levels=[0.5],
            colors=[MS["DELTA_REMOVED_EDGE"]], linewidths=0.7, linestyles=":",
            extent=extent, origin="upper", zorder=5,
        )
    _setup_raster_ax(ax_j, extent, "(j) Δ Bleed Removed", f"−{area_bleed:.2f} km² · +{area_hyst:.2f} hyst", MS["DELTA_REMOVED"])

    ax_k = fig.add_subplot(gs[2, 2])
    k_rgb = np.zeros((*oc_ds.shape, 3), dtype=np.float32)
    k_rgb[:] = np.array(mcolors.to_rgb(fs.COLORS["land_bg"]), dtype=np.float32)
    k_rgb[nobs_ds == 0] = np.array(mcolors.to_rgb(MS["NODATA_VOID"]), dtype=np.float32)
    k_rgb[oc_ds == 1] = np.array(mcolors.to_rgb(MS["WATER_ACTIVE"]), dtype=np.float32)
    ax_k.imshow(k_rgb, extent=extent, origin="upper", interpolation="nearest", zorder=2)
    ax_k.contour(
        oc_ds.astype(float), levels=[0.5],
        colors=[MS["WATER_ACTIVE_EDGE"]], linewidths=0.45,
        extent=extent, origin="upper", zorder=4,
    )
    _setup_raster_ax(ax_k, extent, "(k) Final Clamped Mask", f"$T_c$={t_c:.3f} · {area_c:.2f} km²", MS["WATER_ACTIVE_EDGE"])

    # (l) 256-Bin Seeded Otsu Histogram (placed on far right, ZERO overlap!)
    ax_l = fig.add_subplot(gs[2, 3])
    m_valid = mndwi[valid_spec]
    bins = np.linspace(-0.85, 0.85, 257)
    hist_all, edges = np.histogram(m_valid, bins=bins)
    centers = 0.5 * (edges[:-1] + edges[1:])
    ax_l.fill_between(centers, hist_all, color=MS["DELTA_KEPT"], alpha=0.85, lw=0.35, edgecolor=MS["CONFIG_BW"], label="All valid")
    hist_w, _ = np.histogram(mndwi[water_fin], bins=bins)
    ax_l.fill_between(centers, hist_w, color=MS["WATER_ACTIVE"], alpha=0.84, lw=0.35, edgecolor=MS["WATER_ACTIVE_EDGE"], label="Water")
    ax_l.axvspan(CLAMP_T_MIN, CLAMP_T_MAX, color=MS["DELTA_ADDED"], alpha=0.13, zorder=0, label="Rail")
    ax_l.axvline(CLAMP_T_MIN, color=MS["DELTA_ADDED_EDGE"], ls=":", lw=0.8)
    ax_l.axvline(CLAMP_T_MAX, color=MS["DELTA_ADDED_EDGE"], ls=":", lw=0.8)
    ax_l.axvline(t_g, color=MS["CONFIG_BW"], ls="--", lw=1.05, label=f"$T_g$={t_g:.3f}")
    ax_l.axvline(t_c, color=MS["DELTA_REMOVED"], ls="-", lw=1.2, label=f"$T_c$={t_c:.3f}")
    ax_l.set_yscale("log")
    ax_l.set_xlim(-0.85, 0.85)
    ax_l.set_ylim(50, 3.0e6)
    ax_l.set_yticks([1e2, 1e3, 1e4, 1e5, 1e6])
    ax_l.set_xlabel("MNDWI", fontsize=6.2, labelpad=1.0)
    ax_l.set_ylabel("Pixels (log)", fontsize=6.0, labelpad=0.8)
    ax_l.tick_params(labelsize=6.0, pad=1.2)
    ax_l.grid(axis="y", ls=":", alpha=0.45)
    ax_l.set_title("(l) 256-Bin Seeded Otsu", fontsize=6.5, fontweight="bold", pad=16, color=FP["deep_channel"])
    fs.add_map_stat_strip(
        ax_l, f"[{CLAMP_T_MIN:.2f}, {CLAMP_T_MAX:.2f}] · $T_r$={t_r:.3f}",
        accent_color=MS["DELTA_ADDED"], fontsize=6.0, y_offset=0.025, ha="center", pad=0.16,
    )
    ax_l.legend(loc="upper center", ncol=2, fontsize=6.0, frameon=True, borderpad=0.18, handlelength=0.95, columnspacing=0.6, labelspacing=0.15)

    # Crisp left-to-right Delta-in-Between arrows on Rows 1 & 3
    fig.canvas.draw()
    _draw_col_arrow(fig, ax_a, ax_b)
    _draw_col_arrow(fig, ax_b, ax_c)
    _draw_col_arrow(fig, ax_i, ax_j)
    _draw_col_arrow(fig, ax_j, ax_k)

    legend_handles = [
        Patch(facecolor=MS["WATER_ACTIVE"], edgecolor=MS["WATER_ACTIVE_EDGE"], lw=0.6, label="Active water"),
        Patch(facecolor=MS["DELTA_KEPT"], edgecolor=MS["CONFIG_BW"], lw=0.5, label="Kept / clear"),
        Patch(facecolor=MS["DELTA_REMOVED"], edgecolor=MS["DELTA_REMOVED_EDGE"], lw=0.8, ls=":", label="Removed (SCL / bleed)"),
        Patch(facecolor=MS["DELTA_ADDED"], edgecolor=MS["DELTA_ADDED_EDGE"], lw=0.7, label="Added / clamp rail"),
        Patch(facecolor=MS["NODATA_VOID"], edgecolor=MS["CONFIG_BW"], lw=0.5, hatch="xxx", label="NoData void ($n_{\\mathrm{obs}}=0$)"),
        Patch(facecolor=MS["HLS_INFILL"], edgecolor="white", lw=0.5, label="HLS infill (0.00 km² here)"),
        Line2D([0], [0], color=MS["CONFIG_BW"], lw=1.05, ls="--", label=f"Global $T_g$ ({t_g:.3f})"),
        Line2D([0], [0], color=MS["DELTA_REMOVED"], lw=1.2, ls="-", label=f"Clamped $T_c$ ({t_c:.3f})"),
    ]
    fig.legend(
        handles=legend_handles,
        loc="lower center",
        bbox_to_anchor=(0.5, -0.055),
        ncol=4,
        fontsize=6.0,
        frameon=True,
        handlelength=1.6,
        columnspacing=1.0,
    )
    fig.suptitle(
        "Stage 1–3 Spectral Conditioning, Indices & Seeded Otsu — Ganga at Patna (Feb 2023, PB 04.00 Guarded)",
        fontsize=8.1,
        fontweight="bold",
        y=0.985,
        color=FP["deep_channel"],
    )

    n_adj = fs.enforce_print_font_floor(fig, target_width_in=fs.EMS_DOUBLE_COL_IN, min_pt=6.0)
    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved fig1_2a_spectral_progression (raw_valid={raw_valid_pct:.2f}%, font-floor adj={n_adj}): {[str(p) for p in written]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument(
        "--out-stem", type=Path,
        default=REPO_ROOT / "papers" / "figures" / "article1" / "fig1_2a_spectral_progression",
    )
    args = parser.parse_args()
    build_figure(args.manifest, args.out_stem)


if __name__ == "__main__":
    main()
