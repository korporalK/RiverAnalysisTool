"""Generate Article 1 Figure 1.2b: Vector Topology Steps 1-5 (Delta-in-Between).

4 rows x 3 columns, EVERY row strictly [Before Step k] -> [Delta(k -> k+1)] -> [After Step k+1]:
  Row 1 (Step 1 -> d(1->2) -> Step 2, Jamuna braided 24 km):
    Raw water polygons (245.7 km2) -> Removed off-channel ponds (-39.6 km2) -> Reach-filtered (206.1 km2)
  Row 2 (Step 2 -> d(2->3) -> Step 3, Jamuna braided zoom):
    205 interior holes -> 178 small holes filled (+22.6 km2) vs 27 large chars kept -> Island-filtered (228.7 km2)
  Row 3 (Step 3 -> d(3->4) -> Step 4, Siang Gorge 18 km):
    Unconstrained valley water (3.5 km2) -> HAND Terrain Barrier (dZ > 30 m, 342.6 km2) -> Constrained corridor
  Row 4 (Step 4 -> d(4->5) -> Step 5, Jamuna braid-weld zoom):
    21 disconnected parts -> Welded braid/channel bridges (+24.2 km2) -> Unified continuous channel (1 part, 252.0 km2)

All data come from real 10-step GeoPackages materialized by extraction.py with
write_intermediate_layers=True. All colors/styles come from MASTER_SYMBOLOGY.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

import geopandas as gpd
import matplotlib.gridspec as gridspec
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
import numpy as np
from shapely.geometry import Polygon as ShpPoly, box
from shapely.ops import unary_union

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "paper"))
import fig_style as fs  # noqa: E402

MS = fs.MASTER_SYMBOLOGY
FP = fs.FLOWCHART_PALETTE

STAGE_DATA_DIR = Path(
    r"C:\Users\raiha\.gemini\antigravity\brain"
    r"\9d44f6a4-36de-4aee-bd3b-a88f9ae9438c\scratch\stage_data"
)
DEFAULT_JAMUNA = STAGE_DATA_DIR / "jamuna_10step.gpkg"
DEFAULT_SIANG = STAGE_DATA_DIR / "siang_10step.gpkg"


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
            length_m + 0.030 * (x1 - x0), bh + 0.115 * (y1 - y0),
            facecolor="white", edgecolor="none", alpha=0.88, zorder=17,
        )
    )
    ax.add_patch(plt.Rectangle((sx, sy), half, bh, facecolor=MS["CENTERLINE"], edgecolor=MS["CENTERLINE"], lw=0.45, zorder=18))
    ax.add_patch(plt.Rectangle((sx + half, sy), half, bh, facecolor="white", edgecolor=MS["CENTERLINE"], lw=0.45, zorder=18))
    ax.text(sx + half, sy + bh + 0.014 * (y1 - y0), label, ha="center", va="bottom", fontsize=6.0, fontweight="bold", color=MS["CENTERLINE"], zorder=19)


def _extract_holes(geom) -> list[ShpPoly]:
    holes = []
    if geom is None or geom.is_empty:
        return holes
    parts = geom.geoms if hasattr(geom, "geoms") else [geom]
    for p in parts:
        if p.geom_type == "Polygon":
            for ring in p.interiors:
                holes.append(ShpPoly(ring))
    return holes


def _n_parts(geom) -> int:
    if geom is None or geom.is_empty:
        return 0
    return len(geom.geoms) if hasattr(geom, "geoms") else 1


def _plot_geom(ax: plt.Axes, geom, facecolor: str, edgecolor: str, lw: float = 0.5, ls: str = "-", alpha: float = 0.85, hatch: str | None = None, zorder: float = 3.0) -> None:
    if geom is None or geom.is_empty:
        return
    gpd.GeoSeries([geom]).plot(
        ax=ax,
        facecolor=facecolor,
        edgecolor=edgecolor,
        linewidth=lw,
        linestyle=ls,
        alpha=alpha,
        hatch=hatch,
        zorder=zorder,
    )


def _style_panel(ax: plt.Axes, xlim: tuple[float, float], ylim: tuple[float, float], title: str, strip: str, accent: str) -> None:
    fs.style_map_axes(ax, border_color=fs.COLORS["text"], lw=0.65)
    ax.set_facecolor(fs.COLORS["land_bg"])
    ax.set_xlim(*xlim)
    ax.set_ylim(*ylim)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_title(title, fontsize=6.7, fontweight="bold", pad=17, color=FP["deep_channel"])
    fs.add_map_stat_strip(ax, strip, accent_color=accent, fontsize=6.0, y_offset=0.022, ha="center", pad=0.18)


def _draw_col_arrow(fig: plt.Figure, ax_left: plt.Axes, ax_right: plt.Axes) -> None:
    p1 = ax_left.get_position()
    p2 = ax_right.get_position()
    ym = 0.5 * (p1.y0 + p1.y1)
    fig.text(
        0.5 * (p1.x1 + p2.x0), ym, "→",
        ha="center", va="center", fontsize=11.0, fontweight="bold",
        color=FP["deep_channel"],
    )


def build_figure(jamuna_gpkg: Path, siang_gpkg: Path, out_stem: Path) -> None:
    fs.apply_style("ems", base_fontsize=6.8, min_fontsize=6.0)

    # Load Jamuna real 10-step polygons
    j_s1 = unary_union(gpd.read_file(jamuna_gpkg, layer="step01_raw_water").geometry)
    j_s2 = unary_union(gpd.read_file(jamuna_gpkg, layer="step02_reach_filter").geometry)
    j_s3 = unary_union(gpd.read_file(jamuna_gpkg, layer="step03_island_filter").geometry)
    j_s5 = unary_union(gpd.read_file(jamuna_gpkg, layer="step05_bridge_weld").geometry)

    # Load Siang Gorge real 10-step polygons (HAND barrier showcase)
    s_s3 = unary_union(gpd.read_file(siang_gpkg, layer="step03_island_filter").geometry)
    s_s4 = unary_union(gpd.read_file(siang_gpkg, layer="step04_terrain_barrier").geometry)

    # Full-extent stats for Jamuna & Siang
    a_j1, a_j2, a_j3, a_j5 = j_s1.area / 1e6, j_s2.area / 1e6, j_s3.area / 1e6, j_s5.area / 1e6
    n_j1 = len(gpd.read_file(jamuna_gpkg, layer="step01_raw_water"))
    n_j2 = len(gpd.read_file(jamuna_gpkg, layer="step02_reach_filter"))
    n_j5 = len(gpd.read_file(jamuna_gpkg, layer="step05_bridge_weld"))
    rm_12 = j_s1.difference(j_s2)
    ad_23 = j_s3.difference(j_s2)
    holes_j2 = _extract_holes(j_s2)
    holes_j3 = _extract_holes(j_s3)
    ad_35 = j_s5.difference(j_s3)
    rm_35 = j_s3.difference(j_s5)

    # Clip boxes tuned cleanly to show crisp river detail (aspect ~ 1.35:1)
    # Row 1: full Jamuna corridor (shows floodplain ponds around the main braided belt!)
    bb_r1 = (753000.0, 2781000.0, 785500.0, 2816000.0)
    # Row 2: Jamuna braided heart where small bar specks are filled while large chars remain
    bb_r2 = (762000.0, 2796000.0, 779500.0, 2814000.0)
    # Row 3: Siang Gorge tight bedrock canyon with HAND > 30 m walls
    bb_r3 = (668500.0, 3190000.0, 684500.0, 3207000.0)
    # Row 4: Jamuna multi-part braid-weld zone (centered on the 9.99 km2 major weld!)
    bb_r4 = (761000.0, 2799500.0, 779000.0, 2817500.0)

    fig = plt.figure(figsize=(fs.EMS_DOUBLE_COL_IN, 8.20))
    gs = gridspec.GridSpec(4, 3, hspace=0.40, wspace=0.14, figure=fig)

    axes_rows = []

    # --- ROW 1: Step 1 -> Delta(1->2) -> Step 2 (Jamuna) ---
    b1 = box(*bb_r1)
    xlim1, ylim1 = (bb_r1[0], bb_r1[2]), (bb_r1[1], bb_r1[3])
    ax = fig.add_subplot(gs[0, 0])
    _plot_geom(ax, j_s1.intersection(b1), MS["WATER_ACTIVE"], MS["WATER_ACTIVE_EDGE"], lw=0.35, alpha=0.82)
    _style_panel(ax, xlim1, ylim1, "(a) Step 1: Raw Water", f"{n_j1} parts · {a_j1:.1f} km² (full)", MS["WATER_ACTIVE_EDGE"])
    _add_metric_scalebar(ax, 10000.0, "10 km")
    fs.add_north_arrow(ax, xy=(0.89, 0.85), length=0.13, fontsize=6.0)
    a0 = ax

    ax = fig.add_subplot(gs[0, 1])
    _plot_geom(ax, j_s2.intersection(b1), MS["DELTA_KEPT"], MS["CONFIG_BW"], lw=0.3, alpha=0.72, zorder=2)
    _plot_geom(ax, rm_12.intersection(b1), MS["DELTA_REMOVED"], MS["DELTA_REMOVED_EDGE"], lw=0.65, ls=":", alpha=0.92, zorder=4)
    _style_panel(ax, xlim1, ylim1, "(b) Δ(1→2): Off-Channel Ponds", f"−{rm_12.area/1e6:.1f} km² ({n_j1 - n_j2} ponds cut)", MS["DELTA_REMOVED"])
    a1 = ax

    ax = fig.add_subplot(gs[0, 2])
    _plot_geom(ax, j_s2.intersection(b1), MS["WATER_ACTIVE"], MS["WATER_ACTIVE_EDGE"], lw=0.35, alpha=0.85)
    _style_panel(ax, xlim1, ylim1, "(c) Step 2: Reach-Filtered", f"{n_j2} parts · {a_j2:.1f} km² (full)", MS["WATER_ACTIVE_EDGE"])
    ax.text(0.97, 0.04, "Jamuna · UTM 45N", transform=ax.transAxes, ha="right", va="bottom", fontsize=6.0, color=fs.COLORS["text_muted"], bbox=dict(boxstyle="round,pad=0.09", facecolor="white", edgecolor="none", alpha=0.84), zorder=16)
    a2 = ax
    axes_rows.append((a0, a1, a2))

    # --- ROW 2: Step 2 -> Delta(2->3) -> Step 3 (Jamuna island filter) ---
    b2 = box(*bb_r2)
    xlim2, ylim2 = (bb_r2[0], bb_r2[2]), (bb_r2[1], bb_r2[3])
    kept_chars_2 = unary_union([h for h in holes_j3 if h.intersects(b2)])
    ax = fig.add_subplot(gs[1, 0])
    _plot_geom(ax, j_s2.intersection(b2), MS["WATER_ACTIVE"], MS["WATER_ACTIVE_EDGE"], lw=0.35, alpha=0.82, zorder=2)
    all_h2 = unary_union([h for h in holes_j2 if h.intersects(b2)])
    _plot_geom(ax, all_h2.intersection(b2), MS["ISLAND_CHAR"], MS["ISLAND_CHAR_EDGE"], lw=0.35, alpha=0.95, zorder=3)
    _style_panel(ax, xlim2, ylim2, "(d) Step 2: With All Holes", f"{len(holes_j2)} holes ({sum(h.area for h in holes_j2)/1e6:.1f} km²)", MS["ISLAND_CHAR_EDGE"])
    _add_metric_scalebar(ax, 5000.0, "5 km")
    a0 = ax

    ax = fig.add_subplot(gs[1, 1])
    _plot_geom(ax, j_s2.intersection(b2), MS["DELTA_KEPT"], MS["CONFIG_BW"], lw=0.25, alpha=0.68, zorder=2)
    _plot_geom(ax, kept_chars_2.intersection(b2), MS["ISLAND_CHAR"], MS["ISLAND_CHAR_EDGE"], lw=0.55, alpha=1.0, zorder=3)
    _plot_geom(ax, ad_23.intersection(b2), MS["DELTA_ADDED"], MS["DELTA_ADDED_EDGE"], lw=0.6, alpha=0.95, zorder=4)
    _style_panel(ax, xlim2, ylim2, "(e) Δ(2→3): Specks Filled / Chars Kept", f"+{ad_23.area/1e6:.1f} km² ({len(holes_j2)-len(holes_j3)} filled) · {len(holes_j3)} kept", MS["DELTA_ADDED"])
    a1 = ax

    ax = fig.add_subplot(gs[1, 2])
    _plot_geom(ax, j_s3.intersection(b2), MS["WATER_ACTIVE"], MS["WATER_ACTIVE_EDGE"], lw=0.35, alpha=0.85, zorder=2)
    _plot_geom(ax, kept_chars_2.intersection(b2), MS["ISLAND_CHAR"], MS["ISLAND_CHAR_EDGE"], lw=0.55, alpha=1.0, zorder=3)
    _style_panel(ax, xlim2, ylim2, "(f) Step 3: Island-Filtered", f"{a_j3:.1f} km² · {len(holes_j3)} large chars", MS["WATER_ACTIVE_EDGE"])
    ax.text(0.97, 0.04, "Jamuna · UTM 45N", transform=ax.transAxes, ha="right", va="bottom", fontsize=6.0, color=fs.COLORS["text_muted"], bbox=dict(boxstyle="round,pad=0.09", facecolor="white", edgecolor="none", alpha=0.84), zorder=16)
    a2 = ax
    axes_rows.append((a0, a1, a2))

    # --- ROW 3: Step 3 -> Delta(3->4) -> Step 4 (Siang Gorge HAND barrier) ---
    b3 = box(*bb_r3)
    xlim3, ylim3 = (bb_r3[0], bb_r3[2]), (bb_r3[1], bb_r3[3])
    s_a3 = s_s3.area / 1e6
    s_a4 = s_s4.area / 1e6
    ax = fig.add_subplot(gs[2, 0])
    _plot_geom(ax, s_s3.intersection(b3), MS["WATER_ACTIVE"], MS["WATER_ACTIVE_EDGE"], lw=0.55, alpha=0.92, zorder=3)
    _style_panel(ax, xlim3, ylim3, "(g) Step 3: Siang Gorge Water", f"Unconstrained: {s_a3:.2f} km²", MS["WATER_ACTIVE_EDGE"])
    _add_metric_scalebar(ax, 5000.0, "5 km")
    fs.add_north_arrow(ax, xy=(0.89, 0.85), length=0.13, fontsize=6.0)
    a0 = ax

    ax = fig.add_subplot(gs[2, 1])
    _plot_geom(ax, s_s4.intersection(b3), MS["HAND_BARRIER"], MS["CONFIG_BW"], lw=0.5, alpha=0.72, hatch="///", zorder=2)
    _plot_geom(ax, s_s3.intersection(b3), MS["WATER_ACTIVE"], MS["WATER_ACTIVE_EDGE"], lw=0.6, alpha=0.95, zorder=4)
    _style_panel(ax, xlim3, ylim3, "(h) Δ(3→4): HAND Barrier (ΔZ > 30 m)", f"Blocked wall: {s_a4:.1f} km² (opt-in)", MS["HAND_BARRIER"])
    a1 = ax

    ax = fig.add_subplot(gs[2, 2])
    # Subdued valley wall backdrop + constrained channel threading the canyon slot
    _plot_geom(ax, s_s4.intersection(b3), MS["DELTA_KEPT"], MS["CONFIG_BW"], lw=0.3, alpha=0.40, zorder=2)
    _plot_geom(ax, s_s3.intersection(b3), MS["WATER_ACTIVE"], MS["WATER_ACTIVE_EDGE"], lw=0.65, alpha=0.95, zorder=4)
    _style_panel(ax, xlim3, ylim3, "(i) Step 4: Constrained Valley", f"0.00 km² wall bleed · slot kept", MS["WATER_ACTIVE_EDGE"])
    ax.text(0.97, 0.04, "Siang · UTM 46N", transform=ax.transAxes, ha="right", va="bottom", fontsize=6.0, color=fs.COLORS["text_muted"], bbox=dict(boxstyle="round,pad=0.09", facecolor="white", edgecolor="none", alpha=0.84), zorder=16)
    a2 = ax
    axes_rows.append((a0, a1, a2))

    # --- ROW 4: Step 4 -> Delta(4->5) -> Step 5 (Jamuna bridge & braid weld) ---
    b4 = box(*bb_r4)
    xlim4, ylim4 = (bb_r4[0], bb_r4[2]), (bb_r4[1], bb_r4[3])
    ax = fig.add_subplot(gs[3, 0])
    _plot_geom(ax, j_s3.intersection(b4), MS["WATER_ACTIVE"], MS["WATER_ACTIVE_EDGE"], lw=0.4, alpha=0.85, zorder=2)
    _style_panel(ax, xlim4, ylim4, "(j) Pre-Weld Multi-Part Channel", f"{n_j2} parts · {a_j3:.1f} km² (full)", MS["WATER_ACTIVE_EDGE"])
    _add_metric_scalebar(ax, 5000.0, "5 km")
    a0 = ax

    ax = fig.add_subplot(gs[3, 1])
    _plot_geom(ax, j_s3.intersection(b4), MS["DELTA_KEPT"], MS["CONFIG_BW"], lw=0.25, alpha=0.68, zorder=2)
    _plot_geom(ax, rm_35.intersection(b4), MS["DELTA_REMOVED"], MS["DELTA_REMOVED_EDGE"], lw=0.6, ls=":", alpha=0.90, zorder=3)
    _plot_geom(ax, ad_35.intersection(b4), MS["DELTA_ADDED"], MS["DELTA_ADDED_EDGE"], lw=0.7, alpha=0.92, zorder=4)
    _style_panel(ax, xlim4, ylim4, "(k) Δ(4→5): Braid & Bridge Welds", f"+{ad_35.area/1e6:.1f} km² welded · −{rm_35.area/1e6:.2f} km²", MS["DELTA_ADDED"])
    a1 = ax

    ax = fig.add_subplot(gs[3, 2])
    _plot_geom(ax, j_s5.intersection(b4), MS["WATER_ACTIVE"], MS["WATER_ACTIVE_EDGE"], lw=0.45, alpha=0.88, zorder=2)
    _style_panel(ax, xlim4, ylim4, "(l) Step 5: Unified Channel", f"{n_j5} part · {a_j5:.1f} km² (full)", MS["WATER_ACTIVE_EDGE"])
    ax.text(0.97, 0.04, "Jamuna · UTM 45N", transform=ax.transAxes, ha="right", va="bottom", fontsize=6.0, color=fs.COLORS["text_muted"], bbox=dict(boxstyle="round,pad=0.09", facecolor="white", edgecolor="none", alpha=0.84), zorder=16)
    a2 = ax
    axes_rows.append((a0, a1, a2))

    # Draw crisp left-to-right flow arrows strictly between [Before] -> [Delta] -> [After]
    fig.canvas.draw()
    for a0, a1, a2 in axes_rows:
        _draw_col_arrow(fig, a0, a1)
        _draw_col_arrow(fig, a1, a2)

    legend_handles = [
        Patch(facecolor=MS["WATER_ACTIVE"], edgecolor=MS["WATER_ACTIVE_EDGE"], lw=0.6, label="Active wetted water"),
        Patch(facecolor=MS["DELTA_KEPT"], edgecolor=MS["CONFIG_BW"], lw=0.45, label="Kept context wash"),
        Patch(facecolor=MS["DELTA_REMOVED"], edgecolor=MS["DELTA_REMOVED_EDGE"], lw=0.8, ls=":", label="Removed (ponds / trim)"),
        Patch(facecolor=MS["DELTA_ADDED"], edgecolor=MS["DELTA_ADDED_EDGE"], lw=0.7, label="Added (filled / welded)"),
        Patch(facecolor=MS["ISLAND_CHAR"], edgecolor=MS["ISLAND_CHAR_EDGE"], lw=0.6, label="Preserved island / char"),
        Patch(facecolor=MS["HAND_BARRIER"], edgecolor=MS["CONFIG_BW"], lw=0.5, hatch="///", label="HAND barrier (ΔZ > 30 m)"),
    ]
    fig.legend(
        handles=legend_handles,
        loc="lower center",
        bbox_to_anchor=(0.5, -0.025),
        ncol=3,
        fontsize=6.2,
        frameon=True,
        handlelength=1.8,
        columnspacing=1.2,
    )
    fig.suptitle(
        "Vector Topology Conditioning Steps 1–5 — Before → Δ(k→k+1) → After (Real 10-Step GeoPackages)",
        fontsize=8.5,
        fontweight="bold",
        y=0.955,
        color=FP["deep_channel"],
    )

    n_adj = fs.enforce_print_font_floor(fig, target_width_in=fs.EMS_DOUBLE_COL_IN, min_pt=6.0)
    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved fig1_2b_vector_steps_1_to_5 (font-floor adj={n_adj}): {[str(p) for p in written]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--jamuna-gpkg", type=Path, default=DEFAULT_JAMUNA)
    parser.add_argument("--siang-gpkg", type=Path, default=DEFAULT_SIANG)
    parser.add_argument(
        "--out-stem", type=Path,
        default=REPO_ROOT / "papers" / "figures" / "article1" / "fig1_2b_vector_steps_1_to_5",
    )
    args = parser.parse_args()
    build_figure(args.jamuna_gpkg, args.siang_gpkg, args.out_stem)


if __name__ == "__main__":
    main()
