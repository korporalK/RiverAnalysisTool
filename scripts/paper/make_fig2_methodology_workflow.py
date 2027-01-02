"""Generate Article 2 Methodology & Decision-Flow Diagram (fig2_methodology_workflow).

Redesigned for JGR: Earth Surface (Stage B, #37):
- Uses fig_style.py River-Themed Symbology Kit (FLOWCHART_PALETTE + embedded vector icons).
- Strictly follows the locked Article 2 blueprint architecture:
    Stage 1: Annual Archive & Corridor Datum
    Stage 2: Genuine 2-Way Parallel Fork (Track A: Transects & Kinematics | Track B: Polygon Mass Balance)
    Stage 3: Sequential Forensics -> Screening -> Coupled Forecasting (all 10 models in 3 families)
             -> Persistence Fallback Gate -> Strict-OOS CQR Screening Envelopes (<= 2050)
- Zero hardcoded empirical results, zero raw Python kwargs or internal code tags.
- Harmonized boolean gate semantics across BOTH diamonds:
    Yes = solid forest green (pass/active/retain) | No = dashed coral (below-LoD / zero-shift fallback)
- Exact 1:1 AGU full width (7.00 in) so 6.0 pt in matplotlib = 6.0 pt in print!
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

P = fs.FLOWCHART_PALETTE
YES_COL = P["ok_forest"]     # Solid forest green = Yes / pass / retain
NO_COL = P["oxbow_coral"]    # Dashed coral = No / below-LoD / zero-shift fallback
ARROW_COL = P["valley_slate"]

STAGES = {
    "s1": {"bg": "#EEF5F8", "edge": P["deep_channel"],  "hdr": P["deep_channel"]},
    "s2": {"bg": "#EEF7F5", "edge": P["river_teal"],    "hdr": "#0B6B70"},
    "s3": {"bg": "#FBF5EC", "edge": P["sandbar_amber"], "hdr": "#9A6212"},
}


def _stage_band(ax, y0: float, y1: float, label: str, pal: dict) -> None:
    ax.add_patch(FancyBboxPatch(
        (0.8, y0), 98.4, y1 - y0,
        boxstyle="round,pad=0.0,rounding_size=1.2",
        facecolor=pal["bg"], edgecolor=pal["edge"], linewidth=0.85, alpha=0.95, zorder=0,
    ))
    ax.add_patch(FancyBboxPatch(
        (0.8, y0), 3.6, y1 - y0,
        boxstyle="round,pad=0.0,rounding_size=0.9",
        facecolor=pal["hdr"], edgecolor="none", zorder=1,
    ))
    ax.text(
        2.6, 0.5 * (y0 + y1), label,
        rotation=90, ha="center", va="center",
        fontsize=6.2, fontweight="bold", color="white", zorder=2,
    )


def _card(
    ax, x: float, y: float, w: float, h: float,
    title: str, body: str = "",
    edge: str = "#0D4F6C", fc: str = "white",
    title_fs: float = 6.3, body_fs: float = 6.0,
    lw: float = 0.85, accent: bool = False,
    title_color: str = "#0F172A", icon: str | None = None,
    icon_size: float = 5.4, linespacing: float = 1.24,
    body_ha: str = "center", icon_pos: str = "top",
) -> None:
    """Draw rounded card with optional river icon cleanly placed at top-left or left."""
    ax.add_patch(FancyBboxPatch(
        (x + 0.25, y - 0.25), w, h,
        boxstyle="round,pad=0.0,rounding_size=0.8",
        facecolor="#0F172A", edgecolor="none", alpha=0.06, zorder=2,
    ))
    ax.add_patch(FancyBboxPatch(
        (x, y), w, h,
        boxstyle="round,pad=0.0,rounding_size=0.8",
        facecolor=fc, edgecolor=edge, linewidth=lw, zorder=3,
    ))
    left_edge = x
    if accent:
        ax.add_patch(FancyBboxPatch(
            (x, y + 0.35), 0.72, h - 0.70,
            boxstyle="round,pad=0.0,rounding_size=0.25",
            facecolor=edge, edgecolor="none", zorder=4,
        ))
        left_edge = x + 0.72

    if icon is not None and icon_pos == "top":
        # Clean icon tucked top-left beside header, full card width free for body below!
        ic_fn = fs.FLOWCHART_ICONS[icon]
        ic_x = left_edge + 1.1
        ic_y = y + h - icon_size - 1.05
        ic_fn(ax, xy=(ic_x, ic_y), size=icon_size, zorder=5)
        tx = ic_x + icon_size + 0.5 * (x + w - (ic_x + icon_size))
        ax.text(tx, y + h - 0.5 * icon_size - 1.05, title,
                ha="center", va="center", fontsize=title_fs,
                fontweight="bold", color=title_color, linespacing=1.10, zorder=6)
        if body:
            bx = (left_edge + 1.3) if body_ha == "left" else (0.5 * (left_edge + x + w))
            by = y + 0.5 * (h - icon_size - 1.2)
            ax.text(bx, by, body, ha=body_ha, va="center",
                    fontsize=body_fs, color="#334155", linespacing=linespacing, zorder=6)
    elif icon is not None and icon_pos == "left":
        ic_fn = fs.FLOWCHART_ICONS[icon]
        ic_x = left_edge + 1.1
        ic_y = y + 0.5 * (h - icon_size)
        ic_fn(ax, xy=(ic_x, ic_y), size=icon_size, zorder=5)
        tx0 = ic_x + icon_size + 1.15
        tx = 0.5 * (tx0 + x + w - 0.6)
        ax.text(tx, y + 0.76 * h, title, ha="center", va="center",
                fontsize=title_fs, fontweight="bold", color=title_color, zorder=6)
        if body:
            bx = tx0 if body_ha == "left" else tx
            ax.text(bx, y + 0.36 * h, body, ha=body_ha, va="center",
                    fontsize=body_fs, color="#334155", linespacing=linespacing, zorder=6)
    else:
        cx = 0.5 * (left_edge + x + w)
        if body:
            ax.text(cx, y + (0.79 if "\n" in title else 0.72) * h, title, ha="center", va="center",
                    fontsize=title_fs, fontweight="bold", color=title_color,
                    linespacing=1.08, zorder=6)
            bx = (left_edge + 1.2) if body_ha == "left" else cx
            ax.text(bx, y + (0.35 if body.count("\n") >= 4 else 0.33) * h, body, ha=body_ha, va="center",
                    fontsize=body_fs, color="#334155", linespacing=linespacing, zorder=6)
        else:
            ax.text(cx, y + 0.50 * h, title, ha="center", va="center",
                    fontsize=title_fs, fontweight="bold", color=title_color,
                    linespacing=1.12, zorder=6)


def _diamond(
    ax, cx: float, cy: float, rx: float, ry: float, text: str,
    edge: str = "#0E8A8F", fc: str = "#FFFFFF", fs_pt: float = 6.0,
) -> None:
    ax.add_patch(Polygon(
        [(cx + 0.25, cy + ry - 0.25), (cx + rx + 0.25, cy - 0.25),
         (cx + 0.25, cy - ry - 0.25), (cx - rx + 0.25, cy - 0.25)],
        closed=True, facecolor="#0F172A", edgecolor="none", alpha=0.06, zorder=2,
    ))
    ax.add_patch(Polygon(
        [(cx, cy + ry), (cx + rx, cy), (cx, cy - ry), (cx - rx, cy)],
        closed=True, facecolor=fc, edgecolor=edge, linewidth=1.0, zorder=4,
    ))
    ax.text(cx, cy, text, ha="center", va="center",
            fontsize=fs_pt, fontweight="bold", color="#0F172A", linespacing=1.14, zorder=6)


def _badge(ax, x: float, y: float, label: str, col: str) -> None:
    ax.text(
        x, y, label, ha="center", va="center", fontsize=6.0, fontweight="bold",
        color="white", zorder=9,
        bbox=dict(boxstyle="round,pad=0.16", facecolor=col, edgecolor="white", linewidth=0.5),
    )


def _arrow(
    ax, p0: tuple[float, float], p1: tuple[float, float],
    col: str = ARROW_COL, lw: float = 1.0, ls: str = "-",
) -> None:
    ax.add_patch(FancyArrowPatch(
        p0, p1,
        arrowstyle="-|>,head_length=3.6,head_width=2.2",
        linewidth=lw, linestyle=ls, color=col,
        shrinkA=0, shrinkB=0, zorder=10,
    ))


def _ortho(
    ax, pts: list[tuple[float, float]],
    col: str = ARROW_COL, lw: float = 1.0, ls: str = "-",
) -> None:
    xs = [pt[0] for pt in pts[:-1]]
    ys = [pt[1] for pt in pts[:-1]]
    ax.plot(xs, ys, color=col, lw=lw, ls=ls,
            solid_capstyle="round", solid_joinstyle="round", zorder=9)
    _arrow(ax, pts[-2], pts[-1], col=col, lw=lw, ls=ls)


def build_figure(out_stem: Path) -> None:
    fs.apply_style("agu", base_fontsize=7.0)

    # Tall 1:1 AGU full width (7.00 in) -> ZERO scaling shrink of 6.0 pt fonts!
    fig, ax = plt.subplots(figsize=(fs.AGU_FULL_WIDTH_IN, 8.20))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 117.1)
    ax.set_aspect("equal")
    ax.axis("off")

    ax.text(
        50, 114.2,
        "Brahmaputra–Yarlung–Jamuna Analytical & Forecasting Workflow",
        ha="center", va="center", fontsize=10.2, fontweight="bold", color="#0F172A",
    )
    ax.text(
        50, 111.0,
        "Three sequential stages  ·  two-way parallel fork (Tracks A & B)  ·  harmonized decision gates",
        ha="center", va="center", fontsize=6.5, color=P["valley_slate"],
    )

    # =========================================================================
    # STAGE 1: Annual Archive & Corridor Datum (§3.1–3.2)
    # =========================================================================
    s1 = STAGES["s1"]
    _stage_band(ax, 90.0, 108.4, "STAGE 1\nARCHIVE", s1)

    _card(ax, 6.2, 92.2, 27.6, 14.0,
          "Optical Archive\n(§3.1)",
          "30 annual composites\nLandsat 30 m & S2 20 m\n4 reaches (R1–R4)",
          edge=s1["edge"], accent=True, icon="satellite_grid", icon_size=5.6,
          title_fs=6.4, body_fs=6.0)

    _card(ax, 37.8, 92.2, 27.6, 14.0,
          "Projection &\nScaling (§3.2)",
          "Continuous TM CRS\nLocal linear $k$, areal $k_A$\nGeodesic area parity",
          edge=s1["edge"], accent=True, icon="river_polygon", icon_size=5.6,
          title_fs=6.4, body_fs=6.0)

    _card(ax, 69.4, 92.2, 27.8, 14.0,
          "Bedrock Datum\n(R2, §3.2)",
          "Control scatter $\\sigma_{\\mathrm{1ep}}$\nCross-sensor bias\nEmpirical P95 tail",
          edge=s1["edge"], accent=True, icon="anomaly_flag", icon_size=5.6,
          title_fs=6.4, body_fs=6.0)

    _arrow(ax, (33.8, 99.2), (37.8, 99.2), col=s1["hdr"])
    _arrow(ax, (65.4, 99.2), (69.4, 99.2), col=s1["hdr"])

    # Drop Stage 1 -> Stage 2 parallel fork (bold, unmistakable routing)
    _ortho(ax, [(83.3, 92.2), (83.3, 88.1), (7.6, 88.1), (7.6, 85.4)], col=s1["hdr"], lw=1.25)

    # =========================================================================
    # STAGE 2: Genuine 2-Way Parallel Fork (Track A | Track B)
    # =========================================================================
    s2 = STAGES["s2"]
    _stage_band(ax, 50.8, 86.2, "STAGE 2\nPARALLEL TRACKS", s2)

    # Split bus for Track A (top) and Track B (bottom)
    ax.plot([7.6, 6.2, 6.2], [85.4, 85.4, 59.5], color=s2["hdr"], lw=1.0, zorder=5)
    _arrow(ax, (6.2, 76.2), (8.6, 76.2), col=s2["hdr"], lw=0.95)
    _arrow(ax, (6.2, 59.5), (8.6, 59.5), col=s2["hdr"], lw=0.95)

    # Track pill headers
    ax.text(8.8, 84.3, "Track A — Orthogonal Transects & Regimes",
            ha="left", va="center", fontsize=6.1, fontweight="bold", color=s2["hdr"],
            bbox=dict(boxstyle="round,pad=0.14", facecolor="#D7ECE8", edgecolor="none"), zorder=4)
    ax.text(8.8, 67.6, "Track B — Polygon Mass Balance & Braiding",
            ha="left", va="center", fontsize=6.1, fontweight="bold", color=s2["hdr"],
            bbox=dict(boxstyle="round,pad=0.14", facecolor="#D7ECE8", edgecolor="none"), zorder=4)

    # Track A (y = 69.8..82.6)
    _card(ax, 8.6, 69.8, 22.8, 12.8,
          "200 m Transects\n& Rates",
          "LB/RB/CL rays\nNBM$_L$, NBM$_R$, $\\Delta W$\n(neg. = retreat)",
          edge=s2["edge"], accent=True, icon="transect_rays", icon_size=5.0,
          title_fs=6.1, body_fs=6.0)

    _card(ax, 33.4, 69.8, 19.6, 12.8,
          "Trends & 29\nMorphometrics",
          "EPR & LRR\n$\\kappa$, $R_c/W_n$, lags,\nsinuosity",
          edge=s2["edge"], accent=True, title_fs=6.1, body_fs=6.0)

    _diamond(ax, 63.0, 76.2, 8.4, 5.2,
             "$|\\Delta d| >$\n$\\mathrm{LoD}_{95}$?",
             edge=s2["edge"], fs_pt=6.1)

    _card(ax, 74.6, 77.2, 13.0, 5.6,
          "Regime Class", "Active shift",
          edge=YES_COL, fc="#EBF7F3", title_fs=6.0, body_fs=6.0, title_color=YES_COL, lw=0.9)
    _card(ax, 74.6, 69.6, 13.0, 5.6,
          "Below LoD", "Stable / noise",
          edge=NO_COL, fc=P["oxbow_light"], title_fs=6.0, body_fs=6.0, title_color=NO_COL, lw=0.9)

    _arrow(ax, (31.4, 76.2), (33.4, 76.2), col=s2["hdr"])
    _arrow(ax, (53.0, 76.2), (54.6, 76.2), col=s2["hdr"])
    _ortho(ax, [(71.4, 76.2), (73.0, 76.2), (73.0, 80.0), (74.6, 80.0)], col=YES_COL, lw=0.95)
    _badge(ax, 72.1, 82.0, "Yes", YES_COL)
    _ortho(ax, [(63.0, 71.0), (63.0, 68.7), (73.0, 68.7), (73.0, 72.4), (74.6, 72.4)],
           col=NO_COL, lw=0.90, ls="--")
    _badge(ax, 68.0, 68.7, "No", NO_COL)

    # Track B (y = 53.0..66.0)
    _card(ax, 8.6, 53.0, 25.0, 13.0,
          "Polygons &\nIslands",
          "$k_A$-scaled areas\n$A_{\\mathrm{env}}, A_{\\mathrm{wet}}, A_{\\mathrm{isl}}$\nEff. width $W_{\\mathrm{eff}}$",
          edge=s2["edge"], accent=True, icon="river_polygon", icon_size=5.0,
          title_fs=6.1, body_fs=6.0)

    _card(ax, 35.8, 53.0, 25.8, 13.0,
          "Disk LoD\nOpening",
          "Radius $\\mathrm{LoD}_{95}/2$\nTrims thin slivers\nTriplet reversals",
          edge=s2["edge"], accent=True, icon="planform_budget", icon_size=5.0,
          title_fs=6.1, body_fs=6.0)

    _card(ax, 63.8, 53.0, 23.8, 13.0,
          "Local-Ray\nBraiding ($B$)",
          "25 orthogonal rays\nHalf-span $3\\,\\overline{W}_n$\n(5–95% reach axis)",
          edge=s2["edge"], accent=True, title_fs=6.1, body_fs=6.0)

    _arrow(ax, (33.6, 59.5), (35.8, 59.5), col=s2["hdr"])
    _arrow(ax, (61.6, 59.5), (63.8, 59.5), col=s2["hdr"])

    # Right merge collector
    _card(ax, 89.8, 53.2, 7.8, 29.4,
          "Merged\nPanel\n(A + B)", "",
          edge=s2["hdr"], fc="#D7ECE8", lw=1.0, title_fs=6.0, title_color=s2["hdr"])
    _arrow(ax, (87.6, 80.0), (89.8, 80.0), col=YES_COL, lw=0.85)
    _arrow(ax, (87.6, 72.4), (89.8, 72.4), col=NO_COL, lw=0.85, ls="--")
    _arrow(ax, (87.6, 59.5), (89.8, 59.5), col=s2["hdr"], lw=0.9)

    # Drop Stage 2 -> Stage 3 directly into first card ('Stage & Bleed Forensics')
    _ortho(ax, [(93.7, 53.2), (93.7, 48.8), (18.7, 48.8), (18.7, 45.2)], col=s2["hdr"], lw=1.30)

    # =========================================================================
    # STAGE 3: Sequential Forensics, Screening, Forecasting & Corridors
    # =========================================================================
    s3 = STAGES["s3"]
    _stage_band(ax, 6.2, 46.8, "STAGE 3\nFORENSICS, FORECAST & CQR", s3)

    # Row 3A (y = 30.8..45.2): Forensics -> Screening -> 10 Models (3 Families)
    _card(ax, 6.2, 30.8, 25.0, 14.4,
          "Stage & Bleed\nForensics (§3.3)",
          "Paired L8 / S2 check\nWinter stage audit\nLat-band bleed",
          edge=s3["edge"], accent=True, icon="cloud_filter", icon_size=5.2,
          title_fs=6.1, body_fs=6.0)

    _card(ax, 33.4, 30.8, 25.2, 14.4,
          "QA & Hotspot\nScreen (§3.5)",
          "6 QA rules · jumps\nMK · Pettitt break\n$G_i^*$ (FDR, $N_{\\mathrm{eff}}$)",
          edge=s3["edge"], accent=True, icon="anomaly_flag", icon_size=5.2,
          title_fs=6.1, body_fs=6.0)

    _card(ax, 60.8, 30.8, 36.4, 14.4,
          "Coupled Models\n(10 in 3 Families)",
          "Targets: $(\\Delta C,\\,\\Delta \\ln W_n)$\n"
          "• Null/Kin.: ZC · Vel. · HMZ\n"
          "• Lin./ML: Ridge · RF · HGBR · MLP\n"
          "• State/Hyb.: KF · EKF-H · CQR",
          edge=s3["edge"], accent=True, icon="forecast_fan", icon_size=5.2,
          title_fs=6.1, body_fs=6.0, linespacing=1.20, body_ha="left")

    _arrow(ax, (31.2, 38.0), (33.4, 38.0), col=s3["hdr"])
    _arrow(ax, (58.6, 38.0), (60.8, 38.0), col=s3["hdr"])

    # Clean wrap connector Row 3A ('Coupled Models') -> Row 3B ('Causal Split & 4-Axis CV')
    _ortho(ax, [(79.0, 30.8), (79.0, 27.9), (17.2, 27.9), (17.2, 25.0)], col=s3["hdr"], lw=1.30)

    # Row 3B (y = 8.4..25.0): Causal CV -> Fallback Gate -> Strict-OOS CQR -> Outputs
    _card(ax, 6.2, 10.6, 22.0, 14.4,
          "Causal Split &\n4-Axis CV",
          "Split: $t_1 \\geq 2016$\nSpatial · Rolling\nST-Block CV\n5 & 10 yr checks",
          edge=s3["edge"], accent=True, title_fs=6.2, body_fs=6.0, linespacing=1.22)

    _diamond(ax, 40.4, 17.8, 9.8, 6.0,
             "$SS_{\\mathrm{zero}} > 0$\nAND\nST-CV $> 0$?",
             edge=s3["hdr"], fs_pt=6.0)

    _card(ax, 53.6, 19.2, 16.4, 5.9,
          "Keep Shift", "Active model",
          edge=YES_COL, fc="#EBF7F3", title_fs=6.1, body_fs=6.0, title_color=YES_COL, lw=0.9)

    _card(ax, 53.6, 10.2, 16.4, 5.9,
          "Fallback Null", "0 m shift",
          edge=NO_COL, fc=P["oxbow_light"], title_fs=6.1, body_fs=6.0, title_color=NO_COL, lw=0.9)

    _card(ax, 73.0, 8.6, 24.2, 17.6,
          "Strict-OOS CQR\n& Outputs (§3.6)",
          "Block-OOS ($\\leq 2050$)\nWinkler vs. null\nBleed sensitivity\nScreening envelopes\n(not setbacks /\nflood lines)",
          edge=P["deep_channel"], fc="#E7F1F5", accent=True, lw=1.05,
          title_fs=6.2, body_fs=6.0, title_color=P["deep_channel"], linespacing=1.18)

    _arrow(ax, (28.2, 17.8), (30.6, 17.8), col=s3["hdr"])
    _ortho(ax, [(50.2, 17.8), (51.9, 17.8), (51.9, 22.15), (53.6, 22.15)], col=YES_COL, lw=0.95)
    _badge(ax, 51.0, 24.0, "Yes", YES_COL)
    _ortho(ax, [(40.4, 11.8), (40.4, 8.6), (51.9, 8.6), (51.9, 13.15), (53.6, 13.15)],
           col=NO_COL, lw=0.90, ls="--")
    _badge(ax, 46.1, 8.6, "No", NO_COL)

    _arrow(ax, (70.0, 22.15), (73.0, 22.15), col=YES_COL, lw=0.9)
    _arrow(ax, (70.0, 13.15), (73.0, 13.15), col=NO_COL, lw=0.9, ls="--")

    # Clean non-overlapping bottom legend strip (two crisp centered rows!)
    ax.add_patch(FancyBboxPatch(
        (0.8, 0.8), 98.4, 4.1,
        boxstyle="round,pad=0.0,rounding_size=0.6",
        facecolor="#F8FAFC", edgecolor="#CBD5E1", linewidth=0.6, zorder=1,
    ))
    ax.plot([3.5, 7.2], [3.45, 3.45], color=YES_COL, lw=1.5, ls="-")
    ax.text(8.2, 3.45, "Yes / pass (above LoD or positive CV)", va="center", ha="left",
            fontsize=6.0, color=YES_COL, fontweight="bold")
    ax.plot([51.5, 55.2], [3.45, 3.45], color=NO_COL, lw=1.5, ls="--")
    ax.text(56.2, 3.45, "No / fail (below LoD or zero-shift fallback)", va="center", ha="left",
            fontsize=6.0, color=NO_COL, fontweight="bold")
    ax.text(50.0, 1.85,
            "Diamonds = gates  ·  ZC = Zero-Change  ·  Vel. = 1-Step Velocity  ·  HGBR = HistGBR  ·  EKF-H = EKF-Hybrid  ·  MK = Hamed–Rao Mann–Kendall",
            va="center", ha="center", fontsize=6.0, color=P["valley_slate"])

    adjusted = fs.enforce_print_font_floor(fig, target_width_in=fs.AGU_FULL_WIDTH_IN, min_pt=6.0)
    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved Fig 2 Workflow ({adjusted} text artists floored to >=6.0 pt): {[str(p) for p in written]}")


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
