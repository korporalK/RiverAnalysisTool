"""Generate Article 1 Figure 1: River-Themed Extraction Pipeline Flowchart (fig1_methodology_workflow).

Canonical sequence matching blueprint_article1_ems.md Section 2:
- Phase 1: Optical Conditioning & Water Masking (Stages 1-3)
  * Explicit 50 km overlapping tile stitching step
  * Corrected early-stop loop: composite FIRST, then check Cov > 99% & n >= 2
  * Conditional HLS Landsat 8/9 infill when missingness >= 0.5%
- Phase 2: Polygon-First Topology Reconstruction (Steps 1-10, zero Step4b or a/b/c tags)
  * Step 4 (HAND terrain barrier) explicitly marked opt-in with dashed border
  * Step 8 Terminal Trim, Step 9 Hybrid Loop Pruning, Step 10 Smooth/Snap/Clean
- Mega-Corridor Post-Step (>1,000 km valley-following chunk splice & spur guard)

Embeds custom colorblind-safe vector icons from fig_style.py (FLOWCHART_PALETTE) and
enforces the >= 6.0 pt print font floor at EMS double-column width (7.48 in).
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

FP = fs.FLOWCHART_PALETTE
YES_COL = FP["ok_forest"]     # "#1F7A63" (solid green)
NO_COL = FP["oxbow_coral"]    # "#D95D39" (dashed coral-vermilion)
ARROW_COL = FP["deep_channel"]

# Swimlane palettes harmonized with FLOWCHART_PALETTE
LANES = {
    "p1a": {"bg": "#EBF6F7", "edge": FP["river_teal"], "hdr": FP["deep_channel"]},
    "p1b": {"bg": "#EEF7F5", "edge": FP["ok_forest"], "hdr": "#155948"},
    "p2":  {"bg": "#FCF4E6", "edge": FP["sandbar_amber"], "hdr": "#996515"},
    "p3":  {"bg": "#EFF3F6", "edge": FP["valley_slate"], "hdr": "#1E293B"},
}

# Coordinate box sized proportionally to EMS double column (7.48 in x 6.18 in)
FIG_W_IN = fs.EMS_DOUBLE_COL_IN  # 7.48 in
FIG_H_IN = 6.18
WORLD_W = 112.0
WORLD_H = WORLD_W * (FIG_H_IN / FIG_W_IN)  # ~92.54


def _lane(ax, y0: float, y1: float, label: str, pal: dict) -> None:
    rect = FancyBboxPatch(
        (0.8, y0), WORLD_W - 1.6, y1 - y0,
        boxstyle="round,pad=0.0,rounding_size=1.3",
        facecolor=pal["bg"], edgecolor=pal["edge"], linewidth=0.85, alpha=0.95, zorder=0,
    )
    ax.add_patch(rect)
    tab = FancyBboxPatch(
        (0.8, y0), 4.0, y1 - y0,
        boxstyle="round,pad=0.0,rounding_size=1.0",
        facecolor=pal["hdr"], edgecolor="none", zorder=1,
    )
    ax.add_patch(tab)
    ax.text(
        2.8, 0.5 * (y0 + y1), label,
        rotation=90, ha="center", va="center",
        fontsize=6.2, fontweight="bold", color="white", zorder=2,
    )


def _card(
    ax,
    x: float,
    y: float,
    w: float,
    h: float,
    title: str,
    body: str = "",
    edge: str = "#0D4F6C",
    fc: str = "white",
    title_fs: float = 6.3,
    body_fs: float = 6.0,
    lw: float = 0.85,
    ls: str = "-",
    icon: str | None = None,
    icon_size: float | None = None,
    title_color: str = "#0F172A",
    body_color: str = "#334155",
    badge_text: str | None = None,
) -> None:
    # Soft drop shadow
    ax.add_patch(FancyBboxPatch(
        (x + 0.30, y - 0.30), w, h,
        boxstyle="round,pad=0.0,rounding_size=0.85",
        facecolor="#0F172A", edgecolor="none", alpha=0.06, zorder=2,
    ))
    ax.add_patch(FancyBboxPatch(
        (x, y), w, h,
        boxstyle="round,pad=0.0,rounding_size=0.85",
        facecolor=fc, edgecolor=edge, linewidth=lw, linestyle=ls, zorder=3,
    ))
    # Subtle left accent bar on solid standard cards
    if ls == "-" and fc == "white":
        ax.add_patch(FancyBboxPatch(
            (x, y + 0.35), 0.72, h - 0.70,
            boxstyle="round,pad=0.0,rounding_size=0.3",
            facecolor=edge, edgecolor="none", zorder=4,
        ))
    # Optional embedded river-themed vector icon
    left_pad = 0.9 if (ls == "-" and fc == "white") else 0.5
    if icon is not None:
        sz = icon_size if icon_size is not None else min(h - 1.5, 4.7)
        ix = x + left_pad + 0.35
        iy = y + 0.5 * (h - sz)
        fs.FLOWCHART_ICONS[icon](ax, xy=(ix, iy), size=sz, zorder=5)
        text_x0 = ix + sz + 0.45
    else:
        text_x0 = x + left_pad
    text_x1 = x + w - 0.45
    cx = 0.5 * (text_x0 + text_x1)

    if body:
        ax.text(
            cx, y + (0.64 if badge_text else 0.70) * h, title,
            ha="center", va="center", fontsize=title_fs, fontweight="bold",
            color=title_color, linespacing=1.08, zorder=6,
        )
        ax.text(
            cx, y + (0.28 if badge_text else 0.31) * h, body,
            ha="center", va="center", fontsize=body_fs,
            color=body_color, linespacing=1.12, zorder=6,
        )
    else:
        ax.text(
            cx, y + 0.50 * h, title,
            ha="center", va="center", fontsize=title_fs, fontweight="bold",
            color=title_color, linespacing=1.1, zorder=6,
        )

    if badge_text:
        ax.text(
            x + w - 0.5, y + h + 0.35, badge_text,
            ha="right", va="center", fontsize=6.0, fontweight="bold",
            color=edge, zorder=7,
            bbox=dict(boxstyle="round,pad=0.14", facecolor=fc, edgecolor=edge, lw=0.65),
        )


def _diamond(
    ax,
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    text: str,
    edge: str = FP["river_teal"],
    fc: str = "#FFFFFF",
    fs_pt: float = 6.0,
) -> None:
    ax.add_patch(Polygon(
        [(cx + 0.28, cy + ry - 0.28), (cx + rx + 0.28, cy - 0.28),
         (cx + 0.28, cy - ry - 0.28), (cx - rx + 0.28, cy - 0.28)],
        closed=True, facecolor="#0F172A", edgecolor="none", alpha=0.06, zorder=2,
    ))
    ax.add_patch(Polygon(
        [(cx, cy + ry), (cx + rx, cy), (cx, cy - ry), (cx - rx, cy)],
        closed=True, facecolor=fc, edgecolor=edge, linewidth=1.05, zorder=4,
    ))
    ax.text(
        cx, cy, text, ha="center", va="center",
        fontsize=fs_pt, fontweight="bold", color="#0F172A", linespacing=1.08, zorder=6,
    )


def _badge(ax, x: float, y: float, label: str, col: str) -> None:
    ax.text(
        x, y, label, ha="center", va="center", fontsize=6.0, fontweight="bold",
        color="white", zorder=9,
        bbox=dict(boxstyle="round,pad=0.16", facecolor=col, edgecolor="white", lw=0.5),
    )


def _arrow(
    ax,
    p0: tuple[float, float],
    p1: tuple[float, float],
    col: str = ARROW_COL,
    lw: float = 0.95,
    ls: str = "-",
) -> None:
    ax.add_patch(FancyArrowPatch(
        p0, p1,
        arrowstyle="-|>,head_length=3.6,head_width=2.2",
        linewidth=lw, linestyle=ls, color=col,
        shrinkA=0, shrinkB=0, zorder=7,
    ))


def _ortho(
    ax,
    pts: list[tuple[float, float]],
    col: str = ARROW_COL,
    lw: float = 0.95,
    ls: str = "-",
) -> None:
    xs = [p[0] for p in pts[:-1]]
    ys = [p[1] for p in pts[:-1]]
    ax.plot(xs, ys, color=col, lw=lw, ls=ls, solid_capstyle="round", solid_joinstyle="round", zorder=6)
    _arrow(ax, pts[-2], pts[-1], col=col, lw=lw, ls=ls)


def build_figure(out_stem: Path) -> None:
    fs.apply_style("ems", base_fontsize=7.2, min_fontsize=6.0)

    fig, ax = plt.subplots(figsize=(FIG_W_IN, FIG_H_IN))
    fig.subplots_adjust(left=0.0, right=1.0, top=1.0, bottom=0.0)
    ax.set_xlim(0, WORLD_W)
    ax.set_ylim(0, WORLD_H)
    ax.set_aspect("equal")
    ax.axis("off")

    # Main Title
    ax.text(
        WORLD_W * 0.5, WORLD_H - 2.2,
        "RiverAnalysisTool: Two-Phase Optical-to-Bankline Extraction Workflow",
        ha="center", va="center", fontsize=10.2, fontweight="bold", color=FP["deep_channel"],
    )
    ax.text(
        WORLD_W * 0.5, WORLD_H - 4.8,
        "Phase 1: Optical Conditioning & Water Masking (Stages 1–3)   "
        "→   Phase 2: Polygon-First Topology (Steps 1–10)   "
        "→   Mega-Corridor Post-Step",
        ha="center", va="center", fontsize=6.4, color=FP["valley_slate"],
    )

    # =========================================================================
    # LANE 1 — Phase 1, Stage 1: Inputs, Tiling & Radiometric Conditioning
    # =========================================================================
    p1a = LANES["p1a"]
    _lane(ax, 70.6, 85.4, "PHASE 1 · STAGE 1", p1a)
    y1, h1 = 72.8, 10.6

    _card(
        ax, 6.2, y1, 20.6, h1,
        "Inputs & Guide",
        "Guide polyline\nSeason · opt. DEM\n& exclusion masks",
        edge=p1a["edge"], title_fs=6.5, body_fs=6.0,
    )
    _card(
        ax, 29.4, y1, 25.0, h1,
        "Stage 1: Tile & Snap",
        "50 km UTM tiles\n(5 km overlap)\nPB 04.00 BOA guard",
        edge=p1a["edge"], icon="satellite_grid", icon_size=4.8, title_fs=6.5, body_fs=6.0,
    )
    _card(
        ax, 57.0, y1, 25.0, h1,
        "Cloud & Season Filter",
        "S2 SCL & L8/9 QA\nmasking; rank scenes\nby valid corridor %",
        edge=p1a["edge"], icon="cloud_filter", icon_size=4.8, title_fs=6.5, body_fs=6.0,
    )
    _card(
        ax, 84.6, y1, 24.4, h1,
        "Grid Stitching",
        "Bilinear bands &\nnearest QA flags\non metric grid",
        edge=p1a["edge"], title_fs=6.5, body_fs=6.0,
    )
    _arrow(ax, (26.8, y1 + h1 * 0.5), (29.4, y1 + h1 * 0.5), col=p1a["hdr"])
    _arrow(ax, (54.4, y1 + h1 * 0.5), (57.0, y1 + h1 * 0.5), col=p1a["hdr"])
    _arrow(ax, (82.0, y1 + h1 * 0.5), (84.6, y1 + h1 * 0.5), col=p1a["hdr"])

    # Drop gutter L1 -> L2
    _ortho(ax, [(96.8, y1), (96.8, 69.1), (16.4, 69.1), (16.4, 64.9)], col=p1a["hdr"], lw=1.0)

    # =========================================================================
    # LANE 2 — Phase 1, Stages 2–3: Compositing, Infill & Water Masking
    # (FIXED: Composite FIRST, THEN check Cov > 99% & n >= 2!)
    # =========================================================================
    p1b = LANES["p1b"]
    _lane(ax, 46.5, 67.6, "STAGES 2–3", p1b)
    y2, h2 = 54.4, 10.5

    _card(
        ax, 6.2, y2, 20.4, h2,
        "Stage 2: Composite",
        "Chunked median\nstack (up to\n$K_{\\max}=5$ dates)",
        edge=p1b["edge"], title_fs=6.4, body_fs=6.0,
    )
    # Decision Gate 1 (AFTER compositing!)
    d1x, d1y = 37.8, y2 + h2 * 0.5
    _diamond(ax, d1x, d1y, 8.6, 5.2, "Cov > 99%\n& $n \\geq 2$?", edge=p1b["edge"], fs_pt=6.0)
    _arrow(ax, (26.6, d1y), (d1x - 8.6, d1y), col=p1b["hdr"])

    # Loop-back No branch (below composite & diamond)
    _card(
        ax, 12.2, 47.9, 25.0, 3.8,
        "Fetch next scene (if $n < K_{\\max}$)",
        edge=NO_COL, fc=FP["oxbow_light"], title_fs=6.0, title_color="#8B2E16", lw=0.75, ls="--",
    )
    _ortho(ax, [(d1x, d1y - 5.2), (d1x, 49.8), (37.2, 49.8)], col=NO_COL, lw=0.85, ls="--")
    _badge(ax, d1x + 2.8, 52.0, "No", NO_COL)
    _ortho(ax, [(12.2, 49.8), (8.6, 49.8), (8.6, y2)], col=NO_COL, lw=0.85, ls="--")

    # Decision Gate 2 (Missing >= 0.5%?)
    d2x, d2y = 57.6, y2 + h2 * 0.5
    _diamond(ax, d2x, d2y, 7.6, 5.0, "Missing\n$\\geq 0.5\\%$?", edge=p1b["edge"], fs_pt=6.0)
    _arrow(ax, (d1x + 8.6, d1y), (d2x - 7.6, d2y), col=YES_COL, lw=0.95)
    _badge(ax, 48.2, d1y + 1.85, "Yes", YES_COL)

    # HLS Landsat infill (Yes branch)
    _card(
        ax, 69.2, y2, 16.0, h2,
        "HLS Infill",
        "Harmonized\nL8/9 fills\ncloudy voids",
        edge=p1b["edge"], title_fs=6.3, body_fs=6.0,
    )
    _arrow(ax, (d2x + 7.6, d2y), (69.2, d2y), col=YES_COL, lw=0.95)
    _badge(ax, 67.2, d2y + 1.85, "Yes", YES_COL)

    # No bypass under HLS Infill
    _ortho(ax, [(d2x, d2y - 5.0), (d2x, 49.8), (94.0, 49.8), (94.0, y2)], col=NO_COL, lw=0.85, ls="--")
    _badge(ax, 61.8, 49.8, "No (skip)", NO_COL)

    # Stage 3: Water Mask (with Otsu histogram icon!)
    _card(
        ax, 87.6, y2, 21.4, h2,
        "Stage 3: Mask",
        "Seeded Otsu +\n$\\mathrm{AWEI}_{\\mathrm{sh}}^*$\nhysteresis",
        edge=p1b["edge"], icon="otsu_hist", icon_size=4.6, title_fs=6.3, body_fs=6.0,
    )
    _arrow(ax, (85.2, d2y), (87.6, d2y), col=p1b["hdr"])

    # Drop gutter L2 -> L3
    _ortho(ax, [(102.0, y2), (102.0, 45.0), (15.8, 45.0), (15.8, 42.3)], col=p1b["hdr"], lw=1.0)

    # =========================================================================
    # LANE 3 — Phase 2: Polygon-First Topology Reconstruction (Steps 1–10)
    # =========================================================================
    p2 = LANES["p2"]
    _lane(ax, 20.6, 43.9, "PHASE 2 · STEPS 1–10", p2)

    cw, ch, gap, x0 = 19.2, 9.0, 1.75, 6.2
    ya, yb = 33.3, 21.8

    row_a = [
        ("1. Vectorize", "Open $r(\\Delta x)$\n& dissolve", "river_polygon", "-", None),
        ("2. Reach Filter", "Drop isolated\nponds (span)", None, "-", None),
        ("3. Island Keep", "Fill $\\leq A_{\\max}$;\nkeep big bars", None, "-", None),
        ("4. HAND Barrier", "GLO-30 relief\n$\\Delta Z_{\\mathrm{thr}}$ ($\\lambda=5$)", "dem_hand", "--", "opt-in"),
        ("5. Cut & Weld", "Canals, braids\n& dam welds", "bridge_weld", "-", None),
    ]
    row_b = [
        ("6. Belt Closing", "Adaptive close\n& stub prune", None, "-", None),
        ("7. Voronoi Split", "Medial-axis\nLB / RB / CL", "voronoi_banks", "-", None),
        ("8. Terminal Trim", "Crop synthetic\nend caps", None, "-", None),
        ("9. Loop Prune", "Hybrid $\\xi,\\eta,$\n$\\rho_w, C$ rules", "loop_prune", "-", None),
        ("10. Final Clean", "Smooth, snap,\nspurs & clip", None, "-", None),
    ]

    for i, (t, b, ic, ls, bdg) in enumerate(row_a):
        xx = x0 + i * (cw + gap)
        _card(
            ax, xx, ya, cw, ch, t, b,
            edge=p2["edge"], icon=ic, icon_size=4.2 if ic else None,
            title_fs=6.15, body_fs=6.0, lw=0.85, ls=ls,
            fc="#FFFDF7" if ls == "--" else "white", badge_text=bdg,
        )
        if i < 4:
            _arrow(ax, (xx + cw, ya + ch * 0.5), (xx + cw + gap, ya + ch * 0.5), col=p2["hdr"], lw=0.85)

    # Gutter Step 5 -> Step 6 inside Lane 3
    x5_c = x0 + 4 * (cw + gap) + cw * 0.5
    x6_c = x0 + cw * 0.5
    _ortho(ax, [(x5_c, ya), (x5_c, 32.0), (x6_c, 32.0), (x6_c, yb + ch)], col=p2["hdr"], lw=0.85)

    for i, (t, b, ic, ls, bdg) in enumerate(row_b):
        xx = x0 + i * (cw + gap)
        _card(
            ax, xx, yb, cw, ch, t, b,
            edge=p2["edge"], icon=ic, icon_size=4.2 if ic else None,
            title_fs=6.15, body_fs=6.0, lw=0.85, ls=ls,
        )
        if i < 4:
            _arrow(ax, (xx + cw, yb + ch * 0.5), (xx + cw + gap, yb + ch * 0.5), col=p2["hdr"], lw=0.85)

    # Drop gutter L3 -> L4
    x10_c = x0 + 4 * (cw + gap) + cw * 0.5
    _ortho(ax, [(x10_c, yb), (x10_c, 19.2), (16.4, 19.2), (16.4, 16.0)], col=p2["hdr"], lw=1.0)

    # =========================================================================
    # LANE 4 — Mega-Corridor Post-Step, Uncertainty & Archival Outputs
    # =========================================================================
    p3 = LANES["p3"]
    _lane(ax, 3.0, 17.8, "SPLICE · OUTPUTS", p3)

    # Decision Gate 3: >1,000 km?
    d3x, d3y = 16.4, 10.6
    _diamond(ax, d3x, d3y, 8.6, 5.2, "Corridor\n> 1,000 km?", edge=p3["edge"], fs_pt=6.0)

    _card(
        ax, 29.8, 11.1, 22.8, 5.6,
        "Valley-Following Splice",
        "Geodesic join + spur guard",
        edge=p3["edge"], title_fs=6.15, body_fs=6.0,
    )
    _card(
        ax, 29.8, 4.2, 22.8, 4.6,
        "Single-Chunk Export",
        "No chunk splice needed",
        edge=p3["edge"], fc="#FFFFFF", title_fs=6.15, body_fs=6.0,
    )
    _ortho(ax, [(d3x + 8.6, d3y), (27.4, d3y), (27.4, 13.9), (29.8, 13.9)], col=YES_COL, lw=0.95)
    _badge(ax, 26.8, 15.2, "Yes", YES_COL)
    _ortho(ax, [(d3x, d3y - 5.2), (d3x, 6.2), (29.8, 6.2)], col=NO_COL, lw=0.85, ls="--")
    _badge(ax, 22.8, 5.0, "No", NO_COL)

    _card(
        ax, 55.6, 5.2, 16.2, 10.5,
        "Dates & Floor",
        "Median date,\nIQR (days) &\n$u_{\\mathrm{px}}$ floor",
        edge=p3["edge"], title_fs=6.25, body_fs=6.0,
    )
    _ortho(ax, [(52.6, 13.9), (54.1, 13.9), (54.1, 10.45), (55.6, 10.45)], col=p3["hdr"])
    _ortho(ax, [(52.6, 6.5), (54.1, 6.5), (54.1, 10.45)], col=p3["hdr"])

    _card(
        ax, 74.2, 5.0, 17.6, 11.0,
        "Archival Vectors",
        "Simple LB & RB\n(0 cross.), CL &\nisland polygons",
        edge=FP["deep_channel"], fc="#DCEDEF", lw=1.25,
        title_fs=6.35, body_fs=6.0, title_color=FP["deep_channel"],
    )
    _arrow(ax, (71.8, 10.45), (74.2, 10.45), col=FP["deep_channel"], lw=1.05)

    _card(
        ax, 94.0, 5.2, 15.0, 10.5,
        "Validation",
        "SWORD v17c\n& USGS\nADCP width",
        edge=p3["edge"], title_fs=6.25, body_fs=6.0,
    )
    _arrow(ax, (91.8, 10.45), (94.0, 10.45), col=p3["hdr"], lw=1.0)

    # Bottom Legend Key
    ax.text(
        WORLD_W * 0.5, 1.35,
        "Gates: solid green = Yes, dashed coral = No   ·   "
        "Dashed card = opt-in (Step 4)   ·   "
        "Shaded = archival output   ·   "
        "Step 10 = linear 10.1–10.5",
        ha="center", va="center", fontsize=6.0, color=FP["valley_slate"],
    )

    n_adj = fs.enforce_print_font_floor(fig, target_width_in=FIG_W_IN, min_pt=6.0)
    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved Fig 1 Workflow (font-floor adjusted={n_adj}): {[str(p) for p in written]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--out-stem", type=Path,
        default=REPO_ROOT / "papers" / "figures" / "article1" / "fig1_methodology_workflow",
    )
    args = parser.parse_args()
    build_figure(args.out_stem)


if __name__ == "__main__":
    main()
