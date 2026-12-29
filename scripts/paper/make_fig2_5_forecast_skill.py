"""Generate Article 2 Figure 2.5: 10-Model × 4-Reach Forecast Skill Benchmark.

Reads strictly from outputs/brahmaputra_1996_2025_analysis_v3/ (per-reach tables &
analytics GPKGs), zero dev jargon:
- (a) 1-yr holdout Murphy Skill Score (SS_zero) across 10 models × 4 reaches, marking both
      R2 (jitter mean-reversion, ST-Block CV < 0) and R4 (negative holdout) persistence fallbacks.
- (b) CQR generalization across Spatial Block, Rolling Temporal, and ST-Block CV (median & IQR).
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

import geopandas as gpd
import matplotlib.gridspec as gridspec
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "paper"))
import fig_style as fs  # noqa: E402

DEFAULT_V3 = REPO_ROOT / "outputs" / "brahmaputra_1996_2025_analysis_v3"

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


def build_figure(v3_dir: Path, out_stem: Path) -> None:
    fs.apply_style("agu", base_fontsize=8.0)

    order = [
        ("R1_Yarlung_Plateau", "R1: Yarlung"),
        ("R2_Tsangpo_Siang_Gorge", "R2: Gorge*†"),
        ("R3_Assam_Valley", "R3: Assam"),
        ("R4_Bangladesh_Jamuna", "R4: Jamuna†"),
    ]
    model_order = [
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

    frames = []
    for rid, _ in order:
        p = v3_dir / rid / "tables" / f"{rid}_forecast_benchmark.csv"
        d = pd.read_csv(p)
        d["Reach_ID"] = rid
        frames.append(d)
    fb = pd.concat(frames, ignore_index=True)

    raw = np.zeros((len(model_order), len(order)))
    for i, m in enumerate(model_order):
        for j, (rid, _) in enumerate(order):
            val = fb.loc[(fb["Reach_ID"] == rid) & (fb["Model"] == m), "Skill_Score_vs_ZeroChange"]
            raw[i, j] = float(val.iloc[0]) if len(val) else np.nan
    disp = np.clip(raw, -2.0, 0.85)

    cv_rows = []
    for rid, lbl in order:
        g = v3_dir / rid / f"{rid}_analytics.gpkg"
        st = gpd.read_file(g, layer="Spatial_Temporal_CV_Metrics")
        for axis in ["Spatial_Block_CV", "Rolling_Temporal_CV", "SpatioTemporal_Block_CV"]:
            sub = st[st["CV_Axis"] == axis]["Skill_Score_vs_ZeroChange"].dropna()
            if len(sub):
                cv_rows.append((rid, lbl, axis, float(sub.median()), float(sub.quantile(0.25)), float(sub.quantile(0.75))))
    cv_df = pd.DataFrame(cv_rows, columns=["rid", "lbl", "axis", "med", "q25", "q75"])

    fig = plt.figure(figsize=(fs.AGU_FULL_WIDTH_IN, 4.55))
    gs = gridspec.GridSpec(1, 2, width_ratios=[1.22, 1.0], wspace=0.72, figure=fig)

    ax_a = fig.add_subplot(gs[0, 0])
    norm = fs.make_diverging_norm(vmin=-2.0, vcenter=0.0, vmax=0.85)
    im = ax_a.imshow(disp, cmap=fs.CMAP_CHANGE, norm=norm, aspect="auto")
    for i in range(len(model_order)):
        for j in range(len(order)):
            v = raw[i, j]
            txt = f"{v:+.2f}" if abs(v) < 10 else f"{v:+.1f}"
            tcol = "white" if (v <= -1.2 or v >= 0.55) else "#111111"
            fw = "bold" if (i == 0 or v > 0.0) else "normal"
            ax_a.text(j, i, txt, ha="center", va="center", fontsize=5.8, color=tcol, fontweight=fw)

    ax_a.set_xticks(np.arange(len(order)))
    ax_a.set_xticklabels([l for _, l in order], fontsize=6.5, rotation=15, ha="right")
    ax_a.set_yticks(np.arange(len(model_order)))
    ax_a.set_yticklabels([MODEL_SHORT[m] for m in model_order], fontsize=6.4)
    cbar = fig.colorbar(im, ax=ax_a, fraction=0.046, pad=0.03)
    cbar.set_label("Holdout Skill vs. Zero-Change (clipped at −2)", fontsize=6.5)
    cbar.ax.tick_params(labelsize=6.0)
    ax_a.set_title("(a) 1-Yr Holdout Skill (10 Models × 4 Reaches)", fontsize=7.8, pad=6)

    ax_b = fig.add_subplot(gs[0, 1])
    axes_order = [
        ("Spatial_Block_CV", "Spatial Block CV", "s", fs.COLORS["forecast_linear"]),
        ("Rolling_Temporal_CV", "Rolling Temporal CV", "o", fs.COLORS["forecast_kf"]),
        ("SpatioTemporal_Block_CV", "ST-Block CV (strictest)", "^", fs.COLORS["defect_flag"]),
    ]
    y_base = np.arange(len(order))
    offsets = [-0.22, 0.0, 0.22]
    ax_b.axvline(0.0, color="#222222", lw=1.0, ls="--", zorder=1)
    ax_b.axvspan(-4.2, 0.0, color=fs.COLORS["erosion"], alpha=0.06, zorder=0)

    for (ax_key, ax_lbl, mk, col), dy in zip(axes_order, offsets):
        for yi, (rid, _) in enumerate(order):
            row = cv_df[(cv_df["rid"] == rid) & (cv_df["axis"] == ax_key)]
            if row.empty:
                continue
            med = float(row["med"].iloc[0])
            q25 = float(row["q25"].iloc[0])
            q75 = float(row["q75"].iloc[0])
            med_d = max(med, -3.9)
            q25_d = max(q25, -3.9)
            q75_d = min(max(q75, -3.9), 0.95)
            ax_b.plot([q25_d, q75_d], [yi + dy, yi + dy], color=col, lw=1.5, alpha=0.85, zorder=3)
            ax_b.scatter([med_d], [yi + dy], s=32, marker=mk, color=col, edgecolor="white", lw=0.45,
                         label=ax_lbl if yi == 0 else None, zorder=5)
            if med < -1.0:
                ax_b.text(med_d, yi + dy - 0.14, f"{med:+.2f}", ha="center", va="bottom", fontsize=5.0, color=col, fontweight="bold",
                          bbox=dict(boxstyle="round,pad=0.06", facecolor="white", edgecolor="none", alpha=0.85))
            else:
                ax_b.text(
                    q75_d + 0.14, yi + dy, f"{med:+.2f}", va="center", fontsize=5.0, color=col, zorder=6,
                    bbox=dict(boxstyle="square,pad=0.05", facecolor="white", edgecolor="none", alpha=0.88),
                )

    ax_b.set_yticks(y_base)
    ax_b.set_yticklabels([l for _, l in order], fontsize=6.5)
    ax_b.set_ylim(3.55, -0.78)
    ax_b.set_xlim(-4.15, 1.35)
    ax_b.set_xlabel("Median Skill Score vs. Zero-Change (IQR bar)", fontsize=7.2)
    ax_b.grid(axis="x", linestyle=":", alpha=0.5)
    ax_b.set_axisbelow(True)
    ax_b.legend(loc="center left", fontsize=5.5, frameon=True, borderpad=0.24)
    ax_b.text(-0.18, -0.66, "← Worse than persistence", ha="right", va="center", fontsize=5.0, color=fs.COLORS["defect_flag"])
    ax_b.set_title("(b) CQR Generalization Across CV Axes", fontsize=7.8, pad=6)

    fig.suptitle(
        "Regime-Dependent Predictability Limits Along the Brahmaputra (Skill Score vs. Zero-Change)",
        fontsize=8.8, fontweight="bold", y=1.02,
    )

    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved Fig 2.5: {[str(p) for p in written]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--v3-dir", type=Path, default=DEFAULT_V3)
    parser.add_argument(
        "--out-stem", type=Path,
        default=REPO_ROOT / "papers" / "figures" / "article2" / "fig2_5_forecast_skill_benchmark",
    )
    args = parser.parse_args()
    build_figure(args.v3_dir, args.out_stem)


if __name__ == "__main__":
    main()
