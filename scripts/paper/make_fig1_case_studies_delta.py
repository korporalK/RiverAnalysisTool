"""Generate Article 1 Figure 7: Real-Data Yangtze Infrastructure & Confluence Case Studies.

2x3 Delta-in-Between layout (Before | Delta | After) using real Yangtze River vectors
from outputs/global_v1/yangtze/2022/yangtze_2022_v1.gpkg & locked MASTER_SYMBOLOGY:
  Row 1 — Gezhouba Dam Weld (Step 5, 111.272°E, 30.739°N):
    (a) Before (Step 2): disconnected upstream/downstream pools split by dam/lock walls
    (b) Delta Welded Bridges (DELTA_ADDED solid emerald)
    (c) After (Final polygon + LB/RB/CL): continuous welded mainstem channel
  Row 2 — Han River @ Wuhan Confluence (Step 9, 114.285°E, 30.562°N):
    (d) Before (Step 2 water + off-stem tributary arm entering mainstem)
    (e) Delta Excised Off-Stem / Tributary Water (DELTA_REMOVED dotted crimson / DELTA_ADDED emerald)
    (f) After (Final polygon + LB/RB/CL): clean mainstem outer banklines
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
import pyproj
from shapely.geometry import box
from shapely.ops import unary_union

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "paper"))
import fig_style as fs  # noqa: E402

MS = fs.MASTER_SYMBOLOGY
FP = fs.FLOWCHART_PALETTE
DEFAULT_YANGTZE_GPKG = REPO_ROOT / "outputs" / "global_v1" / "yangtze" / "2022" / "yangtze_2022_v1.gpkg"


def _add_metric_scalebar(ax, length_m: float, label: str) -> None:
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    sx = x0 + 0.05 * (x1 - x0)
    sy = y0 + 0.07 * (y1 - y0)
    half = length_m * 0.5
    bh = 0.025 * (y1 - y0)
    ax.add_patch(plt.Rectangle((sx - 0.015 * (x1 - x0), sy - 0.025 * (y1 - y0)), length_m + 0.030 * (x1 - x0), bh + 0.095 * (y1 - y0), facecolor="white", edgecolor="none", alpha=0.88, zorder=17))
    ax.add_patch(plt.Rectangle((sx, sy), half, bh, facecolor=MS["CENTERLINE"], edgecolor=MS["CENTERLINE"], lw=0.45, zorder=18))
    ax.add_patch(plt.Rectangle((sx + half, sy), half, bh, facecolor="white", edgecolor=MS["CENTERLINE"], lw=0.45, zorder=18))
    ax.text(sx + half, sy + bh + 0.012 * (y1 - y0), label, ha="center", va="bottom", fontsize=6.0, fontweight="bold", color=MS["CENTERLINE"], zorder=19)


def _count_parts(gdf: gpd.GeoDataFrame) -> int:
    n = 0
    for g in gdf.geometry:
        if g is None or g.is_empty:
            continue
        n += len(g.geoms) if hasattr(g, "geoms") else 1
    return n


def _draw_col_arrow(fig: plt.Figure, ax_left: plt.Axes, ax_right: plt.Axes) -> None:
    p1 = ax_left.get_position()
    p2 = ax_right.get_position()
    ym = 0.5 * (p1.y0 + p1.y1)
    fig.text(
        0.5 * (p1.x1 + p2.x0), ym, "→",
        ha="center", va="center", fontsize=11.0, fontweight="bold",
        color=FP["deep_channel"],
    )


def build_figure(yangtze_gpkg: Path, out_stem: Path) -> None:
    fs.apply_style("ems", base_fontsize=7.0, min_fontsize=6.0)
    if not yangtze_gpkg.exists():
        raise FileNotFoundError(f"Yangtze GPKG not found: {yangtze_gpkg}")

    crs_y = gpd.read_file(yangtze_gpkg, layer="Annual_River_Polygons", rows=0).crs
    tr = pyproj.Transformer.from_crs("EPSG:4326", crs_y, always_xy=True)

    cases = [
        ("Gezhouba Dam (Step 5: Weld)", 111.272, 30.739, 3200.0, 1000.0, "1 km", "weld"),
        ("Han River at Wuhan (Step 9: Cut)", 114.285, 30.562, 5800.0, 2000.0, "2 km", "cut"),
    ]

    fig = plt.figure(figsize=(fs.EMS_DOUBLE_COL_IN, 5.25))
    gs = gridspec.GridSpec(2, 3, hspace=0.46, wspace=0.16, figure=fig)

    rows_axes = []
    for row_i, (label, lon_c, lat_c, half_m, bar_m, bar_lbl, mode) in enumerate(cases):
        cx, cy = tr.transform(lon_c, lat_c)
        bb = (cx - half_m, cy - half_m, cx + half_m, cy + half_m)
        clip_b = box(*bb)

        s2 = gpd.clip(gpd.read_file(yangtze_gpkg, layer="Step2_Reach_Span_Filtered", bbox=bb), clip_b)
        fn = gpd.clip(gpd.read_file(yangtze_gpkg, layer="Annual_River_Polygons", bbox=bb), clip_b)
        lb = gpd.clip(gpd.read_file(yangtze_gpkg, layer="Annual_Left_Banks", bbox=bb), clip_b)
        rb = gpd.clip(gpd.read_file(yangtze_gpkg, layer="Annual_Right_Banks", bbox=bb), clip_b)
        cl = gpd.clip(gpd.read_file(yangtze_gpkg, layer="Annual_Centerlines", bbox=bb), clip_b)

        u_before = unary_union(s2.geometry) if not s2.empty else None
        u_after = unary_union(fn.geometry) if not fn.empty else None
        added_g = u_after.difference(u_before) if (u_before and u_after) else None
        removed_g = u_before.difference(u_after) if (u_before and u_after) else None

        n_before = _count_parts(s2)
        n_after = _count_parts(fn)
        a_before = float(s2.geometry.area.sum()) / 1e6
        a_after = float(fn.geometry.area.sum()) / 1e6
        a_add = (added_g.area / 1e6) if (added_g and not added_g.is_empty) else 0.0
        a_rm = (removed_g.area / 1e6) if (removed_g and not removed_g.is_empty) else 0.0

        # Delta-in-Between: Before -> Delta -> After!
        col_specs = [
            (
                f"({chr(ord('a') + row_i * 3)}) Before · {label.split(' (')[0]}",
                f"Step 2: {n_before} parts · {a_before:.2f} km²",
                MS["CONFIG_BW"],
            ),
            (
                f"({chr(ord('b') + row_i * 3)}) Δ {'Added (Weld)' if mode == 'weld' else 'Excised vs. Added'}",
                f"+{a_add:.2f} km² added · −{a_rm:.2f} km² cut",
                MS["DELTA_ADDED"] if mode == "weld" else MS["DELTA_REMOVED"],
            ),
            (
                f"({chr(ord('c') + row_i * 3)}) After · {'Welded' if mode == 'weld' else 'Pruned'} Channel",
                f"Final: {n_after} part{'s' if n_after != 1 else ''} · {a_after:.2f} km²",
                MS["CONFIG_BR"],
            ),
        ]

        row_ax = []
        for col_i, (title, strip, accent) in enumerate(col_specs):
            ax = fig.add_subplot(gs[row_i, col_i])
            fs.style_map_axes(ax)
            ax.set_facecolor(fs.COLORS["land_bg"])

            if col_i == 0:
                if not s2.empty:
                    s2.plot(ax=ax, facecolor=MS["WATER_ACTIVE"], edgecolor=MS["WATER_ACTIVE_EDGE"], lw=0.55, alpha=0.80, zorder=2)
                fs.add_north_arrow(ax, xy=(0.90, 0.86), length=0.13, fontsize=6.0)
                _add_metric_scalebar(ax, bar_m, bar_lbl)
            elif col_i == 1:
                if not fn.empty:
                    fn.plot(ax=ax, facecolor=MS["DELTA_KEPT"], edgecolor=MS["CONFIG_BW"], lw=0.3, alpha=0.60, zorder=1)
                if removed_g and not removed_g.is_empty:
                    gpd.GeoSeries([removed_g], crs=crs_y).plot(
                        ax=ax, facecolor=MS["DELTA_REMOVED"], edgecolor=MS["DELTA_REMOVED_EDGE"],
                        lw=0.8, ls=":", alpha=0.92, zorder=3,
                    )
                if added_g and not added_g.is_empty:
                    gpd.GeoSeries([added_g], crs=crs_y).plot(
                        ax=ax, facecolor=MS["DELTA_ADDED"], edgecolor=MS["DELTA_ADDED_EDGE"],
                        lw=0.75, alpha=0.92, zorder=4,
                    )
                if not lb.empty:
                    lb.plot(ax=ax, color=MS["CONFIG_BW"], lw=0.65, alpha=0.65, zorder=5)
                if not rb.empty:
                    rb.plot(ax=ax, color=MS["CONFIG_BW"], lw=0.65, alpha=0.65, zorder=5)
            else:
                if not fn.empty:
                    fn.plot(ax=ax, facecolor=MS["WATER_ACTIVE"], edgecolor=MS["WATER_ACTIVE_EDGE"], lw=0.35, alpha=0.82, zorder=2)
                if not lb.empty:
                    lb.plot(ax=ax, color=MS["LEFT_BANK"], lw=1.35, zorder=4)
                if not rb.empty:
                    rb.plot(ax=ax, color=MS["RIGHT_BANK"], lw=1.35, zorder=4)
                if not cl.empty:
                    cl.plot(ax=ax, color=MS["CENTERLINE"], lw=0.85, ls="--", zorder=5)
                if mode == "weld":
                    dx_w, dy_w = tr.transform(111.272, 30.739)
                    ax.annotate(
                        "Dam gap\nwelded",
                        xy=(dx_w, dy_w), xytext=(dx_w - 2850, dy_w - 1950),
                        fontsize=6.0, fontweight="bold", color=MS["DELTA_ADDED_EDGE"],
                        bbox=dict(boxstyle="round,pad=0.14", facecolor="white", edgecolor=MS["DELTA_ADDED_EDGE"], lw=0.65),
                        arrowprops=dict(arrowstyle="->", color=MS["DELTA_ADDED_EDGE"], lw=0.85),
                        zorder=15,
                    )
                else:
                    dx_h, dy_h = tr.transform(114.281, 30.560)
                    ax.annotate(
                        "Han mouth cut\n(LB bypass)",
                        xy=(dx_h, dy_h), xytext=(dx_h - 4900, dy_h + 2600),
                        fontsize=6.0, fontweight="bold", color=MS["LEFT_BANK"],
                        bbox=dict(boxstyle="round,pad=0.14", facecolor="white", edgecolor=MS["LEFT_BANK"], lw=0.65),
                        arrowprops=dict(arrowstyle="->", color=MS["LEFT_BANK"], lw=0.85),
                        zorder=15,
                    )
                ax.text(
                    0.97, 0.04, "Corridor TMerc\nYangtze 2022",
                    transform=ax.transAxes, ha="right", va="bottom", fontsize=6.0,
                    color=fs.COLORS["text_muted"],
                    bbox=dict(boxstyle="round,pad=0.10", facecolor="white", edgecolor="none", alpha=0.86),
                    zorder=18,
                )

            ax.set_xlim(bb[0], bb[2])
            ax.set_ylim(bb[1], bb[3])
            ax.set_aspect("equal")
            ax.set_xticks([])
            ax.set_yticks([])
            ax.set_title(title, fontsize=6.8, fontweight="bold", pad=16, color=FP["deep_channel"])
            fs.add_map_stat_strip(ax, strip, accent_color=accent, fontsize=6.0, y_offset=0.018, ha="center")
            row_ax.append(ax)
        rows_axes.append(tuple(row_ax))

    fig.canvas.draw()
    for a0, a1, a2 in rows_axes:
        _draw_col_arrow(fig, a0, a1)
        _draw_col_arrow(fig, a1, a2)

    legend_handles = [
        Patch(facecolor=MS["WATER_ACTIVE"], edgecolor=MS["WATER_ACTIVE_EDGE"], lw=0.5, label="Active wetted channel"),
        Patch(facecolor=MS["DELTA_KEPT"], edgecolor=MS["CONFIG_BW"], lw=0.45, label="Kept context"),
        Patch(facecolor=MS["DELTA_ADDED"], edgecolor=MS["DELTA_ADDED_EDGE"], lw=0.6, label="Added (weld / closing)"),
        Patch(facecolor=MS["DELTA_REMOVED"], edgecolor=MS["DELTA_REMOVED_EDGE"], lw=0.8, ls=":", label="Removed (cut / pruned)"),
        Line2D([0], [0], color=MS["LEFT_BANK"], lw=1.45, label="Left bank"),
        Line2D([0], [0], color=MS["RIGHT_BANK"], lw=1.45, label="Right bank"),
        Line2D([0], [0], color=MS["CENTERLINE"], lw=0.9, ls="--", label="Centerline"),
    ]
    fig.legend(handles=legend_handles, loc="lower center", bbox_to_anchor=(0.5, -0.045), ncol=4, fontsize=6.0, frameon=True, handlelength=1.6)
    fig.suptitle(
        "Real-Data Infrastructure & Confluence Topology Rules — Yangtze River (Before → Δ → After)",
        fontsize=8.3, fontweight="bold", y=1.01, color=FP["deep_channel"],
    )

    n_adj = fs.enforce_print_font_floor(fig, target_width_in=fs.EMS_DOUBLE_COL_IN, min_pt=6.0)
    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved fig1_case_studies_delta (font-floor adj={n_adj}): {[str(p) for p in written]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--yangtze-gpkg", type=Path, default=DEFAULT_YANGTZE_GPKG)
    parser.add_argument(
        "--out-stem",
        type=Path,
        default=REPO_ROOT / "papers" / "figures" / "article1" / "fig1_case_studies_delta",
    )
    args = parser.parse_args()
    build_figure(args.yangtze_gpkg, args.out_stem)


if __name__ == "__main__":
    main()
