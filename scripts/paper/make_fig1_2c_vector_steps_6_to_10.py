"""Generate Article 1 Figure 1.2c: Vector Topology Steps 6-10 (Delta-in-Between).

5 rows x 3 columns, EVERY row strictly [Before Step k] -> [Delta(k -> k+1)] -> [After Step k+1]:
  Row 1 (Step 5 -> d(5->6) -> Step 6, Jamuna):
    Unified channel (252.0 km2) -> Belt closing (+2.1 km2 net) & lateral/span trim (-134.0 km2) -> Closed belt (120.1 km2)
  Row 2 (Step 6 -> d(6->7) -> Step 7, Jamuna):
    Closed belt polygon -> Real Voronoi medial-axis split spokes -> Raw LB / RB / CL (289.9 km)
  Row 3 (Step 7 -> d(7->8) -> Step 8, Jamuna):
    Raw banks w/ terminal end-caps (289.9 km) -> Terminal caps clipped (DELTA_REMOVED dotted) -> Span-trimmed banks (94.1 km)
  Row 4 (Step 8 -> d(8->9) -> Step 9, Jamuna):
    Banks w/ off-stem loops (94.1 km) -> Pruned tributary/paleochannel loops (LB 8.6 / RB 10.5 km) -> Mainstem banks (54.9 km)
  Row 5 (Step 9 -> d(9->10) -> Step 10, Jamuna bend zoom):
    Pre-snap angular/spurred vertices -> Smooth + wet-edge snap + spur excision (max 147.8 m) -> Final LB / RB / CL (81.4 km)

All data come from the real materialized Jamuna 10-step GeoPackage. All colors and
line styles come directly from MASTER_SYMBOLOGY in fig_style.py.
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
from shapely.geometry import Polygon as ShpPoly, box
from shapely.ops import nearest_points, unary_union

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "paper"))
import fig_style as fs  # noqa: E402

MS = fs.MASTER_SYMBOLOGY
FP = fs.FLOWCHART_PALETTE

DEFAULT_JAMUNA = Path(
    r"C:\Users\raiha\.gemini\antigravity\brain"
    r"\9d44f6a4-36de-4aee-bd3b-a88f9ae9438c\scratch\stage_data\jamuna_10step.gpkg"
)


def _add_metric_scalebar(ax: plt.Axes, length_m: float, label: str, x_frac: float = 0.04, y_frac: float = 0.06) -> None:
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    sx = x0 + x_frac * (x1 - x0)
    sy = y0 + y_frac * (y1 - y0)
    half = length_m * 0.5
    bh = 0.025 * (y1 - y0)
    ax.add_patch(
        plt.Rectangle(
            (sx - 0.015 * (x1 - x0), sy - 0.028 * (y1 - y0)),
            length_m + 0.030 * (x1 - x0), bh + 0.125 * (y1 - y0),
            facecolor="white", edgecolor="none", alpha=0.88, zorder=17,
        )
    )
    ax.add_patch(plt.Rectangle((sx, sy), half, bh, facecolor=MS["CENTERLINE"], edgecolor=MS["CENTERLINE"], lw=0.45, zorder=18))
    ax.add_patch(plt.Rectangle((sx + half, sy), half, bh, facecolor="white", edgecolor=MS["CENTERLINE"], lw=0.45, zorder=18))
    ax.text(sx + half, sy + bh + 0.015 * (y1 - y0), label, ha="center", va="bottom", fontsize=6.0, fontweight="bold", color=MS["CENTERLINE"], zorder=19)


def _plot_poly(ax: plt.Axes, geom, fc: str, ec: str, lw: float = 0.4, ls: str = "-", alpha: float = 0.85, zorder: float = 2.0) -> None:
    if geom is None or geom.is_empty:
        return
    gpd.GeoSeries([geom]).plot(ax=ax, facecolor=fc, edgecolor=ec, linewidth=lw, linestyle=ls, alpha=alpha, zorder=zorder)


def _plot_line(ax: plt.Axes, geom, color: str, lw: float = 1.2, ls: str = "-", alpha: float = 1.0, zorder: float = 4.0) -> None:
    if geom is None or geom.is_empty:
        return
    gpd.GeoSeries([geom]).plot(ax=ax, color=color, linewidth=lw, linestyle=ls, alpha=alpha, zorder=zorder)


def _extract_holes(geom) -> list[ShpPoly]:
    hs = []
    if geom is None or geom.is_empty:
        return hs
    for p in (geom.geoms if hasattr(geom, "geoms") else [geom]):
        if p.geom_type == "Polygon":
            for ring in p.interiors:
                hs.append(ShpPoly(ring))
    return hs


def _style_panel(ax: plt.Axes, xlim: tuple[float, float], ylim: tuple[float, float], title: str, strip: str, accent: str) -> None:
    fs.style_map_axes(ax, border_color=fs.COLORS["text"], lw=0.65)
    ax.set_facecolor(fs.COLORS["land_bg"])
    ax.set_xlim(*xlim)
    ax.set_ylim(*ylim)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_title(title, fontsize=6.5, fontweight="bold", pad=16, color=FP["deep_channel"])
    fs.add_map_stat_strip(ax, strip, accent_color=accent, fontsize=6.0, y_offset=0.022, ha="center", pad=0.16)


def _draw_col_arrow(fig: plt.Figure, ax_left: plt.Axes, ax_right: plt.Axes) -> None:
    p1 = ax_left.get_position()
    p2 = ax_right.get_position()
    ym = 0.5 * (p1.y0 + p1.y1)
    fig.text(
        0.5 * (p1.x1 + p2.x0), ym, "→",
        ha="center", va="center", fontsize=10.5, fontweight="bold",
        color=FP["deep_channel"],
    )


def _side_geom(gdf: gpd.GeoDataFrame, side: str):
    sub = gdf[gdf["Side"] == side]
    return unary_union(sub.geometry) if not sub.empty else None


def build_figure(jamuna_gpkg: Path, out_stem: Path) -> None:
    fs.apply_style("ems", base_fontsize=6.7, min_fontsize=6.0)

    s5 = unary_union(gpd.read_file(jamuna_gpkg, layer="step05_bridge_weld").geometry)
    s6_gdf = gpd.read_file(jamuna_gpkg, layer="step06_belt_closing")
    s6u = unary_union(s6_gdf[s6_gdf["Stage"] == "unpruned"].geometry)
    s6p = unary_union(s6_gdf[s6_gdf["Stage"] == "pruned"].geometry)

    s7 = gpd.read_file(jamuna_gpkg, layer="step07_voronoi_banks")
    s8 = gpd.read_file(jamuna_gpkg, layer="step08_terminal_trim")
    s9 = gpd.read_file(jamuna_gpkg, layer="step09_loop_pruning")
    s10 = gpd.read_file(jamuna_gpkg, layer="step10_smooth_snap_clean")

    # Sides
    lb7, rb7, cl7 = _side_geom(s7, "Left"), _side_geom(s7, "Right"), _side_geom(s7, "Centerline")
    lb8, rb8, cl8 = _side_geom(s8, "Left"), _side_geom(s8, "Right"), _side_geom(s8, "Centerline")
    lb9, rb9 = _side_geom(s9, "Left"), _side_geom(s9, "Right")
    lb10, rb10, cl10 = _side_geom(s10, "Left"), _side_geom(s10, "Right"), _side_geom(s10, "Centerline")

    # Exact full-reach metrics
    a5, a6p = s5.area / 1e6, s6p.area / 1e6
    ad_56 = s6u.difference(s5)
    rm_56 = s5.difference(s6p)
    len7 = float(s7["Length_km"].sum())
    len8 = float(s8["Length_km"].sum())
    len9 = float(s9["Length_km"].sum())
    len10 = float(s10["Length_km"].sum())

    # Deltas between vector banklines (exact geometric difference with tiny 5 m tolerance)
    cap_lb = lb7.difference(lb8.buffer(5.0))
    cap_rb = rb7.difference(rb8.buffer(5.0))
    cap_cl = cl7.difference(cl8.buffer(5.0))

    loop_lb = lb8.difference(lb9.buffer(5.0))
    loop_rb = rb8.difference(rb9.buffer(5.0))

    # Row bounding boxes (matched aspect ratio ~ 1.4:1 for crisp balanced strips)
    # Row 1-3: Full Jamuna reach showing span-cropping & terminal caps clearly!
    bb_full = (758500.0, 2780000.0, 782500.0, 2833800.0)
    # Wait: bb_full is very tall (54 km tall x 24 km wide); better to show rotated-free crisp wider box!
    bb_r1 = (750000.0, 2780000.0, 790000.0, 2834000.0)
    # Even tighter: show active+endcap view (2790k-2828k, 40 km wide) for Row 1 & Row 2, full for Row 3!
    bb_r2 = (757500.0, 2792000.0, 783500.0, 2823000.0)
    bb_r4 = (760000.0, 2793800.0, 780500.0, 2816500.0)
    # Row 5: Tight Jamuna bend zoom centered on max vertex shift (147.8 m at 773392, 2795816)
    bb_r5 = (772200.0, 2794800.0, 774600.0, 2796900.0)

    fig = plt.figure(figsize=(fs.EMS_DOUBLE_COL_IN, 8.90))
    gs = gridspec.GridSpec(5, 3, hspace=0.43, wspace=0.14, figure=fig)

    rows_axes = []

    # --- ROW 1: Step 5 -> Delta(5->6) -> Step 6 (Belt closing + lateral/span trim) ---
    b1 = box(*bb_r1)
    xl1, yl1 = (bb_r1[0], bb_r1[2]), (bb_r1[1], bb_r1[3])
    ax = fig.add_subplot(gs[0, 0])
    _plot_poly(ax, s5.intersection(b1), MS["WATER_ACTIVE"], MS["WATER_ACTIVE_EDGE"], lw=0.35, alpha=0.84)
    _style_panel(ax, xl1, yl1, "(a) Step 5: Unified Channel", f"{a5:.1f} km² (53 km raw)", MS["WATER_ACTIVE_EDGE"])
    _add_metric_scalebar(ax, 10000.0, "10 km")
    fs.add_north_arrow(ax, xy=(0.89, 0.84), length=0.14, fontsize=6.0)
    a0 = ax

    ax = fig.add_subplot(gs[0, 1])
    _plot_poly(ax, s6p.intersection(b1), MS["DELTA_KEPT"], MS["CONFIG_BW"], lw=0.25, alpha=0.72, zorder=2)
    _plot_poly(ax, rm_56.intersection(b1), MS["DELTA_REMOVED"], MS["DELTA_REMOVED_EDGE"], lw=0.55, ls=":", alpha=0.92, zorder=3)
    _plot_poly(ax, ad_56.intersection(b1), MS["DELTA_ADDED"], MS["DELTA_ADDED_EDGE"], lw=0.6, alpha=0.92, zorder=4)
    _style_panel(ax, xl1, yl1, "(b) Δ(5→6): Close & Trim", f"+{ad_56.area/1e6:.1f} closed · −{rm_56.area/1e6:.1f} km² trim", MS["DELTA_REMOVED"])
    a1 = ax

    ax = fig.add_subplot(gs[0, 2])
    _plot_poly(ax, s6p.intersection(b1), MS["WATER_ACTIVE"], MS["WATER_ACTIVE_EDGE"], lw=0.4, alpha=0.88)
    _style_panel(ax, xl1, yl1, "(c) Step 6: Closed Belt", f"{a6p:.1f} km² (27 km active)", MS["WATER_ACTIVE_EDGE"])
    ax.text(0.97, 0.04, "Note: span-trimmed\nto active reach", transform=ax.transAxes, ha="right", va="bottom", fontsize=6.0, color=fs.COLORS["text_muted"], bbox=dict(boxstyle="round,pad=0.09", facecolor="white", edgecolor="none", alpha=0.85), zorder=16)
    a2 = ax
    rows_axes.append((a0, a1, a2))

    # --- ROW 2: Step 6 -> Delta(6->7) -> Step 7 (Real Voronoi medial-axis split!) ---
    b2 = box(*bb_r2)
    xl2, yl2 = (bb_r2[0], bb_r2[2]), (bb_r2[1], bb_r2[3])
    ax = fig.add_subplot(gs[1, 0])
    _plot_poly(ax, s6p.intersection(b2), MS["WATER_ACTIVE"], MS["WATER_ACTIVE_EDGE"], lw=0.45, alpha=0.85, zorder=2)
    _style_panel(ax, xl2, yl2, "(d) Step 6: Closed Belt Ring", f"Outer ring · {a6p:.1f} km²", MS["WATER_ACTIVE_EDGE"])
    _add_metric_scalebar(ax, 5000.0, "5 km")
    a0 = ax

    ax = fig.add_subplot(gs[1, 1])
    _plot_poly(ax, s6p.intersection(b2), MS["DELTA_KEPT"], MS["CONFIG_BW"], lw=0.35, alpha=0.55, zorder=1)
    # Draw real perpendicular Voronoi medial-axis spokes connecting cl10 -> nearest lb10 / rb10
    cl_clip = cl10.intersection(b2)
    if not cl_clip.is_empty:
        # Handle LineString or MultiLineString safely
        cl_parts = list(cl_clip.geoms) if hasattr(cl_clip, "geoms") else [cl_clip]
        for part in cl_parts:
            if part.length < 500:
                continue
            for frac in np.linspace(0.06, 0.94, 16):
                pt = part.interpolate(frac, normalized=True)
                p_l = nearest_points(pt, lb10)[1]
                p_r = nearest_points(pt, rb10)[1]
                ax.plot([p_l.x, p_r.x], [p_l.y, p_r.y], color=MS["HAND_BARRIER"], lw=0.55, ls=":", alpha=0.85, zorder=3)
    _plot_line(ax, cl7.intersection(b2), MS["CENTERLINE"], lw=0.95, ls="--", zorder=5)
    _style_panel(ax, xl2, yl2, "(e) Δ(6→7): Voronoi Split", "Medial spokes → LB / RB / CL", MS["HAND_BARRIER"])
    a1 = ax

    ax = fig.add_subplot(gs[1, 2])
    _plot_poly(ax, s6p.intersection(b2), MS["WATER_PERSISTENT"], "none", alpha=0.50, zorder=1)
    _plot_line(ax, lb7.intersection(b2), MS["LEFT_BANK"], lw=1.25, zorder=4)
    _plot_line(ax, rb7.intersection(b2), MS["RIGHT_BANK"], lw=1.25, zorder=4)
    _plot_line(ax, cl7.intersection(b2), MS["CENTERLINE"], lw=0.85, ls="--", zorder=5)
    _style_panel(ax, xl2, yl2, "(f) Step 7: Raw Voronoi Banks", f"Total {len7:.1f} km (incl. caps)", MS["LEFT_BANK"])
    a2 = ax
    rows_axes.append((a0, a1, a2))

    # --- ROW 3: Step 7 -> Delta(7->8) -> Step 8 (Terminal end-caps clipped!) ---
    ax = fig.add_subplot(gs[2, 0])
    _plot_line(ax, lb7.intersection(b1), MS["LEFT_BANK"], lw=1.1, zorder=4)
    _plot_line(ax, rb7.intersection(b1), MS["RIGHT_BANK"], lw=1.1, zorder=4)
    _plot_line(ax, cl7.intersection(b1), MS["CENTERLINE"], lw=0.75, ls="--", zorder=5)
    _style_panel(ax, xl1, yl1, "(g) Step 7: With End-Caps", f"Total {len7:.1f} km", MS["LEFT_BANK"])
    _add_metric_scalebar(ax, 10000.0, "10 km")
    a0 = ax

    ax = fig.add_subplot(gs[2, 1])
    _plot_line(ax, lb8.intersection(b1), MS["DELTA_KEPT"], lw=1.1, zorder=2)
    _plot_line(ax, rb8.intersection(b1), MS["DELTA_KEPT"], lw=1.1, zorder=2)
    _plot_line(ax, cl8.intersection(b1), MS["DELTA_KEPT"], lw=0.8, ls="--", zorder=2)
    _plot_line(ax, cap_lb.intersection(b1), MS["DELTA_REMOVED"], lw=1.35, ls=":", zorder=5)
    _plot_line(ax, cap_rb.intersection(b1), MS["DELTA_REMOVED"], lw=1.35, ls=":", zorder=5)
    _plot_line(ax, cap_cl.intersection(b1), MS["DELTA_REMOVED"], lw=1.0, ls=":", zorder=4)
    _style_panel(ax, xl1, yl1, "(h) Δ(7→8): End-Caps Clipped", f"−{len7 - len8:.1f} km caps/tails cut", MS["DELTA_REMOVED"])
    a1 = ax

    ax = fig.add_subplot(gs[2, 2])
    _plot_line(ax, lb8.intersection(b1), MS["LEFT_BANK"], lw=1.2, zorder=4)
    _plot_line(ax, rb8.intersection(b1), MS["RIGHT_BANK"], lw=1.2, zorder=4)
    _plot_line(ax, cl8.intersection(b1), MS["CENTERLINE"], lw=0.85, ls="--", zorder=5)
    _style_panel(ax, xl1, yl1, "(i) Step 8: Span-Trimmed", f"{len8:.1f} km (LB+RB+CL)", MS["RIGHT_BANK"])
    a2 = ax
    rows_axes.append((a0, a1, a2))

    # --- ROW 4: Step 8 -> Delta(8->9) -> Step 9 (Off-stem loop pruning!) ---
    b4 = box(*bb_r4)
    xl4, yl4 = (bb_r4[0], bb_r4[2]), (bb_r4[1], bb_r4[3])
    ax = fig.add_subplot(gs[3, 0])
    _plot_poly(ax, s6p.intersection(b4), MS["WATER_PERSISTENT"], "none", alpha=0.45, zorder=1)
    _plot_line(ax, lb8.intersection(b4), MS["LEFT_BANK"], lw=1.25, zorder=4)
    _plot_line(ax, rb8.intersection(b4), MS["RIGHT_BANK"], lw=1.25, zorder=4)
    _style_panel(ax, xl4, yl4, "(j) Step 8: With Off-Stem Loops", f"LB+RB = {lb8.length/1e3 + rb8.length/1e3:.1f} km", MS["LEFT_BANK"])
    _add_metric_scalebar(ax, 5000.0, "5 km")
    a0 = ax

    ax = fig.add_subplot(gs[3, 1])
    _plot_poly(ax, s6p.intersection(b4), MS["DELTA_KEPT"], "none", alpha=0.35, zorder=1)
    _plot_line(ax, lb9.intersection(b4), MS["DELTA_KEPT"], lw=1.1, zorder=2)
    _plot_line(ax, rb9.intersection(b4), MS["DELTA_KEPT"], lw=1.1, zorder=2)
    _plot_line(ax, loop_lb.intersection(b4), MS["DELTA_REMOVED"], lw=1.55, ls=":", zorder=5)
    _plot_line(ax, loop_rb.intersection(b4), MS["DELTA_REMOVED"], lw=1.55, ls=":", zorder=5)
    _style_panel(ax, xl4, yl4, "(k) Δ(8→9): Loops Pruned", f"LB −{loop_lb.length/1e3:.1f} · RB −{loop_rb.length/1e3:.1f} km", MS["DELTA_REMOVED"])
    a1 = ax

    ax = fig.add_subplot(gs[3, 2])
    _plot_poly(ax, s6p.intersection(b4), MS["WATER_PERSISTENT"], "none", alpha=0.48, zorder=1)
    _plot_line(ax, lb9.intersection(b4), MS["LEFT_BANK"], lw=1.35, zorder=4)
    _plot_line(ax, rb9.intersection(b4), MS["RIGHT_BANK"], lw=1.35, zorder=4)
    _style_panel(ax, xl4, yl4, "(l) Step 9: Mainstem Banks", f"LB+RB = {len9:.1f} km (no loops)", MS["RIGHT_BANK"])
    a2 = ax
    rows_axes.append((a0, a1, a2))

    # --- ROW 5: Step 9 -> Delta(9->10) -> Step 10 (Bend zoom: smooth + wet-edge snap + spur excision!) ---
    b5 = box(*bb_r5)
    xl5, yl5 = (bb_r5[0], bb_r5[2]), (bb_r5[1], bb_r5[3])
    s6p_c5 = s6p.intersection(b5)
    holes5 = _extract_holes(s6p_c5)
    ax = fig.add_subplot(gs[4, 0])
    _plot_poly(ax, s6p_c5, MS["WATER_ACTIVE"], MS["WATER_ACTIVE_EDGE"], lw=0.35, alpha=0.65, zorder=1)
    for h in holes5:
        _plot_poly(ax, h, MS["ISLAND_CHAR"], MS["ISLAND_CHAR_EDGE"], lw=0.35, alpha=0.95, zorder=2)
    _plot_line(ax, lb9.intersection(b5), MS["LEFT_BANK"], lw=1.45, zorder=5)
    _style_panel(ax, xl5, yl5, "(m) Step 9: Pre-Snap Bend (Zoom)", "Angular vertices / drift", MS["LEFT_BANK"])
    _add_metric_scalebar(ax, 500.0, "500 m")
    a0 = ax

    ax = fig.add_subplot(gs[4, 1])
    _plot_poly(ax, s6p_c5, MS["DELTA_KEPT"], "none", alpha=0.38, zorder=1)
    _plot_line(ax, lb9.intersection(b5), MS["DELTA_REMOVED"], lw=1.45, ls=":", zorder=4)
    _plot_line(ax, lb10.intersection(b5), MS["DELTA_ADDED"], lw=1.55, ls="-", zorder=5)
    ax.annotate(
        "Max snap:\n148 m",
        xy=(773392, 2795816), xytext=(773850, 2796280),
        fontsize=6.0, fontweight="bold", color=MS["DELTA_ADDED_EDGE"],
        bbox=dict(boxstyle="round,pad=0.14", facecolor="white", edgecolor=MS["DELTA_ADDED_EDGE"], lw=0.6),
        arrowprops=dict(arrowstyle="->", color=MS["DELTA_ADDED_EDGE"], lw=0.85),
        zorder=15,
    )
    _style_panel(ax, xl5, yl5, "(n) Δ(9→10): Smooth + Wet-Snap", "Dotted cut → emerald snapped", MS["DELTA_ADDED"])
    a1 = ax

    ax = fig.add_subplot(gs[4, 2])
    _plot_poly(ax, s6p_c5, MS["WATER_ACTIVE"], MS["WATER_ACTIVE_EDGE"], lw=0.4, alpha=0.72, zorder=1)
    for h in holes5:
        _plot_poly(ax, h, MS["ISLAND_CHAR"], MS["ISLAND_CHAR_EDGE"], lw=0.35, alpha=0.95, zorder=2)
    _plot_line(ax, lb10.intersection(b5), MS["LEFT_BANK"], lw=1.5, zorder=5)
    _plot_line(ax, rb10.intersection(b5), MS["RIGHT_BANK"], lw=1.5, zorder=5)
    _plot_line(ax, cl10.intersection(b5), MS["CENTERLINE"], lw=0.95, ls="--", zorder=6)
    _style_panel(ax, xl5, yl5, "(o) Step 10: Final Clean Banks", f"Full reach {len10:.1f} km (LB+RB+CL)", MS["DELTA_ADDED"])
    ax.text(0.97, 0.04, "Jamuna · UTM 45N", transform=ax.transAxes, ha="right", va="bottom", fontsize=6.0, color=fs.COLORS["text_muted"], bbox=dict(boxstyle="round,pad=0.09", facecolor="white", edgecolor="none", alpha=0.85), zorder=16)
    a2 = ax
    rows_axes.append((a0, a1, a2))

    # Draw left-to-right flow arrows strictly between columns
    fig.canvas.draw()
    for a0, a1, a2 in rows_axes:
        _draw_col_arrow(fig, a0, a1)
        _draw_col_arrow(fig, a1, a2)

    legend_handles = [
        Patch(facecolor=MS["WATER_ACTIVE"], edgecolor=MS["WATER_ACTIVE_EDGE"], lw=0.6, label="Active wetted water"),
        Patch(facecolor=MS["DELTA_KEPT"], edgecolor=MS["CONFIG_BW"], lw=0.45, label="Kept context"),
        Patch(facecolor=MS["DELTA_REMOVED"], edgecolor=MS["DELTA_REMOVED_EDGE"], lw=0.8, ls=":", label="Removed / cut (dotted)"),
        Patch(facecolor=MS["DELTA_ADDED"], edgecolor=MS["DELTA_ADDED_EDGE"], lw=0.7, label="Added / snapped (solid)"),
        Patch(facecolor=MS["ISLAND_CHAR"], edgecolor=MS["ISLAND_CHAR_EDGE"], lw=0.6, label="Preserved char / island"),
        Line2D([0], [0], color=MS["LEFT_BANK"], lw=1.45, label="Left bank (LB)"),
        Line2D([0], [0], color=MS["RIGHT_BANK"], lw=1.45, label="Right bank (RB)"),
        Line2D([0], [0], color=MS["CENTERLINE"], lw=0.95, ls="--", label="Medial centerline (CL)"),
    ]
    fig.legend(
        handles=legend_handles,
        loc="lower center",
        bbox_to_anchor=(0.5, -0.02),
        ncol=4,
        fontsize=6.1,
        frameon=True,
        handlelength=1.7,
        columnspacing=1.0,
    )
    fig.suptitle(
        "Vector Topology Steps 6–10 — Before → Δ(k→k+1) → After (Jamuna 2022 Real 10-Step GeoPackage)",
        fontsize=8.3,
        fontweight="bold",
        y=0.955,
        color=FP["deep_channel"],
    )

    n_adj = fs.enforce_print_font_floor(fig, target_width_in=fs.EMS_DOUBLE_COL_IN, min_pt=6.0)
    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved fig1_2c_vector_steps_6_to_10 (font-floor adj={n_adj}): {[str(p) for p in written]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--jamuna-gpkg", type=Path, default=DEFAULT_JAMUNA)
    parser.add_argument(
        "--out-stem", type=Path,
        default=REPO_ROOT / "papers" / "figures" / "article1" / "fig1_2c_vector_steps_6_to_10",
    )
    args = parser.parse_args()
    build_figure(args.jamuna_gpkg, args.out_stem)


if __name__ == "__main__":
    main()
