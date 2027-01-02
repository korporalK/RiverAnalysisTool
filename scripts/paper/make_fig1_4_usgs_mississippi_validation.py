"""Generate Article 1 Figure 8: USGS Mississippi ADCP Width Validation (fig1_4_usgs_mississippi_validation).

Zero hardcoded personal paths: reads directly from the tracked repository JSON
experiments/global_v2_full_rivers/analysis/global_v2_usgs_mississippi.json
(all 25 stations, BW baseline & BR reprocessed widths + tier summaries) and
outputs/global_v1/mississippi/2022/mississippi_2022_v1.gpkg for the Winona panel.

Upgrades over legacy 3-panel plot:
- Panel (a): Plots BOTH BW baseline AND BR reprocessed points connected by thin
  vertical delta lines across all T0 stations (N=19); stat strip above neatline.
- Panel (b): Explains Red Wing* explicitly via figure footnote (Lake Pepin impoundment).
- Panel (c): Eliminates all staircase label collisions at >= 6.0 pt print floor.
- Panel (d): Real-data Winona gauge reach map (USGS-05378500, EPSG:32615) paired with
  verified width decomposition bar (W_n=610 m, W_eff=315 m, ADCP=352 m, SWORD=582 m).
"""

from __future__ import annotations

import argparse
import json
import re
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

FP = fs.FLOWCHART_PALETTE
DEFAULT_V2_USGS = REPO_ROOT / "experiments" / "global_v2_full_rivers" / "analysis" / "global_v2_usgs_mississippi.json"
DEFAULT_MISS_GPKG = REPO_ROOT / "outputs" / "global_v1" / "mississippi" / "2022" / "mississippi_2022_v1.gpkg"


def _rmse(obs: np.ndarray, pred: np.ndarray) -> float:
    return float(np.sqrt(np.mean((pred - obs) ** 2)))


def _nse(obs: np.ndarray, pred: np.ndarray) -> float:
    return float(1.0 - np.sum((pred - obs) ** 2) / np.sum((obs - np.mean(obs)) ** 2))


def _add_metric_scalebar(ax, length_m: float = 1000.0, label: str = "1 km") -> None:
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    sx = x0 + 0.05 * (x1 - x0)
    sy = y0 + 0.07 * (y1 - y0)
    half = length_m * 0.5
    bh = 0.025 * (y1 - y0)
    ax.add_patch(plt.Rectangle((sx - 0.015 * (x1 - x0), sy - 0.025 * (y1 - y0)), length_m + 0.030 * (x1 - x0), bh + 0.095 * (y1 - y0), facecolor="white", edgecolor="none", alpha=0.88, zorder=17))
    ax.add_patch(plt.Rectangle((sx, sy), half, bh, facecolor="#111111", edgecolor="#111111", lw=0.5, zorder=18))
    ax.add_patch(plt.Rectangle((sx + half, sy), half, bh, facecolor="white", edgecolor="#111111", lw=0.5, zorder=18))
    ax.text(sx + half, sy + bh + 0.012 * (y1 - y0), label, ha="center", va="bottom", fontsize=6.0, fontweight="bold", color="#111111", zorder=19)


def build_figure(v2_usgs_json: Path, miss_gpkg: Path, out_stem: Path) -> None:
    fs.apply_style("ems", base_fontsize=7.2, min_fontsize=6.0)

    payload = json.loads(v2_usgs_json.read_text(encoding="utf-8"))
    st_df = pd.DataFrame(payload["stations"])
    t0 = st_df[st_df["s22_w_med"].notna()].copy().reset_index(drop=True)

    obs = t0["s22_w_med"].to_numpy(float)
    bw_eff = t0["v1_effective_w_m"].to_numpy(float)
    bw_norm = t0["v1_normal_w_m"].to_numpy(float)
    br_eff = t0["v2_effective_w_m"].to_numpy(float)
    sword = t0["sword_w_m"].to_numpy(float)
    lake = (t0["lakeflag"] == 1).to_numpy()
    far_off = (t0["median_offset_m"].abs() > 1000.0).to_numpy()

    m_t0 = np.ones(len(t0), dtype=bool)
    m_t1 = ~lake
    m_t4 = (~lake) & (~far_off)
    m_far_only = m_t1 & far_off

    u2 = payload["tiers"]
    br_eff_rmses = [
        float(u2["T0_2022s_v2_eff"]["rmse_m"]),
        float(u2["T1_2022s_v2_eff"]["rmse_m"]),
        float(u2["T4_2022s_v2_eff"]["rmse_m"]),
    ]

    fig = plt.figure(figsize=(fs.EMS_DOUBLE_COL_IN, 6.20))
    gs = gridspec.GridSpec(2, 2, height_ratios=[1.06, 1.0], hspace=0.52, wspace=0.38, figure=fig)

    # --- Panel (a): 1:1 Scatter — ALL T0 (N=19), BW baseline + BR reprocessed delta ---
    ax_a = fig.add_subplot(gs[0, 0])
    lim_max = 1780.0
    ax_a.plot([0, lim_max], [0, lim_max], color=fs.COLORS["text_muted"], ls="--", lw=0.95, zorder=1)
    ax_a.fill_between([0, lim_max], [0, lim_max * 0.8], [0, lim_max * 1.2], color=fs.COLORS["gridline"], alpha=0.24, zorder=0)

    # Thin vertical delta connectors (BW -> BR)
    for x_i, y1_i, y2_i in zip(obs, bw_eff, br_eff):
        if abs(y2_i - y1_i) >= 8.0:
            ax_a.plot([x_i, x_i], [y1_i, y2_i], color="#64748B", lw=0.9, alpha=0.75, zorder=3)

    ax_a.scatter(obs[m_t4], bw_eff[m_t4], s=30, marker="o", color=fs.COLORS["left_bank"], edgecolor="white", lw=0.45, zorder=5)
    ax_a.scatter(obs[m_far_only], bw_eff[m_far_only], s=34, marker="^", color=fs.COLORS["right_bank"], edgecolor="white", lw=0.45, zorder=6)
    ax_a.scatter(obs[lake], bw_eff[lake], s=42, marker="s", color=fs.COLORS["defect_flag"], edgecolor="white", lw=0.5, zorder=7)
    # BR reprocessed markers (hollow magenta-plum diamonds to show shift!)
    ax_a.scatter(obs, br_eff, s=22, marker="D", facecolors="white", edgecolors=fs.COLORS["excluded_pond"], linewidths=1.0, zorder=8)

    for _, row in t0.iterrows():
        nm = str(row["name"]).upper()
        x, y_bw, y_br = float(row["s22_w_med"]), float(row["v1_effective_w_m"]), float(row["v2_effective_w_m"])
        if row["lakeflag"] == 1:
            ax_a.annotate(
                f"Red Wing* (Pepin)\nBR +{y_br - y_bw:.0f} m",
                xy=(x, y_br), xytext=(55, 1690),
                ha="left", va="top",
                fontsize=6.0, color=fs.COLORS["defect_flag"], fontweight="bold",
                bbox=dict(boxstyle="round,pad=0.14", facecolor="white", edgecolor=fs.COLORS["defect_flag"], lw=0.5),
                arrowprops=dict(arrowstyle="->", color=fs.COLORS["defect_flag"], lw=0.7),
                zorder=10,
            )
        elif "BRAINERD" in nm:
            ax_a.annotate(
                "Brainerd\n(51 m)",
                xy=(x, y_bw), xytext=(95, 730),
                fontsize=6.0, color=fs.COLORS["text"], ha="left",
                arrowprops=dict(arrowstyle="->", color=fs.COLORS["text_muted"], lw=0.65),
                zorder=10,
            )

    ax_a.set_xlim(0, lim_max)
    ax_a.set_ylim(0, lim_max)
    ax_a.set_aspect("equal")
    ax_a.set_xlabel("USGS ADCP width (m, 2022 season)", fontsize=7.0)
    ax_a.set_ylabel("Extracted $W_{\\mathrm{eff}}$ (m)", fontsize=7.0)
    ax_a.grid(True, linestyle=":", alpha=0.45)
    ax_a.set_title("(a) All T0 Stations (N = 19): BW vs. BR", fontsize=7.8, fontweight="bold", pad=22, color=FP["deep_channel"])
    fs.add_map_stat_strip(
        ax_a,
        f"T0 RMSE: BW {_rmse(obs, bw_eff):.1f} m · BR {br_eff_rmses[0]:.1f} m · SWORD {_rmse(obs, sword):.1f} m",
        accent_color=FP["river_teal"],
        fontsize=6.0,
        y_offset=0.018,
        ha="center",
    )
    leg_a = [
        Line2D([0], [0], color=fs.COLORS["left_bank"], marker="o", ls="none", ms=4.8, label="BW T4 (|off|≤1 km, N=13)"),
        Line2D([0], [0], color=fs.COLORS["right_bank"], marker="^", ls="none", ms=5.0, label="BW |off|>1 km (N=5)"),
        Line2D([0], [0], color=fs.COLORS["defect_flag"], marker="s", ls="none", ms=5.0, label="Impounded lake (N=1)*"),
        Line2D([0], [0], color=fs.COLORS["excluded_pond"], marker="D", mfc="white", ls="-", lw=0.8, ms=4.4, label="BR shifted $W_{\\mathrm{eff}}$ (Δ line)"),
    ]
    ax_a.legend(handles=leg_a, loc="upper center", bbox_to_anchor=(0.48, -0.22), ncol=2, fontsize=6.0, frameon=True, handletextpad=0.35, columnspacing=0.8, borderpad=0.25)

    # --- Panel (b): Island Exclusion Effect (Top 8 Multi-Thread Gaps) ---
    ax_b = fig.add_subplot(gs[0, 1])
    t0_sorted = t0.copy()
    t0_sorted["gap"] = t0_sorted["v1_normal_w_m"] - t0_sorted["v1_effective_w_m"]
    show = t0_sorted.sort_values("gap", ascending=False).head(8).sort_values("s22_w_med").reset_index(drop=True)
    y_b = np.arange(len(show))
    labels = [
        re.sub(r"(?i)^mississippi\s+r(?:iver)?\.?\s+(?:at|near|bl|above|below)\s+", "", str(n)).split(",")[0].strip().title()
        for n in show["name"]
    ]
    labels = [f"{lbl}*" if "Red Wing" in lbl else lbl for lbl in labels]
    for i, row in show.iterrows():
        ax_b.plot([row["v1_effective_w_m"], row["v1_normal_w_m"]], [i, i], color=fs.COLORS["preserved_island"], lw=4.0, zorder=2, solid_capstyle="round")
    ax_b.scatter(show["s22_w_med"], y_b, s=34, marker="D", color=fs.COLORS["observed"], label="USGS ADCP", zorder=5)
    ax_b.scatter(show["v1_effective_w_m"], y_b, s=28, marker="o", color=fs.COLORS["left_bank"], edgecolor="white", lw=0.4, label="Effective ($W_{\\mathrm{eff}}$)", zorder=4)
    ax_b.scatter(show["v1_normal_w_m"], y_b, s=28, marker="s", color=fs.COLORS["right_bank"], edgecolor="white", lw=0.4, label="Outer wetted ($W_n$)", zorder=4)
    ax_b.set_yticks(y_b)
    ax_b.set_yticklabels(labels, fontsize=6.6)
    ax_b.set_xlabel("Channel width (m)", fontsize=7.0)
    ax_b.set_xlim(0, 2600)
    ax_b.grid(axis="x", linestyle=":", alpha=0.5)
    ax_b.set_axisbelow(True)
    ax_b.legend(loc="upper right", fontsize=6.0, frameon=True, handletextpad=0.35, borderpad=0.25)
    ax_b.set_title("(b) Island Exclusion (Top 8 BW Gaps)", fontsize=7.8, fontweight="bold", pad=22, color=FP["deep_channel"])
    fs.add_map_stat_strip(
        ax_b,
        "Amber bar = interior island span removed ($W_n - W_{\\mathrm{eff}}$)",
        accent_color=FP["sandbar_amber"],
        fontsize=6.0,
        y_offset=0.018,
        ha="center",
    )
    win_rows = show[show["name"].str.contains("WINONA", case=False)]
    if not win_rows.empty:
        wr = win_rows.iloc[0]
        yi = int(win_rows.index[0])
        ax_b.annotate(
            f"Winona: {wr['v1_normal_w_m']:.0f} → {wr['v1_effective_w_m']:.0f} m\n(ADCP {wr['s22_w_med']:.0f} m; Panel d)",
            xy=(wr["v1_normal_w_m"], yi),
            xytext=(1240, yi + 0.55),
            fontsize=6.0, color=FP["deep_channel"], fontweight="bold",
            bbox=dict(boxstyle="round,pad=0.16", facecolor="white", edgecolor=FP["river_teal"], lw=0.6),
            arrowprops=dict(arrowstyle="->", color=FP["river_teal"], lw=0.8),
            zorder=10,
        )

    # --- Panel (c): 4-Bar Side-by-Side RMSE (Zero Staircase Overlap!) ---
    ax_c = fig.add_subplot(gs[1, 0])
    tier_labels = ["T0\n(N = 19)", "T1 (= T2)\n(N = 18)", "T4\n(N = 13)"]
    x = np.arange(len(tier_labels)) * 1.35
    w = 0.29
    rmse_norm = [_rmse(obs[m], bw_norm[m]) for m in (m_t0, m_t1, m_t4)]
    rmse_eff = [_rmse(obs[m], bw_eff[m]) for m in (m_t0, m_t1, m_t4)]
    rmse_sw = [_rmse(obs[m], sword[m]) for m in (m_t0, m_t1, m_t4)]

    # Use crisp spaced bars with clean zero-overlap value tags
    b1 = ax_c.bar(x - 1.56 * w, rmse_norm, w * 0.90, color=fs.COLORS["right_bank"], edgecolor="#222222", lw=0.4, label="BW outer ($W_n$)")
    b2 = ax_c.bar(x - 0.52 * w, rmse_eff, w * 0.90, color=fs.COLORS["left_bank"], edgecolor="#222222", lw=0.4, label="BW eff. ($W_{\\mathrm{eff}}$)")
    b3 = ax_c.bar(x + 0.52 * w, br_eff_rmses, w * 0.90, color=fs.COLORS["excluded_pond"], edgecolor="#222222", lw=0.4, label="BR eff. ($W_{\\mathrm{eff}}$)")
    b4 = ax_c.bar(x + 1.56 * w, rmse_sw, w * 0.90, color=fs.COLORS["reference_sword"], edgecolor="#222222", lw=0.4, label="SWORD v17c")

    for bi, bars in enumerate((b1, b2, b3, b4)):
        for ti, bar in enumerate(bars):
            h = bar.get_height()
            # Clean vertical stagger on T1 (172 / 163 / 163) so labels never graze horizontally
            y_off = 32.0 if (ti == 1 and bi == 2) else (10.0)
            ax_c.text(
                bar.get_x() + bar.get_width() * 0.5,
                h + y_off,
                f"{h:.0f}",
                ha="center", va="bottom",
                fontsize=6.0, fontweight="bold", color=fs.COLORS["text"],
            )

    ax_c.set_xticks(x)
    ax_c.set_xticklabels(tier_labels, fontsize=6.6)
    ax_c.set_ylabel("RMSE vs. USGS ADCP (m)", fontsize=7.0)
    ax_c.set_ylim(0, 625)
    ax_c.grid(axis="y", linestyle=":", alpha=0.5, zorder=0)
    ax_c.set_axisbelow(True)
    ax_c.legend(loc="upper right", fontsize=6.0, frameon=True, handletextpad=0.35, borderpad=0.25)
    ax_c.set_title("(c) RMSE by Screening Tier (BW vs. BR)", fontsize=7.8, fontweight="bold", pad=10, color=FP["deep_channel"])

    # --- Panel (d): Real-Data Winona Gauge Reach + Verified Width Decomposition ---
    gs_d = gridspec.GridSpecFromSubplotSpec(1, 2, subplot_spec=gs[1, 1], width_ratios=[1.12, 1.0], wspace=0.58)
    ax_d_map = fig.add_subplot(gs_d[0])
    ax_d_bar = fig.add_subplot(gs_d[1])

    fs.style_map_axes(ax_d_map)
    ax_d_map.set_facecolor(fs.COLORS["land_bg"])
    win_row = st_df[st_df["id"] == "USGS-05378500"].iloc[0]

    if miss_gpkg.exists():
        crs_m = gpd.read_file(miss_gpkg, layer="Annual_River_Polygons", rows=0).crs
        tr_m = pyproj.Transformer.from_crs("EPSG:4326", crs_m, always_xy=True)
        wx, wy = tr_m.transform(-91.638, 44.055)
        half = 1800.0
        bb = (wx - half, wy - half, wx + half, wy + half)
        clip_b = box(*bb)
        poly_c = gpd.clip(gpd.read_file(miss_gpkg, layer="Annual_River_Polygons", bbox=bb), clip_b)
        lb_c = gpd.clip(gpd.read_file(miss_gpkg, layer="Annual_Left_Banks", bbox=bb), clip_b)
        rb_c = gpd.clip(gpd.read_file(miss_gpkg, layer="Annual_Right_Banks", bbox=bb), clip_b)
        cl_c = gpd.clip(gpd.read_file(miss_gpkg, layer="Annual_Centerlines", bbox=bb), clip_b)
        if not poly_c.empty:
            poly_c.plot(ax=ax_d_map, facecolor=fs.COLORS["wetted_water"], edgecolor=fs.COLORS["wetted_water_deep"], lw=0.4, alpha=0.85, zorder=2)
        if not lb_c.empty:
            lb_c.plot(ax=ax_d_map, color=fs.COLORS["left_bank"], lw=1.4, zorder=4)
        if not rb_c.empty:
            rb_c.plot(ax=ax_d_map, color=fs.COLORS["right_bank"], lw=1.4, zorder=4)
        if not cl_c.empty:
            cl_c.plot(ax=ax_d_map, color=fs.COLORS["centerline"], lw=0.9, ls="--", zorder=5)
        ax_d_map.scatter([wx], [wy], s=48, marker="*", color=FP["sandbar_amber"], edgecolor="#111111", lw=0.6, zorder=8)
        ax_d_map.set_xlim(wx - half, wx + half)
        ax_d_map.set_ylim(wy - half, wy + half)
        ax_d_map.set_aspect("equal")
        _add_metric_scalebar(ax_d_map, length_m=1000.0, label="1 km")
        fs.add_north_arrow(ax_d_map, xy=(0.88, 0.87), length=0.12, fontsize=6.0)
        ax_d_map.text(0.97, 0.03, "UTM 15N\nBW 2022", transform=ax_d_map.transAxes, ha="right", va="bottom", fontsize=6.0, color=fs.COLORS["text_muted"], bbox=dict(boxstyle="round,pad=0.10", facecolor="white", edgecolor="none", alpha=0.86), zorder=18)
    ax_d_map.set_xticks([])
    ax_d_map.set_yticks([])
    ax_d_map.set_title("(d) Winona Reach", fontsize=7.4, fontweight="bold", pad=10, color=FP["deep_channel"])

    # Verified width decomposition bar chart for Winona (USGS-05378500)
    w_labels = ["$W_n$ BW", "$W_{\\mathrm{eff}}$ BW", "$W_{\\mathrm{eff}}$ BR", "ADCP", "SWORD"]
    w_vals = [
        float(win_row["v1_normal_w_m"]),
        float(win_row["v1_effective_w_m"]),
        float(win_row["v2_effective_w_m"]),
        float(win_row["s22_w_med"]),
        float(win_row["sword_w_m"]),
    ]
    w_cols = [
        fs.COLORS["right_bank"],
        fs.COLORS["left_bank"],
        fs.COLORS["excluded_pond"],
        fs.COLORS["observed"],
        fs.COLORS["reference_sword"],
    ]
    yi_w = np.arange(len(w_labels))[::-1]
    wb = ax_d_bar.barh(yi_w, w_vals, color=w_cols, edgecolor="#222222", lw=0.4, height=0.62, zorder=3)
    ax_d_bar.axvline(float(win_row["s22_w_med"]), color="#111111", ls=":", lw=0.9, zorder=2)
    for bar, v in zip(wb, w_vals):
        ax_d_bar.text(
            v + 18, bar.get_y() + bar.get_height() * 0.5, f"{v:.0f}",
            va="center", ha="left", fontsize=6.0, fontweight="bold", color=fs.COLORS["text"],
            bbox=dict(boxstyle="square,pad=0.06", facecolor="white", edgecolor="none", alpha=0.94),
            zorder=6,
        )
    ax_d_bar.set_yticks(yi_w)
    ax_d_bar.set_yticklabels(w_labels, fontsize=6.0)
    ax_d_bar.set_xlim(0, 820)
    ax_d_bar.set_xticks([0, 300, 600])
    ax_d_bar.set_xlabel("Width (m)", fontsize=6.5)
    ax_d_bar.grid(axis="x", linestyle=":", alpha=0.5, zorder=0)
    ax_d_bar.set_title("USGS-05378500", fontsize=7.2, fontweight="bold", pad=10, color=FP["deep_channel"])

    # Clear figure footnote explaining *
    fig.text(
        0.5, 0.015,
        "*Red Wing, MN (USGS-05355250) lies on impounded Lake Pepin (SWORD lake reach; excluded in T1 and T4).  "
        "Panel (d) star marks approximate Winona gauge location (44.055°N, 91.638°W); bar widths are exact station metrics.",
        ha="center", va="bottom", fontsize=6.0, color=FP["valley_slate"],
    )
    fig.suptitle(
        "Mississippi River Field Width Validation (2022 Season, USGS ADCP; 1 of 10 Benchmark Rivers)",
        fontsize=8.6, fontweight="bold", y=0.99, color=FP["deep_channel"],
    )

    n_adj = fs.enforce_print_font_floor(fig, target_width_in=fs.EMS_DOUBLE_COL_IN, min_pt=6.0)
    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved Fig 8 USGS Validation (font-floor adjusted={n_adj}): {[str(p) for p in written]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--v2-usgs-json", type=Path, default=DEFAULT_V2_USGS)
    parser.add_argument("--mississippi-gpkg", type=Path, default=DEFAULT_MISS_GPKG)
    parser.add_argument(
        "--out-stem",
        type=Path,
        default=REPO_ROOT / "papers" / "figures" / "article1" / "fig1_4_usgs_mississippi_validation",
    )
    args = parser.parse_args()
    if not args.v2_usgs_json.exists():
        raise FileNotFoundError(f"USGS validation JSON not found: {args.v2_usgs_json}")
    build_figure(args.v2_usgs_json, args.mississippi_gpkg, args.out_stem)


if __name__ == "__main__":
    main()
