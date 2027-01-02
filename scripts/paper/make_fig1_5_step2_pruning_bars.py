"""Generate Article 1 Figure 5: Cross-River Step 1 -> Step 2 Polygon Pruning (fig1_5_step2_pruning_bars).

Split cleanly out of legacy Fig. 2(f) per blueprint_article1_ems.md.
Uses real vector counts from outputs/global_v1/ (explicitly labeled broad-window
20 m baseline per blueprint pre-draft gate). Highlights Brahmaputra in river teal
(NOT defect_flag red!) and displays exact removed counts alongside percentages.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

import fiona
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "paper"))
import fig_style as fs  # noqa: E402

MS = fs.MASTER_SYMBOLOGY
FP = fs.FLOWCHART_PALETTE


def _count_features(gpkg: Path, layer: str) -> int:
    with fiona.open(str(gpkg), layer=layer) as src:
        return len(src)


def build_figure(global_dir: Path, out_stem: Path, focal_river: str = "brahmaputra") -> None:
    fs.apply_style("ems", base_fontsize=7.8, min_fontsize=6.0)

    rows = []
    for rdir in sorted(p for p in global_dir.iterdir() if p.is_dir()):
        gpkgs = sorted((rdir / "2022").glob("*.gpkg"))
        if not gpkgs:
            continue
        gp = gpkgs[0]
        layers = fiona.listlayers(str(gp))
        s1_name = "step01_raw_water" if "step01_raw_water" in layers else "Step1_Raw_Water_Polygons"
        s2_name = "step02_reach_filter" if "step02_reach_filter" in layers else "Step2_Reach_Span_Filtered"
        if s1_name not in layers or s2_name not in layers:
            continue
        n1 = _count_features(gp, s1_name)
        n2 = _count_features(gp, s2_name)
        removed = max(n1 - n2, 0)
        pct = 100.0 * removed / max(n1, 1)
        rows.append((rdir.name.capitalize(), rdir.name.lower(), n1, n2, removed, pct))

    if not rows:
        raise FileNotFoundError(f"No Step 1/2 layers found under {global_dir}")

    df = pd.DataFrame(rows, columns=["river", "river_id", "n_s1", "n_s2", "removed", "pct_removed"])
    df = df.sort_values("pct_removed", ascending=True).reset_index(drop=True)

    fig, ax = plt.subplots(figsize=(fs.EMS_1_5_COL_IN, 3.65))
    y = np.arange(len(df))
    colors = [
        MS["CONFIG_BR"] if rid == focal_river.lower() else MS["DELTA_KEPT"]
        for rid in df["river_id"]
    ]
    edge_cols = [
        MS["CENTERLINE"] if rid == focal_river.lower() else MS["CONFIG_BW"]
        for rid in df["river_id"]
    ]
    bars = ax.barh(y, df["pct_removed"], color=colors, edgecolor=edge_cols, lw=0.65, height=0.66, zorder=3)
    for bar, rid in zip(bars, df["river_id"]):
        if rid == focal_river.lower():
            bar.set_hatch("/")

    # Highlight focal river label slightly
    ax.set_yticks(y)
    ytick_labels = [
        f"{r} (focal)" if rid == focal_river.lower() else r
        for r, rid in zip(df["river"], df["river_id"])
    ]
    ax.set_yticklabels(ytick_labels, fontsize=7.0)
    for lbl, rid in zip(ax.get_yticklabels(), df["river_id"]):
        if rid == focal_river.lower():
            lbl.set_fontweight("bold")
            lbl.set_color(MS["CONFIG_BR"])

    # Exact percentage + removed/total count annotations
    for bar, (_, row) in zip(bars, df.iterrows()):
        w = float(bar.get_width())
        is_focal = row["river_id"] == focal_river.lower()
        ax.text(
            w + 1.2,
            bar.get_y() + bar.get_height() * 0.5,
            f"{row['pct_removed']:.1f}%  ({int(row['removed']):,} / {int(row['n_s1']):,})",
            va="center",
            ha="left",
            fontsize=6.1,
            fontweight="bold" if is_focal else "normal",
            color=FP["deep_channel"] if is_focal else fs.COLORS["text"],
            bbox=dict(boxstyle="square,pad=0.06", facecolor="white", edgecolor="none", alpha=0.93),
            zorder=6,
        )

    med_pct = float(df["pct_removed"].median())
    ax.axvline(med_pct, color=MS["DELTA_REMOVED"], ls="--", lw=1.0, zorder=2)
    ax.text(
        med_pct, len(df) - 0.35, f"Median: {med_pct:.1f}%",
        ha="center", va="bottom", fontsize=6.1, fontweight="bold",
        color=MS["DELTA_REMOVED_EDGE"],
        bbox=dict(boxstyle="round,pad=0.14", facecolor="white", edgecolor=MS["DELTA_REMOVED"], lw=0.55),
    )

    ax.set_xlim(0, 130)
    ax.set_xticks([0, 20, 40, 60, 80, 100])
    ax.set_ylim(-0.65, len(df) + 0.25)
    ax.set_xlabel("Off-channel polygons removed in Step 2 (% of Step 1 count)", fontsize=7.5)
    ax.grid(axis="x", linestyle=":", alpha=0.55, zorder=0)
    ax.set_axisbelow(True)
    ax.set_title(
        "Step 1 → Step 2 Off-Channel Pond Pruning (Broad-Window 20 m Baseline)",
        fontsize=8.3,
        fontweight="bold",
        pad=18,
        color=FP["deep_channel"],
    )
    ax.text(
        0.5, 1.045,
        "Labels show % removed  (polygons dropped / Step 1 raw water count)  ·  "
        "Focal river highlighted (petrol teal hatch)",
        transform=ax.transAxes,
        ha="center", va="bottom", fontsize=6.0, color=FP["valley_slate"],
    )

    n_adj = fs.enforce_print_font_floor(fig, target_width_in=fs.EMS_1_5_COL_IN, min_pt=6.0)
    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved Fig 5 Step 2 Pruning Bars (font-floor adjusted={n_adj}): {[str(p) for p in written]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--global-dir", type=Path, default=REPO_ROOT / "outputs" / "global_v1")
    parser.add_argument(
        "--out-stem",
        type=Path,
        default=REPO_ROOT / "papers" / "figures" / "article1" / "fig1_5_step2_pruning_bars",
    )
    parser.add_argument("--focal-river", type=str, default="brahmaputra")
    args = parser.parse_args()
    build_figure(args.global_dir, args.out_stem, focal_river=args.focal_river)


if __name__ == "__main__":
    main()
