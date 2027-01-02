"""Generate Article 2 Figure 2.5: 10-Model × 4-Reach Skill, Broken-Axis CV & Multi-Horizon Swings.

Stage B P0 upgrade (#38):
- Adds explicit '*' and '†' footnote explaining R2 static datum (shadow-noise rebound)
  and R2/R4 zero-shift persistence fallback.
- Panel (a): Bolds BEST-per-column (not always CQR row 0!), draws dashed frame around
  fallback reaches (R2, R4), and ensures strong text contrast on -1.38.
- Panel (b): Clean BROKEN x-axis ([-4.10, -0.55] // [-0.38, +0.42]) so R4 ST-Block CV
  (-1.31, bar to -3.90) never crushes the other 11 CV medians & IQRs!
- Panel (c): NEW multi-horizon 1 / 5 / 10 yr skill swings (SI Table S7: Ridge & HistGBR)
  showing origin-year stage sensitivity on R4 (+0.60 at 5 yr vs -3.20 at 10 yr).
- Supports live --v3-dir when available, defaulting cleanly to verified main.tex Table 3,
  archived analysis_v3 PDF CV IQRs, and SI Table S3 (never stale analysis_v1 numbers!).
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Optional

import matplotlib.gridspec as gridspec
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "paper"))
import fig_style as fs  # noqa: E402

MS = fs.MASTER_SYMBOLOGY
MST = fs.MASTER_STYLES

DEFAULT_V3 = REPO_ROOT / "outputs" / "brahmaputra_1996_2025_analysis_v3"

MODEL_ORDER = [
    "Conformal Quantile (CQR)",
    "Gradient Boosting (HistGBR)",
    "Random Forest",
    "Ridge Regression",
    "Multi-Layer Perceptron (MLP)",
    "CMZ Historical Envelope (HMZ)",
    "Zero-Change Persistence",
    "Velocity Extrapolation (1-Step)",
    "EKF-Hybrid (KF + HistGBR)",
    "Kinematic Kalman Filter (KF)",
]

MODEL_SHORT = {
    "Zero-Change Persistence": "Zero-Change (null)",
    "CMZ Historical Envelope (HMZ)": "CMZ / HMZ",
    "Conformal Quantile (CQR)": "CQR (HistGBR)",
    "Gradient Boosting (HistGBR)": "HistGBR",
    "Random Forest": "Random Forest",
    "Ridge Regression": "Ridge Reg.",
    "Multi-Layer Perceptron (MLP)": "MLP",
    "Velocity Extrapolation (1-Step)": "Velocity (1-step)",
    "EKF-Hybrid (KF + HistGBR)": "EKF-Hybrid",
    "Kinematic Kalman Filter (KF)": "Kalman Filter",
}

ORDER = [
    ("R1_Yarlung_Plateau", "R1: Yarlung"),
    ("R2_Tsangpo_Siang_Gorge", "R2: Gorge*†"),
    ("R3_Assam_Valley", "R3: Assam"),
    ("R4_Bangladesh_Jamuna", "R4: Jamuna†"),
]

# Verified main.tex Table 3 (1-yr 2024->2025 holdout SS_zero; analysis_v3)
TABLE3_SSZERO = {
    "Conformal Quantile (CQR)":         [+0.0365, +0.7160, +0.1489, -0.2353],
    "Gradient Boosting (HistGBR)":      [+0.0664, +0.5944, +0.0287, -0.4616],
    "Random Forest":                    [+0.0339, +0.6461, +0.1346, -0.7666],
    "Ridge Regression":                 [+0.0379, +0.4610, +0.1488, -0.3985],
    "Multi-Layer Perceptron (MLP)":     [+0.0224, +0.6613, +0.0225, -1.3752],
    "CMZ Historical Envelope (HMZ)":    [-0.0196, -0.0234, -0.0055, -0.0034],
    "Zero-Change Persistence":          [+0.0000, +0.0000, +0.0000, +0.0000],
    "Velocity Extrapolation (1-Step)":  [-0.6577, -2.8297, -2.0965, -4.4975],
    "EKF-Hybrid (KF + HistGBR)":        [-0.0417, -0.2964, -0.8758, -2.8104],
    "Kinematic Kalman Filter (KF)":     [-0.6788, -2.6936, -3.7917, -13.1362],
}

# Exact analysis_v3 CV medians & IQRs extracted from archived vector PDF paths (matches Table 3 ST-Block med)
V3_CV_STATS = [
    ("R1_Yarlung_Plateau",     "Spatial_Block_CV",        +0.2517, +0.2344, +0.2588),
    ("R2_Tsangpo_Siang_Gorge", "Spatial_Block_CV",        +0.1923, +0.1629, +0.2323),
    ("R3_Assam_Valley",        "Spatial_Block_CV",        +0.1185, +0.0887, +0.1611),
    ("R4_Bangladesh_Jamuna",   "Spatial_Block_CV",        +0.0820, -0.0157, +0.1093),
    ("R1_Yarlung_Plateau",     "Rolling_Temporal_CV",     +0.0628, +0.0244, +0.1692),
    ("R2_Tsangpo_Siang_Gorge", "Rolling_Temporal_CV",     +0.1404, -0.1301, +0.2219),
    ("R3_Assam_Valley",        "Rolling_Temporal_CV",     +0.1533, +0.0711, +0.2285),
    ("R4_Bangladesh_Jamuna",   "Rolling_Temporal_CV",     +0.0777, -0.1833, +0.3689),
    ("R1_Yarlung_Plateau",     "SpatioTemporal_Block_CV", +0.0252, -0.0156, +0.0395),
    ("R2_Tsangpo_Siang_Gorge", "SpatioTemporal_Block_CV", -0.0191, -0.3361, +0.2051),
    ("R3_Assam_Valley",        "SpatioTemporal_Block_CV", +0.0529, +0.0302, +0.0958),
    ("R4_Bangladesh_Jamuna",   "SpatioTemporal_Block_CV", -1.3114, -3.9000, -0.7335),
]

# Verified SI Table S7 (Multi-horizon Ridge & HistGBR SS_zero; reordered S1-S8)
TABLE_S3_MULTI_HORIZON = [
    ("R1", 1,  +0.149, +0.121), ("R1", 5,  +0.009, -0.054), ("R1", 10, +0.107, +0.073),
    ("R2", 1,  +0.555, +0.586), ("R2", 5,  -0.306, -0.513), ("R2", 10, +0.353, +0.057),
    ("R3", 1,  +0.074, +0.105), ("R3", 5,  +0.225, +0.102), ("R3", 10, -0.025, +0.041),
    ("R4", 1,  +0.137, -0.135), ("R4", 5,  +0.502, +0.604), ("R4", 10, -3.198, -0.469),
]


def _load_data(v3_dir: Optional[Path]) -> tuple[np.ndarray, pd.DataFrame]:
    if v3_dir is not None and v3_dir.exists():
        import geopandas as gpd
        frames = []
        for rid, _ in ORDER:
            d = pd.read_csv(v3_dir / rid / "tables" / f"{rid}_forecast_benchmark.csv")
            d["Reach_ID"] = rid
            frames.append(d)
        fb = pd.concat(frames, ignore_index=True)
        raw = np.zeros((len(MODEL_ORDER), len(ORDER)))
        for i, m in enumerate(MODEL_ORDER):
            for j, (rid, _) in enumerate(ORDER):
                v = fb.loc[(fb["Reach_ID"] == rid) & (fb["Model"] == m), "Skill_Score_vs_ZeroChange"]
                raw[i, j] = float(v.iloc[0]) if len(v) else np.nan
        cv_rows = []
        for rid, _ in ORDER:
            g = v3_dir / rid / f"{rid}_analytics.gpkg"
            st = gpd.read_file(g, layer="Spatial_Temporal_CV_Metrics")
            for axis in ["Spatial_Block_CV", "Rolling_Temporal_CV", "SpatioTemporal_Block_CV"]:
                sub = st[st["CV_Axis"] == axis]["Skill_Score_vs_ZeroChange"].dropna()
                if len(sub):
                    cv_rows.append((rid, axis, float(sub.median()), float(sub.quantile(0.25)), float(sub.quantile(0.75))))
        return raw, pd.DataFrame(cv_rows, columns=["rid", "axis", "med", "q25", "q75"])

    raw = np.array([TABLE3_SSZERO[m] for m in MODEL_ORDER], dtype=float)
    cv_df = pd.DataFrame(V3_CV_STATS, columns=["rid", "axis", "med", "q25", "q75"])
    return raw, cv_df


def build_figure(v3_dir: Optional[Path], out_stem: Path) -> None:
    fs.apply_style("agu", base_fontsize=7.6)
    raw, cv_df = _load_data(v3_dir)
    disp = np.clip(raw, -2.0, 0.85)
    best_row_per_col = [int(np.nanargmax(raw[:, j])) for j in range(len(ORDER))]

    fig = plt.figure(figsize=(fs.AGU_FULL_WIDTH_IN, 5.85))
    # Explicit non-overlapping axis rectangles (guaranteed clearance for colorbar + y-labels!)
    ax_a = fig.add_axes([0.135, 0.430, 0.285, 0.445])
    cax = fig.add_axes([0.428, 0.430, 0.014, 0.445])
    ax_bl = fig.add_axes([0.600, 0.430, 0.088, 0.445])
    ax_br = fig.add_axes([0.706, 0.430, 0.268, 0.445], sharey=ax_bl)
    ax_c = fig.add_axes([0.095, 0.118, 0.879, 0.152])

    # --- Panel (a): 10 x 4 Holdout SS_zero Heatmap ---
    norm = fs.make_diverging_norm(vmin=-2.0, vcenter=0.0, vmax=0.85)
    im = ax_a.imshow(disp, cmap=fs.CMAP_CHANGE, norm=norm, aspect="auto")

    for i in range(len(MODEL_ORDER)):
        for j in range(len(ORDER)):
            v = raw[i, j]
            txt = f"{v:+.2f}" if abs(v) < 10 else f"{v:+.1f}"
            is_best = (i == best_row_per_col[j])
            # Stronger contrast rule: white only on very dark cells
            tcol = "white" if (v <= -1.55 or v >= 0.62) else MS["CENTERLINE"]
            ax_a.text(j, i, txt, ha="center", va="center", fontsize=6.0,
                      color=tcol, fontweight="bold" if is_best else "normal")

    # Dashed frames around fallback reaches (R2 col 1, R4 col 3)
    for col_idx in (1, 3):
        ax_a.add_patch(Rectangle(
            (col_idx - 0.48, -0.48), 0.96, len(MODEL_ORDER) - 0.04,
            fill=False, edgecolor=MS["CENTERLINE"], lw=1.05, ls="--", zorder=8,
        ))

    ax_a.set_xticks(np.arange(len(ORDER)))
    ax_a.set_xticklabels([l for _, l in ORDER], fontsize=6.1, rotation=16, ha="right")
    ax_a.set_yticks(np.arange(len(MODEL_ORDER)))
    ax_a.set_yticklabels([MODEL_SHORT[m] for m in MODEL_ORDER], fontsize=6.1)

    cbar = fig.colorbar(im, cax=cax)
    cbar.set_label(r"$SS_{\mathrm{zero}}$ (clip −2)", fontsize=6.1, labelpad=3)
    cbar.ax.tick_params(labelsize=6.0)
    ax_a.set_title("(a) 1-Yr Holdout Skill (best/reach bolded)", fontsize=7.2, pad=6)

    # --- Panel (b): Clean BROKEN X-AXIS CQR Generalization ---

    axes_order = [
        ("Spatial_Block_CV", "Spatial Block", "s", MS["CONFIG_BR"]),
        ("Rolling_Temporal_CV", "Rolling Temporal", "o", MS["SWORD"]),
        ("SpatioTemporal_Block_CV", "ST-Block (strict)", "^", MS["DEFECT_CHORD"]),
    ]
    offsets = [-0.23, 0.0, 0.23]
    ax_bl.axvspan(-4.2, -0.5, color=MS["EROSION"], alpha=0.06, zorder=0)
    ax_br.axvspan(-0.42, 0.0, color=MS["EROSION"], alpha=0.06, zorder=0)
    ax_br.axvline(0.0, color=fs.COLORS["text"], lw=0.95, ls="--", zorder=1)

    for (ax_key, ax_lbl, mk, col), dy in zip(axes_order, offsets):
        for yi, (rid, _) in enumerate(ORDER):
            row = cv_df[(cv_df["rid"] == rid) & (cv_df["axis"] == ax_key)]
            if row.empty:
                continue
            med = float(row["med"].iloc[0])
            q25 = float(row["q25"].iloc[0])
            q75 = float(row["q75"].iloc[0])
            if med < -0.5:
                # Plot on left broken panel (R4 ST-Block outlier)
                ax_bl.plot([max(q25, -3.95), min(q75, -0.60)], [yi + dy, yi + dy], color=col, lw=1.6, zorder=3)
                ax_bl.scatter([med], [yi + dy], s=30, marker=mk, color=col, edgecolor="white", lw=0.45, zorder=5)
                ax_bl.text(med, yi + dy - 0.20, f"{med:+.2f}", ha="center", va="bottom",
                           fontsize=6.0, color=col, fontweight="bold")
            else:
                ax_br.plot([q25, q75], [yi + dy, yi + dy], color=col, lw=1.5, alpha=0.88, zorder=3)
                ax_br.scatter([med], [yi + dy], s=30, marker=mk, color=col, edgecolor="white", lw=0.45,
                              label=ax_lbl if yi == 0 else None, zorder=5)
                x_lbl = max(q75, med) + 0.025
                ax_br.text(x_lbl, yi + dy, f"{med:+.2f}", va="center", ha="left", fontsize=6.0, color=col)

    ax_bl.set_xlim(-4.15, -0.52)
    ax_br.set_xlim(-0.39, 0.56)
    ax_bl.set_xticks([-4, -2])
    ax_br.set_xticks([-0.3, 0.0, 0.3])
    ax_bl.set_yticks(np.arange(len(ORDER)))
    ax_bl.set_yticklabels([l for _, l in ORDER], fontsize=6.2)
    ax_bl.set_ylim(3.55, -0.72)
    ax_br.tick_params(axis="y", left=False, labelleft=False)
    ax_bl.tick_params(axis="x", labelsize=6.0)
    ax_br.tick_params(axis="x", labelsize=6.0)
    ax_bl.spines["right"].set_visible(False)
    ax_br.spines["left"].set_visible(False)
    ax_bl.grid(axis="x", linestyle=":", alpha=0.5)
    ax_br.grid(axis="x", linestyle=":", alpha=0.5)

    # Diagonal break slashes '//'
    d = 0.025
    kw_bl = dict(transform=ax_bl.transAxes, color=fs.COLORS["text"], clip_on=False, lw=0.9)
    ax_bl.plot((1 - d * 1.4, 1 + d * 1.4), (-d, +d), **kw_bl)
    ax_bl.plot((1 - d * 1.4, 1 + d * 1.4), (1 - d, 1 + d), **kw_bl)
    kw_br = dict(transform=ax_br.transAxes, color=fs.COLORS["text"], clip_on=False, lw=0.9)
    ax_br.plot((-d * 0.6, +d * 0.6), (-d, +d), **kw_br)
    ax_br.plot((-d * 0.6, +d * 0.6), (1 - d, 1 + d), **kw_br)

    ax_br.legend(loc="upper center", bbox_to_anchor=(0.30, -0.175), ncol=3, fontsize=6.0,
                 frameon=True, borderpad=0.22, columnspacing=0.8, handletextpad=0.30)
    ax_br.set_title("(b) CQR Cross-Validation (broken axis)", fontsize=7.3, pad=6, x=0.30)
    ax_bl.set_xlabel(r"$SS_{\mathrm{zero}}$", fontsize=6.3)
    ax_br.set_xlabel("Median Skill Score vs. Zero-Change (IQR)", fontsize=6.3, x=0.40)

    # --- Panel (c): Multi-Horizon 1 / 5 / 10 yr Skill Swings (SI Table S7) ---
    mh = pd.DataFrame(TABLE_S3_MULTI_HORIZON, columns=["reach", "dt", "ridge", "hgbr"])
    reaches = ["R1", "R2", "R3", "R4"]
    r_names = ["R1: Yarlung", "R2: Gorge*", "R3: Assam", "R4: Jamuna"]
    dt_vals = [1, 5, 10]
    w = 0.24
    x_base = np.arange(len(reaches))
    col_dt = {1: MS["WATER_PERSISTENT"], 5: MS["CONFIG_BR"], 10: MS["CQR_CORRIDOR"]}

    ax_c.axhline(0.0, color=fs.COLORS["text"], lw=0.9, ls="--", zorder=1)
    for k, dt_yr in enumerate(dt_vals):
        sub = mh[mh["dt"] == dt_yr].set_index("reach").loc[reaches]
        xpos = x_base + (k - 1) * (w + 0.03)
        r_vals = sub["ridge"].to_numpy(float)
        h_vals = sub["hgbr"].to_numpy(float)
        # Clip extreme R4 10-yr Ridge (-3.198) cleanly at -1.0 with numeric label
        r_disp = np.clip(r_vals, -1.05, 0.85)
        h_disp = np.clip(h_vals, -1.05, 0.85)
        ax_c.bar(xpos - w / 4, r_disp, width=w / 2, color=col_dt[dt_yr], edgecolor=fs.COLORS["text"], lw=0.4,
                 label=f"{dt_yr} yr — Ridge", zorder=3)
        ax_c.bar(xpos + w / 4, h_disp, width=w / 2, color=col_dt[dt_yr], edgecolor=fs.COLORS["text"], lw=0.4,
                 hatch="///", alpha=0.80, label=f"{dt_yr} yr — HistGBR", zorder=3)
        # Annotate clipped outlier & notable swing on R4
        for idx, (rv, hv) in enumerate(zip(r_vals, h_vals)):
            if rv < -1.05:
                ax_c.text(xpos[idx] - w / 4, -1.08, f"{rv:+.2f}", ha="center", va="top",
                          fontsize=6.0, fontweight="bold", color=col_dt[dt_yr])
            if reaches[idx] == "R4" and dt_yr == 5:
                ax_c.text(xpos[idx] + w / 4, hv + 0.04, f"{hv:+.2f}", ha="center", va="bottom",
                          fontsize=6.0, fontweight="bold", color=col_dt[dt_yr])

    ax_c.set_xticks(x_base)
    ax_c.set_xticklabels(r_names, fontsize=6.6)
    ax_c.set_ylim(-1.32, 0.85)
    ax_c.set_ylabel(r"$SS_{\mathrm{zero}}$ (clip < −1.05)", fontsize=6.4)
    ax_c.grid(axis="y", linestyle=":", alpha=0.5)
    ax_c.set_axisbelow(True)
    ax_c.tick_params(axis="y", labelsize=6.0)
    ax_c.legend(loc="lower left", ncol=3, fontsize=6.0, frameon=True, borderpad=0.18,
                columnspacing=0.9, handlelength=1.4)
    ax_c.set_title("(c) Multi-Horizon Skill Swings (SI Table S7: 1, 5 & 10 yr; origin-year stage sensitivity on R4)",
                   fontsize=7.3, pad=4)

    fig.suptitle(
        "Regime-Dependent Predictability Limits Along the Brahmaputra (Skill Score vs. Zero-Change)",
        fontsize=8.9, fontweight="bold", y=0.955,
    )
    fig.text(
        0.5, 0.015,
        "*R2: static bedrock datum (apparent 1-yr skill exploits shadow-noise mean reversion; S2 median null = +0.385).   "
        "†Zero-shift persistence fallback triggered (dashed column frames in a).\n"
        "Panel (b): left slice shows R4 ST-Block CV outlier (−1.31, IQR to −3.90); right slice expands remaining 11 medians/IQRs.   "
        "Panel (c): Ridge (solid) vs. HistGBR (hatched).",
        ha="center", va="bottom", fontsize=6.0, color=fs.COLORS["text_muted"],
    )

    adjusted = fs.enforce_print_font_floor(fig, target_width_in=fs.AGU_FULL_WIDTH_IN, min_pt=6.0)
    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved Fig 2.5 ({adjusted} text artists floored): {[str(p) for p in written]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--v3-dir", type=Path, default=None, help="Optional analysis_v3 directory.")
    parser.add_argument(
        "--out-stem", type=Path,
        default=REPO_ROOT / "papers" / "figures" / "article2" / "fig2_5_forecast_skill_benchmark",
    )
    args = parser.parse_args()
    v3_dir = args.v3_dir if (args.v3_dir and args.v3_dir.exists()) else (DEFAULT_V3 if DEFAULT_V3.exists() else None)
    build_figure(v3_dir, args.out_stem)


if __name__ == "__main__":
    main()
