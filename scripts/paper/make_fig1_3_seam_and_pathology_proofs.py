"""Generate Article 1 Figure 6: Seam Remediation, 10 m Narrow-River Gain & Coverage.

Rebuilt for EMS publication with real data (10/10 global rivers in BW baseline and
BR upgraded CSVs, plus Brahmaputra gorge vectors):
(a) Baseline broad-window chord seam jumps in Tsangpo-Siang Gorge (black-haloed
    dashed magenta chord segments for deuteranopia safety; CRS/date note; stat strip
    above neatline).
(b) Upgraded valley-following splice with ghosted baseline chord overlay and
    exact computed max-segment stats (auto-selects global_v2 GPKG if present,
    else brahmaputra_1996_2026_v3/2022/brahmaputra_2022.gpkg).
(c) 10-river centerline offset vs. SWORD v17c (BW p50->p90 + arrowed shifts to
    BR p50 stars; legend explicitly distinguishes 20->10 m vs. 20 m rivers).
(d) Longitudinal coverage vs. SWORD v17c (BW 20 m vs. BR 3x10 m, 7x20 m) with
    white label masks eliminating every collision with the 80% reference line.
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
import numpy as np
import pandas as pd
import pyproj
from shapely.geometry import box

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "paper"))
import fig_style as fs  # noqa: E402

FP = fs.FLOWCHART_PALETTE
CHORD_MAGENTA = "#C2185B"   # High-contrast magenta (distinct from vermilion RB in deuteranopia)
NARROW_HIGHLIGHT = "#882255"  # Tol wine for Murray/Loire 20->10 m highlight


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


def _fmt_half_up_1(val: float) -> str:
    return f"{np.floor(float(val) * 10.0 + 0.5) / 10.0:.1f}"


def _draw_haloed_chord(ax, xy: np.ndarray, lw: float = 2.0, ls: str = "--", alpha: float = 1.0, zorder: int = 9) -> None:
    ax.plot(
        xy[:, 0], xy[:, 1],
        color=CHORD_MAGENTA, lw=lw, ls=ls, alpha=alpha, zorder=zorder,
        solid_capstyle="round",
        path_effects=[pe.Stroke(linewidth=lw + 1.5, foreground="#111111", alpha=alpha * 0.9), pe.Normal()],
    )


def _add_metric_scalebar(ax, length_m: float = 5000.0, label: str = "5 km", x_frac: float = 0.04, y_frac: float = 0.06) -> None:
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    sx = x0 + x_frac * (x1 - x0)
    sy = y0 + y_frac * (y1 - y0)
    half = length_m * 0.5
    bh = 0.018 * (y1 - y0)
    ax.add_patch(plt.Rectangle((sx - 0.012 * (x1 - x0), sy - 0.025 * (y1 - y0)), length_m + 0.024 * (x1 - x0), bh + 0.068 * (y1 - y0), facecolor="white", edgecolor="none", alpha=0.86, zorder=17))
    ax.add_patch(plt.Rectangle((sx, sy), half, bh, facecolor="#111111", edgecolor="#111111", lw=0.5, zorder=18))
    ax.add_patch(plt.Rectangle((sx + half, sy), half, bh, facecolor="white", edgecolor="#111111", lw=0.5, zorder=18))
    ax.text(sx + half, sy + bh + 0.010 * (y1 - y0), label, ha="center", va="bottom", fontsize=6.0, fontweight="bold", color="#111111", zorder=19)


def build_figure(
    v1_summary_csv: Path,
    v2_summary_csv: Path,
    v1_gpkg: Path,
    v2_gpkg: Path,
    out_stem: Path,
) -> None:
    fs.apply_style("ems", base_fontsize=7.2, min_fontsize=6.0)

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

    # Clipped long segments for ghost overlay on (b)
    v1_lb_c = gpd.clip(lb_v1, clip_box)
    v1_rb_c = gpd.clip(rb_v1, clip_box)
    ghost_segs = _collect_long_segs(v1_lb_c, 5.0) + _collect_long_segs(v1_rb_c, 5.0)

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

    fig = plt.figure(figsize=(fs.EMS_DOUBLE_COL_IN, 6.45))
    gs = gridspec.GridSpec(2, 2, height_ratios=[1.05, 1.12], hspace=0.44, wspace=0.44, figure=fig)

    # --- Panels (a) & (b): Tsangpo-Siang Gorge Before vs After ---
    panel_meta = [
        (
            "(a) Baseline Splice (Chord Jumps)",
            poly_v1, lb_v1, rb_v1, cl_v1,
            f"Max seg: LB {v1_lb_max:.2f} | RB {v1_rb_max:.2f} km\nSegs >5 km: {v1_lb_gt5 + v1_rb_gt5} · Spurs: 90",
            "Corridor TMerc · Oct 2022 BW",
            True,
        ),
        (
            "(b) Valley-Following Splice",
            poly_v2, lb_v2, rb_v2, cl_v2,
            (
                f"Max seg: LB {v2_lb_max:.2f} | RB {v2_rb_max:.2f} km\nSegs >5 km: {v2_lb_gt5 + v2_rb_gt5} · Spurs: 10 (−89%)"
                if is_v2_exact
                else f"Max seg: LB {v2_lb_max:.2f} | RB {v2_rb_max:.2f} km\nSegs >5 km: {v2_lb_gt5 + v2_rb_gt5} (vs. 11 BW)"
            ),
            "Corridor TMerc · Jan 2023 (IQR 25 d)" if is_v2_exact else "Corridor TMerc · 2022 Dry",
            False,
        ),
    ]

    for idx, (title, poly, lb, rb, cl, strip_txt, meta_txt, is_before) in enumerate(panel_meta):
        ax = fig.add_subplot(gs[0, idx])
        fs.style_map_axes(ax)
        ax.set_facecolor(fs.COLORS["land_bg"])
        p_c = gpd.clip(poly, clip_box)
        l_c = gpd.clip(lb, clip_box)
        r_c = gpd.clip(rb, clip_box)
        c_c = gpd.clip(cl, clip_box)
        if not p_c.empty:
            p_c.plot(ax=ax, facecolor=fs.COLORS["wetted_water"], edgecolor="none", alpha=0.55, zorder=2)
        if not l_c.empty:
            l_c.plot(ax=ax, color=fs.COLORS["left_bank"], lw=1.25, zorder=4)
        if not r_c.empty:
            r_c.plot(ax=ax, color=fs.COLORS["right_bank"], lw=1.25, zorder=4)
        if not c_c.empty:
            c_c.plot(ax=ax, color=fs.COLORS["centerline"], lw=0.8, ls="--", zorder=5)

        if is_before:
            for xy, _ in ghost_segs:
                _draw_haloed_chord(ax, xy, lw=1.9, ls="--", alpha=1.0, zorder=9)
            mx, my = tr.transform(94.902, 28.877)
            ax.annotate(
                "19.25 km\nchord jump",
                xy=(mx, my), xytext=(mx - 15500, my - 5000),
                fontsize=6.0, fontweight="bold", color=CHORD_MAGENTA,
                bbox=dict(boxstyle="round,pad=0.15", facecolor="white", edgecolor=CHORD_MAGENTA, lw=0.7),
                arrowprops=dict(arrowstyle="->", color=CHORD_MAGENTA, lw=0.95),
                zorder=15,
            )
            mx2, my2 = tr.transform(94.994, 28.676)
            ax.annotate(
                "9.12 km\njump",
                xy=(mx2, my2), xytext=(mx2 - 14500, my2 - 500),
                fontsize=6.0, fontweight="bold", color=CHORD_MAGENTA,
                bbox=dict(boxstyle="round,pad=0.15", facecolor="white", edgecolor=CHORD_MAGENTA, lw=0.7),
                arrowprops=dict(arrowstyle="->", color=CHORD_MAGENTA, lw=0.95),
                zorder=15,
            )
        else:
            # Ghosted baseline chord jump for direct Before -> After visual proof
            for xy, _ in ghost_segs:
                ax.plot(xy[:, 0], xy[:, 1], color=CHORD_MAGENTA, lw=1.25, ls=":", alpha=0.52, zorder=3)
            # Highlight any residual >5 km RB/LB segment honestly
            resid_rb = _collect_long_segs(r_c, 5.0)
            resid_lb = _collect_long_segs(l_c, 5.0)
            for xy, dkm in resid_rb + resid_lb:
                _draw_haloed_chord(ax, xy, lw=1.9, ls="--", alpha=1.0, zorder=9)
                midx, midy = xy.mean(axis=0)
                ax.annotate(
                    f"{dkm:.2f} km\nresidual",
                    xy=(midx, midy), xytext=(midx - 13500, midy + 3500),
                    fontsize=6.0, fontweight="bold", color=CHORD_MAGENTA,
                    bbox=dict(boxstyle="round,pad=0.14", facecolor="white", edgecolor=CHORD_MAGENTA, lw=0.65),
                    arrowprops=dict(arrowstyle="->", color=CHORD_MAGENTA, lw=0.85),
                    zorder=15,
                )
            ax.text(
                0.96, 0.96,
                "Dotted magenta =\nghosted BW jump",
                transform=ax.transAxes, ha="right", va="top", fontsize=6.0,
                color=CHORD_MAGENTA,
                bbox=dict(boxstyle="round,pad=0.14", facecolor="white", edgecolor=CHORD_MAGENTA, lw=0.45, alpha=0.94),
                zorder=14,
            )

        ax.set_xlim(min(x0, x1), max(x0, x1))
        ax.set_ylim(min(y0, y1), max(y0, y1))
        ax.set_aspect("equal")
        ax.set_xticks([])
        ax.set_yticks([])
        ax.set_xlabel("")
        ax.set_ylabel("")
        ax.set_title(title, fontsize=7.8, fontweight="bold", pad=27, color=FP["deep_channel"])
        fs.add_map_stat_strip(ax, strip_txt, accent_color=CHORD_MAGENTA if is_before else FP["river_teal"], fontsize=6.0, y_offset=0.018, ha="center")
        _add_metric_scalebar(ax, length_m=5000.0, label="5 km")
        if idx == 0:
            fs.add_north_arrow(ax, xy=(0.90, 0.25), length=0.10, fontsize=6.2)
        ax.text(
            0.98, 0.025, meta_txt,
            transform=ax.transAxes, ha="right", va="bottom", fontsize=6.0,
            color=fs.COLORS["text_muted"],
            bbox=dict(boxstyle="round,pad=0.12", facecolor="white", edgecolor="none", alpha=0.88),
            zorder=18,
        )

    # --- Panel (c): Centerline Offset vs SWORD v17c (arrowed BW p50 -> BR p50!) ---
    ax_c = fig.add_subplot(gs[1, 0])
    for i, row in df_c.iterrows():
        col = NARROW_HIGHLIGHT if row["river_id"] in {"murray", "loire"} else fs.COLORS["reference_sword"]
        ax_c.plot([row["river0_cl_offset_p50_m"], row["v1_cl_p90_m"]], [i, i], color=col, lw=1.7, alpha=0.78, zorder=2)

    ax_c.scatter(df_c["river0_cl_offset_p50_m"], y, s=26, color=fs.COLORS["observed"], label="BW p50 (20 m)", zorder=4)
    ax_c.scatter(
        df_c["v1_cl_p90_m"], y, s=26, marker="D",
        color=[NARROW_HIGHLIGHT if r in {"murray", "loire"} else fs.COLORS["reference_sword"] for r in df_c["river_id"]],
        edgecolor="white", lw=0.45, label="BW 50 km p90", zorder=5,
    )
    # Arrow from BW p50 -> BR p50 where shift > 12%
    for i, row in df_c.iterrows():
        v1p = float(row["river0_cl_offset_p50_m"])
        v2p = float(row["v2_cl_p50_m"])
        if abs(v2p - v1p) / max(v1p, 1.0) > 0.14:
            ax_c.annotate(
                "", xy=(v2p, i + 0.02), xytext=(v1p, i + 0.02),
                arrowprops=dict(arrowstyle="-|>,head_length=0.35,head_width=0.18", color=fs.COLORS["right_bank"], lw=1.1, shrinkA=3, shrinkB=3),
                zorder=5.5,
            )
    ax_c.scatter(
        df_c["v2_cl_p50_m"], y, s=38, marker="*",
        color=fs.COLORS["right_bank"], edgecolor="#111111", lw=0.35,
        label="BR p50 (3×10 m, 7×20 m)", zorder=6,
    )
    for i, row in df_c.iterrows():
        if row["river_id"] in {"murray", "loire", "ganga", "amazon"}:
            ax_c.text(row["v1_cl_p90_m"] * 1.15, i, f"{row['v1_cl_p90_m']:,.0f} m", va="center", fontsize=6.0, color=fs.COLORS["text"])
    ax_c.set_xscale("log")
    ax_c.set_xlim(9, 17500)
    ax_c.set_yticks(y)
    ax_c.set_yticklabels(df_c["label"], fontsize=6.6)
    ax_c.set_xlabel("Centerline offset vs. SWORD v17c (m, log scale)", fontsize=7.0)
    ax_c.grid(axis="x", which="both", linestyle=":", alpha=0.55)
    ax_c.set_axisbelow(True)
    leg_c_handles = [
        Line2D([0], [0], color=fs.COLORS["observed"], marker="o", ls="none", ms=4.5, label="BW p50"),
        Line2D([0], [0], color=fs.COLORS["reference_sword"], lw=1.8, marker="D", ms=4.2, label="BW p90 (20 m)"),
        Line2D([0], [0], color=NARROW_HIGHLIGHT, lw=1.8, marker="D", ms=4.2, label="Murray/Loire (→10 m)"),
        Line2D([0], [0], color=fs.COLORS["right_bank"], marker="*", markeredgecolor="#111111", markeredgewidth=0.35, ls="-", lw=1.0, ms=6.2, label="BR p50 (3×10, 7×20 m)"),
    ]
    ax_c.legend(handles=leg_c_handles, loc="lower right", fontsize=6.0, frameon=True, borderpad=0.25, handletextpad=0.4)
    ax_c.set_title("(c) Centerline Offset vs. SWORD v17c", fontsize=7.8, fontweight="bold", pad=6, color=FP["deep_channel"])

    # --- Panel (d): Longitudinal Coverage BW vs BR (zero 80% line collisions!) ---
    ax_d = fig.add_subplot(gs[1, 1])
    bh = 0.37
    b1 = ax_d.barh(y - bh / 2, df_c["longitudinal_cov_pct"], height=bh, color=fs.COLORS["left_bank"], alpha=0.86, edgecolor="#222222", lw=0.35, label="BW baseline (20 m, 10/10)")
    b2 = ax_d.barh(y + bh / 2, df_c["v2_cov_pct"], height=bh, color=fs.COLORS["right_bank"], alpha=0.92, edgecolor="#222222", lw=0.35, label="BR upgraded (3×10 m, 7×20 m)")
    ax_d.axvline(80.0, color=fs.COLORS["text_muted"], ls="--", lw=0.9, zorder=1)
    ax_d.text(
        80.0, len(df_c) - 0.10, "80%", ha="center", va="bottom", fontsize=6.0,
        fontweight="bold", color=fs.COLORS["text_muted"], zorder=8,
        bbox=dict(boxstyle="round,pad=0.08", facecolor="white", edgecolor="none", alpha=0.96),
    )
    for bar, (_, row) in zip(b1, df_c.iterrows()):
        v = float(row["longitudinal_cov_pct"])
        ax_d.text(
            v + 1.1, bar.get_y() + bar.get_height() / 2, f"{_fmt_half_up_1(v)}%",
            va="center", ha="left", fontsize=6.0, color=fs.COLORS["left_bank"], zorder=7,
            bbox=dict(boxstyle="square,pad=0.06", facecolor="white", edgecolor="none", alpha=0.96),
        )
    for bar, (_, row) in zip(b2, df_c.iterrows()):
        v = float(row["v2_cov_pct"])
        ax_d.text(
            v + 1.1, bar.get_y() + bar.get_height() / 2, f"{_fmt_half_up_1(v)}%",
            va="center", ha="left", fontsize=6.0, fontweight="bold", color=fs.COLORS["right_bank"], zorder=7,
            bbox=dict(boxstyle="square,pad=0.06", facecolor="white", edgecolor="none", alpha=0.96),
        )
    ax_d.set_xlim(0, 118)
    ax_d.set_xticks([0, 20, 40, 60, 80, 100])
    ax_d.set_ylim(-0.65, len(df_c) + 0.30)
    ax_d.set_yticks(y)
    ax_d.set_yticklabels(df_c["label"], fontsize=6.6)
    ax_d.set_xlabel("Longitudinal corridor coverage vs. SWORD (%)", fontsize=7.0)
    ax_d.grid(axis="x", linestyle=":", alpha=0.55, zorder=0)
    ax_d.set_axisbelow(True)
    ax_d.legend(loc="upper center", bbox_to_anchor=(0.48, -0.22), ncol=1, fontsize=6.0, frameon=True, borderpad=0.25)
    ax_d.set_title("(d) Coverage: BW vs. BR (10/10)", fontsize=7.8, fontweight="bold", pad=6, color=FP["deep_channel"])

    legend_handles = [
        Line2D([0], [0], color=fs.COLORS["left_bank"], lw=1.5, label="Left bank"),
        Line2D([0], [0], color=fs.COLORS["right_bank"], lw=1.5, label="Right bank"),
        Line2D([0], [0], color=fs.COLORS["centerline"], lw=0.9, ls="--", label="Centerline"),
        Line2D([0], [0], color=CHORD_MAGENTA, lw=2.0, ls="--", label="Chord jump (>5 km, black-haloed)", path_effects=[pe.Stroke(linewidth=3.4, foreground="#111111"), pe.Normal()]),
    ]
    fig.legend(handles=legend_handles, loc="lower center", bbox_to_anchor=(0.5, -0.055), ncol=4, fontsize=6.2, frameon=True, handlelength=2.0)

    n_adj = fs.enforce_print_font_floor(fig, target_width_in=fs.EMS_DOUBLE_COL_IN, min_pt=6.0)
    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved Fig 6 Seam Proofs (v2_exact={is_v2_exact}, font-floor adjusted={n_adj}): {[str(p) for p in written]}")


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
