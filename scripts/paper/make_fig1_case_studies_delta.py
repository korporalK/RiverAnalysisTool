"""Generate Article 1 Figure 7: Real-Data Yangtze Infrastructure & Confluence Case Studies.

2x3 Before | After | Delta proof using real Yangtze River vectors from
outputs/global_v1/yangtze/2022/yangtze_2022_v1.gpkg (no synthetic cartoons;
stat strips placed strictly above neatlines):
  Row 1 — Gezhouba Dam Weld (Step 5, 111.272°E, 30.739°N):
    (a) Before (Step 2): disconnected upstream/downstream pools split by dam/lock walls
    (b) After (Final polygon + LB/RB/CL): continuous welded mainstem channel
    (c) Δ Welded Bridges (After − Before): exact spillway/lock connectors added
  Row 2 — Han River @ Wuhan Confluence (Step 9, 114.285°E, 30.562°N):
    (d) Before (Step 2 water + off-stem tributary arm entering mainstem)
    (e) After (Final polygon + LB/RB/CL): clean mainstem outer banklines
    (f) Δ Excised Off-Stem / Tributary Water (Before − After)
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
import pyproj
from shapely.geometry import box
from shapely.ops import unary_union

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "paper"))
import fig_style as fs  # noqa: E402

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
    ax.add_patch(plt.Rectangle((sx, sy), half, bh, facecolor="#111111", edgecolor="#111111", lw=0.45, zorder=18))
    ax.add_patch(plt.Rectangle((sx + half, sy), half, bh, facecolor="white", edgecolor="#111111", lw=0.45, zorder=18))
    ax.text(sx + half, sy + bh + 0.012 * (y1 - y0), label, ha="center", va="bottom", fontsize=6.0, fontweight="bold", color="#111111", zorder=19)


def _count_parts(gdf: gpd.GeoDataFrame) -> int:
    n = 0
    for g in gdf.geometry:
        if g is None or g.is_empty:
            continue
        n += len(g.geoms) if hasattr(g, "geoms") else 1
    return n


def build_figure(yangtze_gpkg: Path, out_stem: Path) -> None:
    fs.apply_style("ems", base_fontsize=7.2, min_fontsize=6.0)
    if not yangtze_gpkg.exists():
        raise FileNotFoundError(f"Yangtze GPKG not found: {yangtze_gpkg}")

    crs_y = gpd.read_file(yangtze_gpkg, layer="Annual_River_Polygons", rows=0).crs
    tr = pyproj.Transformer.from_crs("EPSG:4326", crs_y, always_xy=True)

    cases = [
        ("Gezhouba Dam (Step 5: Weld)", 111.272, 30.739, 3200.0, 1000.0, "1 km", "weld"),
        ("Han River at Wuhan (Step 9: Cut)", 114.285, 30.562, 5800.0, 2000.0, "2 km", "cut"),
    ]

    fig = plt.figure(figsize=(fs.EMS_DOUBLE_COL_IN, 5.15))
    gs = gridspec.GridSpec(2, 3, hspace=0.46, wspace=0.14, figure=fig)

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

        # Column titles & strips
        col_specs = [
            (
                f"({chr(ord('a') + row_i * 3)}) Before · {label.split(' (')[0]}",
                f"Step 2: {n_before} parts · {a_before:.2f} km²",
                FP["valley_slate"],
            ),
            (
                f"({chr(ord('b') + row_i * 3)}) After · {'Welded' if mode == 'weld' else 'Pruned'} Channel",
                f"Final: {n_after} part{'s' if n_after != 1 else ''} · {a_after:.2f} km²",
                FP["ok_forest"],
            ),
            (
                f"({chr(ord('c') + row_i * 3)}) Δ {'Added (Weld)' if mode == 'weld' else 'Excised vs. Added'}",
                f"+{a_add:.2f} km² added · −{a_rm:.2f} km² cut",
                FP["sandbar_amber"] if mode == "weld" else FP["oxbow_coral"],
            ),
        ]

        for col_i, (title, strip, accent) in enumerate(col_specs):
            ax = fig.add_subplot(gs[row_i, col_i])
            fs.style_map_axes(ax)
            ax.set_facecolor(fs.COLORS["land_bg"])

            if col_i == 0:
                if not s2.empty:
                    s2.plot(ax=ax, facecolor=fs.COLORS["raw_water"], edgecolor=FP["deep_channel"], lw=0.55, zorder=2)
                fs.add_north_arrow(ax, xy=(0.90, 0.86), length=0.13, fontsize=6.0)
                _add_metric_scalebar(ax, bar_m, bar_lbl)
            elif col_i == 1:
                if not fn.empty:
                    fn.plot(ax=ax, facecolor=fs.COLORS["wetted_water"], edgecolor=fs.COLORS["wetted_water_deep"], lw=0.35, alpha=0.82, zorder=2)
                if not lb.empty:
                    lb.plot(ax=ax, color=fs.COLORS["left_bank"], lw=1.35, zorder=4)
                if not rb.empty:
                    rb.plot(ax=ax, color=fs.COLORS["right_bank"], lw=1.35, zorder=4)
                if not cl.empty:
                    cl.plot(ax=ax, color=fs.COLORS["centerline"], lw=0.85, ls="--", zorder=5)
                if mode == "weld":
                    dx_w, dy_w = tr.transform(111.271, 30.742)
                    ax.annotate(
                        "Dam gap\nwelded",
                        xy=(dx_w, dy_w), xytext=(dx_w - 2500, dy_w - 2300),
                        fontsize=6.0, fontweight="bold", color="#7C4D00",
                        bbox=dict(boxstyle="round,pad=0.14", facecolor="white", edgecolor=FP["sandbar_amber"], lw=0.65),
                        arrowprops=dict(arrowstyle="->", color="#7C4D00", lw=0.85),
                        zorder=15,
                    )
                else:
                    dx_h, dy_h = tr.transform(114.281, 30.560)
                    ax.annotate(
                        "Han mouth cut\n(LB bypass)",
                        xy=(dx_h, dy_h), xytext=(dx_h - 4900, dy_h + 2600),
                        fontsize=6.0, fontweight="bold", color=FP["deep_channel"],
                        bbox=dict(boxstyle="round,pad=0.14", facecolor="white", edgecolor=fs.COLORS["left_bank"], lw=0.65),
                        arrowprops=dict(arrowstyle="->", color=fs.COLORS["left_bank"], lw=0.85),
                        zorder=15,
                    )
            else:
                if not fn.empty:
                    fn.plot(ax=ax, facecolor="#CBD5E1", edgecolor="#94A3B8", lw=0.3, alpha=0.55, zorder=1)
                if removed_g and not removed_g.is_empty:
                    gpd.GeoSeries([removed_g], crs=crs_y).plot(ax=ax, facecolor=FP["oxbow_coral"], edgecolor="#8B2E16", lw=0.55, zorder=3)
                if added_g and not added_g.is_empty:
                    gpd.GeoSeries([added_g], crs=crs_y).plot(ax=ax, facecolor=FP["sandbar_amber"], edgecolor="#7C4D00", lw=0.65, zorder=4)
                if not lb.empty:
                    lb.plot(ax=ax, color=FP["deep_channel"], lw=0.75, alpha=0.7, zorder=5)
                if not rb.empty:
                    rb.plot(ax=ax, color=FP["deep_channel"], lw=0.75, alpha=0.7, zorder=5)
                ax.text(
                    0.97, 0.04,
                    "Corridor TMerc\nYangtze 2022",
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
            ax.set_title(title, fontsize=6.9, fontweight="bold", pad=16, color=FP["deep_channel"])
            fs.add_map_stat_strip(ax, strip, accent_color=accent, fontsize=6.0, y_offset=0.018, ha="center")

    legend_handles = [
        Patch(facecolor=fs.COLORS["raw_water"], edgecolor=FP["deep_channel"], lw=0.5, label="Step 2 water (Before)"),
        Patch(facecolor=fs.COLORS["wetted_water"], edgecolor=fs.COLORS["wetted_water_deep"], lw=0.5, label="Final wetted channel"),
        Patch(facecolor=FP["sandbar_amber"], edgecolor="#7C4D00", lw=0.5, label="Added (weld / closing)"),
        Patch(facecolor=FP["oxbow_coral"], edgecolor="#8B2E16", lw=0.5, label="Removed (cut / pruned)"),
        Line2D([0], [0], color=fs.COLORS["left_bank"], lw=1.5, label="Left bank"),
        Line2D([0], [0], color=fs.COLORS["right_bank"], lw=1.5, label="Right bank"),
        Line2D([0], [0], color=fs.COLORS["centerline"], lw=0.9, ls="--", label="Centerline"),
    ]
    fig.legend(handles=legend_handles, loc="lower center", bbox_to_anchor=(0.5, -0.045), ncol=4, fontsize=6.1, frameon=True, handlelength=1.6)
    fig.suptitle(
        "Real-Data Infrastructure & Confluence Topology Rules — Yangtze River (Before → After → Delta)",
        fontsize=8.5, fontweight="bold", y=1.01, color=FP["deep_channel"],
    )

    n_adj = fs.enforce_print_font_floor(fig, target_width_in=fs.EMS_DOUBLE_COL_IN, min_pt=6.0)
    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved Fig 7 Case Studies Delta (font-floor adjusted={n_adj}): {[str(p) for p in written]}")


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
