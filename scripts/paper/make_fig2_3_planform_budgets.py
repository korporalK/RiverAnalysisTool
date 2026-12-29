"""Generate Article 2 Figure 2.3: 30-Year Planform Evolution, Stage Reversals & Landmarks.

Reads strictly from outputs/brahmaputra_1996_2025_analysis_v3/ (per-reach tables so it
works whether or not basin_wide aggregation is refreshed), with zero internal dev jargon:
- (a) Annual wetted water area (1996-2025) highlighting 2009-11, 2016-18, 2019-21 reversals.
- (b) Outer wetted vs. island-excluded effective width (R3, R4).
- (c) 1996-2025 erosion/accretion planform budget (round-disk LoD=35.3 m).
- (d) 5 physical landmarks (30-yr median width +/- 1 SD & CL SD) noting adjacent reach offsets.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

import matplotlib.gridspec as gridspec
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "paper"))
import fig_style as fs  # noqa: E402

DEFAULT_V3 = REPO_ROOT / "outputs" / "brahmaputra_1996_2025_analysis_v3"
DEFAULT_LANDMARKS = Path(
    r"C:\Users\aadil\AppData\Local\Programs\MultiGravity\profiles\Alpha\home\.gemini"
    r"\antigravity\brain\01cea1c4-6710-4298-a8d8-d16c2dd640a2\scratch\article2_diagnostics\e5_brahmaputra_landmarks.csv"
)


def _load_per_reach(v3_dir: Path, suffix: str, order: list[str]) -> pd.DataFrame:
    frames = []
    for rid in order:
        p = v3_dir / rid / "tables" / f"{rid}_{suffix}.csv"
        if p.exists():
            d = pd.read_csv(p)
            d["Parent_Reach_ID"] = rid
            frames.append(d)
    return pd.concat(frames, ignore_index=True)


def build_figure(v3_dir: Path, landmarks_csv: Path, out_stem: Path) -> None:
    fs.apply_style("agu", base_fontsize=8.0)

    order = [
        "R1_Yarlung_Plateau",
        "R2_Tsangpo_Siang_Gorge",
        "R3_Assam_Valley",
        "R4_Bangladesh_Jamuna",
    ]
    short = {
        "R1_Yarlung_Plateau": "R1: Yarlung",
        "R2_Tsangpo_Siang_Gorge": "R2: Gorge",
        "R3_Assam_Valley": "R3: Assam",
        "R4_Bangladesh_Jamuna": "R4: Jamuna",
    }

    epochs = _load_per_reach(v3_dir, "planform_epochs", order)
    budget = _load_per_reach(v3_dir, "planform_budget", order)
    lm = pd.read_csv(landmarks_csv)

    fig = plt.figure(figsize=(fs.AGU_FULL_WIDTH_IN, 5.85))
    gs = gridspec.GridSpec(2, 2, height_ratios=[1.05, 1.0], hspace=0.42, wspace=0.46, figure=fig)

    def _mark_events(ax):
        for x0, x1 in [(2009, 2011), (2016, 2018), (2019, 2021)]:
            ax.axvspan(x0, x1, color=fs.COLORS["hmz_envelope"], alpha=0.24, zorder=0)
        ax.axvline(2016.5, color=fs.COLORS["text_muted"], ls="--", lw=0.8, zorder=1)

    # --- Panel (a): Wetted Water Area Time Series (1996-2025) ---
    ax_a = fig.add_subplot(gs[0, 0])
    _mark_events(ax_a)
    for rid in order:
        sub = epochs[epochs["Parent_Reach_ID"] == rid].sort_values("Epoch")
        ax_a.plot(sub["Epoch"], sub["Wetted_Water_Area_km2"], color=fs.REACH_COLORS[rid], lw=1.5, label=short[rid], zorder=3)
    pct_bbox = dict(boxstyle="round,pad=0.10", facecolor="white", edgecolor="none", alpha=0.95)
    ax_a.text(2010, 4880, "54.8%\nrev.", ha="center", va="top", fontsize=4.8, color=fs.COLORS["text_muted"], bbox=pct_bbox, zorder=7)
    ax_a.text(2017.3, 4880, "38.9%", ha="center", va="top", fontsize=4.8, color=fs.COLORS["text_muted"], bbox=pct_bbox, zorder=7)
    ax_a.text(2020.4, 4880, "46.4%", ha="center", va="top", fontsize=4.8, color=fs.COLORS["text_muted"], bbox=pct_bbox, zorder=7)
    ax_a.text(2002.0, 4220, "Landsat 30 m", ha="center", fontsize=5.1, color=fs.COLORS["sensor_landsat"])
    ax_a.text(2022.8, 4350, "S2 20 m", ha="center", fontsize=5.1, color=fs.COLORS["sensor_s2"])
    ax_a.set_ylabel("Wetted water area (km²)", fontsize=7.3)
    ax_a.set_xlim(1995.5, 2025.5)
    ax_a.set_ylim(0, 5850)
    ax_a.grid(axis="y", linestyle=":", alpha=0.5)
    ax_a.legend(
        loc="upper center", bbox_to_anchor=(0.50, 0.99),
        ncol=4, fontsize=4.3, frameon=True, handlelength=1.0, borderpad=0.18, columnspacing=0.45,
    )
    ax_a.set_title("(a) Annual Wetted Area & Stage Reversals", fontsize=7.8, pad=4)

    # --- Panel (b): Bank-to-Bank Wetted vs Island-Excluded Effective Width (R3 & R4) ---
    ax_b = fig.add_subplot(gs[0, 1])
    _mark_events(ax_b)
    for rid in ["R4_Bangladesh_Jamuna", "R3_Assam_Valley"]:
        sub = epochs[epochs["Parent_Reach_ID"] == rid].sort_values("Epoch")
        col = fs.REACH_COLORS[rid]
        ax_b.plot(sub["Epoch"], sub["Mean_Bank_to_Bank_Width_m"], color=col, lw=1.35, ls="-", label=f"{short[rid]} (outer wetted)", zorder=3)
        ax_b.plot(sub["Epoch"], sub["Mean_Effective_Width_m"], color=col, lw=1.2, ls="--", alpha=0.85, label=f"{short[rid]} (effective)", zorder=3)
        ax_b.fill_between(sub["Epoch"], sub["Mean_Effective_Width_m"], sub["Mean_Bank_to_Bank_Width_m"], color=col, alpha=0.10, zorder=2)
    ax_b.set_ylabel("Mean channel width (m)", fontsize=7.3)
    ax_b.set_xlim(1995.5, 2025.5)
    ax_b.set_ylim(2200, 14800)
    ax_b.grid(axis="y", linestyle=":", alpha=0.5)
    ax_b.legend(loc="upper right", fontsize=4.8, frameon=True, handlelength=1.3, borderpad=0.20)
    ax_b.set_title("(b) Outer Wetted vs. Effective Width (R3, R4)", fontsize=7.8, pad=4)

    # --- Panel (c): 30-Year Cumulative Planform Budget (1996-2025, LoD=35.33 m, round disk) ---
    ax_c = fig.add_subplot(gs[1, 0])
    b30 = budget[budget["Period"].str.contains("1996") & budget["Period"].str.contains("2025")].copy()
    if len(b30) > 4:
        b30 = b30.drop_duplicates(subset=["Parent_Reach_ID"])
    b30 = b30.set_index("Parent_Reach_ID").loc[order].reset_index()
    y = np.arange(len(order))
    ero = b30["Erosion_Area_km2"].to_numpy(float)
    acc = b30["Accretion_Area_km2"].to_numpy(float)
    ax_c.barh(y, -ero, height=0.58, color=fs.COLORS["erosion"], edgecolor="#333333", lw=0.4, label="Erosion (loss)")
    ax_c.barh(y, acc, height=0.58, color=fs.COLORS["accretion"], edgecolor="#333333", lw=0.4, label="Accretion (gain)")
    ax_c.axvline(0, color="#222222", lw=0.8)
    for i, (e, a) in enumerate(zip(ero, acc)):
        ax_c.text(-e - 35, i, f"{e:,.0f}", ha="right", va="center", fontsize=5.5, color=fs.COLORS["erosion"])
        ax_c.text(a + 35, i, f"{a:,.0f}", ha="left", va="center", fontsize=5.5, color=fs.COLORS["accretion"])
    ax_c.set_yticks(y)
    ax_c.set_yticklabels([short[r] for r in order], fontsize=6.6)
    ax_c.set_xlim(-2100, 1780)
    ax_c.set_xlabel("1996–2025 area change (km²; LoD = 35.3 m)", fontsize=7.2)
    ax_c.grid(axis="x", linestyle=":", alpha=0.5)
    ax_c.set_axisbelow(True)
    ax_c.legend(loc="lower left", fontsize=5.2, frameon=True, borderpad=0.22)
    ax_c.set_title("(c) 30-Year Erosion / Accretion Budget*", fontsize=7.8, pad=4)

    # --- Panel (d): 5 Physical Landmarks (3.9–10.0 km adj. reaches) ---
    ax_d = fig.add_subplot(gs[1, 1])
    lm_labels = {
        "Guwahati_Pandu_Narrows": "Guwahati narrows\n(R3, 4.4 km d/s)",
        "Bogibeel_Bridge": "Bogibeel Bridge\n(R3, 3.9 km u/s)",
        "Majuli_Island_Reach": "Majuli Island\n(R3, 3.4 km adj.)",
        "Jamuna_Bangabandhu_Bridge": "Jamuna Bridge\n(R4, 7.0 km u/s)",
        "Dibrugarh_Bank_Protection": "Dibrugarh\n(R3, 10.0 km u/s)",
    }
    lm_s = lm.sort_values("Width_30yr_Median_m", ascending=True).reset_index(drop=True)
    yd = np.arange(len(lm_s))
    rcols = [fs.REACH_COLORS[r] for r in lm_s["Reach_ID"]]
    ax_d.barh(yd, lm_s["Width_30yr_Median_m"], color=rcols, alpha=0.78, edgecolor="#333333", lw=0.45, height=0.60)
    ax_d.errorbar(
        lm_s["Width_30yr_Median_m"], yd,
        xerr=lm_s["Width_30yr_Std_m"],
        fmt="none", ecolor="#222222", elinewidth=1.0, capsize=2.8, zorder=5,
    )
    for i, row in lm_s.iterrows():
        x_txt = row["Width_30yr_Median_m"] + row["Width_30yr_Std_m"] + 160
        ax_d.text(x_txt, i, f"σ={row['Centerline_30yr_Std_m']:.0f} m CL", va="center", fontsize=5.1, color=fs.COLORS["text"])
    ax_d.set_yticks(yd)
    ax_d.set_yticklabels([lm_labels.get(k, k) for k in lm_s["Landmark"]], fontsize=5.6)
    ax_d.set_xlim(0, 12800)
    ax_d.set_xlabel("30-yr median wetted width ± 1 SD (m)", fontsize=7.2)
    ax_d.grid(axis="x", linestyle=":", alpha=0.5)
    ax_d.set_axisbelow(True)
    ax_d.set_title("(d) Physical Landmarks (3.9–10.0 km Adj. Reach)", fontsize=7.4, pad=4)

    fig.suptitle(
        "Brahmaputra 30-Year Planform Evolution, Stage Reversals & Landmark Controls (1996–2025)",
        fontsize=8.8, fontweight="bold", y=1.005,
    )

    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved Fig 2.3: {[str(p) for p in written]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--v3-dir", type=Path, default=DEFAULT_V3)
    parser.add_argument("--landmarks-csv", type=Path, default=DEFAULT_LANDMARKS)
    parser.add_argument(
        "--out-stem", type=Path,
        default=REPO_ROOT / "papers" / "figures" / "article2" / "fig2_3_planform_budgets_and_landmarks",
    )
    args = parser.parse_args()
    build_figure(args.v3_dir, args.landmarks_csv, args.out_stem)


if __name__ == "__main__":
    main()
