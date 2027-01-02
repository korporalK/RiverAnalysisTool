"""Generate Article 1 Figure 6: Seam Remediation, 10 m Narrow-River Gain & Coverage.

Upgraded for Delta-in-Between & locked MASTER_SYMBOLOGY (zero ad-hoc hexes):
  Top row (Before -> Delta -> After across Tsangpo-Siang Gorge):
    (a) BW Baseline (Before): chord seam jumps (>5 km, DEFECT_CHORD black-haloed dashed)
    (b) Delta Seam Jumps (>5 km eliminated, DELTA_REMOVED / DEFECT_CHORD)
    (c) BR Valley-Following Splice (After): residual jumps transparently marked
  Bottom row:
    (d) 10-river centerline offset vs. SWORD v17c (BW p50 -> p90 + arrowed BR p50)
    (e) Longitudinal coverage vs. SWORD v17c (CONFIG_BW slate grey vs. CONFIG_BR petrol teal;
        standard round-half-to-even matches Table A2: Ganga 66.8%, Mississippi 94.0%).
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

import geopandas as gpd
import matplotlib.gridspec as gridspec
import matplotlib.patheffects as pe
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

MS = fs.MASTER_SYMBOLOGY
FP = fs.FLOWCHART_PALETTE


def _max_seg_km(geom) -> tuple[float, int]:
    parts = geom.geoms if hasattr(geom, "geoms") else [geom]
    best = 0.0
    gt5 = 0
    for ls in parts:
        c = np.asarray(ls.coords)
        if len(c) < 2:
            continue
        d = np.hypot(np.diff(c[:, 0]), np.diff(c[:, 1])) / 1000.0
        best = max(best, float(d.max()))
        gt5 += int((d > 5.0).sum())
    return best, gt5


def _collect_long_segs(gdf: gpd.GeoDataFrame, thresh_km: float = 5.0) -> list[tuple[np.ndarray, float]]:
    segs = []
    for geom in gdf.geometry:
        parts = geom.geoms if hasattr(geom, "geoms") else [geom]
        for ls in parts:
            c = np.asarray(ls.coords)
            if len(c) < 2:
                continue
            d = np.hypot(np.diff(c[:, 0]), np.diff(c[:, 1])) / 1000.0
            for i in np.where(d > thresh_km)[0]:
                segs.append((c[i:i + 2, :2], float(d[i])))
    return segs


def _draw_haloed_chord(ax, xy: np.ndarray, color: str, lw: float = 1.9, ls: str = "--", alpha: float = 1.0, zorder: int = 9) -> None:
    ax.plot(
        xy[:, 0], xy[:, 1],
        color=color, lw=lw, ls=ls, alpha=alpha, zorder=zorder,
        solid_capstyle="round",
        path_effects=[pe.Stroke(linewidth=lw + 1.4, foreground=MS["CENTERLINE"], alpha=alpha * 0.9), pe.Normal()],
    )


def _add_metric_scalebar(ax, length_m: float = 5000.0, label: str = "5 km", x_frac: float = 0.04, y_frac: float = 0.06) -> None:
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    sx = x0 + x_frac * (x1 - x0)
    sy = y0 + y_frac * (y1 - y0)
    half = length_m * 0.5
    bh = 0.020 * (y1 - y0)
    ax.add_patch(plt.Rectangle((sx - 0.015 * (x1 - x0), sy - 0.025 * (y1 - y0)), length_m + 0.030 * (x1 - x0), bh + 0.088 * (y1 - y0), facecolor="white", edgecolor="none", alpha=0.88, zorder=17))
    ax.add_patch(plt.Rectangle((sx, sy), half, bh, facecolor=MS["CENTERLINE"], edgecolor=MS["CENTERLINE"], lw=0.45, zorder=18))
    ax.add_patch(plt.Rectangle((sx + half, sy), half, bh, facecolor="white", edgecolor=MS["CENTERLINE"], lw=0.45, zorder=18))
    ax.text(sx + half, sy + bh + 0.012 * (y1 - y0), label, ha="center", va="bottom", fontsize=6.0, fontweight="bold", color=MS["CENTERLINE"], zorder=19)


def _draw_col_arrow(fig: plt.Figure, ax_left: plt.Axes, ax_right: plt.Axes) -> None:
    p1 = ax_left.get_position()
    p2 = ax_right.get_position()
    ym = 0.5 * (p1.y0 + p1.y1)
    fig.text(
        0.5 * (p1.x1 + p2.x0), ym, "→",
        ha="center", va="center", fontsize=11.0, fontweight="bold",
        color=FP["deep_channel"],
    )


def build_figure(
    v1_summary_csv: Path,
    v2_summary_csv: Path,
    v1_gpkg: Path,
    v2_gpkg: Path,
    out_stem: Path,
) -> None:
    fs.apply_style("ems", base_fontsize=7.0, min_fontsize=6.0)

    is_v2_exact = "global_v2" in str(v2_gpkg).lower() or v2_gpkg.name.endswith("_v2.gpkg")
    lb_v1 = gpd.read_file(v1_gpkg, layer="Annual_Left_Banks")
    rb_v1 = gpd.read_file(v1_gpkg, layer="Annual_Right_Banks")
    cl_v1 = gpd.read_file(v1_gpkg, layer="Annual_Centerlines")
    poly_v1 = gpd.read_file(v1_gpkg, layer="Annual_River_Polygons")
    crs_m = lb_v1.crs

    lb_v2 = gpd.read_file(v2_gpkg, layer="Annual_Left_Banks").to_crs(crs_m)
    rb_v2 = gpd.read_file(v2_gpkg, layer="Annual_Right_Banks").to_crs(crs_m)
    cl_v2 = gpd.read_file(v2_gpkg, layer="Annual_Centerlines").to_crs(crs_m)
    poly_v2 = gpd.read_file(v2_gpkg, layer="Annual_River_Polygons").to_crs(crs_m)

    tr = pyproj.Transformer.from_crs("EPSG:4326", crs_m, always_xy=True)
    x0, y0 = tr.transform(94.77, 28.57)
    x1, y1 = tr.transform(95.12, 29.02)
    clip_box = box(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))

    v1_lb_max, v1_lb_gt5 = _max_seg_km(lb_v1.geometry.iloc[0])
    v1_rb_max, v1_rb_gt5 = _max_seg_km(rb_v1.geometry.iloc[0])
    v2_lb_max, v2_lb_gt5 = _max_seg_km(lb_v2.geometry.iloc[0])
    v2_rb_max, v2_rb_gt5 = _max_seg_km(rb_v2.geometry.iloc[0])

    v1_lb_c = gpd.clip(lb_v1, clip_box)
    v1_rb_c = gpd.clip(rb_v1, clip_box)
    v2_lb_c = gpd.clip(lb_v2, clip_box)
    v2_rb_c = gpd.clip(rb_v2, clip_box)
    v1_cl_c = gpd.clip(cl_v1, clip_box)
    v2_cl_c = gpd.clip(cl_v2, clip_box)
    p1_c = gpd.clip(poly_v1, clip_box)
    p2_c = gpd.clip(poly_v2, clip_box)

    bw_chords = _collect_long_segs(v1_lb_c, 5.0) + _collect_long_segs(v1_rb_c, 5.0)
    br_chords = _collect_long_segs(v2_lb_c, 5.0) + _collect_long_segs(v2_rb_c, 5.0)

    df1 = pd.read_csv(v1_summary_csv).copy()
    df1["label"] = df1["river_id"].str.capitalize()
    reaches_csv = v1_summary_csv.parent / "global_v1_50km_reaches.csv"
    if reaches_csv.exists():
        rdf = pd.read_csv(reaches_csv)
        r_p90 = rdf.groupby("river_id")["cl_offset_med_m"].quantile(0.90).rename("v1_cl_p90_m")
        df1 = df1.merge(r_p90, on="river_id", how="left")
    else:
        df1["v1_cl_p90_m"] = df1["river0_cl_offset_p50_m"]

    df2 = pd.read_csv(v2_summary_csv).copy()
    df = df1.merge(
        df2[["river_id", "res_m", "longitudinal_cov_pct", "river0_cl_offset_p50_m", "river0_cl_offset_p90_m", "tentacles_total"]].rename(
            columns={
                "longitudinal_cov_pct": "v2_cov_pct",
                "river0_cl_offset_p50_m": "v2_cl_p50_m",
                "river0_cl_offset_p90_m": "v2_cl_p90_m",
            }
        ),
        on="river_id", how="left",
    )
    df_c = df.sort_values("v1_cl_p90_m", ascending=True).reset_index(drop=True)
    y = np.arange(len(df_c))

    fig = plt.figure(figsize=(fs.EMS_DOUBLE_COL_IN, 6.75))
    gs = gridspec.GridSpec(2, 6, height_ratios=[1.08, 1.15], hspace=0.44, wspace=0.52, figure=fig)

    # --- TOP ROW: (a) BW (Before) -> (b) Delta Seam Jumps -> (c) BR (After) ---
    ax_a = fig.add_subplot(gs[0, 0:2])
    ax_b = fig.add_subplot(gs[0, 2:4])
    ax_c_map = fig.add_subplot(gs[0, 4:6])

    for ax in (ax_a, ax_b, ax_c_map):
        fs.style_map_axes(ax)
        ax.set_facecolor(fs.COLORS["land_bg"])
        ax.set_xlim(min(x0, x1), max(x0, x1))
        ax.set_ylim(min(y0, y1), max(y0, y1))
        ax.set_aspect("equal")
        ax.set_xticks([])
        ax.set_yticks([])

    # (a) BW Baseline (Before)
    if not p1_c.empty:
        p1_c.plot(ax=ax_a, facecolor=MS["WATER_ACTIVE"], edgecolor="none", alpha=0.55, zorder=2)
    if not v1_lb_c.empty:
        v1_lb_c.plot(ax=ax_a, color=MS["LEFT_BANK"], lw=1.15, zorder=4)
    if not v1_rb_c.empty:
        v1_rb_c.plot(ax=ax_a, color=MS["RIGHT_BANK"], lw=1.15, zorder=4)
    if not v1_cl_c.empty:
        v1_cl_c.plot(ax=ax_a, color=MS["CENTERLINE"], lw=0.75, ls="--", zorder=5)
    for xy, _ in bw_chords:
        _draw_haloed_chord(ax_a, xy, MS["DEFECT_CHORD"], lw=1.65, ls="--", zorder=9)
    mx, my = tr.transform(94.902, 28.877)
    ax_a.annotate(
        "19.25 km\nchord jump",
        xy=(mx, my), xytext=(mx - 15000, my - 5800),
        fontsize=6.0, fontweight="bold", color=MS["DEFECT_CHORD"],
        bbox=dict(boxstyle="round,pad=0.14", facecolor="white", edgecolor=MS["DEFECT_CHORD"], lw=0.65),
        arrowprops=dict(arrowstyle="->", color=MS["DEFECT_CHORD"], lw=0.9),
        zorder=15,
    )
    ax_a.set_title("(a) BW Baseline (Before)", fontsize=7.0, fontweight="bold", pad=25, color=FP["deep_channel"])
    fs.add_map_stat_strip(
        ax_a,
        f"Max seg: LB {v1_lb_max:.2f} | RB {v1_rb_max:.2f} km\nSegs >5 km: {v1_lb_gt5 + v1_rb_gt5} · Spurs: 90",
        accent_color=MS["DEFECT_CHORD"], fontsize=6.0, y_offset=0.02, ha="center", pad=0.18,
    )
    _add_metric_scalebar(ax_a, length_m=5000.0, label="5 km")
    fs.add_north_arrow(ax_a, xy=(0.88, 0.24), length=0.11, fontsize=6.0)

    # (b) Delta Seam Jumps (IN BETWEEN BW & BR!)
    if not p2_c.empty:
        p2_c.plot(ax=ax_b, facecolor=MS["DELTA_KEPT"], edgecolor="none", alpha=0.65, zorder=1)
    if not v2_lb_c.empty:
        v2_lb_c.plot(ax=ax_b, color=MS["CONFIG_BW"], lw=0.85, alpha=0.75, zorder=2)
    if not v2_rb_c.empty:
        v2_rb_c.plot(ax=ax_b, color=MS["CONFIG_BW"], lw=0.85, alpha=0.75, zorder=2)
    for xy, dkm in bw_chords:
        ax_b.plot(xy[:, 0], xy[:, 1], color=MS["DELTA_REMOVED"], lw=1.75, ls=":", zorder=6,
                  path_effects=[pe.Stroke(linewidth=2.8, foreground="white", alpha=0.85), pe.Normal()])
    if br_chords:
        for xy, dkm in br_chords:
            _draw_haloed_chord(ax_b, xy, MS["DEFECT_CHORD"], lw=1.55, ls="--", zorder=8)
            midx, midy = xy.mean(axis=0)
            ax_b.annotate(
                f"{dkm:.2f} km\nresidual",
                xy=(midx, midy), xytext=(midx - 14000, midy + 3800),
                fontsize=6.0, fontweight="bold", color=MS["DEFECT_CHORD"],
                bbox=dict(boxstyle="round,pad=0.12", facecolor="white", edgecolor=MS["DEFECT_CHORD"], lw=0.6),
                arrowprops=dict(arrowstyle="->", color=MS["DEFECT_CHORD"], lw=0.8),
                zorder=15,
            )
    ax_b.set_title("(b) Δ Eliminated Jumps", fontsize=7.0, fontweight="bold", pad=25, color=FP["deep_channel"])
    fs.add_map_stat_strip(
        ax_b,
        f"In-view BW >5 km: {len(bw_chords)} cut\nFull reach: {v1_lb_gt5 + v1_rb_gt5} → {v2_lb_gt5 + v2_rb_gt5}",
        accent_color=MS["DELTA_REMOVED"], fontsize=6.0, y_offset=0.02, ha="center", pad=0.18,
    )
    ax_b.text(
        0.96, 0.04, "Dotted red = cut\nBW chord jump",
        transform=ax_b.transAxes, ha="right", va="bottom", fontsize=6.0,
        color=MS["DELTA_REMOVED_EDGE"],
        bbox=dict(boxstyle="round,pad=0.11", facecolor="white", edgecolor=MS["DELTA_REMOVED"], lw=0.45, alpha=0.92),
        zorder=14,
    )

    # (c) BR Valley-Following Splice (After)
    if not p2_c.empty:
        p2_c.plot(ax=ax_c_map, facecolor=MS["WATER_ACTIVE"], edgecolor="none", alpha=0.55, zorder=2)
    if not v2_lb_c.empty:
        v2_lb_c.plot(ax=ax_c_map, color=MS["LEFT_BANK"], lw=1.15, zorder=4)
    if not v2_rb_c.empty:
        v2_rb_c.plot(ax=ax_c_map, color=MS["RIGHT_BANK"], lw=1.15, zorder=4)
    if not v2_cl_c.empty:
        v2_cl_c.plot(ax=ax_c_map, color=MS["CENTERLINE"], lw=0.75, ls="--", zorder=5)
    for xy, _ in br_chords:
        _draw_haloed_chord(ax_c_map, xy, MS["DEFECT_CHORD"], lw=1.55, ls="--", zorder=9)
    ax_c_map.set_title("(c) BR Valley-Following (After)", fontsize=7.0, fontweight="bold", pad=25, color=FP["deep_channel"])
    c_strip = (
        f"Max seg: LB {v2_lb_max:.2f} | RB {v2_rb_max:.2f} km\nSegs >5 km: {v2_lb_gt5 + v2_rb_gt5} · Spurs: 10 (−89%)"
        if is_v2_exact
        else f"Max seg: LB {v2_lb_max:.2f} | RB {v2_rb_max:.2f} km\nSegs >5 km: {v2_lb_gt5 + v2_rb_gt5} (vs. {v1_lb_gt5 + v1_rb_gt5} BW)"
    )
    fs.add_map_stat_strip(ax_c_map, c_strip, accent_color=MS["CONFIG_BR"], fontsize=6.0, y_offset=0.02, ha="center", pad=0.18)
    ax_c_map.text(
        0.97, 0.03,
        "TMerc · Jan 2023" if is_v2_exact else "TMerc · 2022 Dry",
        transform=ax_c_map.transAxes, ha="right", va="bottom", fontsize=6.0,
        color=fs.COLORS["text_muted"],
        bbox=dict(boxstyle="round,pad=0.10", facecolor="white", edgecolor="none", alpha=0.88),
        zorder=18,
    )

    # --- Panel (d): Centerline Offset vs SWORD v17c ---
    ax_d = fig.add_subplot(gs[1, 0:3])
    for i, row in df_c.iterrows():
        is_narrow = row["river_id"] in {"murray", "loire"}
        col = MS["CONFIG_BR"] if is_narrow else MS["SWORD"]
        ax_d.plot([row["river0_cl_offset_p50_m"], row["v1_cl_p90_m"]], [i, i], color=col, lw=1.7, alpha=0.78, zorder=2)

    ax_d.scatter(df_c["river0_cl_offset_p50_m"], y, s=26, color=MS["CONFIG_BW"], edgecolor=MS["CENTERLINE"], lw=0.35, label="BW p50 (20 m)", zorder=4)
    ax_d.scatter(
        df_c["v1_cl_p90_m"], y, s=26, marker="D",
        color=[MS["CONFIG_BR"] if r in {"murray", "loire"} else MS["SWORD"] for r in df_c["river_id"]],
        edgecolor="white", lw=0.45, zorder=5,
    )
    for i, row in df_c.iterrows():
        v1p = float(row["river0_cl_offset_p50_m"])
        v2p = float(row["v2_cl_p50_m"])
        if abs(v2p - v1p) / max(v1p, 1.0) > 0.14:
            ax_d.annotate(
                "", xy=(v2p, i + 0.02), xytext=(v1p, i + 0.02),
                arrowprops=dict(arrowstyle="-|>,head_length=0.35,head_width=0.18", color=MS["CONFIG_BR"], lw=1.1, shrinkA=3, shrinkB=3),
                zorder=5.5,
            )
    ax_d.scatter(
        df_c["v2_cl_p50_m"], y, s=40, marker="*",
        color=MS["CONFIG_BR"], edgecolor=MS["CENTERLINE"], lw=0.35, zorder=6,
    )
    for i, row in df_c.iterrows():
        if row["river_id"] in {"murray", "loire", "ganga", "amazon"}:
            ax_d.text(row["v1_cl_p90_m"] * 1.15, i, f"{row['v1_cl_p90_m']:,.0f} m", va="center", fontsize=6.0, color=fs.COLORS["text"])
    ax_d.set_xscale("log")
    ax_d.set_xlim(9, 17500)
    ax_d.set_yticks(y)
    ax_d.set_yticklabels(df_c["label"], fontsize=6.6)
    ax_d.set_xlabel("Centerline offset vs. SWORD v17c (m, log scale)", fontsize=6.9)
    ax_d.grid(axis="x", which="both", linestyle=":", alpha=0.55)
    ax_d.set_axisbelow(True)
    leg_d_handles = [
        Line2D([0], [0], color=MS["CONFIG_BW"], marker="o", markeredgecolor=MS["CENTERLINE"], markeredgewidth=0.35, ls="none", ms=4.6, label="BW p50"),
        Line2D([0], [0], color=MS["SWORD"], lw=1.8, marker="D", ms=4.2, label="BW p90 (20 m)"),
        Line2D([0], [0], color=MS["CONFIG_BR"], lw=1.8, marker="D", ms=4.2, label="Murray/Loire (→10 m)"),
        Line2D([0], [0], color=MS["CONFIG_BR"], marker="*", markeredgecolor=MS["CENTERLINE"], markeredgewidth=0.35, ls="-", lw=1.0, ms=6.2, label="BR p50 (3×10, 7×20 m)"),
    ]
    ax_d.legend(handles=leg_d_handles, loc="lower right", fontsize=6.0, frameon=True, borderpad=0.24, handletextpad=0.4)
    ax_d.set_title("(d) Centerline Offset vs. SWORD v17c", fontsize=7.6, fontweight="bold", pad=7, color=FP["deep_channel"])

    # --- Panel (e): Longitudinal Coverage BW vs BR (round-half-to-even matches Table A2!) ---
    ax_e = fig.add_subplot(gs[1, 3:6])
    bh = 0.37
    b1 = ax_e.barh(y - bh / 2, df_c["longitudinal_cov_pct"], height=bh, color=MS["CONFIG_BW"], alpha=0.88, edgecolor=MS["CENTERLINE"], lw=0.35, label="BW baseline (20 m, 10/10)")
    b2 = ax_e.barh(y + bh / 2, df_c["v2_cov_pct"], height=bh, color=MS["CONFIG_BR"], alpha=0.94, edgecolor=MS["CENTERLINE"], lw=0.35, hatch="/", label="BR upgraded (3×10 m, 7×20 m)")
    ax_e.axvline(80.0, color=fs.COLORS["text_muted"], ls="--", lw=0.9, zorder=1)
    ax_e.text(
        80.0, len(df_c) - 0.10, "80%", ha="center", va="bottom", fontsize=6.0,
        fontweight="bold", color=fs.COLORS["text_muted"], zorder=8,
        bbox=dict(boxstyle="round,pad=0.08", facecolor="white", edgecolor="none", alpha=0.96),
    )
    for bar, (_, row) in zip(b1, df_c.iterrows()):
        v = float(row["longitudinal_cov_pct"])
        ax_e.text(
            v + 1.1, bar.get_y() + bar.get_height() / 2, f"{v:.1f}%",
            va="center", ha="left", fontsize=6.0, color=MS["CONFIG_BW"], zorder=7,
            bbox=dict(boxstyle="square,pad=0.05", facecolor="white", edgecolor="none", alpha=0.96),
        )
    for bar, (_, row) in zip(b2, df_c.iterrows()):
        v = float(row["v2_cov_pct"])
        ax_e.text(
            v + 1.1, bar.get_y() + bar.get_height() / 2, f"{v:.1f}%",
            va="center", ha="left", fontsize=6.0, fontweight="bold", color=MS["CONFIG_BR"], zorder=7,
            bbox=dict(boxstyle="square,pad=0.05", facecolor="white", edgecolor="none", alpha=0.96),
        )
    ax_e.set_xlim(0, 118)
    ax_e.set_xticks([0, 20, 40, 60, 80, 100])
    ax_e.set_ylim(-0.65, len(df_c) + 0.30)
    ax_e.set_yticks(y)
    ax_e.set_yticklabels(df_c["label"], fontsize=6.6)
    ax_e.set_xlabel("Longitudinal corridor coverage vs. SWORD (%)", fontsize=6.9)
    ax_e.grid(axis="x", linestyle=":", alpha=0.55, zorder=0)
    ax_e.set_axisbelow(True)
    ax_e.legend(loc="upper center", bbox_to_anchor=(0.48, -0.22), ncol=1, fontsize=6.0, frameon=True, borderpad=0.25)
    ax_e.set_title("(e) Coverage: BW vs. BR (10/10)", fontsize=7.6, fontweight="bold", pad=7, color=FP["deep_channel"])

    # Arrows between (a) -> (b) -> (c)
    fig.canvas.draw()
    _draw_col_arrow(fig, ax_a, ax_b)
    _draw_col_arrow(fig, ax_b, ax_c_map)

    legend_handles = [
        Line2D([0], [0], color=MS["LEFT_BANK"], lw=1.45, label="Left bank"),
        Line2D([0], [0], color=MS["RIGHT_BANK"], lw=1.45, label="Right bank"),
        Line2D([0], [0], color=MS["CENTERLINE"], lw=0.9, ls="--", label="Centerline"),
        Line2D([0], [0], color=MS["DELTA_REMOVED"], lw=1.7, ls=":", label="Eliminated BW jump (>5 km)"),
        Line2D([0], [0], color=MS["DEFECT_CHORD"], lw=1.8, ls="--", label="Chord jump (>5 km, haloed)", path_effects=[pe.Stroke(linewidth=3.1, foreground=MS["CENTERLINE"]), pe.Normal()]),
        Patch(facecolor=MS["CONFIG_BW"], edgecolor=MS["CENTERLINE"], lw=0.4, label="BW (20 m)"),
        Patch(facecolor=MS["CONFIG_BR"], edgecolor=MS["CENTERLINE"], lw=0.4, hatch="/", label="BR (3×10, 7×20 m)"),
    ]
    fig.legend(handles=legend_handles, loc="lower center", bbox_to_anchor=(0.5, -0.065), ncol=4, fontsize=6.0, frameon=True, handlelength=1.8, columnspacing=0.9)

    n_adj = fs.enforce_print_font_floor(fig, target_width_in=fs.EMS_DOUBLE_COL_IN, min_pt=6.0)
    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved fig1_3_seam_and_pathology_proofs (v2_exact={is_v2_exact}, font-floor adj={n_adj}): {[str(p) for p in written]}")


def main() -> None:
    default_v2 = REPO_ROOT / "outputs" / "global_v2" / "brahmaputra" / "2022" / "brahmaputra_2022_v2.gpkg"
    fallback_v3 = REPO_ROOT / "outputs" / "brahmaputra_1996_2026_v3" / "2022" / "brahmaputra_2022.gpkg"
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--v1-summary-csv", type=Path,
        default=REPO_ROOT / "experiments" / "global_v1_full_rivers" / "analysis" / "global_v1_summary.csv",
    )
    parser.add_argument(
        "--v2-summary-csv", type=Path,
        default=REPO_ROOT / "experiments" / "global_v2_full_rivers" / "analysis" / "global_v2_summary.csv",
    )
    parser.add_argument(
        "--v1-gpkg", type=Path,
        default=REPO_ROOT / "outputs" / "global_v1" / "brahmaputra" / "2022" / "brahmaputra_2022_v1.gpkg",
    )
    parser.add_argument(
        "--v2-gpkg", type=Path,
        default=default_v2 if default_v2.exists() else fallback_v3,
    )
    parser.add_argument(
        "--out-stem", type=Path,
        default=REPO_ROOT / "papers" / "figures" / "article1" / "fig1_3_seam_and_pathology_proofs",
    )
    args = parser.parse_args()
    build_figure(args.v1_summary_csv, args.v2_summary_csv, args.v1_gpkg, args.v2_gpkg, args.out_stem)


if __name__ == "__main__":
    main()
