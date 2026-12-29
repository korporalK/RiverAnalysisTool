"""Generate Article 1 Methodology & Decision-Flow Diagram (fig1_methodology_workflow).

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

# Harmonious Okabe-Ito-derived lane palette
LANES = {
    "l1": {"bg": "#EEF4F9", "edge": "#0072B2", "hdr": "#005587"},
    "l2": {"bg": "#EEF6F4", "edge": "#009E73", "hdr": "#006D4F"},
    "l3": {"bg": "#FAF3EC", "edge": "#D55E00", "hdr": "#9C4500"},
    "l4": {"bg": "#F4F0F7", "edge": "#6A3D9A", "hdr": "#4A235A"},
}
YES_COL = "#007D5B"
NO_COL = "#B83227"
ARROW_COL = "#334155"


def _lane(ax, y0: float, y1: float, label: str, pal: dict) -> None:
    rect = FancyBboxPatch(
        (1.0, y0), 98.0, y1 - y0,
        boxstyle="round,pad=0.0,rounding_size=1.2",
        facecolor=pal["bg"], edgecolor=pal["edge"], linewidth=0.75, alpha=0.92, zorder=0,
    )
    ax.add_patch(rect)
    tab = FancyBboxPatch(
        (1.0, y0), 3.3, y1 - y0,
        boxstyle="round,pad=0.0,rounding_size=0.9",
        facecolor=pal["hdr"], edgecolor="none", zorder=1,
    )
    ax.add_patch(tab)
    ax.text(
        2.65, 0.5 * (y0 + y1), label,
        rotation=90, ha="center", va="center",
        fontsize=4.35, fontweight="bold", color="white", zorder=2,
    )


def _card(
    ax, x: float, y: float, w: float, h: float,
    title: str, body: str = "", edge: str = "#334155", fc: str = "white",
    title_fs: float = 5.4, body_fs: float = 4.45, lw: float = 0.8,
    accent: bool = False, title_color: str = "#111827",
) -> None:
    # Subtle drop shadow
    sh = FancyBboxPatch(
        (x + 0.28, y - 0.28), w, h,
        boxstyle="round,pad=0.0,rounding_size=0.75",
        facecolor="#0F172A", edgecolor="none", alpha=0.07, zorder=2,
    )
    ax.add_patch(sh)
    box = FancyBboxPatch(
        (x, y), w, h,
        boxstyle="round,pad=0.0,rounding_size=0.75",
        facecolor=fc, edgecolor=edge, linewidth=lw, zorder=3,
    )
    ax.add_patch(box)
    if accent:
        bar = FancyBboxPatch(
            (x, y + 0.3), 0.72, h - 0.6,
            boxstyle="round,pad=0.0,rounding_size=0.3",
            facecolor=edge, edgecolor="none", zorder=4,
        )
        ax.add_patch(bar)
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
    edge: str = "#0072B2", fc: str = "#FFFFFF", fs_pt: float = 4.45,
) -> None:
    sh = Polygon(
        [(cx + 0.28, cy + ry - 0.28), (cx + rx + 0.28, cy - 0.28),
         (cx + 0.28, cy - ry - 0.28), (cx - rx + 0.28, cy - 0.28)],
        closed=True, facecolor="#0F172A", edgecolor="none", alpha=0.07, zorder=2,
    )
    ax.add_patch(sh)
    poly = Polygon(
        [(cx, cy + ry), (cx + rx, cy), (cx, cy - ry), (cx - rx, cy)],
        closed=True, facecolor=fc, edgecolor=edge, linewidth=0.95, zorder=4,
    )
    ax.add_patch(poly)
    ax.text(cx, cy, text, ha="center", va="center",
            fontsize=fs_pt, fontweight="bold", color="#111827", linespacing=1.12, zorder=5)


def _badge(ax, x: float, y: float, label: str, col: str) -> None:
    ax.text(
        x, y, label, ha="center", va="center", fontsize=4.15, fontweight="bold",
        color="white", zorder=8,
        bbox=dict(boxstyle="round,pad=0.18", facecolor=col, edgecolor="white", linewidth=0.45),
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
    fs.apply_style("ems", base_fontsize=8.0)

    fig, ax = plt.subplots(figsize=(7.2, 5.4))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 75)
    ax.set_aspect("equal")
    ax.axis("off")

    # Title
    ax.text(
        50, 72.4,
        "RiverAnalysisTool Extraction Pipeline & Decision Architecture",
        ha="center", va="center", fontsize=8.8, fontweight="bold", color="#0F172A",
    )

    # =========================================================================
    # LANE 1: Inputs & Tiling (Stage 1)
    # =========================================================================
    p1 = LANES["l1"]
    _lane(ax, 56.2, 69.4, "INPUTS & TILING", p1)
    _card(ax, 6.0, 58.6, 19.6, 8.6, "Guide & YAML Config",
          "Centerline guide polyline\nres 10/20 m, months,\nA_max, H_max", edge=p1["edge"], accent=True, body_fs=4.25)
    _card(ax, 28.4, 58.6, 23.0, 8.6, "STAC & DEM Sources",
          "Sentinel-2 L2A · Landsat C2 L2\nCopernicus GLO-30 DEM\noptional negative controls", edge=p1["edge"], accent=True, body_fs=4.25)
    _card(ax, 54.2, 58.6, 22.0, 8.6, "Stage 1: 50 km UTM Tiling",
          "Local projected EPSG per tile\nPB 04.00 BOA guard\n(offset = 0.0 fallback)", edge=p1["edge"], accent=True, body_fs=4.25)
    _card(ax, 79.0, 58.6, 18.2, 8.6, "Dry-Window Filter",
          "exclude_months screen\ncloud & snow masking\nrank valid corridor %", edge=p1["edge"], accent=True, body_fs=4.25)

    _arrow(ax, (25.6, 62.9), (28.4, 62.9))
    _arrow(ax, (51.4, 62.9), (54.2, 62.9))
    _arrow(ax, (76.2, 62.9), (79.0, 62.9))

    # Drop gutter L1 -> L2
    _ortho(ax, [(88.1, 58.6), (88.1, 54.7), (14.4, 54.7), (14.4, 50.8)], col=p1["hdr"], lw=0.95)

    # =========================================================================
    # LANE 2: Spectral Compositing & Water Classification (Stages 2–3)
    # =========================================================================
    p2 = LANES["l2"]
    _lane(ax, 36.8, 53.2, "STAGES 2–3", p2)

    _diamond(ax, 14.4, 46.0, 8.2, 4.7, "Cov ≥ 99% &\nscenes ≥ 2?", edge=p2["edge"], fs_pt=4.35)
    # No loop below D1
    _card(ax, 6.2, 38.0, 16.4, 3.0, "Fetch next scene (≤ max)", edge=NO_COL, fc="#FDF2F2", title_fs=3.85, title_color=NO_COL, lw=0.65)
    _arrow(ax, (14.4, 41.3), (14.4, 41.0), col=NO_COL, lw=0.75)
    _badge(ax, 17.6, 42.1, "No", NO_COL)
    _ortho(ax, [(6.2, 39.5), (5.0, 39.5), (5.0, 46.0), (6.2, 46.0)], col=NO_COL, lw=0.7, ls="--")

    # Yes -> Early-stop composite
    _card(ax, 26.2, 41.8, 15.6, 8.4, "Early-Stop Composite",
          "Dry-season median\nspectral stack\n+ pixel QA mask", edge=p2["edge"], accent=True, title_fs=4.45, body_fs=4.2)
    _arrow(ax, (22.6, 46.0), (26.2, 46.0), col=YES_COL, lw=0.85)
    _badge(ax, 24.4, 47.7, "Yes", YES_COL)

    # D2: Corridor voids > 0%?
    _diamond(ax, 51.4, 46.0, 7.2, 4.6, "Corridor voids\n> 0%?", edge=p2["edge"], fs_pt=4.3)
    _arrow(ax, (41.8, 46.0), (44.2, 46.0))

    # Yes -> HLS Landsat Infill
    _card(ax, 62.2, 41.8, 16.0, 8.4, "HLS Landsat Infill",
          "Bandpass-harmonized\nL8/9 fills cloudy\ncorridor voids", edge=p2["edge"], accent=True, title_fs=4.55, body_fs=4.2)
    _arrow(ax, (58.6, 46.0), (62.2, 46.0), col=YES_COL, lw=0.85)
    _badge(ax, 60.4, 47.7, "Yes", YES_COL)

    # No bypass under HLS box (separated cleanly from L2->L3 drop wire)
    _ortho(ax, [(51.4, 41.4), (51.4, 38.8), (85.2, 38.8), (85.2, 41.8)], col=NO_COL, lw=0.75, ls="--")
    _badge(ax, 54.6, 39.8, "No (skip)", NO_COL)

    # Stage 3: Water Classification
    _card(ax, 81.2, 41.8, 16.0, 8.4, "Stage 3: Water Mask",
          "Water-seeded\nclamped Otsu +\nAWEI_sh* > −0.02", edge=p2["edge"], accent=True, title_fs=4.5, body_fs=4.2)
    _arrow(ax, (78.2, 46.0), (81.2, 46.0))

    # Drop gutter L2 -> L3
    _ortho(ax, [(92.4, 41.8), (92.4, 35.4), (14.4, 35.4), (14.4, 32.8)], col=p2["hdr"], lw=0.95)

    # =========================================================================
    # LANE 3: Polygon-First Topology Reconstruction (Steps 1–10)
    # =========================================================================
    p3 = LANES["l3"]
    _lane(ax, 18.8, 34.0, "STEPS 1–10 TOPOLOGY", p3)

    row_a = [
        ("1. Raw Water", "Vectorize binary\nwater mask"),
        ("2. Span Filter", "Remove isolated\nfloodplain ponds"),
        ("3. Hole Fill", "Fill gaps ≤ A_max;\nkeep large islands"),
        ("4. HAND Barrier", "Mask steep slopes\nabove H_max"),
        ("5. Cut & Weld", "Canal cuts &\nbridge / dam welds"),
    ]
    row_b = [
        ("6. Envelope", "Unified outer belt\n+ medial skeleton"),
        ("7. Voronoi Split", "Partition bank\nmedial axis"),
        ("8. Loop Prune", "Hybrid ξ / η\nside-loop removal"),
        ("9. Spur Trim", "Excise branch\nstubs via ρ_w"),
        ("10. Edge Snap", "Snap LB / RB to\nfinal wet edge"),
    ]
    cw, ch, gap, x_start = 16.8, 5.4, 1.85, 6.0
    ya, yb = 27.4, 19.8
    for i, (t, b) in enumerate(row_a):
        xx = x_start + i * (cw + gap)
        _card(ax, xx, ya, cw, ch, t, b, edge=p3["edge"], title_fs=4.85, body_fs=4.1, lw=0.78)
        if i < 4:
            _arrow(ax, (xx + cw, ya + ch / 2), (xx + cw + gap, ya + ch / 2), col=p3["hdr"], lw=0.78)
    # Step 5 -> Step 6 gutter inside Lane 3
    x5_end = x_start + 4 * (cw + gap) + cw / 2
    _ortho(ax, [(x5_end, ya), (x5_end, 26.3), (x_start + cw / 2, 26.3), (x_start + cw / 2, yb + ch)], col=p3["hdr"], lw=0.78)
    for i, (t, b) in enumerate(row_b):
        xx = x_start + i * (cw + gap)
        _card(ax, xx, yb, cw, ch, t, b, edge=p3["edge"], title_fs=4.95, body_fs=4.15, lw=0.78)
        if i < 4:
            _arrow(ax, (xx + cw, yb + ch / 2), (xx + cw + gap, yb + ch / 2), col=p3["hdr"], lw=0.78)

    # Drop gutter L3 -> L4
    x10_mid = x_start + 4 * (cw + gap) + cw / 2
    _ortho(ax, [(x10_mid, yb), (x10_mid, 17.55), (14.4, 17.55), (14.4, 13.7)], col=p3["hdr"], lw=0.95)

    # =========================================================================
    # LANE 4: Assembly, Uncertainty & Outputs
    # =========================================================================
    p4 = LANES["l4"]
    _lane(ax, 1.8, 16.2, "ASSEMBLY & OUTPUTS", p4)

    _diamond(ax, 14.4, 9.2, 7.8, 4.4, "Multi-chunk\ncorridor?", edge=p4["edge"], fs_pt=4.35)
    _card(ax, 26.0, 8.2, 16.2, 6.2, "Valley-Following Splice",
          "Geodesic chunk join +\npost-splice spur excision", edge=p4["edge"], accent=True, title_fs=4.35, body_fs=4.05)
    _card(ax, 26.0, 3.2, 16.2, 3.8, "Direct Single-Tile Export", edge=p4["edge"], fc="#FFFFFF", title_fs=4.3, lw=0.7)

    _ortho(ax, [(22.2, 9.2), (24.0, 9.2), (24.0, 11.3), (26.0, 11.3)], col=YES_COL, lw=0.8)
    _badge(ax, 23.6, 12.6, "Yes", YES_COL)
    _ortho(ax, [(14.4, 4.8), (26.0, 4.8)], col=NO_COL, lw=0.75, ls="--")
    _badge(ax, 20.1, 3.6, "No", NO_COL)

    _card(ax, 45.4, 4.8, 16.2, 8.4, "Uncertainty & Dates",
          "Sensor Uncy_m (5 / 10 m)\nTrue median date_med\n+ scene IQR (days)", edge=p4["edge"], accent=True, title_fs=4.55, body_fs=4.15)
    _ortho(ax, [(42.2, 11.3), (43.8, 11.3), (43.8, 9.0), (45.4, 9.0)])
    _ortho(ax, [(42.2, 5.1), (43.8, 5.1), (43.8, 9.0)])

    _card(ax, 64.4, 4.4, 17.6, 9.2, "18-Layer GeoPackage",
          "Simple LB / RB (0 cross.)\nMedial centerline (CL)\nPreserved island polygons", edge=p4["hdr"], fc="#E9E0F2", lw=1.15, title_fs=5.1, body_fs=4.15, title_color=p4["hdr"])
    _arrow(ax, (61.6, 9.0), (64.4, 9.0), col=p4["hdr"], lw=0.9)

    _card(ax, 84.8, 4.8, 12.6, 8.4, "Benchmarking",
          "SWORD v17c\n(10 global rivers)\n+ USGS ADCP", edge=p4["edge"], fc="#FFFFFF", lw=0.9, title_fs=4.9, body_fs=4.05)
    _arrow(ax, (82.0, 9.0), (84.8, 9.0), col=p4["hdr"], lw=0.9)

    # Subtle bottom key strip
    ax.text(
        50, 0.55,
        "Diamonds = binary decision gates (solid green: Yes  ·  dashed vermilion: No)   |   Rounded cards = deterministic processing stages   |   Shaded terminal box = archival vector output",
        ha="center", va="center", fontsize=4.2, color="#475569",
    )

    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved Fig 1 Workflow: {[str(p) for p in written]}")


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