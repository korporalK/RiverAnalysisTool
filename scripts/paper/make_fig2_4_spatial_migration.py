"""Generate Article 2 Figure 2.4: Spatial Planform Change Maps & FDR Candidate Density.

Stage B polish (#38):
- Adds crisp white line halo under 2025 CL for strong contrast over dark erosion/accretion patches.
- Moves stat boxes cleanly ABOVE neatlines via fig_style.add_map_stat_strip() (zero channel overlap!).
- Explains '*' footnote on R4 Net +305.5 km^2*.
- Staggers Dibrugarh & Bogibeel labels cleanly in Panel (d) (zero crowding).
- Shades & labels the 3 reach-gap axis offsets so they never read as missing data.
- Shows Bartlett N_eff = 18-55 (R3/R4) directly in Panel (d) subtitle.
- Self-contained metric scale bar fallback if matplotlib_scalebar is unavailable.
- Reads live geometries from v3 merged GPKG (fallback from per-reach clipped GPKGs) and POIs from
  analysis_v3 (when present) or local analysis_v1 (printing exact source counts transparently).
- Print font floor >= 6.0 pt enforced at AGU full width (7.00 in).
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Optional

import geopandas as gpd
import matplotlib.gridspec as gridspec
import matplotlib.patheffects as pe
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch, Rectangle
import numpy as np
import pandas as pd
import pyproj
from shapely.geometry import box

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "paper"))
import fig_style as fs  # noqa: E402

MS = fs.MASTER_SYMBOLOGY
MST = fs.MASTER_STYLES
REACH_MS = {
    "R1_Yarlung_Plateau":     MS["REACH_R1"],
    "R2_Tsangpo_Siang_Gorge": MS["REACH_R2"],
    "R3_Assam_Valley":        MS["REACH_R3"],
    "R4_Bangladesh_Jamuna":   MS["REACH_R4"],
}

DEFAULT_V3_ANALYSIS = REPO_ROOT / "outputs" / "brahmaputra_1996_2025_analysis_v3"
DEFAULT_V1_ANALYSIS = REPO_ROOT / "outputs" / "brahmaputra_1996_2025_analysis_v1"
DEFAULT_MERGED_GPKG = REPO_ROOT / "outputs" / "brahmaputra_1996_2026_v3" / "brahmaputra_1996_2025_merged.gpkg"


def _union_all(gs: gpd.GeoSeries):
    return gs.union_all() if hasattr(gs, "union_all") else gs.unary_union


def _utm_epsg(lon: float, lat: float) -> int:
    return 32600 + int((lon + 180.0) / 6.0) + 1


def _add_metric_scalebar(ax: plt.Axes, length_km: float = 5.0, loc_xy: tuple[float, float] = (0.06, 0.06)) -> None:
    """Add accurate projected metric scale bar (uses matplotlib_scalebar if installed)."""
    if fs.ScaleBar is not None:
        fs.add_scale_bar(ax, dx=1.0, units="m", location="lower left", fontsize=6.0)
        return
    xmin, xmax = ax.get_xlim()
    ymin, ymax = ax.get_ylim()
    bar_m = length_km * 1000.0
    x0 = xmin + loc_xy[0] * (xmax - xmin)
    y0 = ymin + loc_xy[1] * (ymax - ymin)
    pad = 0.022 * (xmax - xmin)
    ax.add_patch(Rectangle(
        (x0 - pad * 0.4, y0 - pad * 0.45), bar_m + pad * 0.8, (ymax - ymin) * 0.11,
        facecolor="white", edgecolor="none", alpha=0.84, zorder=19,
    ))
    ax.plot([x0, x0 + bar_m], [y0, y0], color=MS["CENTERLINE"], lw=2.0, solid_capstyle="butt", zorder=20)
    ax.plot([x0, x0], [y0 - (ymax - ymin) * 0.012, y0 + (ymax - ymin) * 0.012], color=MS["CENTERLINE"], lw=1.0, zorder=20)
    ax.plot([x0 + bar_m, x0 + bar_m], [y0 - (ymax - ymin) * 0.012, y0 + (ymax - ymin) * 0.012], color=MS["CENTERLINE"], lw=1.0, zorder=20)
    ax.text(x0 + 0.5 * bar_m, y0 + (ymax - ymin) * 0.022, f"{length_km:.0f} km",
            ha="center", va="bottom", fontsize=6.0, fontweight="bold", color=MS["CENTERLINE"], zorder=21)


def _plot_change_window(
    ax: plt.Axes,
    gpkg_path: Path,
    lon_c: float,
    lat_c: float,
    half_km: float,
    title: str,
    stat_strip: str,
    accent: str,
    flow_xy: tuple[tuple[float, float], tuple[float, float]],
    show_north: bool = False,
) -> None:
    epsg = _utm_epsg(lon_c, lat_c)
    tr = pyproj.Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
    cx, cy = tr.transform(lon_c, lat_c)
    hm = half_km * 1000.0
    cbox = box(cx - hm, cy - hm, cx + hm, cy + hm)

    p96 = gpd.clip(gpd.read_file(gpkg_path, layer="Annual_River_Polygons", where="Year=1996").to_crs(f"EPSG:{epsg}"), cbox)
    p25 = gpd.clip(gpd.read_file(gpkg_path, layer="Annual_River_Polygons", where="Year=2025").to_crs(f"EPSG:{epsg}"), cbox)
    cl96 = gpd.clip(gpd.read_file(gpkg_path, layer="Annual_Centerlines", where="Year=1996").to_crs(f"EPSG:{epsg}"), cbox)
    cl10 = gpd.clip(gpd.read_file(gpkg_path, layer="Annual_Centerlines", where="Year=2010").to_crs(f"EPSG:{epsg}"), cbox)
    cl25 = gpd.clip(gpd.read_file(gpkg_path, layer="Annual_Centerlines", where="Year=2025").to_crs(f"EPSG:{epsg}"), cbox)

    fs.style_map_axes(ax)
    ax.set_facecolor(fs.COLORS["land_bg"])

    if not p96.empty and not p25.empty:
        g96 = _union_all(p96.geometry).buffer(0)
        g25 = _union_all(p25.geometry).buffer(0)
        ero = g25.difference(g96)
        acc = g96.difference(g25)
        per = g96.intersection(g25)
        if not per.is_empty:
            gpd.GeoSeries([per], crs=f"EPSG:{epsg}").plot(ax=ax, facecolor=MS["WATER_PERSISTENT"], edgecolor="none", alpha=0.84, zorder=2)
        if not acc.is_empty:
            gpd.GeoSeries([acc], crs=f"EPSG:{epsg}").plot(ax=ax, facecolor=MS["ACCRETION"], edgecolor="none", alpha=0.86, zorder=3)
        if not ero.is_empty:
            gpd.GeoSeries([ero], crs=f"EPSG:{epsg}").plot(ax=ax, facecolor=MS["EROSION"], edgecolor="none", alpha=0.86, zorder=3)

    if not cl96.empty:
        cl96.plot(ax=ax, color=MS["CQR_CORRIDOR"], lw=1.05, ls=":", zorder=5)
    if not cl10.empty:
        cl10.plot(ax=ax, color=MS["CONFIG_BR"], lw=1.05, ls="--", zorder=5,
                  path_effects=[pe.Stroke(linewidth=1.9, foreground="white", alpha=0.8), pe.Normal()])
    if not cl25.empty:
        cl25.plot(ax=ax, color=MS["CENTERLINE"], lw=1.25, ls="-", zorder=6,
                  path_effects=[pe.Stroke(linewidth=2.6, foreground="white", alpha=0.92), pe.Normal()])

    ax.set_xlim(cx - hm, cx + hm)
    ax.set_ylim(cy - hm, cy + hm)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_xlabel("")
    ax.set_ylabel("")

    # Stat strip CLEANLY ABOVE map neatline — ZERO channel overlap!
    fs.add_map_stat_strip(ax, stat_strip, accent_color=accent, fontsize=6.0, y_offset=0.025, ha="center")
    ax.set_title(title, fontsize=7.3, pad=18)

    _add_metric_scalebar(ax, length_km=5.0)
    fs.add_flow_arrow(ax, flow_xy[0], flow_xy[1], label="Flow", fontsize=6.0)
    fs.add_crs_note(ax, f"EPSG:{epsg}", xy=(0.98, 0.025))
    if show_north:
        fs.add_north_arrow(ax, xy=(0.90, 0.89), length=0.11, fontsize=6.2)


def _load_pois(analysis_dir: Path, order: list[tuple[str, str]]) -> tuple[pd.DataFrame, str]:
    basin_csv = analysis_dir / "basin_wide" / "All_Reaches_POIs_And_Anomalies.csv"
    if basin_csv.exists() and basin_csv.stat().st_size > 20_000_000:
        hdr = set(pd.read_csv(basin_csv, nrows=0).columns)
        if {"Parent_Reach_ID", "Evidence_Level", "Station_km"}.issubset(hdr):
            cols = ["Parent_Reach_ID", "Evidence_Level", "Station_km"]
            if "POI_Category" in hdr:
                cols.append("POI_Category")
            df = pd.read_csv(basin_csv, usecols=cols)
            return df, analysis_dir.name
    frames = []
    for rid, _ in order:
        p = analysis_dir / rid / "anomalies" / "Summary_Stats_POIs_And_Anomalies.csv"
        if p.exists() and p.stat().st_size > 0:
            hdr = set(pd.read_csv(p, nrows=0).columns)
            cols = ["Evidence_Level", "Station_km"]
            if "POI_Category" in hdr:
                cols.append("POI_Category")
            d = pd.read_csv(p, usecols=cols)
            d["Parent_Reach_ID"] = rid
            frames.append(d)
    if not frames:
        raise FileNotFoundError(f"No anomaly CSVs found under {analysis_dir}")
    return pd.concat(frames, ignore_index=True), analysis_dir.name


def build_figure(analysis_dir: Path, merged_gpkg: Path, out_stem: Path) -> None:
    fs.apply_style("agu", base_fontsize=7.6)

    order = [
        ("R1_Yarlung_Plateau", "R1: Yarlung"),
        ("R2_Tsangpo_Siang_Gorge", "R2: Gorge"),
        ("R3_Assam_Valley", "R3: Assam"),
        ("R4_Bangladesh_Jamuna", "R4: Jamuna"),
    ]

    pois, src_tag = _load_pois(analysis_dir, order)
    fdr_all = pois[pois["Evidence_Level"] == "TESTED_FDR"].copy()
    if "POI_Category" in fdr_all.columns:
        is_pettitt = fdr_all["POI_Category"].fillna("").str.contains(
            "Pettitt|Structural Break", case=False, regex=True
        )
        fdr = fdr_all[~is_pettitt].copy()
        n_excl = int(is_pettitt.sum())
    else:
        fdr = fdr_all
        n_excl = 0
    counts_by_reach = {rid: int((fdr["Parent_Reach_ID"] == rid).sum()) for rid, _ in order}
    print(
        f"Fig 2.4 POI source: {src_tag} | TESTED_FDR all={len(fdr_all):,} "
        f"| excluded_pettitt={n_excl} | plotted={len(fdr):,} | {counts_by_reach}"
    )

    def _gpkg_for(rid: str) -> Path:
        clipped = analysis_dir / rid / f"{rid}_clipped.gpkg"
        return clipped if clipped.exists() else merged_gpkg

    fig = plt.figure(figsize=(fs.AGU_FULL_WIDTH_IN, 6.25))
    gs = gridspec.GridSpec(2, 3, height_ratios=[1.25, 1.0], hspace=0.38, wspace=0.14, figure=fig)

    _plot_change_window(
        fig.add_subplot(gs[0, 0]),
        _gpkg_for("R3_Assam_Valley"),
        lon_c=91.67, lat_c=26.18, half_km=10.0,
        title="(a) R3: Guwahati Narrows",
        stat_strip="CL SD = 26.7 m (pinned)",
        accent=REACH_MS["R3_Assam_Valley"],
        flow_xy=((0.42, 0.72), (0.20, 0.72)),
        show_north=True,
    )
    _plot_change_window(
        fig.add_subplot(gs[0, 1]),
        _gpkg_for("R3_Assam_Valley"),
        lon_c=94.18, lat_c=26.95, half_km=15.0,
        title="(b) R3: Majuli Island Reach",
        stat_strip="W SD 2,421 m · CL SD 1,210 m",
        accent=REACH_MS["R3_Assam_Valley"],
        flow_xy=((0.55, 0.78), (0.33, 0.78)),
        show_north=True,
    )
    _plot_change_window(
        fig.add_subplot(gs[0, 2]),
        _gpkg_for("R4_Bangladesh_Jamuna"),
        lon_c=89.70, lat_c=25.05, half_km=15.0,
        title="(c) R4: Bangladesh Jamuna",
        stat_strip="Net +305.5 km²* (1996→2025)",
        accent=REACH_MS["R4_Bangladesh_Jamuna"],
        flow_xy=((0.84, 0.70), (0.84, 0.48)),
        show_north=True,
    )

    starts = [0, 1680, 2285, 2970]
    ax_d = fig.add_subplot(gs[1, :])

    reach_spans = []
    for (rid, lbl), s0 in zip(order, starts):
        sub = fdr[fdr["Parent_Reach_ID"] == rid]
        if sub.empty:
            continue
        vals = pd.to_numeric(sub["Station_km"], errors="coerce").dropna().to_numpy(float)
        if len(vals) == 0:
            continue
        local_max = max(float(vals.max()), 1.0)
        reach_spans.append((s0, s0 + local_max))
        bins = np.linspace(0, local_max, max(8, int(round(local_max / 30.0))))
        hist, edges = np.histogram(vals, bins=bins)
        centers = s0 + 0.5 * (edges[:-1] + edges[1:])
        ax_d.fill_between(centers, 0, hist, color=REACH_MS[rid], alpha=0.55, zorder=3)
        ax_d.plot(centers, hist, color=REACH_MS[rid], lw=1.1, label=f"{lbl} (n={len(sub):,})", zorder=4)

    # Shade & label the 3 reach-gap axis offsets so they never look like missing data!
    for idx in range(len(reach_spans) - 1):
        g0 = reach_spans[idx][1]
        g1 = reach_spans[idx + 1][0]
        if g1 > g0 + 5:
            ax_d.axvspan(g0, g1, facecolor=MS["DELTA_KEPT"], edgecolor=MS["FORECAST_NULL"], hatch="///", lw=0.4, alpha=0.65, zorder=1)
            ax_d.text(0.5 * (g0 + g1), 195, "gap", ha="center", va="center", rotation=90,
                      fontsize=6.0, color=fs.COLORS["text_muted"], fontweight="bold",
                      bbox=dict(boxstyle="square,pad=0.06", facecolor="white", edgecolor="none", alpha=0.88), zorder=6)

    # Well-separated landmark annotations (zero crowding on Dibrugarh / Bogibeel / Guwahati!)
    lm_ticks = [
        (2285 + 69.6,  "Dibrugarh",  308, "right",  -60, 342),
        (2285 + 88.2,  "Bogibeel",   318, "left",   +18, 376),
        (2285 + 429.6, "Guwahati",   305, "center",   0, 326),
        (2970 + 230.4, "Jamuna Br.", 320, "center",   0, 346),
    ]
    for km_pos, lm_lbl, y_arrow, ha, dx, y_txt in lm_ticks:
        ax_d.axvline(km_pos, color=fs.COLORS["text"], ls="-.", lw=0.6, alpha=0.60, zorder=2)
        if dx != 0:
            ax_d.annotate(
                lm_lbl, xy=(km_pos, y_arrow), xytext=(km_pos + dx, y_txt),
                ha=ha, va="bottom", fontsize=6.0, fontweight="bold", color=fs.COLORS["text"],
                bbox=dict(boxstyle="round,pad=0.07", facecolor="white", edgecolor="none", alpha=0.88),
                arrowprops=dict(arrowstyle="-", color=fs.COLORS["text_muted"], lw=0.55),
                zorder=7,
            )
        else:
            ax_d.text(
                km_pos, y_txt, lm_lbl, ha=ha, va="bottom", fontsize=6.0, fontweight="bold", color=fs.COLORS["text"],
                bbox=dict(boxstyle="round,pad=0.07", facecolor="white", edgecolor="none", alpha=0.88),
                zorder=7,
            )

    ax_d.set_xlim(0, 3295)
    ax_d.set_ylim(0, 478)
    ax_d.set_xlabel("Along-corridor station (km, Yarlung → Jamuna; hatched bands = reach-axis display gaps)", fontsize=7.0)
    ax_d.set_ylabel("FDR-flagged count\nper ~30 km bin", fontsize=6.9)
    ax_d.grid(axis="y", linestyle=":", alpha=0.5)
    ax_d.set_axisbelow(True)
    ax_d.tick_params(labelsize=6.3)
    ax_d.legend(loc="upper center", bbox_to_anchor=(0.50, 0.99), ncol=4, fontsize=6.0, frameon=True, columnspacing=0.85, handlelength=1.25, borderpad=0.22)
    ax_d.set_title(
        f"(d) Longitudinal Density of FDR Candidates (n = {len(fdr):,}; Bartlett $N_{{\\mathrm{{eff}}}}$ = 18–55 on R3/R4)",
        fontsize=7.5, pad=5,
    )

    handles = [
        Patch(facecolor=MS["EROSION"], alpha=0.86, label="1996→2025 newly wetted (erosion/stage)"),
        Patch(facecolor=MS["ACCRETION"], alpha=0.86, label="1996→2025 newly dry (accretion/bar)"),
        Patch(facecolor=MS["WATER_PERSISTENT"], alpha=0.84, label="Persistent wetted channel"),
        Line2D([0], [0], color=MS["CQR_CORRIDOR"], lw=1.15, ls=":", label="1996 CL"),
        Line2D([0], [0], color=MS["CONFIG_BR"], lw=1.15, ls="--", label="2010 CL"),
        Line2D([0], [0], color=MS["CENTERLINE"], lw=1.3, ls="-", label="2025 CL (white halo)"),
    ]
    fig.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.5, -0.045), ncol=3, fontsize=6.0, frameon=True)
    fig.text(
        0.5, -0.088,
        "*R4 net wetted-area change (+305.5 km², 1996→2025) reflects un-normalized dry-season stage sampling alongside planform expansion.\n"
        "Hatched vertical bands in (d) mark display-offset gaps separating independently indexed reach axes (1,580–1,680; 2,200–2,285; 2,910–2,970 km).",
        ha="center", va="top", fontsize=6.0, color=fs.COLORS["text_muted"],
    )

    adjusted = fs.enforce_print_font_floor(fig, target_width_in=fs.AGU_FULL_WIDTH_IN, min_pt=6.0)
    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved Fig 2.4 ({adjusted} text artists floored): {[str(p) for p in written]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--v3-dir", type=Path, default=None, help="analysis_v3 dir (defaults to local analysis_v1).")
    parser.add_argument("--merged-gpkg", type=Path, default=DEFAULT_MERGED_GPKG)
    parser.add_argument(
        "--out-stem", type=Path,
        default=REPO_ROOT / "papers" / "figures" / "article2" / "fig2_4_spatial_migration_and_hotspots",
    )
    args = parser.parse_args()
    analysis_dir = args.v3_dir or (DEFAULT_V3_ANALYSIS if DEFAULT_V3_ANALYSIS.exists() else DEFAULT_V1_ANALYSIS)
    build_figure(analysis_dir, args.merged_gpkg, args.out_stem)


if __name__ == "__main__":
    main()
