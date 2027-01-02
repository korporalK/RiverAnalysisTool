"""Generate Article 2 Figure 2.3: 30-Year Planform Evolution, Stage Reversals & Landmarks.

Stage B P0 bug fix (#38):
- Panel (c) fixes the raw-vs-LoD contradiction: plots TRUE circular-disk LoD-filtered
  (35.33 m) 1996-2025 budgets from main.tex Table 2 (R1 203.2/219.7, R2 40.6/42.6,
  R3 1,534.8/1,181.8, R4 769.5/464.0 km^2) with thin open-tick markers for raw
  unfiltered values and an explicit footnote explaining '*'.
- Moves legends cleanly outside Panels (a) and (b) (zero overlap with data/labels).
- Labels the 2016.5 Landsat->Sentinel-2 transition in (b) and R1's 2018 spike in (a).
- Adds thousands commas, reach-color legend, wider xlim, and u/s-adj.-d/s definitions in (d).
- Reads all 30 annual epochs live from local analysis CSVs (v3 or v1, identical to Table 2).
- Print font floor >= 6.0 pt enforced at AGU full width (7.00 in).
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Optional

import matplotlib.gridspec as gridspec
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "paper"))
import fig_style as fs  # noqa: E402

MS = fs.MASTER_SYMBOLOGY
MST = fs.MASTER_STYLES
REACH_MS = {
    "R1_Yarlung_Plateau":     MS["REACH_R1"],
    "R2_Tsangpo_Siang_Gorge": MS["REACH_R2"],
    "R3_Assam_Valley":        MS["REACH_R3"],
    "R4_Bangladesh_Jamuna":   MS["REACH_R4"],
}

DEFAULT_V3 = REPO_ROOT / "outputs" / "brahmaputra_1996_2025_analysis_v3"
DEFAULT_V1 = REPO_ROOT / "outputs" / "brahmaputra_1996_2025_analysis_v1"

# Verified main.tex Table 2 Panel A (circular-disk LoD = 35.33 m vs raw unfiltered, km^2)
TABLE2_BUDGET_KM2 = {
    "R1_Yarlung_Plateau":     {"ero_lod": 203.2,  "acc_lod": 219.7,  "ero_raw": 211.7,  "acc_raw": 234.6},
    "R2_Tsangpo_Siang_Gorge": {"ero_lod": 40.6,   "acc_lod": 42.6,   "ero_raw": 44.5,   "acc_raw": 47.8},
    "R3_Assam_Valley":        {"ero_lod": 1534.8, "acc_lod": 1181.8, "ero_raw": 1535.3, "acc_raw": 1182.7},
    "R4_Bangladesh_Jamuna":   {"ero_lod": 769.5,  "acc_lod": 464.0,  "ero_raw": 769.8,  "acc_raw": 464.3},
}

# Verified main.tex Table 2 Panel B (5 physical landmark approach windows)
TABLE2_LANDMARKS = [
    ("Guwahati_Pandu_Narrows",    "R3_Assam_Valley",       1165.0,   84.0,   27.0),
    ("Bogibeel_Bridge",           "R3_Assam_Valley",       4817.0, 1075.0,  567.0),
    ("Majuli_Island_Reach",       "R3_Assam_Valley",       5494.0, 2421.0, 1210.0),
    ("Jamuna_Bangabandhu_Bridge", "R4_Bangladesh_Jamuna",  6529.0, 1188.0,  521.0),
    ("Dibrugarh_Bank_Protection", "R3_Assam_Valley",       7250.0, 2867.0, 1187.0),
]


def _load_per_reach(data_dir: Path, suffix: str, order: list[str]) -> pd.DataFrame:
    frames = []
    for rid in order:
        p = data_dir / rid / "tables" / f"{rid}_{suffix}.csv"
        if p.exists():
            d = pd.read_csv(p)
            d["Parent_Reach_ID"] = rid
            frames.append(d)
    if not frames:
        raise FileNotFoundError(f"No *_{suffix}.csv files found under {data_dir}")
    return pd.concat(frames, ignore_index=True)


def _load_budget(data_dir: Path, order: list[str], use_table2_lod: bool) -> pd.DataFrame:
    rows = []
    has_v3_lod = (data_dir.name.endswith("_v3") and not use_table2_lod)
    if has_v3_lod:
        b = _load_per_reach(data_dir, "planform_budget", order)
        b30 = b[b["Period"].astype(str).str.contains("1996") & b["Period"].astype(str).str.contains("2025")]
        b30 = b30.drop_duplicates(subset=["Parent_Reach_ID"]).set_index("Parent_Reach_ID")
        for rid in order:
            r = b30.loc[rid]
            ero_raw = float(r["Erosion_Area_km2"])
            acc_raw = float(r["Accretion_Area_km2"])
            ero_lod = float(r.get("LoD_Filtered_Erosion_km2", ero_raw))
            acc_lod = float(r.get("LoD_Filtered_Accretion_km2", acc_raw))
            rows.append((rid, ero_lod, acc_lod, ero_raw, acc_raw))
    else:
        for rid in order:
            v = TABLE2_BUDGET_KM2[rid]
            rows.append((rid, v["ero_lod"], v["acc_lod"], v["ero_raw"], v["acc_raw"]))
    return pd.DataFrame(rows, columns=["Parent_Reach_ID", "ero_lod", "acc_lod", "ero_raw", "acc_raw"])


def _load_landmarks(landmarks_csv: Optional[Path]) -> pd.DataFrame:
    if landmarks_csv is not None and landmarks_csv.exists():
        return pd.read_csv(landmarks_csv)
    return pd.DataFrame(
        TABLE2_LANDMARKS,
        columns=["Landmark", "Reach_ID", "Width_30yr_Median_m", "Width_30yr_Std_m", "Centerline_30yr_Std_m"],
    )


def build_figure(
    data_dir: Path,
    landmarks_csv: Optional[Path],
    out_stem: Path,
    use_table2_lod: bool = False,
) -> None:
    fs.apply_style("agu", base_fontsize=7.6)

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

    epochs = _load_per_reach(data_dir, "planform_epochs", order)
    b30 = _load_budget(data_dir, order, use_table2_lod=use_table2_lod)
    lm = _load_landmarks(landmarks_csv)

    fig = plt.figure(figsize=(fs.AGU_FULL_WIDTH_IN, 6.25))
    gs = gridspec.GridSpec(2, 2, height_ratios=[1.05, 1.0], hspace=0.58, wspace=0.40, figure=fig)

    def _mark_events(ax):
        for x0, x1 in [(2009, 2011), (2016, 2018), (2019, 2021)]:
            ax.axvspan(x0, x1, color=fs.COLORS["hmz_envelope"], alpha=0.25, zorder=0)
        ax.axvline(2016.5, color=fs.COLORS["text_muted"], ls="--", lw=0.85, zorder=1)

    # --- Panel (a): Wetted Water Area Time Series (1996-2025) ---
    ax_a = fig.add_subplot(gs[0, 0])
    _mark_events(ax_a)
    for rid in order:
        sub = epochs[epochs["Parent_Reach_ID"] == rid].sort_values("Epoch")
        ax_a.plot(sub["Epoch"], sub["Wetted_Water_Area_km2"], color=REACH_MS[rid], lw=1.45, label=short[rid], zorder=3)

    pct_bbox = dict(boxstyle="round,pad=0.10", facecolor="white", edgecolor="none", alpha=0.90)
    ax_a.text(2010.0, 4680, "54.8%\nrev.", ha="center", va="top", fontsize=6.0, color=fs.COLORS["text_muted"], bbox=pct_bbox, zorder=7)
    ax_a.text(2016.8, 4680, "38.9%", ha="center", va="top", fontsize=6.0, color=fs.COLORS["text_muted"], bbox=pct_bbox, zorder=7)
    ax_a.text(2021.3, 4680, "46.4%", ha="center", va="top", fontsize=6.0, color=fs.COLORS["text_muted"], bbox=pct_bbox, zorder=7)
    ax_a.text(2001.5, 3850, "Landsat 30 m", ha="center", fontsize=6.0, color=MS["LANDSAT"], fontweight="bold")
    ax_a.text(2022.4, 240, "S2 20 m", ha="center", fontsize=6.0, color=MS["SENTINEL2"], fontweight="bold",
              bbox=dict(boxstyle="round,pad=0.06", facecolor="white", edgecolor="none", alpha=0.8))

    # Label R1 2018 wetted spike (~887 km^2)
    r1_sub = epochs[(epochs["Parent_Reach_ID"] == "R1_Yarlung_Plateau") & (epochs["Epoch"] == 2018)]
    if not r1_sub.empty:
        r1_val = float(r1_sub["Wetted_Water_Area_km2"].iloc[0])
        ax_a.annotate(
            f"R1 2018\n({r1_val:.0f} km²)",
            xy=(2018, r1_val), xytext=(2021.8, 1210),
            ha="center", va="bottom", fontsize=6.0, color=REACH_MS["R1_Yarlung_Plateau"],
            bbox=dict(boxstyle="round,pad=0.08", facecolor="white", edgecolor="none", alpha=0.88),
            arrowprops=dict(arrowstyle="->", color=REACH_MS["R1_Yarlung_Plateau"], lw=0.65),
            zorder=8,
        )

    ax_a.set_ylabel("Wetted water area (km²)", fontsize=7.3)
    ax_a.set_xlim(1995.5, 2025.8)
    ax_a.set_ylim(0, 5050)
    ax_a.grid(axis="y", linestyle=":", alpha=0.5)
    ax_a.tick_params(labelsize=6.4)
    ax_a.legend(
        loc="upper center", bbox_to_anchor=(0.50, -0.17),
        ncol=2, fontsize=6.0, frameon=True, handlelength=1.4, borderpad=0.22, columnspacing=1.0,
    )
    ax_a.set_title("(a) Annual Wetted Area & Stage Reversals", fontsize=7.8, pad=5)

    # --- Panel (b): Bank-to-Bank Wetted vs Island-Excluded Effective Width (R3 & R4) ---
    ax_b = fig.add_subplot(gs[0, 1])
    _mark_events(ax_b)
    for rid in ["R4_Bangladesh_Jamuna", "R3_Assam_Valley"]:
        sub = epochs[epochs["Parent_Reach_ID"] == rid].sort_values("Epoch")
        col = REACH_MS[rid]
        ax_b.plot(sub["Epoch"], sub["Mean_Bank_to_Bank_Width_m"], color=col, lw=1.35, ls="-", label=f"{short[rid]} (outer)", zorder=3)
        ax_b.plot(sub["Epoch"], sub["Mean_Effective_Width_m"], color=col, lw=1.2, ls="--", alpha=0.88, label=f"{short[rid]} (effective)", zorder=3)
        ax_b.fill_between(sub["Epoch"], sub["Mean_Effective_Width_m"], sub["Mean_Bank_to_Bank_Width_m"], color=col, alpha=0.11, zorder=2)

    # Explicitly label the 2016.5 transition line
    ax_b.text(2016.25, 13450, "2016.5\nL8→S2", ha="right", va="top", fontsize=6.0,
              color=fs.COLORS["text_muted"],
              bbox=dict(boxstyle="round,pad=0.08", facecolor="white", edgecolor="none", alpha=0.85))
    ax_b.set_ylabel("Mean channel width (m)", fontsize=7.3)
    ax_b.set_xlim(1995.5, 2025.8)
    ax_b.set_ylim(2200, 13900)
    ax_b.grid(axis="y", linestyle=":", alpha=0.5)
    ax_b.tick_params(labelsize=6.4)
    ax_b.legend(
        loc="upper center", bbox_to_anchor=(0.50, -0.17),
        ncol=2, fontsize=6.0, frameon=True, handlelength=1.4, borderpad=0.22, columnspacing=0.9,
    )
    ax_b.set_title("(b) Outer Wetted vs. Effective Width (R3, R4)", fontsize=7.8, pad=5)

    # --- Panel (c): TRUE Circular-Disk LoD = 35.33 m Filtered Budget (+ raw ticks) ---
    ax_c = fig.add_subplot(gs[1, 0])
    y = np.arange(len(order))
    ero = b30["ero_lod"].to_numpy(float)
    acc = b30["acc_lod"].to_numpy(float)
    ero_r = b30["ero_raw"].to_numpy(float)
    acc_r = b30["acc_raw"].to_numpy(float)

    ax_c.barh(y, -ero, height=0.56, color=MS["EROSION"], edgecolor=MST["EROSION"]["edgecolor"], lw=0.5,
              label="Erosion (LoD-filtered)", zorder=3)
    ax_c.barh(y, acc, height=0.56, color=MS["ACCRETION"], edgecolor=MST["ACCRETION"]["edgecolor"], lw=0.5,
              label="Accretion (LoD-filtered)", zorder=3)
    # Crisp white-filled diamond + tall tick markers so raw unfiltered values clearly stand out!
    ax_c.scatter(-ero_r, y, marker="|", s=195, color=MS["CENTERLINE"], lw=1.45, zorder=5)
    ax_c.scatter(acc_r, y, marker="|", s=195, color=MS["CENTERLINE"], lw=1.45, zorder=5)
    ax_c.scatter(-ero_r, y, marker="D", s=24, facecolor="white", edgecolor=MS["CENTERLINE"], lw=1.05, zorder=6,
                 label="Raw unfiltered* (◇ / |)")
    ax_c.scatter(acc_r, y, marker="D", s=24, facecolor="white", edgecolor=MS["CENTERLINE"], lw=1.05, zorder=6)

    ax_c.axvline(0, color=fs.COLORS["text"], lw=0.85, zorder=4)
    for i, (e, a) in enumerate(zip(ero, acc)):
        de = ero_r[i] - e
        da = acc_r[i] - a
        e_txt = f"{e:,.1f}" if e < 100 else f"{e:,.0f}"
        a_txt = f"{a:,.1f}" if a < 100 else f"{a:,.0f}"
        if de >= 0.05:
            e_lbl = f"{e_txt}\n(−{de:.1f})"
        else:
            e_lbl = e_txt
        if da >= 0.05:
            a_lbl = f"{a_txt}\n(−{da:.1f})"
        else:
            a_lbl = a_txt
        e_pad = 165 if e < 100 else 115
        a_pad = 165 if a < 100 else 115
        ax_c.text(-max(e, ero_r[i]) - e_pad, i, e_lbl,
                  ha="right", va="center", fontsize=6.0, color=MS["EROSION"], fontweight="bold", linespacing=0.95)
        ax_c.text(max(a, acc_r[i]) + a_pad, i, a_lbl,
                  ha="left", va="center", fontsize=6.0, color=MS["ACCRETION"], fontweight="bold", linespacing=0.95)

    ax_c.set_yticks(y)
    ax_c.set_yticklabels([short[r] for r in order], fontsize=6.5)
    ax_c.set_xlim(-2520, 2150)
    ax_c.set_xlabel("1996–2025 area change (km²; LoD = 35.3 m)*", fontsize=6.9)
    ax_c.grid(axis="x", linestyle=":", alpha=0.5)
    ax_c.set_axisbelow(True)
    ax_c.tick_params(axis="x", labelsize=6.3)
    ax_c.legend(
        loc="upper center", bbox_to_anchor=(0.48, -0.22),
        ncol=2, fontsize=6.0, frameon=True, borderpad=0.22, handlelength=1.2, columnspacing=0.9,
    )
    ax_c.set_title("(c) LoD-Filtered 30-Year Budget*", fontsize=7.8, pad=5)

    # --- Panel (d): 5 Physical Landmarks (3.4-8.9 km adj./u/s/d/s reaches) ---
    ax_d = fig.add_subplot(gs[1, 1])
    lm_labels = {
        "Guwahati_Pandu_Narrows":    "Guwahati narrows\n(R3, 4.2 km d/s)",
        "Bogibeel_Bridge":           "Bogibeel Bridge\n(R3, 3.7 km u/s)",
        "Majuli_Island_Reach":       "Majuli Island\n(R3, 3.4 km adj.)",
        "Jamuna_Bangabandhu_Bridge": "Jamuna Bridge\n(R4, 7.3 km u/s)",
        "Dibrugarh_Bank_Protection": "Dibrugarh\n(R3, 8.9 km u/s)",
    }
    lm_s = lm.sort_values("Width_30yr_Median_m", ascending=True).reset_index(drop=True)
    yd = np.arange(len(lm_s))
    rcols = [REACH_MS[r] for r in lm_s["Reach_ID"]]
    ax_d.barh(yd, lm_s["Width_30yr_Median_m"], color=rcols, alpha=0.82, edgecolor=fs.COLORS["text"], lw=0.45, height=0.58)
    ax_d.errorbar(
        lm_s["Width_30yr_Median_m"], yd,
        xerr=lm_s["Width_30yr_Std_m"],
        fmt="none", ecolor=fs.COLORS["text"], elinewidth=1.0, capsize=2.8, zorder=5,
    )
    for i, row in lm_s.iterrows():
        x_txt = row["Width_30yr_Median_m"] + row["Width_30yr_Std_m"] + 190
        ax_d.text(x_txt, i, f"σ={row['Centerline_30yr_Std_m']:,.0f} m\nCL", va="center", ha="left",
                  fontsize=6.0, color=fs.COLORS["text"], linespacing=0.95)
    ax_d.set_yticks(yd)
    ax_d.set_yticklabels([lm_labels.get(k, k) for k in lm_s["Landmark"]], fontsize=6.0)
    ax_d.set_xlim(0, 14100)
    ax_d.set_xlabel("30-yr median wetted width ± 1 SD (m)", fontsize=6.9)
    ax_d.grid(axis="x", linestyle=":", alpha=0.5)
    ax_d.set_axisbelow(True)
    ax_d.tick_params(axis="x", labelsize=6.3)
    reach_leg = [
        Patch(facecolor=REACH_MS["R3_Assam_Valley"], edgecolor=fs.COLORS["text"], lw=0.4, label="R3: Assam"),
        Patch(facecolor=REACH_MS["R4_Bangladesh_Jamuna"], edgecolor=fs.COLORS["text"], lw=0.4, label="R4: Jamuna"),
    ]
    ax_d.legend(handles=reach_leg, loc="lower right", fontsize=6.0, frameon=True, borderpad=0.20, handlelength=1.1)
    ax_d.set_title("(d) Landmarks (3.4–8.9 km Offset Windows)*", fontsize=7.6, pad=5)

    fig.suptitle(
        "Brahmaputra 30-Year Planform Evolution, Stage Reversals & Landmark Controls (1996–2025)",
        fontsize=8.9, fontweight="bold", y=0.99,
    )
    fig.text(
        0.5, -0.055,
        "*Panel (c): circular-disk LoD = 35.33 m bars (Table 2); (◇ / |) mark raw unfiltered budgets, with (−Δ) = area trimmed by LoD opening.\n"
        "Panel (d): u/s = upstream, adj. = adjacent, d/s = downstream of named structure; σ = 30-yr centerline SD. Shaded bands in (a,b) = reversal triplets.",
        ha="center", va="top", fontsize=6.0, color=fs.COLORS["text_muted"],
    )

    adjusted = fs.enforce_print_font_floor(fig, target_width_in=fs.AGU_FULL_WIDTH_IN, min_pt=6.0)
    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved Fig 2.3 ({adjusted} text artists floored): {[str(p) for p in written]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--v3-dir", type=Path, default=None, help="analysis_v3 dir (or analysis_v1 dir for live epochs).")
    parser.add_argument("--landmarks-csv", type=Path, default=None, help="Optional e5_brahmaputra_landmarks.csv.")
    parser.add_argument("--use-table2-lod", action="store_true", help="Force Table 2 Panel A LoD-35.33 m budgets.")
    parser.add_argument(
        "--out-stem", type=Path,
        default=REPO_ROOT / "papers" / "figures" / "article2" / "fig2_3_planform_budgets_and_landmarks",
    )
    args = parser.parse_args()
    data_dir = args.v3_dir or (DEFAULT_V3 if DEFAULT_V3.exists() else DEFAULT_V1)
    if not data_dir.exists():
        raise FileNotFoundError(f"Neither analysis_v3 nor analysis_v1 directory found ({data_dir}).")
    build_figure(data_dir, args.landmarks_csv, args.out_stem, use_table2_lod=args.use_table2_lod)


if __name__ == "__main__":
    main()
