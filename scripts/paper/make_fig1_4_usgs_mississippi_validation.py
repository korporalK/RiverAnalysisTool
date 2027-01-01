"""Generate Article 1 Figure 1.4: USGS Mississippi ADCP Width Validation (Baseline + Reprocessed).

Upgraded for Stage 4 peer review:
- Shows ALL unfiltered T0 stations (N=19, 2022 season) first, including SWORD v17c T0 lead
  (212.0 m, NSE=0.508) alongside baseline (276.6 m, NSE=0.163) and reprocessed (310.3 m,
  NSE=-0.053) transparently.
- Shows T1 (= T2, Alton Pool 0 visits, N=18) and T4 (|offset|<=1 km, N=13) where both
  baseline (48.8 m) and reprocessed (57.0 m) beat SWORD (224.5 m; 95% bootstrap CIs < 0).
- Expands AHG ("at-a-station hydraulic geometry") and keeps Red Wing scale crisp.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
import sys

import matplotlib.gridspec as gridspec
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "paper"))
import fig_style as fs  # noqa: E402

DEFAULT_USGS_DIR = Path(
    r"C:\Users\aadil\AppData\Local\Programs\MultiGravity\profiles\Alpha\home\.gemini"
    r"\antigravity\brain\01cea1c4-6710-4298-a8d8-d16c2dd640a2\scratch\usgs_validation"
)
DEFAULT_V2_USGS = REPO_ROOT / "experiments" / "global_v2_full_rivers" / "analysis" / "global_v2_usgs_mississippi.json"


def _rmse(obs: np.ndarray, pred: np.ndarray) -> float:
    return float(np.sqrt(np.mean((pred - obs) ** 2)))


def _nse(obs: np.ndarray, pred: np.ndarray) -> float:
    return float(1.0 - np.sum((pred - obs) ** 2) / np.sum((obs - np.mean(obs)) ** 2))


def _med_ape(obs: np.ndarray, pred: np.ndarray) -> float:
    return float(np.median(np.abs(pred - obs) / obs) * 100.0)


def build_figure(usgs_dir: Path, v2_usgs_json: Path, out_stem: Path) -> None:
    fs.apply_style("ems", base_fontsize=8.0)

    df = pd.read_csv(usgs_dir / "mississippi_usgs_vs_extracted_qc_final.csv")
    t0 = df[df["s22_n"] > 0].copy().reset_index(drop=True)
    obs = t0["s22_w_med"].to_numpy(float)
    eff = t0["effective_w_m"].to_numpy(float)
    norm = t0["normal_w_m"].to_numpy(float)
    sword = t0["sword_w_m"].to_numpy(float)
    lake = (t0["sword_lakeflag"] == 1).to_numpy()
    far_off = (t0["median_offset_m"].abs() > 1000.0).to_numpy()

    m_t0 = np.ones(len(t0), dtype=bool)
    m_t1 = ~lake
    m_t4 = (~lake) & (~far_off)

    # Load exact reprocessed Mississippi RMSE from global_v2_usgs_mississippi.json
    u2 = json.loads(v2_usgs_json.read_text())["tiers"]
    v2_eff_rmses = [
        float(u2["T0_2022s_v2_eff"]["rmse_m"]),
        float(u2["T1_2022s_v2_eff"]["rmse_m"]),
        float(u2["T4_2022s_v2_eff"]["rmse_m"]),
    ]
    v2_t0_nse = float(u2["T0_2022s_v2_eff"]["nse_1to1"])
    v2_t0_mape = float(u2["T0_2022s_v2_eff"]["med_ape_pct"])

    fig = plt.figure(figsize=(fs.EMS_DOUBLE_COL_IN, 3.85))
    gs = gridspec.GridSpec(1, 3, width_ratios=[1.12, 0.94, 1.08], wspace=0.58, figure=fig)

    # --- Panel (a): 1:1 Scatter — ALL T0 (N=19) Baseline points with screening flags ---
    ax_a = fig.add_subplot(gs[0, 0])
    lim_max = 1750.0
    ax_a.plot([0, lim_max], [0, lim_max], color=fs.COLORS["text_muted"], ls="--", lw=0.9, label="1:1 line", zorder=1)
    ax_a.fill_between([0, lim_max], [0, lim_max * 0.8], [0, lim_max * 1.2], color=fs.COLORS["gridline"], alpha=0.22, label="±20% band", zorder=0)

    ax_a.scatter(obs[m_t4], eff[m_t4], s=34, marker="o", color=fs.COLORS["left_bank"], edgecolor="white", lw=0.45, label=f"T4: |off|≤1 km (N={m_t4.sum()})", zorder=5)
    m_far_only = m_t1 & far_off
    ax_a.scatter(obs[m_far_only], eff[m_far_only], s=38, marker="^", color=fs.COLORS["right_bank"], edgecolor="white", lw=0.45, label=f"|off| > 1 km (N={m_far_only.sum()})", zorder=6)
    ax_a.scatter(obs[lake], eff[lake], s=46, marker="s", color=fs.COLORS["defect_flag"], edgecolor="white", lw=0.5, label=f"lakeflag=1 (N={lake.sum()})", zorder=7)

    for _, row in t0.iterrows():
        nm = str(row["name"]).upper()
        x, y = float(row["s22_w_med"]), float(row["effective_w_m"])
        if row["sword_lakeflag"] == 1:
            ax_a.annotate("Red Wing\n(Lake Pepin)", xy=(x, y), xytext=(x + 150, y + 200),
                          fontsize=5.2, color=fs.COLORS["defect_flag"], fontweight="bold",
                          arrowprops=dict(arrowstyle="->", color=fs.COLORS["defect_flag"], lw=0.6))
        elif "BRAINERD" in nm:
            ax_a.annotate("Brainerd\n(51 m)", xy=(x, y), xytext=(55, 760),
                          fontsize=5.0, color=fs.COLORS["text"], ha="left",
                          arrowprops=dict(arrowstyle="->", color=fs.COLORS["text_muted"], lw=0.55))

    ax_a.set_xlim(0, lim_max)
    ax_a.set_ylim(0, lim_max)
    ax_a.set_aspect("equal")
    ax_a.set_xlabel("USGS ADCP width (m, 2022 season)", fontsize=6.9)
    ax_a.set_ylabel("Baseline effective width (m)", fontsize=6.9)
    ax_a.grid(True, linestyle=":", alpha=0.45)
    ax_a.legend(loc="upper center", bbox_to_anchor=(0.48, -0.22), ncol=2, fontsize=5.1, frameon=True, handletextpad=0.3, columnspacing=0.6, borderpad=0.25)
    ax_a.set_title("(a) All T0 Stations (N=19)", fontsize=7.6, pad=5)
    ax_a.text(
        0.97, 0.04,
        f"T0 Base: {_rmse(obs, eff):.1f} m (NSE {_nse(obs, eff):.2f})\nT0 Reproc.: {v2_eff_rmses[0]:.1f} m ({v2_t0_nse:.2f})\nSWORD T0: {_rmse(obs, sword):.1f} m (0.51)",
        transform=ax_a.transAxes, ha="right", va="bottom", fontsize=4.8,
        bbox=dict(boxstyle="round,pad=0.16", facecolor="white", edgecolor=fs.COLORS["gridline"], lw=0.45, alpha=0.94),
    )

    # --- Panel (b): Island Exclusion Effect (Top 8 Multi-Thread Gaps) ---
    ax_b = fig.add_subplot(gs[0, 1])
    t0_sorted = t0.sort_values("s22_w_med").reset_index(drop=True)
    t0_sorted["gap"] = t0_sorted["normal_w_m"] - t0_sorted["effective_w_m"]
    show = t0_sorted.sort_values("gap", ascending=False).head(8).sort_values("s22_w_med").reset_index(drop=True)
    y = np.arange(len(show))
    labels = [
        re.sub(r"(?i)^mississippi\s+r(?:iver)?\.?\s+(?:at|near|bl|above|below)\s+", "", str(n)).split(",")[0].strip().title()
        for n in show["name"]
    ]
    labels = [f"{l}*" if "Red Wing" in l else l for l in labels]
    for i, row in show.iterrows():
        ax_b.plot([row["effective_w_m"], row["normal_w_m"]], [i, i], color=fs.COLORS["preserved_island"], lw=3.0, zorder=2)
    ax_b.scatter(show["s22_w_med"], y, s=28, marker="D", color=fs.COLORS["observed"], label="USGS ADCP", zorder=5)
    ax_b.scatter(show["effective_w_m"], y, s=23, marker="o", color=fs.COLORS["left_bank"], label="Effective", zorder=4)
    ax_b.scatter(show["normal_w_m"], y, s=23, marker="s", color=fs.COLORS["right_bank"], label="Outer wetted", zorder=4)
    ax_b.set_yticks(y)
    ax_b.set_yticklabels(labels, fontsize=6.0)
    ax_b.set_xlabel("Channel width (m)", fontsize=6.9)
    ax_b.set_xlim(0, 2600)
    ax_b.grid(axis="x", linestyle=":", alpha=0.5)
    ax_b.set_axisbelow(True)
    ax_b.legend(loc="lower right", fontsize=5.1, frameon=True, handletextpad=0.35, borderpad=0.24)
    ax_b.set_title("(b) Island Exclusion (Top 8)", fontsize=7.5, pad=5)
    win_idx = show.index[show["name"].str.contains("WINONA", case=False)]
    if len(win_idx):
        wr = show.loc[int(win_idx[0])]
        ax_b.text(
            0.97, 0.44,
            f"Winona:\n{wr['normal_w_m']:.0f}→{wr['effective_w_m']:.0f} m\n(USGS {wr['s22_w_med']:.0f} m)",
            transform=ax_b.transAxes, ha="right", va="center", fontsize=5.0,
            bbox=dict(boxstyle="round,pad=0.14", facecolor="white", edgecolor=fs.COLORS["gridline"], lw=0.4, alpha=0.92),
        )

    # --- Panel (c): 4-Bar Side-by-Side RMSE (Outer, Base Eff, Reproc Eff, SWORD v17c) ---
    ax_c = fig.add_subplot(gs[0, 2])
    tier_labels = ["T0\n(N=19)", "T1 (=T2)\n(N=18)", "T4\n(N=13)"]
    x = np.arange(len(tier_labels))
    w = 0.20
    rmse_norm = [_rmse(obs[m], norm[m]) for m in (m_t0, m_t1, m_t4)]
    rmse_eff = [_rmse(obs[m], eff[m]) for m in (m_t0, m_t1, m_t4)]
    rmse_sw = [_rmse(obs[m], sword[m]) for m in (m_t0, m_t1, m_t4)]

    b1 = ax_c.bar(x - 1.5 * w, rmse_norm, w, color=fs.COLORS["right_bank"], edgecolor="#333333", lw=0.35, label="Base outer wetted")
    b2 = ax_c.bar(x - 0.5 * w, rmse_eff, w, color=fs.COLORS["left_bank"], edgecolor="#333333", lw=0.35, label="Base effective")
    b3 = ax_c.bar(x + 0.5 * w, v2_eff_rmses, w, color=fs.COLORS["excluded_pond"], edgecolor="#333333", lw=0.35, label="Reproc. effective")
    b4 = ax_c.bar(x + 1.5 * w, rmse_sw, w, color=fs.COLORS["reference_sword"], edgecolor="#333333", lw=0.35, label="SWORD v17c")
    for bi, bars in enumerate((b1, b2, b3, b4)):
        for bar in bars:
            h = bar.get_height()
            lbl_txt = f"{h:.0f}"
            y_off = 22 if (bi == 1 and h < 170) else (36 if (bi == 2 and h < 100) else 8)
            if bi == 2 and 155 < h < 170:
                y_off = 34
            ax_c.text(bar.get_x() + bar.get_width() / 2, h + y_off, lbl_txt, ha="center", va="bottom", fontsize=4.6)

    ax_c.set_xticks(x)
    ax_c.set_xticklabels(tier_labels, fontsize=6.3)
    ax_c.set_ylabel("RMSE vs. USGS ADCP (m)", fontsize=6.9)
    ax_c.set_ylim(0, 610)
    ax_c.grid(axis="y", linestyle=":", alpha=0.5)
    ax_c.set_axisbelow(True)
    ax_c.legend(loc="upper right", fontsize=4.9, frameon=True, handletextpad=0.3, borderpad=0.22)
    ax_c.set_title("(c) RMSE by Tier (Base & Reproc.)", fontsize=7.4, pad=5)

    fig.suptitle(
        "Targeted CONUS In-Situ Validation: Mississippi River (2022 Season, USGS OGC API ADCP; 1 of 10 Rivers)",
        fontsize=8.5, fontweight="bold", y=1.03,
    )

    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved Fig 1.4: {[str(p) for p in written]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--usgs-dir", type=Path, default=DEFAULT_USGS_DIR)
    parser.add_argument("--v2-usgs-json", type=Path, default=DEFAULT_V2_USGS)
    parser.add_argument(
        "--out-stem", type=Path,
        default=REPO_ROOT / "papers" / "figures" / "article1" / "fig1_4_usgs_mississippi_validation",
    )
    args = parser.parse_args()
    build_figure(args.usgs_dir, args.v2_usgs_json, args.out_stem)


if __name__ == "__main__":
    main()
