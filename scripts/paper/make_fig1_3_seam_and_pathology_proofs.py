"""Generate Article 1 Figure 1.3: Seam Remediation, 10 m Narrow-River Gain & Coverage.

Upgraded for Stage 4 peer review using LIVE 7/10 global_v2 outputs (no opaque HEAD v3):
(a) Baseline global_v1 Brahmaputra 2022 chord seam jump (LB 19.25 / RB 19.50 km, 11 segs >5 km).
(b) Reprocessed global_v2 Brahmaputra 2022 valley-following splice (LB 3.03 / RB 7.14 km,
    tentacles 90 -> 10, real median Date 2023-01-22, IQR 25 d).
(c) 10-river baseline CL p50 -> p90 offset vs SWORD v17c with live 7/10 10 m/20 m v2 p50 markers
    (highlighting Murray 59.4 -> 18.7 m and Loire 21.0 -> 12.4 m).
(d) Longitudinal coverage vs SWORD v17c: baseline (10/10, Ganga 66.9% fixed rounding) vs live
    reprocessed (7/10, Murray 48.2 -> 73.7%, Loire 67.1 -> 82.4%, Ganga 66.9 -> 57.5%).
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

import geopandas as gpd
import matplotlib.gridspec as gridspec
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
import numpy as np
import pandas as pd
import pyproj
from shapely.geometry import box

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "paper"))
import fig_style as fs  # noqa: E402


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


def _highlight_long_segs(ax, gdf: gpd.GeoDataFrame, thresh_km: float = 5.0, color: str = "#CC3311") -> None:
    for geom in gdf.geometry:
        parts = geom.geoms if hasattr(geom, "geoms") else [geom]
        for ls in parts:
            c = np.asarray(ls.coords)
            if len(c) < 2:
                continue
            d = np.hypot(np.diff(c[:, 0]), np.diff(c[:, 1])) / 1000.0
            for i in np.where(d > thresh_km)[0]:
                ax.plot(
                    [c[i, 0], c[i + 1, 0]], [c[i, 1], c[i + 1, 1]],
                    color=color, lw=2.2, ls="-", zorder=9,
                )


def build_figure(
    v1_summary_csv: Path,
    v2_summary_csv: Path,
    v1_gpkg: Path,
    v2_gpkg: Path,
    out_stem: Path,
) -> None:
    fs.apply_style("ems", base_fontsize=8.0)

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

    df1 = pd.read_csv(v1_summary_csv).copy()
    df1["label"] = df1["river_id"].str.capitalize()
    reaches_csv = v1_summary_csv.parent / "global_v1_50km_reaches.csv"
    if reaches_csv.exists():
        rdf = pd.read_csv(reaches_csv)
        r_p90 = rdf.groupby("river_id")["cl_offset_med_m"].quantile(0.90).rename("v1_cl_p90_m")
        df1 = df1.merge(r_p90, on="river_id", how="left")
    else:
        df1["v1_cl_p90_m"] = df1["river0_cl_offset_p50_m"]

    df2 = pd.read_csv(v2_summary_csv).copy() if v2_summary_csv.exists() else pd.DataFrame()
    if not df2.empty:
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
    else:
        df = df1.copy()
        df["v2_cov_pct"] = np.nan
        df["v2_cl_p50_m"] = np.nan
        df["res_m"] = np.nan

    df_c = df.sort_values("v1_cl_p90_m", ascending=True).reset_index(drop=True)
    y = np.arange(len(df_c))

    fig = plt.figure(figsize=(fs.EMS_DOUBLE_COL_IN, 5.85))
    gs = gridspec.GridSpec(2, 2, height_ratios=[1.05, 1.05], hspace=0.35, wspace=0.42, figure=fig)

    # --- Panels (a) & (b): Before (2022 Baseline) vs After (2022 Reprocessed, live!) ---
    for idx, (lbl, poly, lb, rb, cl, lmax, rmax, gt5_tot, is_before) in enumerate([
        ("(a) Baseline Splice (Chord Jumps)", poly_v1, lb_v1, rb_v1, cl_v1, v1_lb_max, v1_rb_max, v1_lb_gt5 + v1_rb_gt5, True),
        ("(b) Upgraded Valley-Following Splice", poly_v2, lb_v2, rb_v2, cl_v2, v2_lb_max, v2_rb_max, v2_lb_gt5 + v2_rb_gt5, False),
    ]):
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
            l_c.plot(ax=ax, color=fs.COLORS["left_bank"], lw=1.15, zorder=4)
        if not r_c.empty:
            r_c.plot(ax=ax, color=fs.COLORS["right_bank"], lw=1.15, zorder=4)
        if not c_c.empty:
            c_c.plot(ax=ax, color=fs.COLORS["centerline"], lw=0.8, ls="--", zorder=5)
        if is_before:
            _highlight_long_segs(ax, l_c, thresh_km=5.0, color=fs.COLORS["defect_flag"])
            _highlight_long_segs(ax, r_c, thresh_km=5.0, color=fs.COLORS["defect_flag"])
            mx, my = tr.transform(94.902, 28.877)
            ax.annotate(
                "19.25 km\nchord jump",
                xy=(mx, my), xytext=(mx - 16500, my - 5500),
                fontsize=6.1, fontweight="bold", color=fs.COLORS["defect_flag"],
                bbox=dict(boxstyle="round,pad=0.14", facecolor="white", edgecolor=fs.COLORS["defect_flag"], lw=0.6),
                arrowprops=dict(arrowstyle="->", color=fs.COLORS["defect_flag"], lw=0.9),
                zorder=15,
            )
            mx2, my2 = tr.transform(94.994, 28.676)
            ax.annotate(
                "9.12 km\njump",
                xy=(mx2, my2), xytext=(mx2 - 14000, my2 - 6000),
                fontsize=6.1, fontweight="bold", color=fs.COLORS["defect_flag"],
                bbox=dict(boxstyle="round,pad=0.14", facecolor="white", edgecolor=fs.COLORS["defect_flag"], lw=0.6),
                arrowprops=dict(arrowstyle="->", color=fs.COLORS["defect_flag"], lw=0.9),
                zorder=15,
            )
        ax.set_xlim(min(x0, x1), max(x0, x1))
        ax.set_ylim(min(y0, y1), max(y0, y1))
        ax.set_aspect("equal")
        ax.set_xticks([])
        ax.set_yticks([])
        ax.set_xlabel("")
        ax.set_ylabel("")
        ax.set_title(lbl, fontsize=7.8, pad=4)
        extra = "\nBranch spurs: 90 → 10 (−89%)" if not is_before else "\nBranch spurs: 90"
        stat_txt = f"Full-river max seg:\nLB {lmax:.2f} | RB {rmax:.2f} km\nSegs >5 km: {gt5_tot}{extra}"
        ax.text(
            0.03, 0.96, stat_txt,
            transform=ax.transAxes, ha="left", va="top", fontsize=5.9,
            bbox=dict(boxstyle="round,pad=0.18", facecolor="white", edgecolor=fs.COLORS["gridline"], lw=0.45, alpha=0.93),
            zorder=14,
        )
        fs.add_scale_bar(ax, dx=1.0, units="m", location="lower left", fontsize=5.8)
        if idx == 0:
            fs.add_north_arrow(ax, xy=(0.90, 0.24), length=0.10, fontsize=6.0)
        else:
            ax.text(
                0.98, 0.025, "Tsangpo–Siang\nJan 2023 (IQR 25 d)",
                transform=ax.transAxes, ha="right", va="bottom", fontsize=4.8,
                color=fs.COLORS["text_muted"],
                bbox=dict(boxstyle="round,pad=0.10", facecolor="white", edgecolor="none", alpha=0.80),
                zorder=18,
            )

    # --- Panel (c): Centerline Offset vs SWORD v17c (Baseline p50->p90 + Reprocessed p50) ---
    ax_c = fig.add_subplot(gs[1, 0])
    for i, row in df_c.iterrows():
        col = fs.COLORS["defect_flag"] if row["river_id"] in {"murray", "loire"} else fs.COLORS["reference_sword"]
        ax_c.plot([row["river0_cl_offset_p50_m"], row["v1_cl_p90_m"]], [i, i], color=col, lw=1.7, alpha=0.82, zorder=2)
    ax_c.scatter(df_c["river0_cl_offset_p50_m"], y, s=24, color=fs.COLORS["observed"], label="Baseline p50", zorder=4)
    ax_c.scatter(
        df_c["v1_cl_p90_m"], y, s=26, marker="D",
        color=[fs.COLORS["defect_flag"] if r in {"murray", "loire"} else fs.COLORS["reference_sword"] for r in df_c["river_id"]],
        edgecolor="white", lw=0.4, label="Baseline 50 km p90", zorder=5,
    )
    has_v2 = df_c["v2_cl_p50_m"].notna()
    if has_v2.any():
        ax_c.scatter(
            df_c.loc[has_v2, "v2_cl_p50_m"], y[has_v2],
            s=32, marker="*", color=fs.COLORS["right_bank"], edgecolor="#222222", lw=0.35,
            label=f"Upgraded p50 ({int(has_v2.sum())}/10)", zorder=6,
        )
    for i, row in df_c.iterrows():
        if row["river_id"] in {"murray", "loire", "ganga", "amazon"}:
            ax_c.text(row["v1_cl_p90_m"] * 1.15, i, f"{row['v1_cl_p90_m']:,.0f} m", va="center", fontsize=5.5, color=fs.COLORS["text"])
    ax_c.set_xscale("log")
    ax_c.set_xlim(9, 14500)
    ax_c.set_yticks(y)
    ax_c.set_yticklabels(df_c["label"], fontsize=6.6)
    ax_c.set_xlabel("Centerline offset vs. SWORD v17c (m, log scale)", fontsize=7.1)
    ax_c.grid(axis="x", which="both", linestyle=":", alpha=0.55)
    ax_c.set_axisbelow(True)
    ax_c.legend(loc="lower right", fontsize=5.4, frameon=True, borderpad=0.22)
    ax_c.set_title("(c) Centerline Offset vs. SWORD v17c", fontsize=7.8, pad=4)

    # --- Panel (d): Longitudinal Coverage Baseline (10/10) vs Reprocessed (7/10) ---
    ax_d = fig.add_subplot(gs[1, 1])
    bh = 0.36
    b1 = ax_d.barh(y - bh / 2, df_c["longitudinal_cov_pct"], height=bh, color=fs.COLORS["left_bank"], alpha=0.82, edgecolor="#333333", lw=0.35, label="Baseline (20 m, 10/10)")
    b2 = ax_d.barh(y[has_v2] + bh / 2, df_c.loc[has_v2, "v2_cov_pct"], height=bh, color=fs.COLORS["right_bank"], alpha=0.90, edgecolor="#333333", lw=0.35, label=f"Upgraded ({int(has_v2.sum())}/10)")
    ax_d.axvline(80.0, color=fs.COLORS["text_muted"], ls="--", lw=0.8, zorder=1)
    ax_d.text(
        80.0, len(df_c) - 0.15, "80%", ha="center", va="bottom", fontsize=5.3,
        color=fs.COLORS["text_muted"], zorder=8,
        bbox=dict(boxstyle="round,pad=0.06", facecolor="white", edgecolor="none", alpha=0.95),
    )
    for bar, (_, row) in zip(b1, df_c.iterrows()):
        v = float(row["longitudinal_cov_pct"])
        txt = f"{v:.1f}%"
        ax_d.text(v + 1.0, bar.get_y() + bar.get_height() / 2, txt, va="center", fontsize=4.9, zorder=6,
                  bbox=dict(boxstyle="square,pad=0.04", facecolor="white", edgecolor="none", alpha=0.88))
    for bar, (_, row) in zip(b2, df_c[has_v2].iterrows()):
        v = float(row["v2_cov_pct"])
        ax_d.text(v + 1.0, bar.get_y() + bar.get_height() / 2, f"{v:.1f}%", va="center", fontsize=4.9, fontweight="bold", color=fs.COLORS["right_bank"], zorder=6,
                  bbox=dict(boxstyle="square,pad=0.04", facecolor="white", edgecolor="none", alpha=0.88))
    ax_d.set_xlim(0, 115)
    ax_d.set_ylim(-0.65, len(df_c) + 0.15)
    ax_d.set_yticks(y)
    ax_d.set_yticklabels(df_c["label"], fontsize=6.6)
    ax_d.set_xlabel("Longitudinal corridor coverage vs. SWORD (%)", fontsize=7.1)
    ax_d.grid(axis="x", linestyle=":", alpha=0.55)
    ax_d.set_axisbelow(True)
    ax_d.legend(
        loc="upper center", bbox_to_anchor=(0.50, -0.20),
        ncol=2, fontsize=5.1, frameon=True, borderpad=0.22,
    )
    ax_d.set_title("(d) Coverage: Baseline vs. Upgraded", fontsize=7.8, pad=4)

    legend_handles = [
        Line2D([0], [0], color=fs.COLORS["left_bank"], lw=1.4, label="Left bank"),
        Line2D([0], [0], color=fs.COLORS["right_bank"], lw=1.4, label="Right bank"),
        Line2D([0], [0], color=fs.COLORS["centerline"], lw=0.9, ls="--", label="Centerline"),
        Line2D([0], [0], color=fs.COLORS["defect_flag"], lw=2.2, label="Chord seam jump (>5 km)"),
        Line2D([0], [0], color=fs.COLORS["reference_sword"], lw=1.7, label="Baseline p50→p90 vs. SWORD"),
    ]
    fig.legend(handles=legend_handles, loc="lower center", bbox_to_anchor=(0.5, -0.095), ncol=5, fontsize=6.2, frameon=True, handlelength=1.6)

    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved Fig 1.3: {[str(p) for p in written]}")


def main() -> None:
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
        default=REPO_ROOT / "outputs" / "global_v2" / "brahmaputra" / "2022" / "brahmaputra_2022_v2.gpkg",
    )
    parser.add_argument(
        "--out-stem", type=Path,
        default=REPO_ROOT / "papers" / "figures" / "article1" / "fig1_3_seam_and_pathology_proofs",
    )
    args = parser.parse_args()
    build_figure(args.v1_summary_csv, args.v2_summary_csv, args.v1_gpkg, args.v2_gpkg, args.out_stem)


if __name__ == "__main__":
    main()
