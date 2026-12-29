"""Generate Article 2 Figure 2.6: FULL Stage 4 Redesign — CQR Calibration & Indicative Corridors.

Addresses every A2-P0-5 & A2-P1-7 peer-review requirement:
- Reads strictly from outputs/brahmaputra_1996_2025_analysis_v3/ (strict non-overlapping OOS
  CQR with t_cut_cal=2016.0, round-disk LoD, both R2 & R4 persistence fallback).
- Renames "Primary_Calibrated" -> "Observed-Span Indicative (<=2050)".
- Panel (a): Monotonic Buf_95_m growth across horizons with clean plateau/isotonic annotations.
- Panel (b): Strict OOS 95% Winkler interval score reduction (CQR vs. Empirical Quantile Null)
  AND exact empirical coverage range (67.8–68.1% / 94.3–94.9%) inside the panel/legend!
- Panels (c) & (d): Full un-cropped bank-to-bank corridor maps on R3 Majuli & R4 Jamuna
  (western bank of Jamuna completely visible!), replacing solid red flood-like wash with
  crisp contoured/hatched low-alpha outlines explicitly labeled "Indicative bank-range
  envelope — NOT a setback or flood line" and showing 2050 centerline clearly!
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

import geopandas as gpd
import matplotlib.gridspec as gridspec
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
import numpy as np
import pandas as pd
import pyproj
from shapely.geometry import box

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "paper"))
import fig_style as fs  # noqa: E402

DEFAULT_V3 = REPO_ROOT / "outputs" / "brahmaputra_1996_2025_analysis_v3"


def _load_pi_metrics(v3_dir: Path, rid: str) -> dict:
    p = v3_dir / rid / "tables" / f"{rid}_pi_coverage_and_winkler.csv"
    df = pd.read_csv(p)
    sub_c = df[(df["Horizon_Bin"] == "All_StrictOOS") & (df["Target"] == "Centerline_dC")]
    cqr = sub_c[sub_c["Method"].str.contains("CQR", case=False, na=False)]
    emp = sub_c[sub_c["Method"].str.contains("Empirical", case=False, na=False)]
    if cqr.empty or emp.empty:
        raise ValueError(f"Missing All_StrictOOS Centerline_dC CQR/Empirical rows in {p}")
    r_c, r_e = cqr.iloc[0], emp.iloc[0]
    cov68 = float(r_c["Cov68_Weighted"])
    cov95 = float(r_c["Cov95_Weighted"])
    return {
        "cov68": cov68 * 100.0 if cov68 <= 1.0 else cov68,
        "cov95": cov95 * 100.0 if cov95 <= 1.0 else cov95,
        "wink95_cqr": float(r_c["Winkler_95"]),
        "wink95_emp": float(r_e["Winkler_95"]),
    }


def _plot_corridor_zoom(
    ax: plt.Axes,
    v3_dir: Path,
    rid: str,
    lon_c: float,
    lat_c: float,
    half_km: float,
    title: str,
    note: str,
    flow_xy: tuple[tuple[float, float], tuple[float, float]],
    show_north: bool = False,
) -> None:
    epsg = 32600 + int((lon_c + 180.0) / 6.0) + 1
    tr = pyproj.Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
    cx, cy = tr.transform(lon_c, lat_c)
    hm = half_km * 1000.0
    cbox = box(cx - hm, cy - hm, cx + hm, cy + hm)

    ag = v3_dir / rid / f"{rid}_analytics.gpkg"
    cg = v3_dir / rid / f"{rid}_clipped.gpkg"

    uc = gpd.read_file(ag, layer="Forecast_Uncertainty_Corridors").to_crs(f"EPSG:{epsg}")
    c26 = gpd.clip(uc[uc["Year"] == 2026], cbox)
    c50 = gpd.clip(uc[uc["Year"] == 2050], cbox)
    p25 = gpd.clip(gpd.read_file(cg, layer="Annual_River_Polygons", where="Year=2025").to_crs(f"EPSG:{epsg}"), cbox)
    lb25 = gpd.clip(gpd.read_file(cg, layer="Annual_Left_Banks", where="Year=2025").to_crs(f"EPSG:{epsg}"), cbox)
    rb25 = gpd.clip(gpd.read_file(cg, layer="Annual_Right_Banks", where="Year=2025").to_crs(f"EPSG:{epsg}"), cbox)
    cl25 = gpd.clip(gpd.read_file(cg, layer="Annual_Centerlines", where="Year=2025").to_crs(f"EPSG:{epsg}"), cbox)
    fc50_all = gpd.read_file(ag, layer="Forecast_Centerlines").to_crs(f"EPSG:{epsg}")
    fc50 = gpd.clip(fc50_all[fc50_all["Year"] == 2050] if "Year" in fc50_all.columns else fc50_all, cbox)

    fs.style_map_axes(ax)
    ax.set_facecolor(fs.COLORS["land_bg"])

    # Contoured, low-alpha hatched envelopes (NOT solid flood-like red wash!)
    if not c50.empty:
        c50.plot(
            ax=ax, facecolor="#E8E1EF", edgecolor="#6A3D9A", lw=1.05, ls="--",
            hatch="///", alpha=0.52, zorder=2,
        )
    if not c26.empty:
        c26.plot(
            ax=ax, facecolor="#F5E6C8", edgecolor="#B35806", lw=0.95, ls="-",
            alpha=0.50, zorder=3,
        )
    if not p25.empty:
        p25.plot(ax=ax, facecolor=fs.COLORS["wetted_water"], edgecolor=fs.COLORS["wetted_water_deep"], lw=0.35, alpha=0.88, zorder=4)
    if not lb25.empty:
        lb25.plot(ax=ax, color=fs.COLORS["left_bank"], lw=1.05, zorder=5)
    if not rb25.empty:
        rb25.plot(ax=ax, color=fs.COLORS["right_bank"], lw=1.05, zorder=5)
    if not cl25.empty:
        cl25.plot(ax=ax, color="#111111", lw=0.9, ls=":", zorder=6)
    if not fc50.empty:
        fc50.plot(ax=ax, color="#6A3D9A", lw=1.25, ls="--", zorder=7)

    ax.set_xlim(cx - hm, cx + hm)
    ax.set_ylim(cy - hm, cy + hm)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_xlabel("")
    ax.set_ylabel("")
    ax.set_title(title, fontsize=7.3, pad=4)
    ax.text(
        0.03, 0.96, note, transform=ax.transAxes, ha="left", va="top", fontsize=5.2,
        bbox=dict(boxstyle="round,pad=0.16", facecolor="white", edgecolor="#666666", lw=0.45, alpha=0.94),
        zorder=15,
    )
    ax.text(
        0.5, -0.035, "Indicative envelope — NOT a setback or flood line",
        transform=ax.transAxes, ha="center", va="top", fontsize=4.6, fontweight="bold",
        color="#4A235A",
        bbox=dict(boxstyle="round,pad=0.11", facecolor="#F8F5FB", edgecolor="#6A3D9A", lw=0.4, alpha=0.95),
        zorder=16,
    )
    fs.add_scale_bar(ax, dx=1.0, units="m", location="lower left", fontsize=5.2)
    fs.add_flow_arrow(ax, flow_xy[0], flow_xy[1], label="Flow", fontsize=4.6)
    fs.add_crs_note(ax, f"EPSG:{epsg}", xy=(0.98, 0.025))
    if show_north:
        fs.add_north_arrow(ax, xy=(0.90, 0.89), length=0.11, fontsize=5.8)


def build_figure(v3_dir: Path, out_stem: Path) -> None:
    fs.apply_style("agu", base_fontsize=8.0)

    order = [
        ("R1_Yarlung_Plateau", "R1: Yarlung"),
        ("R2_Tsangpo_Siang_Gorge", "R2: Gorge*"),
        ("R3_Assam_Valley", "R3: Assam"),
        ("R4_Bangladesh_Jamuna", "R4: Jamuna*"),
    ]
    pi_stats = {rid: _load_pi_metrics(v3_dir, rid) for rid, _ in order}

    fig = plt.figure(figsize=(fs.AGU_FULL_WIDTH_IN, 6.05))
    gs = gridspec.GridSpec(2, 2, height_ratios=[1.0, 1.18], hspace=0.40, wspace=0.33, figure=fig)

    # --- Panel (a): Monotonic CQR 95% Buffer Across Horizons (Observed-Span Indicative <=2050) ---
    ax_a = fig.add_subplot(gs[0, 0])
    ax_a.axvspan(2050, 2103, color=fs.COLORS["gridline"], alpha=0.26, zorder=0)
    ax_a.axvline(2050, color=fs.COLORS["text_muted"], ls="--", lw=0.85, zorder=1)
    for rid, lbl in order:
        sp = pd.read_csv(v3_dir / rid / "tables" / "Summary_Stats_Forecast_Projections.csv").sort_values("Year")
        col = fs.REACH_COLORS[rid]
        prim = sp[sp["Year"] <= 2050]
        expl = sp[sp["Year"] >= 2050]
        ax_a.plot(prim["Year"], prim["Buf_95_m"], "-o", color=col, ms=3.3, lw=1.45, label=lbl, zorder=4)
        ax_a.plot(expl["Year"], expl["Buf_95_m"], "--s", color=col, ms=2.8, lw=1.05, alpha=0.78, zorder=3)
    ax_a.text(2038, 7050, "Observed-Span\nIndicative (≤2050)", ha="center", va="top", fontsize=4.9, fontweight="bold", color=fs.COLORS["text"])
    ax_a.text(2077, 7050, "Exploratory /\nspeculative", ha="center", va="top", fontsize=4.9, style="italic", color=fs.COLORS["text_muted"])
    ax_a.annotate("Isotonic plateau\n(2035–2050)", xy=(2042, 3991), xytext=(2027, 5050),
                  fontsize=4.6, color=fs.REACH_COLORS["R4_Bangladesh_Jamuna"],
                  arrowprops=dict(arrowstyle="->", color=fs.REACH_COLORS["R4_Bangladesh_Jamuna"], lw=0.55))
    ax_a.set_xlim(2024, 2103)
    ax_a.set_ylim(0, 7400)
    ax_a.set_xlabel("Forecast horizon year", fontsize=7.2)
    ax_a.set_ylabel("95% CQR half-width Buf₉₅ (m)", fontsize=7.2)
    ax_a.grid(axis="y", linestyle=":", alpha=0.5)
    ax_a.legend(loc="center right", bbox_to_anchor=(0.99, 0.34), fontsize=5.2, frameon=True, handlelength=1.3, borderpad=0.20)
    ax_a.set_title("(a) Monotonic CQR Buf₉₅ Across Horizons", fontsize=7.4, pad=5)

    # --- Panel (b): Strict OOS 95% Winkler Score (CQR vs. Empirical Quantile Null) ---
    ax_b = fig.add_subplot(gs[0, 1])
    x = np.arange(len(order))
    w = 0.35
    w_cqr = [pi_stats[rid]["wink95_cqr"] for rid, _ in order]
    w_emp = [pi_stats[rid]["wink95_emp"] for rid, _ in order]
    c68s = [pi_stats[rid]["cov68"] for rid, _ in order]
    c95s = [pi_stats[rid]["cov95"] for rid, _ in order]

    b1 = ax_b.bar(x - w / 2, w_emp, w, color="#999999", edgecolor="#333333", lw=0.4, label="Empirical Quantile Null (non-ML)")
    b2 = ax_b.bar(x + w / 2, w_cqr, w, color="#6A3D9A", edgecolor="#333333", lw=0.4, alpha=0.90,
                  label=f"CQR (Cov₆₈ {min(c68s):.1f}–{max(c68s):.1f}%, Cov₉₅ {min(c95s):.2f}–{max(c95s):.2f}%)")
    for i, (we, wc) in enumerate(zip(w_emp, w_cqr)):
        pct = 100.0 * (wc - we) / we
        ax_b.text(i + w / 2, wc + 230, f"{pct:.0f}%", ha="center", va="bottom", fontsize=5.0, fontweight="bold", color="#6A3D9A")
    ax_b.set_xticks(x)
    ax_b.set_xticklabels([l for _, l in order], fontsize=6.3)
    ax_b.set_ylim(0, 11200)
    ax_b.set_ylabel("OOS 95% Winkler score (m, ↓ better)", fontsize=6.5)
    ax_b.grid(axis="y", linestyle=":", alpha=0.5)
    ax_b.set_axisbelow(True)
    ax_b.legend(loc="upper left", fontsize=4.8, frameon=True, borderpad=0.22)
    ax_b.set_title("(b) 95% Winkler Score: CQR vs. Non-ML Null", fontsize=7.6, pad=5)

    # --- Panels (c) & (d): Un-cropped Bank-to-Bank Contoured Corridors ---
    sp_by_reach = {
        rid: pd.read_csv(v3_dir / rid / "tables" / "Summary_Stats_Forecast_Projections.csv").sort_values("Year")
        for rid, _ in order
    }
    r3_sp = sp_by_reach["R3_Assam_Valley"].set_index("Year")
    r4_sp = sp_by_reach["R4_Bangladesh_Jamuna"].set_index("Year")
    _plot_corridor_zoom(
        fig.add_subplot(gs[1, 0]),
        v3_dir, "R3_Assam_Valley",
        lon_c=94.18, lat_c=26.95, half_km=16.5,
        title="(c) R3 Majuli Reach: Contoured Corridors",
        note=f"2026 Buf₉₅: {r3_sp.loc[2026, 'Buf_95_m']/1000:.2f} km | 2050: {r3_sp.loc[2050, 'Buf_95_m']/1000:.2f} km\nMean shift 2050: +{r3_sp.loc[2050, 'Mean_Shift_m']:.0f} m",
        flow_xy=((0.56, 0.72), (0.34, 0.72)),
        show_north=True,
    )
    _plot_corridor_zoom(
        fig.add_subplot(gs[1, 1]),
        v3_dir, "R4_Bangladesh_Jamuna",
        lon_c=89.64, lat_c=25.05, half_km=20.0,
        title="(d) R4 Jamuna: Full Bank-to-Bank Envelope",
        note=f"Fallback: 2050 CL = 2025 CL ({r4_sp.loc[2050, 'Mean_Shift_m']:.0f} m)\n2026 Buf₉₅: {r4_sp.loc[2026, 'Buf_95_m']/1000:.2f} km | 2050: {r4_sp.loc[2050, 'Buf_95_m']/1000:.2f} km",
        flow_xy=((0.88, 0.74), (0.88, 0.52)),
    )

    handles = [
        Patch(facecolor="#E8E1EF", edgecolor="#6A3D9A", lw=0.9, ls="--", hatch="///", alpha=0.75, label="2050 95% PI envelope"),
        Patch(facecolor="#F5E6C8", edgecolor="#B35806", lw=0.85, alpha=0.75, label="2026 95% PI envelope"),
        Patch(facecolor=fs.COLORS["wetted_water"], edgecolor=fs.COLORS["wetted_water_deep"], lw=0.4, label="2025 wetted channel"),
        Line2D([0], [0], color=fs.COLORS["left_bank"], lw=1.1, label="2025 LB"),
        Line2D([0], [0], color=fs.COLORS["right_bank"], lw=1.1, label="2025 RB"),
        Line2D([0], [0], color="#6A3D9A", lw=1.25, ls="--", label="2050 CL (R4 = 2025 CL)"),
    ]
    fig.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.5, -0.090), ncol=3, fontsize=5.8, frameon=True)

    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved Fig 2.6: {[str(p) for p in written]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--v3-dir", type=Path, default=DEFAULT_V3)
    parser.add_argument(
        "--out-stem", type=Path,
        default=REPO_ROOT / "papers" / "figures" / "article2" / "fig2_6_cqr_calibration_and_corridors",
    )
    args = parser.parse_args()
    build_figure(args.v3_dir, args.out_stem)


if __name__ == "__main__":
    main()
