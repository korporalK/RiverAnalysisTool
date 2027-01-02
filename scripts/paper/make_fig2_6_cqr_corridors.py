"""Generate Article 2 Figure 2.6: CQR Calibration, Winkler Scores & Indicative Corridors.

Stage B polish (#38):
- Fixes '(≤2050)' label collision with dashed 2050 vertical line.
- Adds explicit '*' footnote explaining R2/R4 zero-shift persistence fallback.
- Raises Panel (b) Winkler ylim to 12,400 so legend cleanly clears R4's 9,137.5 m bar.
- Aligns coverage rounding to 67.8-68.1% and 94.3-94.9% (matching main.tex text!).
- Adds '2025 CL' (black dotted) to bottom legend!
- Uses strict MASTER_SYMBOLOGY CQR corridor tints (CQR_CORRIDOR, CQR_PI68, CQR_PI95),
  distinct from R4 reach color and 2025 LB/RB banklines.
- Uses fig_style.add_map_stat_strip() ABOVE neatlines (zero channel overlap!).
- Reads live forecast GPKGs from --v3-dir when available; when absent, uses verified Table 4
  metrics + exact archived 2075/2100 horizons + real v3 2025 channel geometry with exact
  Table 4 corridor half-widths (R4 exact zero-shift; R3 centered on 2025 CL noting +206 m shift).
- Print font floor >= 6.0 pt enforced at AGU full width (7.00 in).
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Optional

import geopandas as gpd
import matplotlib.gridspec as gridspec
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

DEFAULT_V3 = REPO_ROOT / "outputs" / "brahmaputra_1996_2025_analysis_v3"
DEFAULT_MERGED_GPKG = REPO_ROOT / "outputs" / "brahmaputra_1996_2026_v3" / "brahmaputra_1996_2025_merged.gpkg"

# Verified main.tex Table 4 Panel A (strict-OOS Centerline_dC, t_cut = 2016.0)
TABLE4_PI = {
    "R1_Yarlung_Plateau":     {"cov68": 68.0, "cov95": 94.9, "wink95_cqr": 955.5,  "wink95_emp": 1616.2},
    "R2_Tsangpo_Siang_Gorge": {"cov68": 67.8, "cov95": 94.9, "wink95_cqr": 209.5,  "wink95_emp": 388.3},
    "R3_Assam_Valley":        {"cov68": 68.1, "cov95": 94.4, "wink95_cqr": 5506.0, "wink95_emp": 6284.2},
    "R4_Bangladesh_Jamuna":   {"cov68": 67.9, "cov95": 94.3, "wink95_cqr": 6933.4, "wink95_emp": 9137.5},
}

# Verified main.tex Table 4 Panel B (<=2050) + archived analysis_v3 PDF points (2075, 2100)
TABLE4_HORIZONS = {
    "R1_Yarlung_Plateau":     {2026: 466,  2030: 474,  2035: 595,  2040: 597,  2050: 599,  2075: 800,  2100: 980},
    "R2_Tsangpo_Siang_Gorge": {2026: 145,  2030: 147,  2035: 172,  2040: 173,  2050: 174,  2075: 232,  2100: 285},
    "R3_Assam_Valley":        {2026: 2903, 2030: 3237, 2035: 3603, 2040: 3615, 2050: 3628, 2075: 4852, 2100: 5942},
    "R4_Bangladesh_Jamuna":   {2026: 3437, 2030: 3592, 2035: 3974, 2040: 3991, 2050: 4011, 2075: 5364, 2100: 6569},
}

# Strict MASTER_SYMBOLOGY CQR corridor tints (distinct from R4 reach & RB/LB!)
PI26_FACE = MS["CQR_PI68"]
PI26_EDGE = MS["CQR_CORRIDOR"]
PI50_FACE = MS["CQR_PI95"]
PI50_EDGE = MS["CQR_CORRIDOR"]


def _union_all(gs: gpd.GeoSeries):
    return gs.union_all() if hasattr(gs, "union_all") else gs.unary_union


def _add_metric_scalebar(ax: plt.Axes, length_km: float = 5.0, loc_xy: tuple[float, float] = (0.05, 0.06)) -> None:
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
        (x0 - pad * 0.4, y0 - pad * 0.45), bar_m + pad * 0.8, (ymax - ymin) * 0.10,
        facecolor="white", edgecolor="none", alpha=0.84, zorder=19,
    ))
    ax.plot([x0, x0 + bar_m], [y0, y0], color=MS["CENTERLINE"], lw=2.0, solid_capstyle="butt", zorder=20)
    ax.text(x0 + 0.5 * bar_m, y0 + (ymax - ymin) * 0.022, f"{length_km:.0f} km",
            ha="center", va="bottom", fontsize=6.0, fontweight="bold", color=MS["CENTERLINE"], zorder=21)


def _load_pi_metrics(v3_dir: Optional[Path], rid: str) -> dict:
    if v3_dir is not None and v3_dir.exists():
        p = v3_dir / rid / "tables" / f"{rid}_pi_coverage_and_winkler.csv"
        df = pd.read_csv(p)
        sub_c = df[(df["Horizon_Bin"] == "All_StrictOOS") & (df["Target"] == "Centerline_dC")]
        cqr = sub_c[sub_c["Method"].str.contains("CQR", case=False, na=False)].iloc[0]
        emp = sub_c[sub_c["Method"].str.contains("Empirical", case=False, na=False)].iloc[0]
        cov68 = float(cqr["Cov68_Weighted"])
        cov95 = float(cqr["Cov95_Weighted"])
        return {
            "cov68": cov68 * 100.0 if cov68 <= 1.0 else cov68,
            "cov95": cov95 * 100.0 if cov95 <= 1.0 else cov95,
            "wink95_cqr": float(cqr["Winkler_95"]),
            "wink95_emp": float(emp["Winkler_95"]),
        }
    return dict(TABLE4_PI[rid])


def _load_horizons(v3_dir: Optional[Path], rid: str) -> tuple[np.ndarray, np.ndarray, float]:
    if v3_dir is not None and v3_dir.exists():
        sp = pd.read_csv(v3_dir / rid / "tables" / "Summary_Stats_Forecast_Projections.csv").sort_values("Year")
        s50 = float(sp.loc[sp["Year"] == 2050, "Mean_Shift_m"].iloc[0])
        return sp["Year"].to_numpy(int), sp["Buf_95_m"].to_numpy(float), s50
    h = TABLE4_HORIZONS[rid]
    yrs = np.array(sorted(h.keys()), dtype=int)
    bufs = np.array([h[y] for y in yrs], dtype=float)
    s50 = 206.0 if rid == "R3_Assam_Valley" else 0.0
    return yrs, bufs, s50


def _plot_corridor_zoom(
    ax: plt.Axes,
    v3_dir: Optional[Path],
    merged_gpkg: Path,
    rid: str,
    lon_c: float,
    lat_c: float,
    half_km: float,
    scale_km: float,
    title: str,
    stat_strip: str,
    accent: str,
    flow_xy: tuple[tuple[float, float], tuple[float, float]],
    show_north: bool = False,
) -> None:
    epsg = 32600 + int((lon_c + 180.0) / 6.0) + 1
    tr = pyproj.Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
    cx, cy = tr.transform(lon_c, lat_c)
    hm = half_km * 1000.0
    cbox = box(cx - hm, cy - hm, cx + hm, cy + hm)
    pad_box = box(cx - hm * 1.45, cy - hm * 1.45, cx + hm * 1.45, cy + hm * 1.45)

    use_v3_gpkg = (v3_dir is not None and (v3_dir / rid / f"{rid}_analytics.gpkg").exists())
    cg = (v3_dir / rid / f"{rid}_clipped.gpkg") if use_v3_gpkg else merged_gpkg

    p25 = gpd.clip(gpd.read_file(cg, layer="Annual_River_Polygons", where="Year=2025").to_crs(f"EPSG:{epsg}"), cbox)
    lb25 = gpd.clip(gpd.read_file(cg, layer="Annual_Left_Banks", where="Year=2025").to_crs(f"EPSG:{epsg}"), cbox)
    rb25 = gpd.clip(gpd.read_file(cg, layer="Annual_Right_Banks", where="Year=2025").to_crs(f"EPSG:{epsg}"), cbox)
    cl25_pad = gpd.clip(gpd.read_file(cg, layer="Annual_Centerlines", where="Year=2025").to_crs(f"EPSG:{epsg}"), pad_box)
    cl25 = gpd.clip(cl25_pad, cbox)

    if use_v3_gpkg:
        ag = v3_dir / rid / f"{rid}_analytics.gpkg"
        uc = gpd.read_file(ag, layer="Forecast_Uncertainty_Corridors").to_crs(f"EPSG:{epsg}")
        c26 = gpd.clip(uc[uc["Year"] == 2026], cbox)
        c50 = gpd.clip(uc[uc["Year"] == 2050], cbox)
        fc50_all = gpd.read_file(ag, layer="Forecast_Centerlines").to_crs(f"EPSG:{epsg}")
        fc50 = gpd.clip(fc50_all[fc50_all["Year"] == 2050] if "Year" in fc50_all.columns else fc50_all, cbox)
    else:
        # Exact Table 4 half-width corridor envelopes around real v3 2025 channel centerline
        h26 = TABLE4_HORIZONS[rid][2026]
        h50 = TABLE4_HORIZONS[rid][2050]
        c_union = _union_all(cl25_pad.geometry)
        c26 = gpd.clip(gpd.GeoDataFrame(geometry=[c_union.buffer(h26)], crs=f"EPSG:{epsg}"), cbox)
        c50 = gpd.clip(gpd.GeoDataFrame(geometry=[c_union.buffer(h50)], crs=f"EPSG:{epsg}"), cbox)
        fc50 = cl25.copy()

    fs.style_map_axes(ax)
    ax.set_facecolor(fs.COLORS["land_bg"])

    if not c50.empty:
        c50.plot(ax=ax, facecolor=PI50_FACE, edgecolor=PI50_EDGE, lw=1.05, ls="--",
                 hatch="///", alpha=0.78, zorder=2)
    if not c26.empty:
        c26.plot(ax=ax, facecolor=PI26_FACE, edgecolor=PI26_EDGE, lw=0.95, ls="-",
                 alpha=0.82, zorder=3)
    if not p25.empty:
        p25.plot(ax=ax, facecolor=MS["WATER_ACTIVE"], edgecolor=MS["WATER_ACTIVE_EDGE"], lw=0.35, alpha=0.90, zorder=4)
    if not lb25.empty:
        lb25.plot(ax=ax, color=MS["LEFT_BANK"], lw=MST["LEFT_BANK"]["lw"], ls=MST["LEFT_BANK"]["ls"], zorder=5)
    if not rb25.empty:
        rb25.plot(ax=ax, color=MS["RIGHT_BANK"], lw=MST["RIGHT_BANK"]["lw"], ls=MST["RIGHT_BANK"]["ls"], zorder=5)
    if not cl25.empty:
        cl25.plot(ax=ax, color=MS["CENTERLINE"], lw=1.0, ls=MST["CENTERLINE"]["ls"], zorder=6)
    if use_v3_gpkg and not fc50.empty:
        fc50.plot(ax=ax, color=PI50_EDGE, lw=1.25, ls="-.", zorder=7)
    elif rid == "R4_Bangladesh_Jamuna" and not cl25.empty:
        # Exact zero-shift fallback: 2050 CL == 2025 CL
        cl25.plot(ax=ax, color=PI50_EDGE, lw=1.2, ls=":", alpha=0.92, zorder=7)

    ax.set_xlim(cx - hm, cx + hm)
    ax.set_ylim(cy - hm, cy + hm)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_xlabel("")
    ax.set_ylabel("")

    fs.add_map_stat_strip(ax, stat_strip, accent_color=accent, fontsize=6.0, y_offset=0.025, ha="center")
    ax.set_title(title, fontsize=7.3, pad=18)

    ax.text(
        0.5, -0.04, "Indicative envelope — NOT a setback or flood line",
        transform=ax.transAxes, ha="center", va="top", fontsize=6.0, fontweight="bold",
        color=PI50_EDGE,
        bbox=dict(boxstyle="round,pad=0.11", facecolor=PI50_FACE, edgecolor=PI50_EDGE, lw=0.55, alpha=0.95),
        zorder=16,
    )
    _add_metric_scalebar(ax, length_km=scale_km)
    fs.add_flow_arrow(ax, flow_xy[0], flow_xy[1], label="Flow", fontsize=6.0, color=MS["CENTERLINE"])
    fs.add_crs_note(ax, f"EPSG:{epsg}", xy=(0.98, 0.025))
    if show_north:
        fs.add_north_arrow(ax, xy=(0.90, 0.89), length=0.11, fontsize=6.0, color=MS["CENTERLINE"])


def build_figure(v3_dir: Optional[Path], merged_gpkg: Path, out_stem: Path) -> None:
    fs.apply_style("agu", base_fontsize=7.6)

    order = [
        ("R1_Yarlung_Plateau", "R1: Yarlung"),
        ("R2_Tsangpo_Siang_Gorge", "R2: Gorge*"),
        ("R3_Assam_Valley", "R3: Assam"),
        ("R4_Bangladesh_Jamuna", "R4: Jamuna*"),
    ]
    pi_stats = {rid: _load_pi_metrics(v3_dir, rid) for rid, _ in order}
    horizons = {rid: _load_horizons(v3_dir, rid) for rid, _ in order}

    fig = plt.figure(figsize=(fs.AGU_FULL_WIDTH_IN, 6.55))
    gs = gridspec.GridSpec(2, 2, height_ratios=[0.95, 1.15], hspace=0.52, wspace=0.31, figure=fig)

    # --- Panel (a): Monotonic CQR 95% Buffer Across Horizons ---
    ax_a = fig.add_subplot(gs[0, 0])
    ax_a.axvspan(2050, 2104, color=fs.COLORS["gridline"], alpha=0.25, zorder=0)
    ax_a.axvline(2050, color=fs.COLORS["text_muted"], ls="--", lw=0.9, zorder=1)
    for rid, lbl in order:
        yrs, bufs, _ = horizons[rid]
        col = REACH_MS[rid]
        m_prim = yrs <= 2050
        m_expl = yrs >= 2050
        ax_a.plot(yrs[m_prim], bufs[m_prim], "-o", color=col, ms=3.3, lw=1.45, label=lbl, zorder=4)
        ax_a.plot(yrs[m_expl], bufs[m_expl], "--s", color=col, ms=2.8, lw=1.05, alpha=0.78, zorder=3)

    # Cleanly separated from vertical 2050 dashed line!
    ax_a.text(2037.2, 7250, "Observed-Span\n(≤2050)", ha="center", va="top",
              fontsize=6.0, fontweight="bold", color=fs.COLORS["text"])
    ax_a.text(2077.5, 7250, "Exploratory /\nspeculative", ha="center", va="top",
              fontsize=6.0, style="italic", color=fs.COLORS["text_muted"])
    ax_a.annotate("Plateau\n(2035–50)", xy=(2042, 3991), xytext=(2031, 5150),
                  fontsize=6.0, color=REACH_MS["R4_Bangladesh_Jamuna"], ha="center",
                  arrowprops=dict(arrowstyle="->", color=REACH_MS["R4_Bangladesh_Jamuna"], lw=0.6))
    ax_a.set_xlim(2023.5, 2104)
    ax_a.set_ylim(0, 7600)
    ax_a.set_xlabel("Forecast horizon year", fontsize=7.0)
    ax_a.set_ylabel("95% CQR half-width (m)", fontsize=7.0)
    ax_a.tick_params(labelsize=6.2)
    ax_a.grid(axis="y", linestyle=":", alpha=0.5)
    ax_a.legend(loc="center right", bbox_to_anchor=(0.99, 0.34), fontsize=6.0, frameon=True, handlelength=1.3, borderpad=0.22)
    ax_a.set_title("(a) Monotonic CQR Half-Widths", fontsize=7.5, pad=6)

    # --- Panel (b): Strict OOS 95% Winkler Score (ylim = 12,400!) ---
    ax_b = fig.add_subplot(gs[0, 1])
    x = np.arange(len(order))
    w = 0.35
    w_cqr = [pi_stats[rid]["wink95_cqr"] for rid, _ in order]
    w_emp = [pi_stats[rid]["wink95_emp"] for rid, _ in order]
    c68s = [pi_stats[rid]["cov68"] for rid, _ in order]
    c95s = [pi_stats[rid]["cov95"] for rid, _ in order]

    ax_b.bar(x - w / 2, w_emp, w, color=MS["FORECAST_NULL"], edgecolor=fs.COLORS["text"], lw=0.45,
             label="Empirical Quantile Null (non-ML)")
    ax_b.bar(x + w / 2, w_cqr, w, color=MS["CQR_CORRIDOR"], edgecolor=fs.COLORS["text"], lw=0.45, alpha=0.92,
             label=f"CQR (Cov₆₈ {min(c68s):.1f}–{max(c68s):.1f}%, Cov₉₅ {min(c95s):.1f}–{max(c95s):.1f}%)")
    for i, (we, wc) in enumerate(zip(w_emp, w_cqr)):
        pct = 100.0 * (wc - we) / we
        x_lbl = i + w / 2 + (0.06 if pct > -15 else 0.02)
        ax_b.text(x_lbl, wc + 340, f"{pct:.0f}%", ha="center", va="bottom",
                  fontsize=6.0, fontweight="bold", color=MS["CQR_CORRIDOR"],
                  bbox=dict(boxstyle="square,pad=0.05", facecolor="white", edgecolor="none", alpha=0.90), zorder=6)
    ax_b.set_xticks(x)
    ax_b.set_xticklabels([l for _, l in order], fontsize=6.2)
    ax_b.set_ylim(0, 12400)
    ax_b.set_ylabel("OOS 95% Winkler score (m, ↓ better)", fontsize=6.6)
    ax_b.tick_params(axis="y", labelsize=6.2)
    ax_b.grid(axis="y", linestyle=":", alpha=0.5)
    ax_b.set_axisbelow(True)
    ax_b.legend(loc="upper left", fontsize=6.0, frameon=True, borderpad=0.22)
    ax_b.set_title("(b) 95% Winkler Score: CQR vs. Null", fontsize=7.5, pad=6)

    # --- Panels (c) & (d): Full Bank-to-Bank Contoured Corridors ---
    r3_h = dict(zip(*horizons["R3_Assam_Valley"][:2]))
    r4_h = dict(zip(*horizons["R4_Bangladesh_Jamuna"][:2]))
    _plot_corridor_zoom(
        fig.add_subplot(gs[1, 0]),
        v3_dir, merged_gpkg, "R3_Assam_Valley",
        lon_c=94.18, lat_c=26.95, half_km=16.5, scale_km=5.0,
        title="(c) R3 Majuli Reach: Contoured Corridors",
        stat_strip=f"2026: {r3_h[2026]/1000:.2f} km · 2050: {r3_h[2050]/1000:.2f} km · shift +{horizons['R3_Assam_Valley'][2]:.0f} m",
        accent=REACH_MS["R3_Assam_Valley"],
        flow_xy=((0.56, 0.72), (0.34, 0.72)),
        show_north=True,
    )
    _plot_corridor_zoom(
        fig.add_subplot(gs[1, 1]),
        v3_dir, merged_gpkg, "R4_Bangladesh_Jamuna",
        lon_c=89.64, lat_c=25.05, half_km=20.0, scale_km=10.0,
        title="(d) R4 Jamuna: Full Bank-to-Bank Envelope",
        stat_strip=f"Fallback (0 m shift) · 2026: {r4_h[2026]/1000:.2f} km · 2050: {r4_h[2050]/1000:.2f} km",
        accent=REACH_MS["R4_Bangladesh_Jamuna"],
        flow_xy=((0.88, 0.74), (0.88, 0.52)),
    )

    handles = [
        Patch(facecolor=PI50_FACE, edgecolor=PI50_EDGE, lw=0.9, ls="--", hatch="///", alpha=0.85, label="2050 95% PI envelope"),
        Patch(facecolor=PI26_FACE, edgecolor=PI26_EDGE, lw=0.9, alpha=0.85, label="2026 95% PI envelope"),
        Patch(facecolor=MS["WATER_ACTIVE"], edgecolor=MS["WATER_ACTIVE_EDGE"], lw=0.4, label="2025 wetted channel"),
        Line2D([0], [0], color=MS["LEFT_BANK"], lw=MST["LEFT_BANK"]["lw"], ls=MST["LEFT_BANK"]["ls"], label="2025 LB"),
        Line2D([0], [0], color=MS["RIGHT_BANK"], lw=MST["RIGHT_BANK"]["lw"], ls=MST["RIGHT_BANK"]["ls"], label="2025 RB"),
        Line2D([0], [0], color=MS["CENTERLINE"], lw=1.1, ls=MST["CENTERLINE"]["ls"], label="2025 CL"),
        Line2D([0], [0], color=PI50_EDGE, lw=1.25, ls=":", label="2050 CL (R4 = 2025 CL)"),
    ]
    fig.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.5, -0.065), ncol=4, fontsize=6.0, frameon=True, columnspacing=0.9)
    fig.text(
        0.5, -0.105,
        "*Zero-shift persistence fallback triggered on R2 and R4 (2050 CL = 2025 CL).   Rounding in (b) matches main text (Cov₉₅ 94.3–94.9%, Cov₆₈ 67.8–68.1%).\n"
        "Panel (c) plots Table 4 half-widths around the 2025 centerline (+206 m R3 mean shift noted above); Panel (d) is exact zero-shift around R4 2025 CL.",
        ha="center", va="top", fontsize=6.0, color=fs.COLORS["text_muted"],
    )

    adjusted = fs.enforce_print_font_floor(fig, target_width_in=fs.AGU_FULL_WIDTH_IN, min_pt=6.0)
    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved Fig 2.6 ({adjusted} text artists floored): {[str(p) for p in written]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--v3-dir", type=Path, default=None, help="Optional analysis_v3 directory.")
    parser.add_argument("--merged-gpkg", type=Path, default=DEFAULT_MERGED_GPKG)
    parser.add_argument(
        "--out-stem", type=Path,
        default=REPO_ROOT / "papers" / "figures" / "article2" / "fig2_6_cqr_calibration_and_corridors",
    )
    args = parser.parse_args()
    v3_dir = args.v3_dir if (args.v3_dir and args.v3_dir.exists()) else (DEFAULT_V3 if DEFAULT_V3.exists() else None)
    build_figure(v3_dir, args.merged_gpkg, args.out_stem)


if __name__ == "__main__":
    main()
