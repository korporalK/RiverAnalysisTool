"""Generate Article 2 Methodology & Decision-Flow Diagram (fig2_methodology_workflow).

Clean 4-swimlane vector flowchart using unified fig_style.py Okabe-Ito palette,
rounded process cards, true rotated diamond decision nodes with Yes/No badges,
exact orthogonal connectors, and TrueType PDF + 600-DPI PNG output.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Polygon

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "paper"))
import fig_style as fs  # noqa: E402

LANES = {
    "l1": {"bg": "#EEF4F9", "edge": "#0072B2", "hdr": "#005587"},
    "l2": {"bg": "#EEF6F4", "edge": "#009E73", "hdr": "#006D4F"},
    "l3": {"bg": "#FAF3EC", "edge": "#D55E00", "hdr": "#9C4500"},
    "l4": {"bg": "#F4F0F7", "edge": "#6A3D9A", "hdr": "#4A235A"},
}
YES_COL = "#007D5B"
NO_COL = "#B83227"
WARN_COL = "#B35806"
ARROW_COL = "#334155"


def _lane(ax, y0: float, y1: float, label: str, pal: dict) -> None:
    ax.add_patch(FancyBboxPatch(
        (1.0, y0), 98.0, y1 - y0,
        boxstyle="round,pad=0.0,rounding_size=1.2",
        facecolor=pal["bg"], edgecolor=pal["edge"], linewidth=0.75, alpha=0.92, zorder=0,
    ))
    ax.add_patch(FancyBboxPatch(
        (1.0, y0), 3.3, y1 - y0,
        boxstyle="round,pad=0.0,rounding_size=0.9",
        facecolor=pal["hdr"], edgecolor="none", zorder=1,
    ))
    ax.text(
        2.65, 0.5 * (y0 + y1), label,
        rotation=90, ha="center", va="center",
        fontsize=4.25, fontweight="bold", color="white", zorder=2,
    )


def _card(
    ax, x: float, y: float, w: float, h: float,
    title: str, body: str = "", edge: str = "#334155", fc: str = "white",
    title_fs: float = 5.2, body_fs: float = 4.2, lw: float = 0.8,
    accent: bool = False, title_color: str = "#111827",
) -> None:
    ax.add_patch(FancyBboxPatch(
        (x + 0.28, y - 0.28), w, h,
        boxstyle="round,pad=0.0,rounding_size=0.75",
        facecolor="#0F172A", edgecolor="none", alpha=0.07, zorder=2,
    ))
    ax.add_patch(FancyBboxPatch(
        (x, y), w, h,
        boxstyle="round,pad=0.0,rounding_size=0.75",
        facecolor=fc, edgecolor=edge, linewidth=lw, zorder=3,
    ))
    if accent:
        ax.add_patch(FancyBboxPatch(
            (x, y + 0.3), 0.72, h - 0.6,
            boxstyle="round,pad=0.0,rounding_size=0.3",
            facecolor=edge, edgecolor="none", zorder=4,
        ))
    cx = x + 0.5 * w + (0.28 if accent else 0.0)
    if body:
        ax.text(cx, y + 0.68 * h, title, ha="center", va="center",
                fontsize=title_fs, fontweight="bold", color=title_color, zorder=5)
        ax.text(cx, y + 0.30 * h, body, ha="center", va="center",
                fontsize=body_fs, color="#334155", linespacing=1.18, zorder=5)
    else:
        ax.text(cx, y + 0.50 * h, title, ha="center", va="center",
                fontsize=title_fs, fontweight="bold", color=title_color, zorder=5)


def _diamond(
    ax, cx: float, cy: float, rx: float, ry: float, text: str,
    edge: str = "#0072B2", fc: str = "#FFFFFF", fs_pt: float = 4.25,
) -> None:
    ax.add_patch(Polygon(
        [(cx + 0.28, cy + ry - 0.28), (cx + rx + 0.28, cy - 0.28),
         (cx + 0.28, cy - ry - 0.28), (cx - rx + 0.28, cy - 0.28)],
        closed=True, facecolor="#0F172A", edgecolor="none", alpha=0.07, zorder=2,
    ))
    ax.add_patch(Polygon(
        [(cx, cy + ry), (cx + rx, cy), (cx, cy - ry), (cx - rx, cy)],
        closed=True, facecolor=fc, edgecolor=edge, linewidth=0.95, zorder=4,
    ))
    ax.text(cx, cy, text, ha="center", va="center",
            fontsize=fs_pt, fontweight="bold", color="#111827", linespacing=1.12, zorder=5)


def _badge(ax, x: float, y: float, label: str, col: str) -> None:
    ax.text(
        x, y, label, ha="center", va="center", fontsize=4.0, fontweight="bold",
        color="white", zorder=8,
        bbox=dict(boxstyle="round,pad=0.17", facecolor=col, edgecolor="white", linewidth=0.45),
    )


def _arrow(ax, p0: tuple[float, float], p1: tuple[float, float], col: str = ARROW_COL, lw: float = 0.85, ls: str = "-") -> None:
    ax.add_patch(FancyArrowPatch(
        p0, p1,
        arrowstyle="-|>,head_length=3.3,head_width=2.0",
        linewidth=lw, linestyle=ls, color=col,
        shrinkA=0, shrinkB=0, zorder=6,
    ))


def _ortho(ax, pts: list[tuple[float, float]], col: str = ARROW_COL, lw: float = 0.85, ls: str = "-") -> None:
    xs, ys = [p[0] for p in pts[:-1]], [p[1] for p in pts[:-1]]
    ax.plot(xs, ys, color=col, lw=lw, ls=ls, solid_capstyle="round", solid_joinstyle="round", zorder=5)
    _arrow(ax, pts[-2], pts[-1], col=col, lw=lw, ls=ls)


def build_figure(out_stem: Path) -> None:
    fs.apply_style("agu", base_fontsize=8.0)

    fig, ax = plt.subplots(figsize=(7.2, 5.4))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 75)
    ax.set_aspect("equal")
    ax.axis("off")

    ax.text(
        50, 72.4,
        "Brahmaputra 30-Year Change Detection, Diagnostics & Forecasting Workflow",
        ha="center", va="center", fontsize=8.5, fontweight="bold", color="#0F172A",
    )

    # =========================================================================
    # LANE 1: Multi-Decadal Archive & Geometry
    # =========================================================================
    p1 = LANES["l1"]
    _lane(ax, 56.8, 69.4, "ARCHIVE & CRS", p1)
    _card(ax, 6.0, 58.8, 22.0, 8.6, "30 Optical Epochs (1996–2025)",
          "Landsat 5/7/8 (30 m, 1996–2016)\nSentinel-2 L2A (20 m, 2017–2025)\nannual dry-season banklines", edge=p1["edge"], accent=True, title_fs=4.4, body_fs=4.1)
    _card(ax, 30.8, 58.8, 20.4, 8.6, "4 Geomorphic Reaches",
          "R1 Yarlung · R2 Gorge\nR3 Assam · R4 Jamuna\n(3,262 km total corridor)", edge=p1["edge"], accent=True)
    _card(ax, 54.0, 58.8, 21.4, 8.6, "Orthogonal Transects",
          "14,701 rays at 200 m spacing\nLB / RB / CL intersections\n(official L-bank sign flip)", edge=p1["edge"], accent=True)
    _card(ax, 78.2, 58.8, 19.0, 8.6, "Ellipsoidal Scale k_A",
          "Scale_Correction_k\n+0.447% → +0.0002%\ngeodesic area parity", edge=p1["edge"], accent=True)

    _arrow(ax, (28.0, 63.1), (30.8, 63.1))
    _arrow(ax, (51.2, 63.1), (54.0, 63.1))
    _arrow(ax, (75.4, 63.1), (78.2, 63.1))

    # Drop gutter L1 -> L2
    _ortho(ax, [(87.7, 58.8), (87.7, 55.2), (16.4, 55.2), (16.4, 53.0)], col=p1["hdr"], lw=0.95)

    # =========================================================================
    # LANE 2: Kinematics, Mass-Balance & Diagnostics (3 parallel tracks)
    # =========================================================================
    p2 = LANES["l2"]
    _lane(ax, 36.2, 53.6, "CHANGE & DIAGNOSTICS", p2)

    # Split bus at left of Lane 2
    ax.plot([16.4, 7.2, 7.2], [53.0, 53.0, 39.2], color=p2["hdr"], lw=0.85, zorder=5)
    _arrow(ax, (7.2, 49.0), (8.6, 49.0), col=p2["hdr"], lw=0.8)
    _arrow(ax, (7.2, 43.7), (9.4, 43.7), col=p2["hdr"], lw=0.8)
    _arrow(ax, (7.2, 39.0), (9.4, 39.0), col=p2["hdr"], lw=0.8)

    # Track 1 (top): LoD_95 decision diamond
    _diamond(ax, 19.6, 48.8, 10.6, 3.4, "|Δd| > LoD_95?\n(27.7 / 35.3 / 41.6 m)", edge=p2["edge"], fs_pt=4.0)
    _card(ax, 36.0, 46.7, 22.8, 4.2, "Fluvial Regime Class",
          "Erosion · accretion · migration · stable", edge=YES_COL, title_fs=4.75, body_fs=4.0)
    _arrow(ax, (30.2, 48.8), (36.0, 48.8), col=YES_COL, lw=0.8)
    _badge(ax, 33.1, 50.4, "Yes", YES_COL)

    _card(ax, 63.4, 46.7, 20.6, 4.2, "Stable / Below LoD",
          "Within sensor-pair noise floor", edge=NO_COL, fc="#FDF2F2", title_fs=4.75, body_fs=3.95, title_color=NO_COL, lw=0.7)
    _ortho(ax, [(19.6, 52.2), (73.7, 52.2), (73.7, 50.9)], col=NO_COL, lw=0.7, ls="--")
    _badge(ax, 46.6, 52.2, "No", NO_COL)

    # Track 2 (middle): Polygon Mass-Balance (full aligned width -> w=74.4!)
    _card(ax, 9.6, 41.7, 74.4, 3.8, "Polygon Mass-Balance  ·  Round-Disk LoD Opening (join_style = 1)  ·  Local-Ray Braiding Intensity",
          "Erosion, accretion, turnover & reversal triplets (R_ov)  |  Restored BI: R2 1.04 < R1 1.08 < R3 1.44 < R4 2.20", edge=p2["edge"], accent=True, title_fs=4.5, body_fs=4.0)

    # Track 3 (bottom): Diagnostics & Trend Tests (full aligned width -> w=74.4!)
    _card(ax, 9.6, 37.1, 74.4, 3.6, "Diagnostics & Statistics  ·  QA Flags  ·  Same-Window L8/S2  ·  2010 Bleed Check",
          "QA_CROSS_BANK / QA_OBLIQUE  |  MMK · Pettitt · Getis-Ord Gi* · FDR (Bartlett N_eff)", edge=p2["edge"], accent=True, title_fs=4.5, body_fs=4.0)

    # Right merge collector card
    _card(ax, 86.2, 37.2, 11.2, 14.0, "Verified\nTime Series\n& QA Table",
          "Clean panels\nfor coupled\nforecasting\n(R1–R4)", edge=p2["hdr"], fc="#DFF0EB", lw=0.95, title_fs=4.5, body_fs=3.85, title_color=p2["hdr"])
    _ortho(ax, [(58.8, 48.8), (61.1, 48.8), (61.1, 46.0), (86.2, 46.0)], col=p2["hdr"], lw=0.72)
    _arrow(ax, (84.0, 48.8), (86.2, 48.8), col=NO_COL, lw=0.68, ls="--")
    _arrow(ax, (84.0, 43.6), (86.2, 43.6), col=p2["hdr"], lw=0.75)
    _arrow(ax, (84.0, 38.9), (86.2, 38.9), col=p2["hdr"], lw=0.75)

    # Drop gutter L2 -> L3
    _ortho(ax, [(91.8, 37.2), (91.8, 34.8), (15.2, 34.8), (15.2, 31.2)], col=p2["hdr"], lw=0.95)

    # =========================================================================
    # LANE 3: Coupled Forecasting & Conformal Calibration
    # =========================================================================
    p3 = LANES["l3"]
    _lane(ax, 18.6, 33.8, "FORECAST & CV", p3)

    _card(ax, 6.0, 22.0, 18.4, 9.2, "Coupled Targets",
          "Centerline C ± W/2 (log W)\n10 models: KF (6r/dt²),\nRidge, RF, MLP,\nHistGBR & CQR", edge=p3["edge"], accent=True, body_fs=4.1)
    _card(ax, 27.6, 22.0, 19.6, 9.2, "Causal Split & CV",
          "t1 ≥ t_cut = 2016 (0 overlap)\nHoldout (2024→25) +\nSpatial, Rolling &\nST-Block CV + 5–10 yr", edge=p3["edge"], accent=True, body_fs=4.1)
    _arrow(ax, (24.4, 26.6), (27.6, 26.6))

    _diamond(ax, 59.0, 26.6, 9.0, 4.9, "Holdout SS_zero ≤ 0\nOR\nST-Block CV ≤ 0?", edge=p3["edge"], fs_pt=4.05)
    _arrow(ax, (47.2, 26.6), (50.0, 26.6))

    _card(ax, 73.2, 27.2, 24.0, 5.2, "Zero-Change Persistence (R2, R4)",
          "Fallback triggered: 0 m mean shift\n(avoids extrapolating jitter or bleed)", edge=WARN_COL, fc="#FEF3E2", title_fs=4.75, body_fs=3.95, title_color=WARN_COL, lw=0.95)
    _card(ax, 73.2, 20.6, 24.0, 5.0, "CQR Point Shift (R1, R3)",
          "Retained positive-CV mean shift\n(R1 Yarlung, R3 Assam Valley)", edge=YES_COL, fc="#EBF7F3", title_fs=4.75, body_fs=3.95, title_color=YES_COL, lw=0.85)

    _ortho(ax, [(68.0, 26.6), (70.2, 26.6), (70.2, 29.8), (73.2, 29.8)], col=WARN_COL, lw=0.85)
    _badge(ax, 70.0, 31.3, "Yes", WARN_COL)
    _ortho(ax, [(59.0, 21.7), (59.0, 20.0), (70.2, 20.0), (70.2, 23.1), (73.2, 23.1)], col=YES_COL, lw=0.8, ls="--")
    _badge(ax, 64.6, 20.0, "No", YES_COL)

    # Drop gutter L3 -> L4
    _ortho(ax, [(97.2, 29.8), (98.2, 29.8), (98.2, 17.2), (16.4, 17.2), (16.4, 13.6)], col=p3["hdr"], lw=0.85)
    _plot_merge_x = 85.2
    ax.plot([97.2, 98.2], [23.1, 23.1], color=p3["hdr"], lw=0.85, zorder=5)
    ax.plot([98.2, 98.2], [23.1, 29.8], color=p3["hdr"], lw=0.85, zorder=5)

    # =========================================================================
    # LANE 4: Uncertainty Envelopes & Outputs
    # =========================================================================
    p4 = LANES["l4"]
    _lane(ax, 1.8, 16.0, "CALIB. & OUTPUTS", p4)

    _card(ax, 6.0, 4.4, 21.0, 9.2, "Monotonic OOS CQR",
          "Observed-Span Indicative\n(≤ 2050, isotonic Buf_95)\nR1–R4: 174–4,011 m\n(2075/2100 excluded)", edge=p4["edge"], accent=True, body_fs=4.1)
    _card(ax, 29.8, 4.4, 20.6, 9.2, "Calibration vs. Null",
          "CQR vs. Empirical Null\nWinkler95: −12% to −46%\nCov_68: 67.8–68.1%\nCov_95: 94.3–94.9%", edge=p4["edge"], accent=True, body_fs=4.1)
    _card(ax, 53.2, 4.4, 20.6, 9.2, "Sensitivity Checks",
          "5–10 yr SS_zero horizons\n2010-excluded R4 CQR:\nCov_95 −0.75 pp,\nBuf_95 RMS −6.5%", edge=p4["edge"], accent=True, body_fs=4.1)
    _card(ax, 76.6, 4.0, 20.6, 10.0, "Archival Outputs",
          "Bankline, CL & regime\nGeoPackages · planform\nbudgets · indicative\nnon-setback corridors", edge=p4["hdr"], fc="#E9E0F2", lw=1.15, title_fs=5.05, body_fs=4.05, title_color=p4["hdr"])

    _arrow(ax, (27.0, 9.0), (29.8, 9.0), col=p4["hdr"], lw=0.85)
    _arrow(ax, (50.4, 9.0), (53.2, 9.0), col=p4["hdr"], lw=0.85)
    _arrow(ax, (73.8, 9.0), (76.6, 9.0), col=p4["hdr"], lw=0.9)

    ax.text(
        50, 0.55,
        "Diamonds = decision gates (Yes/No badges)   |   Un-normalized annual optical-archive limits; indicative corridors are screening envelopes, not setbacks or flood lines",
        ha="center", va="center", fontsize=4.15, color="#475569",
    )

    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved Fig 2 Workflow: {[str(p) for p in written]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--out-stem", type=Path,
        default=REPO_ROOT / "papers" / "figures" / "article2" / "fig2_methodology_workflow",
    )
    args = parser.parse_args()
    build_figure(args.out_stem)


if __name__ == "__main__":
    main()