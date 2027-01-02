"""Generate Article 1 Figure 1: River-Themed Extraction Workflow (fig1_methodology_workflow).

V2 — Polished after @visual-critic review:
- Full-page tall portrait layout (7.48 x 9.60 in, 1:1 EMS double-column print scale)
- LOCKED Master Symbology Namespace from fig_style.py (100% consistent palette)
- Calm cohesive phase accent bars (cerulean Phase 1, teal Phase 2, slate Output);
  crimson/emerald/violet/orange/navy reserved strictly for physical operations
  inside the bespoke mini-graphic icons!
- Sleek pill badges matching Fig 2 (1a, 1b, 2a, 2b, B1-B3, 3a, 3b, S1-S10)
- Exact _stac_ingest.py fidelity: Landsat-primary merges cleanly into Phase 1
  (1a-2b -> 3a/3b) while Branch 3a is strictly the n_S2==0 fallback; calm amber
  dashed loop-back arrow for n < K_max (never colliding with DELTA_REMOVED).
- Enforces >= 6.5 pt print font floor at 7.48 in width.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

import matplotlib.pyplot as plt
from matplotlib.patches import (
    Circle,
    FancyArrowPatch,
    FancyBboxPatch,
    Polygon as MplPolygon,
    Rectangle,
)
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "paper"))
import fig_style as fs  # noqa: E402

MS = fs.MASTER_SYMBOLOGY

FIG_W_IN = fs.EMS_DOUBLE_COL_IN  # 7.48 in
FIG_H_IN = 9.60
WORLD_W = 100.0
WORLD_H = WORLD_W * (FIG_H_IN / FIG_W_IN)  # 128.342

MIN_PT = 6.5
DOTTED_LS = (0, (1.4, 1.4))
LOOP_AMBER = "#B45309"  # Distinct from DELTA_REMOVED crimson & RIGHT_BANK orange

# Cohesive phase bar palette (calm hierarchy; vivid colors stay inside icons!)
P1_BAR = fs.RIVER_CERULEAN       # "#126782"
P2_BAR = "#0B5E6F"
OUT_BAR = "#1B4353"


# ---------------------------------------------------------------------------
# Card, Banner & Mini-Icon Frame Helpers
# ---------------------------------------------------------------------------
def _card(
    ax: plt.Axes,
    x: float,
    y: float,
    w: float,
    h: float,
    title: str,
    body: str = "",
    accent: str = P1_BAR,
    fc: str = "#FFFFFF",
    edge: str = "#CBD5E1",
    ls: str = "-",
    lw: float = 0.72,
    top_bar: bool = True,
    badge: str | None = None,
    badge_fc: str | None = None,
    badge_tc: str = "#FFFFFF",
    title_fs: float = 6.7,
    body_fs: float = 6.5,
    title_color: str = "#0F172A",
    body_color: str = "#334155",
    icon_box: tuple[float, float, float, float] | None = None,
    body_ha: str = "center",
    badge_side: str = "left",
    zorder: float = 3.0,
) -> tuple[float, float, float, float] | None:
    """Draw a crisp rounded card with calm top accent bar, optional pill badge, and icon well."""
    ax.add_patch(FancyBboxPatch(
        (x + 0.26, y - 0.30), w, h,
        boxstyle="round,pad=0.0,rounding_size=0.85",
        facecolor="#0B4F6C", edgecolor="none", alpha=0.07, zorder=zorder - 0.3,
    ))
    ax.add_patch(FancyBboxPatch(
        (x, y), w, h,
        boxstyle="round,pad=0.0,rounding_size=0.85",
        facecolor=fc, edgecolor=edge, linewidth=lw, linestyle=ls, zorder=zorder,
    ))
    if top_bar and ls == "-":
        ax.add_patch(FancyBboxPatch(
            (x + 0.45, y + h - 0.72), w - 0.90, 0.66,
            boxstyle="round,pad=0.0,rounding_size=0.28",
            facecolor=accent, edgecolor="none", zorder=zorder + 0.3,
        ))
    if badge:
        bx = (x + 0.55) if badge_side == "left" else (x + w - 0.55)
        ha = "left" if badge_side == "left" else "right"
        ax.text(
            bx, y + h + 0.05, badge,
            ha=ha, va="center", fontsize=6.5, fontweight="bold",
            color=badge_tc, zorder=zorder + 2.0,
            bbox=dict(boxstyle="round,pad=0.14,rounding_size=0.24",
                      facecolor=badge_fc or accent, edgecolor="white", lw=0.45),
        )

    if icon_box is not None:
        ix, iy, iw, ih = icon_box
        ax.add_patch(FancyBboxPatch(
            (ix, iy), iw, ih,
            boxstyle="round,pad=0.0,rounding_size=0.45",
            facecolor="#F4F9FC", edgecolor="#D4E4ED", linewidth=0.5, zorder=zorder + 0.2,
        ))
        text_top = iy - 0.32
        text_bot = y + 0.45
        span = text_top - text_bot
        cx = x + w * 0.5
        if body:
            ax.text(
                cx, text_top - span * 0.24, title,
                ha="center", va="center", fontsize=title_fs, fontweight="bold",
                color=title_color, linespacing=1.05, zorder=zorder + 1.0,
            )
            bx = (x + 0.8) if body_ha == "left" else cx
            ax.text(
                bx, text_bot + span * 0.33, body,
                ha=body_ha, va="center", fontsize=body_fs,
                color=body_color, linespacing=1.10, zorder=zorder + 1.0,
            )
        else:
            ax.text(
                cx, 0.5 * (text_top + text_bot), title,
                ha="center", va="center", fontsize=title_fs, fontweight="bold",
                color=title_color, linespacing=1.05, zorder=zorder + 1.0,
            )
        return (ix, iy, iw, ih)

    cx = x + w * 0.5
    if body:
        ax.text(cx, y + h * 0.65, title, ha="center", va="center",
                fontsize=title_fs, fontweight="bold", color=title_color,
                linespacing=1.06, zorder=zorder + 1.0)
        bx = (x + 0.9) if body_ha == "left" else cx
        ax.text(bx, y + h * 0.30, body, ha=body_ha, va="center",
                fontsize=body_fs, color=body_color, linespacing=1.12, zorder=zorder + 1.0)
    else:
        ax.text(cx, y + h * 0.50, title, ha="center", va="center",
                fontsize=title_fs, fontweight="bold", color=title_color,
                linespacing=1.08, zorder=zorder + 1.0)
    return None


def _pt_box(b, u, v):
    return (b[0] + u * b[2], b[1] + v * b[3])


def _pts_box(b, coords):
    return [_pt_box(b, u, v) for u, v in coords]


def _poly(ax, b, coords, fc, ec="none", lw=0.55, ls="-", alpha=1.0, hatch=None, z=5.0):
    ax.add_patch(MplPolygon(
        _pts_box(b, coords), closed=True, facecolor=fc, edgecolor=ec,
        linewidth=lw, linestyle=ls, alpha=alpha, hatch=hatch, zorder=z,
    ))


def _line(ax, b, coords, color, lw=0.9, ls="-", alpha=1.0, z=6.0):
    xs = [b[0] + u * b[2] for u, _ in coords]
    ys = [b[1] + v * b[3] for _, v in coords]
    ax.plot(xs, ys, color=color, lw=lw, ls=ls, alpha=alpha,
            solid_capstyle="round", solid_joinstyle="round", zorder=z)


def _pill(ax, x, y, w, h, text, fc, ec, tc="#FFFFFF", fs_pt=6.5, z=6.0):
    ax.add_patch(FancyBboxPatch(
        (x, y), w, h,
        boxstyle="round,pad=0.0,rounding_size=0.65",
        facecolor=fc, edgecolor=ec, linewidth=0.8, zorder=z,
    ))
    ax.text(x + w * 0.5, y + h * 0.5, text, ha="center", va="center",
            fontsize=fs_pt, fontweight="bold", color=tc, linespacing=1.05, zorder=z + 0.5)


def _diamond(ax, cx, cy, rx, ry, text, ec=fs.RIVER_CERULEAN_DARK, fc=fs.ALLUVIAL_TINT, fs_pt=6.5, z=5.0):
    ax.add_patch(MplPolygon(
        [(cx + 0.24, cy + ry - 0.28), (cx + rx + 0.24, cy - 0.28),
         (cx + 0.24, cy - ry - 0.28), (cx - rx + 0.24, cy - 0.28)],
        closed=True, facecolor="#0B4F6C", edgecolor="none", alpha=0.075, zorder=z - 0.4,
    ))
    ax.add_patch(MplPolygon(
        [(cx, cy + ry), (cx + rx, cy), (cx, cy - ry), (cx - rx, cy)],
        closed=True, facecolor=fc, edgecolor=ec, linewidth=1.0, zorder=z,
    ))
    ax.text(cx, cy, text, ha="center", va="center", fontsize=fs_pt,
            fontweight="bold", color="#0F172A", linespacing=1.06, zorder=z + 0.6)


# ---------------------------------------------------------------------------
# Upgraded Bespoke Mini-Graphic Illustrations (MASTER_SYMBOLOGY)
# ---------------------------------------------------------------------------
def _icon_inputs(ax, b):
    # Corridor wash + dashed guide polyline + small crimson-dotted exclusion polygon INSIDE corridor
    _poly(ax, b, [(0.04, 0.16), (0.34, 0.46), (0.68, 0.34), (0.96, 0.64),
                  (0.96, 0.88), (0.68, 0.58), (0.34, 0.70), (0.04, 0.40)],
          fc=MS["WATER_PERSISTENT"], ec=MS["WATER_ACTIVE_EDGE"], lw=0.5, alpha=0.62)
    _line(ax, b, [(0.04, 0.28), (0.34, 0.58), (0.68, 0.46), (0.96, 0.76)],
          color=MS["LEFT_BANK"], lw=1.15, ls="--", z=6.6)
    # Small optional exclusion zone nestled inside the corridor
    _poly(ax, b, [(0.52, 0.40), (0.62, 0.38), (0.63, 0.54), (0.51, 0.55)],
          fc=MS["DELTA_REMOVED"], ec=MS["DELTA_REMOVED_EDGE"], lw=0.8, ls=DOTTED_LS, alpha=0.82, z=6.8)


def _icon_stage1a_tiling(ax, b):
    # Curved river crossed by 3 overlapping 50 km UTM tiles + yellow dashed seam
    _poly(ax, b, [(0.04, 0.42), (0.32, 0.62), (0.68, 0.36), (0.96, 0.58),
                  (0.96, 0.40), (0.68, 0.18), (0.32, 0.44), (0.04, 0.24)],
          fc=MS["WATER_ACTIVE"], ec=MS["WATER_ACTIVE_EDGE"], lw=0.45, alpha=0.88)
    for x0, x1 in [(0.07, 0.40), (0.33, 0.67), (0.60, 0.93)]:
        px, py = _pt_box(b, x0, 0.14)
        ax.add_patch(Rectangle((px, py), (x1 - x0) * b[2], 0.72 * b[3],
                               facecolor="none", edgecolor=MS["LEFT_BANK"], lw=0.65, zorder=6.2))
    for sx in (0.365, 0.635):
        _line(ax, b, [(sx, 0.12), (sx, 0.88)], color=MS["TILE_SEAM"], lw=1.1, ls="--", z=7.0)


def _icon_stage1b_boa(ax, b):
    # Two level reflectance bars aligned by vertical 0.1 BOA offset guard bracket (NO Gaussian!)
    _line(ax, b, [(0.08, 0.18), (0.92, 0.18)], color="#475569", lw=0.65)
    # Pre-PB 04.00 baseline bar (shifted +0.1)
    _poly(ax, b, [(0.14, 0.18), (0.36, 0.18), (0.36, 0.76), (0.14, 0.76)],
          fc=MS["DELTA_REMOVED"], ec=MS["DELTA_REMOVED_EDGE"], lw=0.75, ls=DOTTED_LS, alpha=0.70)
    # Aligned BOA bar (PB 04.00 corrected)
    _poly(ax, b, [(0.44, 0.18), (0.66, 0.18), (0.66, 0.54), (0.44, 0.54)],
          fc=MS["DELTA_ADDED"], ec=MS["DELTA_ADDED_EDGE"], lw=0.65, alpha=0.88)
    # Dashed reference baseline + 0.1 bracket
    _line(ax, b, [(0.12, 0.54), (0.78, 0.54)], color=MS["LEFT_BANK"], lw=0.75, ls="--", z=6.6)
    _line(ax, b, [(0.36, 0.76), (0.78, 0.76)], color="#64748B", lw=0.6, ls=":", z=6.5)
    ax.add_patch(FancyArrowPatch(_pt_box(b, 0.74, 0.77), _pt_box(b, 0.74, 0.53),
                                 arrowstyle="<->,head_length=2.2,head_width=1.5",
                                 color=MS["LEFT_BANK"], lw=0.95, zorder=7.4))
    tx, ty = _pt_box(b, 0.86, 0.65)
    ax.text(tx, ty, "0.1", ha="center", va="center", fontsize=6.5, fontweight="bold", color=MS["LEFT_BANK"], zorder=7.5)


def _icon_stage2a_cloud(ax, b):
    # Clean blue river + sandbar edge + masked cloud cutout in crimson dotted outline
    _poly(ax, b, [(0.05, 0.24), (0.95, 0.24), (0.95, 0.64), (0.05, 0.64)],
          fc=MS["WATER_ACTIVE"], ec=MS["WATER_ACTIVE_EDGE"], lw=0.45, alpha=0.84)
    _poly(ax, b, [(0.05, 0.12), (0.95, 0.12), (0.95, 0.24), (0.05, 0.24)],
          fc=MS["ISLAND_CHAR"], ec="none", alpha=0.68)
    for cu, cv, cr in [(0.34, 0.56, 0.14), (0.50, 0.68, 0.17), (0.66, 0.56, 0.13)]:
        px, py = _pt_box(b, cu, cv)
        ax.add_patch(Circle((px, py), cr * min(b[2], b[3]) * 0.90,
                            facecolor=MS["NODATA_VOID"], edgecolor=MS["DELTA_REMOVED"],
                            lw=0.8, ls=DOTTED_LS, zorder=6.5))
    _line(ax, b, [(0.24, 0.36), (0.76, 0.82)], color=MS["DELTA_REMOVED"], lw=1.25, z=7.5)


def _icon_stage2b_stack(ax, b):
    # 3 stacked scenes each showing tiny river lines + arrow into front median frame
    for idx, (du, dv, fc) in enumerate([
        (0.00, 0.28, "#E2E8F0"),
        (0.07, 0.16, "#CBE7F5"),
        (0.14, 0.04, MS["WATER_ACTIVE"]),
    ]):
        _poly(ax, b, [(0.06 + du, 0.14 + dv), (0.56 + du, 0.14 + dv),
                      (0.56 + du, 0.58 + dv), (0.06 + du, 0.58 + dv)],
              fc=fc, ec=MS["WATER_ACTIVE_EDGE"], lw=0.5, alpha=0.92 if idx == 2 else 0.78, z=5.0 + idx * 0.4)
        _line(ax, b, [(0.12 + du, 0.28 + dv), (0.31 + du, 0.40 + dv), (0.50 + du, 0.34 + dv)],
              color="#FFFFFF" if idx == 2 else MS["WATER_ACTIVE_EDGE"], lw=0.85, z=5.2 + idx * 0.4)
    # Arrow -> crisp median composite frame on right
    ax.add_patch(FancyArrowPatch(_pt_box(b, 0.72, 0.46), _pt_box(b, 0.79, 0.46),
                                 arrowstyle="-|>,head_length=2.4,head_width=1.6",
                                 color=MS["LEFT_BANK"], lw=0.9, zorder=7.4))
    _poly(ax, b, [(0.80, 0.18), (0.96, 0.18), (0.96, 0.74), (0.80, 0.74)],
          fc=MS["WATER_ACTIVE"], ec=MS["LEFT_BANK"], lw=0.75, alpha=0.92, z=6.6)
    _line(ax, b, [(0.82, 0.34), (0.88, 0.50), (0.94, 0.44)], color="#FFFFFF", lw=0.9, z=6.9)


def _icon_branch1_clean(ax, b):
    # Full blue river tile + crisp emerald checkmark (>=99%)
    _poly(ax, b, [(0.05, 0.16), (0.95, 0.16), (0.95, 0.84), (0.05, 0.84)],
          fc=MS["WATER_PERSISTENT"], ec=MS["WATER_ACTIVE_EDGE"], lw=0.45, alpha=0.55)
    _poly(ax, b, [(0.05, 0.34), (0.34, 0.56), (0.66, 0.36), (0.95, 0.58),
                  (0.95, 0.76), (0.66, 0.54), (0.34, 0.74), (0.05, 0.52)],
          fc=MS["WATER_ACTIVE"], ec=MS["WATER_ACTIVE_EDGE"], lw=0.5, alpha=0.92)
    px, py = _pt_box(b, 0.82, 0.28)
    ax.add_patch(Circle((px, py), 0.19 * min(b[2], b[3]), facecolor=MS["DELTA_ADDED"],
                        edgecolor="white", lw=0.55, zorder=7.2))
    _line(ax, b, [(0.77, 0.28), (0.81, 0.21), (0.87, 0.34)], color="white", lw=1.05, z=7.6)


def _icon_branch2_hls(ax, b):
    # Blue S2 river flowing straight INTO and OUT OF violet HLS_INFILL patch
    _poly(ax, b, [(0.05, 0.16), (0.95, 0.16), (0.95, 0.84), (0.05, 0.84)],
          fc=MS["WATER_PERSISTENT"], ec=MS["WATER_ACTIVE_EDGE"], lw=0.45, alpha=0.45)
    _poly(ax, b, [(0.05, 0.38), (0.95, 0.38), (0.95, 0.62), (0.05, 0.62)],
          fc=MS["WATER_ACTIVE"], ec=MS["WATER_ACTIVE_EDGE"], lw=0.45, alpha=0.92)
    # Violet HLS infill bridge patch with river continuity dashed cue
    _poly(ax, b, [(0.35, 0.18), (0.65, 0.18), (0.65, 0.82), (0.35, 0.82)],
          fc=MS["HLS_INFILL"], ec="white", lw=0.75, alpha=0.82, z=6.6)
    _line(ax, b, [(0.35, 0.50), (0.65, 0.50)], color="#FFFFFF", lw=1.2, ls="--", z=7.0)


def _icon_branch3_void(ax, b):
    # Split mini-icon: 3a warm-brown LS tile | 3b blue tile with small grey xxx residual void
    _poly(ax, b, [(0.04, 0.16), (0.46, 0.16), (0.46, 0.84), (0.04, 0.84)],
          fc="#EFE3D5", ec=MS["LANDSAT"], lw=0.65)
    _poly(ax, b, [(0.04, 0.40), (0.46, 0.46), (0.46, 0.62), (0.04, 0.56)],
          fc=MS["WATER_ACTIVE"], ec=MS["WATER_ACTIVE_EDGE"], lw=0.4)
    # Divider
    _line(ax, b, [(0.50, 0.12), (0.50, 0.88)], color="#94A3B8", lw=0.6, ls=":")
    # 3b blue tile + small residual grey cross-hatch void
    _poly(ax, b, [(0.54, 0.16), (0.96, 0.16), (0.96, 0.84), (0.54, 0.84)],
          fc=MS["WATER_PERSISTENT"], ec=MS["WATER_ACTIVE_EDGE"], lw=0.55, alpha=0.65)
    _poly(ax, b, [(0.54, 0.38), (0.96, 0.44), (0.96, 0.62), (0.54, 0.56)],
          fc=MS["WATER_ACTIVE"], ec=MS["WATER_ACTIVE_EDGE"], lw=0.4)
    _poly(ax, b, [(0.68, 0.24), (0.90, 0.24), (0.90, 0.72), (0.68, 0.72)],
          fc=MS["NODATA_VOID"], ec="#475569", lw=0.55, hatch="xxx", alpha=0.96, z=6.8)


def _icon_stage3a_indices(ax, b):
    # 4 upright mini raster chips showing distinct land/water contrast + tiny B11 guard chip
    specs = [
        ("MNDWI", "#E5EEF5", "#2B83BA", MS["LEFT_BANK"]),
        ("NDWI",  "#EEF5EC", "#0EA5E9", "#0369A1"),
        ("NDVI",  "#E3F3DF", "#4ADE80", "#166534"),
        ("AWEI*", "#EDF1F8", "#1D4ED8", "#1E3A8A"),
        ("B11",   "#F3ECE4", "#78716C", "#44403C"),
    ]
    sw = 0.168
    gap = 0.025
    for i, (lbl, bg, c1, c2) in enumerate(specs):
        u0 = 0.03 + i * (sw + gap)
        _poly(ax, b, [(u0, 0.30), (u0 + sw, 0.30), (u0 + sw, 0.90), (u0, 0.90)],
              fc=bg, ec="#64748B", lw=0.45)
        # Sinuous water band across upright raster chip (distinct contrast per index)
        if lbl == "NDVI":
            # Low NDVI river (brown/pale) against bright green vegetation
            _poly(ax, b, [(u0 + 0.005, 0.42), (u0 + sw * 0.55, 0.62), (u0 + sw - 0.005, 0.52),
                          (u0 + sw - 0.005, 0.72), (u0 + sw * 0.55, 0.80), (u0 + 0.005, 0.62)],
                  fc="#E6D5A8", ec="#8C7335", lw=0.35, alpha=0.95)
        elif lbl == "B11":
            # Dark SWIR16 water absorption band
            _poly(ax, b, [(u0 + 0.005, 0.42), (u0 + sw * 0.55, 0.62), (u0 + sw - 0.005, 0.52),
                          (u0 + sw - 0.005, 0.72), (u0 + sw * 0.55, 0.80), (u0 + 0.005, 0.62)],
                  fc="#334155", ec="#0F172A", lw=0.35, alpha=0.92)
        else:
            _poly(ax, b, [(u0 + 0.005, 0.42), (u0 + sw * 0.55, 0.62), (u0 + sw - 0.005, 0.52),
                          (u0 + sw - 0.005, 0.72), (u0 + sw * 0.55, 0.80), (u0 + 0.005, 0.62)],
                  fc=c1, ec=c2, lw=0.35, alpha=0.92)
        tx, ty = _pt_box(b, u0 + sw * 0.5, 0.145)
        ax.text(tx, ty, lbl, ha="center", va="center", fontsize=6.5, fontweight="bold", color="#1E293B", zorder=7)


def _icon_stage3b_otsu(ax, b):
    # Left: bimodal histogram with clamp-rail brackets [T_min, T_max] + T_g dotted vs T_w dashed
    t = np.linspace(0.0, 1.0, 36)
    land = 0.22 + 0.56 * np.exp(-((t - 0.24) / 0.13) ** 2)
    water = 0.22 + 0.50 * np.exp(-((t - 0.74) / 0.13) ** 2)
    _poly(ax, b, [(0.04 + 0.42 * ti, y) for ti, y in zip(t, land)] + [(0.46, 0.22), (0.04, 0.22)],
          fc=MS["ISLAND_CHAR"], ec=MS["ISLAND_CHAR_EDGE"], lw=0.4, alpha=0.85)
    _poly(ax, b, [(0.04 + 0.42 * ti, y) for ti, y in zip(t, water)] + [(0.46, 0.22), (0.04, 0.22)],
          fc=MS["WATER_ACTIVE"], ec=MS["WATER_ACTIVE_EDGE"], lw=0.4, alpha=0.85)
    # Clamp rail brackets [T_min, T_max]
    _line(ax, b, [(0.19, 0.16), (0.19, 0.88), (0.21, 0.88)], color="#475569", lw=0.75, z=6.8)
    _line(ax, b, [(0.31, 0.16), (0.31, 0.88), (0.29, 0.88)], color="#475569", lw=0.75, z=6.8)
    _line(ax, b, [(0.19, 0.16), (0.21, 0.16)], color="#475569", lw=0.75, z=6.8)
    _line(ax, b, [(0.31, 0.16), (0.29, 0.16)], color="#475569", lw=0.75, z=6.8)
    # Unclamped T_g vs clamped T_w
    _line(ax, b, [(0.25, 0.18), (0.25, 0.86)], color=MS["LEFT_BANK"], lw=1.05, ls="--", z=7.0)
    # Mini arrow
    ax.add_patch(FancyArrowPatch(_pt_box(b, 0.48, 0.52), _pt_box(b, 0.55, 0.52),
                                 arrowstyle="-|>,head_length=2.6,head_width=1.7",
                                 color="#334155", lw=0.85, zorder=7))
    # Right: blue core + emerald hysteresis rim + tiny red dotted bleed outside corridor
    _poly(ax, b, [(0.57, 0.26), (0.95, 0.36), (0.95, 0.72), (0.57, 0.62)],
          fc=MS["DELTA_ADDED"], ec=MS["DELTA_ADDED_EDGE"], lw=0.55, alpha=0.92)
    _poly(ax, b, [(0.60, 0.32), (0.92, 0.41), (0.92, 0.66), (0.60, 0.57)],
          fc=MS["WATER_ACTIVE"], ec=MS["WATER_ACTIVE_EDGE"], lw=0.4, alpha=0.96)
    # Small removed bleed outside corridor
    _poly(ax, b, [(0.76, 0.76), (0.87, 0.75), (0.85, 0.89), (0.74, 0.88)],
          fc=MS["DELTA_REMOVED"], ec=MS["DELTA_REMOVED_EDGE"], lw=0.7, ls=DOTTED_LS, alpha=0.88, z=7.0)


# --- Phase 2: ALL 10 Individual Step Icons ---
def _icon_step1_raw(ax, b):
    # Clean raw bumpy water polygon + tiny speckles
    _poly(ax, b, [(0.06, 0.30), (0.24, 0.54), (0.38, 0.46), (0.58, 0.70), (0.74, 0.58),
                  (0.94, 0.66), (0.90, 0.36), (0.68, 0.44), (0.46, 0.24), (0.14, 0.16)],
          fc=MS["WATER_ACTIVE"], ec=MS["WATER_ACTIVE_EDGE"], lw=0.55, alpha=0.90)
    for u, v, r in [(0.16, 0.76, 0.055), (0.84, 0.80, 0.045), (0.56, 0.15, 0.048)]:
        px, py = _pt_box(b, u, v)
        ax.add_patch(Circle((px, py), r * min(b[2], b[3]), fc=MS["WATER_ACTIVE"],
                            ec=MS["WATER_ACTIVE_EDGE"], lw=0.4, zorder=6.5))


def _icon_step2_ponds(ax, b):
    # Blue main river + crimson dotted detached floodplain ponds disappearing
    _poly(ax, b, [(0.05, 0.30), (0.34, 0.58), (0.68, 0.34), (0.95, 0.60),
                  (0.95, 0.40), (0.68, 0.16), (0.34, 0.38), (0.05, 0.12)],
          fc=MS["WATER_ACTIVE"], ec=MS["WATER_ACTIVE_EDGE"], lw=0.5, alpha=0.90)
    for u, v, r in [(0.20, 0.76, 0.10), (0.77, 0.76, 0.095), (0.50, 0.80, 0.068)]:
        px, py = _pt_box(b, u, v)
        ax.add_patch(Circle((px, py), r * min(b[2], b[3]), fc=MS["DELTA_REMOVED"],
                            ec=MS["DELTA_REMOVED_EDGE"], lw=0.85, ls=DOTTED_LS, alpha=0.88, zorder=6.5))


def _icon_step3_islands(ax, b):
    # Blue wide river with large preserved sandbar char + tiny emerald filled specks
    _poly(ax, b, [(0.05, 0.16), (0.95, 0.16), (0.95, 0.84), (0.05, 0.84)],
          fc=MS["WATER_ACTIVE"], ec=MS["WATER_ACTIVE_EDGE"], lw=0.5, alpha=0.90)
    _poly(ax, b, [(0.20, 0.34), (0.48, 0.32), (0.55, 0.58), (0.35, 0.68), (0.17, 0.52)],
          fc=MS["ISLAND_CHAR"], ec=MS["ISLAND_CHAR_EDGE"], lw=0.75, z=6.5)
    for u, v, r in [(0.74, 0.60, 0.068), (0.78, 0.35, 0.052)]:
        px, py = _pt_box(b, u, v)
        ax.add_patch(Circle((px, py), r * min(b[2], b[3]), fc=MS["DELTA_ADDED"],
                            ec=MS["DELTA_ADDED_EDGE"], lw=0.65, zorder=6.8))


def _icon_step4_hand(ax, b):
    # Slate hatched gorge walls blocking a crimson dotted valley bleed stub behind the wall
    _poly(ax, b, [(0.04, 0.08), (0.29, 0.08), (0.34, 0.92), (0.04, 0.92)],
          fc=MS["HAND_BARRIER"], ec="#334155", lw=0.55, hatch="///", alpha=0.86)
    _poly(ax, b, [(0.71, 0.08), (0.96, 0.08), (0.96, 0.92), (0.66, 0.92)],
          fc=MS["HAND_BARRIER"], ec="#334155", lw=0.55, hatch="///", alpha=0.86)
    # Gorge floor river
    _poly(ax, b, [(0.36, 0.08), (0.64, 0.08), (0.58, 0.92), (0.42, 0.92)],
          fc=MS["WATER_ACTIVE"], ec=MS["WATER_ACTIVE_EDGE"], lw=0.5, alpha=0.94)
    # Blocked bleed stub behind right gorge wall (crimson dotted)
    _poly(ax, b, [(0.68, 0.42), (0.89, 0.40), (0.89, 0.62), (0.70, 0.60)],
          fc=MS["DELTA_REMOVED"], ec=MS["DELTA_REMOVED_EDGE"], lw=0.8, ls=DOTTED_LS, alpha=0.9, z=6.8)


def _icon_step5_weld(ax, b):
    # Dam gap bridged by emerald weld + crimson dotted canal mouth cut
    _poly(ax, b, [(0.05, 0.28), (0.40, 0.28), (0.40, 0.72), (0.05, 0.72)],
          fc=MS["WATER_ACTIVE"], ec=MS["WATER_ACTIVE_EDGE"], lw=0.5, alpha=0.9)
    _poly(ax, b, [(0.60, 0.28), (0.95, 0.28), (0.95, 0.72), (0.60, 0.72)],
          fc=MS["WATER_ACTIVE"], ec=MS["WATER_ACTIVE_EDGE"], lw=0.5, alpha=0.9)
    _poly(ax, b, [(0.45, 0.14), (0.55, 0.14), (0.55, 0.86), (0.45, 0.86)],
          fc=MS["NODATA_VOID"], ec="#475569", lw=0.55)
    for v0 in (0.36, 0.56):
        _poly(ax, b, [(0.38, v0), (0.62, v0), (0.62, v0 + 0.09), (0.38, v0 + 0.09)],
              fc=MS["DELTA_ADDED"], ec=MS["DELTA_ADDED_EDGE"], lw=0.65, z=6.9)
    _poly(ax, b, [(0.74, 0.08), (0.86, 0.08), (0.86, 0.28), (0.74, 0.28)],
          fc=MS["DELTA_REMOVED"], ec=MS["DELTA_REMOVED_EDGE"], lw=0.8, ls=DOTTED_LS, z=6.8)


def _icon_step6_belt(ax, b):
    # Braided blue river: emerald fills interior chute gap, crimson dotted trims outward lateral stub
    _poly(ax, b, [(0.05, 0.44), (0.95, 0.44), (0.95, 0.78), (0.05, 0.78)],
          fc=MS["WATER_ACTIVE"], ec=MS["WATER_ACTIVE_EDGE"], lw=0.45, alpha=0.92)
    _poly(ax, b, [(0.05, 0.20), (0.95, 0.20), (0.95, 0.36), (0.05, 0.36)],
          fc=MS["WATER_ACTIVE"], ec=MS["WATER_ACTIVE_EDGE"], lw=0.45, alpha=0.92)
    # Sandbar between braids
    _poly(ax, b, [(0.16, 0.36), (0.42, 0.36), (0.42, 0.44), (0.16, 0.44)],
          fc=MS["ISLAND_CHAR"], ec=MS["ISLAND_CHAR_EDGE"], lw=0.45, z=6.4)
    # Emerald solid filling interior chute gap
    _poly(ax, b, [(0.44, 0.35), (0.68, 0.35), (0.68, 0.45), (0.44, 0.45)],
          fc=MS["DELTA_ADDED"], ec=MS["DELTA_ADDED_EDGE"], lw=0.6, z=6.8)
    # Outward lateral stub trimmed (crimson dotted)
    _poly(ax, b, [(0.70, 0.06), (0.82, 0.06), (0.79, 0.22), (0.68, 0.22)],
          fc=MS["DELTA_REMOVED"], ec=MS["DELTA_REMOVED_EDGE"], lw=0.8, ls=DOTTED_LS, z=6.8)


def _icon_step7_voronoi(ax, b):
    t = np.linspace(0.05, 0.95, 30)
    cy = 0.50 + 0.16 * np.sin((t - 0.05) * 2.0 * np.pi / 0.90)
    lb = cy + 0.20
    rb = cy - 0.20
    _poly(ax, b, list(zip(t, lb)) + list(zip(t[::-1], rb[::-1])),
          fc=MS["WATER_PERSISTENT"], ec="none", alpha=0.78)
    for idx in (4, 10, 15, 20, 26):
        _line(ax, b, [(t[idx], rb[idx]), (t[idx], lb[idx])], color="#64748B", lw=0.45, alpha=0.65)
    _line(ax, b, list(zip(t, lb)), color=MS["LEFT_BANK"], lw=1.35, z=6.8)
    _line(ax, b, list(zip(t, rb)), color=MS["RIGHT_BANK"], lw=1.35, z=6.8)
    _line(ax, b, list(zip(t, cy)), color=MS["CENTERLINE"], lw=0.9, ls="--", z=7.0)


def _icon_step8_trim(ax, b):
    _poly(ax, b, [(0.14, 0.26), (0.82, 0.26), (0.82, 0.74), (0.14, 0.74)],
          fc=MS["WATER_PERSISTENT"], ec="none", alpha=0.74)
    _line(ax, b, [(0.14, 0.74), (0.82, 0.74)], color=MS["LEFT_BANK"], lw=1.35)
    _line(ax, b, [(0.14, 0.26), (0.82, 0.26)], color=MS["RIGHT_BANK"], lw=1.35)
    _line(ax, b, [(0.82, 0.74), (0.94, 0.64), (0.92, 0.34), (0.82, 0.26)],
          color=MS["DELTA_REMOVED"], lw=1.2, ls=DOTTED_LS, z=7.0)
    _line(ax, b, [(0.82, 0.12), (0.82, 0.88)], color=MS["CENTERLINE"], lw=0.75, ls="--", z=6.8)


def _icon_step9_loop(ax, b):
    # Vertical red dotted necks clearly touching navy main bankline!
    _poly(ax, b, [(0.05, 0.18), (0.95, 0.18), (0.95, 0.44), (0.05, 0.44)],
          fc=MS["WATER_PERSISTENT"], ec="none", alpha=0.74)
    _line(ax, b, [(0.05, 0.44), (0.95, 0.44)], color=MS["LEFT_BANK"], lw=1.35, z=6.7)
    _line(ax, b, [(0.05, 0.18), (0.95, 0.18)], color=MS["RIGHT_BANK"], lw=1.35, z=6.7)
    ang = np.linspace(0.0, np.pi, 26)
    lu = 0.50 + 0.23 * np.cos(ang)
    lv = 0.52 + 0.30 * np.sin(ang)
    # Necks connecting cleanly into LB at y=0.44
    _line(ax, b, [(0.27, 0.44), (0.27, 0.52)], color=MS["DELTA_REMOVED"], lw=1.2, ls=DOTTED_LS, z=7.0)
    _line(ax, b, [(0.73, 0.44), (0.73, 0.52)], color=MS["DELTA_REMOVED"], lw=1.2, ls=DOTTED_LS, z=7.0)
    _line(ax, b, list(zip(lu, lv)), color=MS["DELTA_REMOVED"], lw=1.2, ls=DOTTED_LS, z=7.0)
    # Cut X mark
    _line(ax, b, [(0.44, 0.52), (0.56, 0.65)], color=MS["DELTA_REMOVED_EDGE"], lw=1.2, z=7.5)
    _line(ax, b, [(0.56, 0.52), (0.44, 0.65)], color=MS["DELTA_REMOVED_EDGE"], lw=1.2, z=7.5)


def _icon_step10_smooth(ax, b):
    t = np.linspace(0.05, 0.95, 30)
    cy = 0.50 + 0.14 * np.sin((t - 0.05) * 2.0 * np.pi / 0.90)
    lb = cy + 0.22
    rb = cy - 0.22
    jitter = 0.048 * np.sin(np.arange(len(t)) * 2.4)
    _poly(ax, b, list(zip(t, lb)) + list(zip(t[::-1], rb[::-1])),
          fc=MS["WATER_ACTIVE"], ec="none", alpha=0.58)
    _line(ax, b, list(zip(t, lb + jitter)), color=MS["DELTA_KEPT"], lw=0.85, ls=":")
    _line(ax, b, list(zip(t, lb)), color=MS["LEFT_BANK"], lw=1.35, z=6.8)
    _line(ax, b, list(zip(t, rb)), color=MS["RIGHT_BANK"], lw=1.35, z=6.8)
    _line(ax, b, list(zip(t, cy)), color=MS["CENTERLINE"], lw=0.85, ls="--", z=7.0)
    _poly(ax, b, [(0.40, 0.42), (0.56, 0.44), (0.52, 0.56), (0.38, 0.54)],
          fc=MS["ISLAND_CHAR"], ec=MS["ISLAND_CHAR_EDGE"], lw=0.55, z=6.6)


def _icon_post_splice(ax, b):
    _poly(ax, b, [(0.05, 0.24), (0.95, 0.24), (0.95, 0.76), (0.05, 0.76)],
          fc=MS["WATER_ACTIVE"], ec="none", alpha=0.58)
    _line(ax, b, [(0.05, 0.76), (0.95, 0.76)], color=MS["LEFT_BANK"], lw=1.25)
    _line(ax, b, [(0.05, 0.24), (0.95, 0.24)], color=MS["RIGHT_BANK"], lw=1.25)
    _line(ax, b, [(0.50, 0.10), (0.50, 0.90)], color=MS["TILE_SEAM"], lw=1.25, ls="--", z=7.2)


def _icon_post_guard(ax, b):
    # Tiny crossing navy/orange banklines corrected (maroon dashed defect crossed out!)
    _poly(ax, b, [(0.05, 0.24), (0.95, 0.24), (0.95, 0.76), (0.05, 0.76)],
          fc=MS["WATER_PERSISTENT"], ec="none", alpha=0.45)
    _line(ax, b, [(0.05, 0.72), (0.95, 0.72)], color=MS["LEFT_BANK"], lw=1.2, z=6.5)
    _line(ax, b, [(0.05, 0.28), (0.95, 0.28)], color=MS["RIGHT_BANK"], lw=1.2, z=6.5)
    # Defect crossing jump in maroon dashed + crisp X
    _line(ax, b, [(0.26, 0.72), (0.50, 0.16), (0.74, 0.72)],
          color=MS["DEFECT_CHORD"], lw=1.25, ls="--", z=6.8)
    _line(ax, b, [(0.44, 0.36), (0.56, 0.62)], color=MS["DELTA_REMOVED_EDGE"], lw=1.15, z=7.4)
    _line(ax, b, [(0.56, 0.36), (0.44, 0.62)], color=MS["DELTA_REMOVED_EDGE"], lw=1.15, z=7.4)


def _icon_post_outputs(ax, b):
    t = np.linspace(0.05, 0.95, 32)
    cy = 0.50 + 0.13 * np.sin((t - 0.05) * 2.0 * np.pi / 0.90)
    lb = cy + 0.24
    rb = cy - 0.24
    _poly(ax, b, list(zip(t, lb)) + list(zip(t[::-1], rb[::-1])),
          fc=MS["WATER_ACTIVE"], ec="none", alpha=0.84)
    _poly(ax, b, [(0.34, 0.42), (0.52, 0.48), (0.58, 0.62), (0.40, 0.60)],
          fc=MS["ISLAND_CHAR"], ec=MS["ISLAND_CHAR_EDGE"], lw=0.65, z=6.5)
    _line(ax, b, list(zip(t, lb)), color=MS["LEFT_BANK"], lw=1.35, z=6.8)
    _line(ax, b, list(zip(t, rb)), color=MS["RIGHT_BANK"], lw=1.35, z=6.8)
    _line(ax, b, list(zip(t, cy)), color=MS["CENTERLINE"], lw=0.9, ls="--", z=7.0)


# ---------------------------------------------------------------------------
# Bottom Visual Symbology Legend Strip (MASTER_SYMBOLOGY)
# ---------------------------------------------------------------------------
def _draw_legend_strip(ax: plt.Axes, x: float, y: float, w: float, h: float) -> None:
    ax.add_patch(FancyBboxPatch(
        (x, y), w, h,
        boxstyle="round,pad=0.0,rounding_size=0.8",
        facecolor="#FFFFFF", edgecolor="#94A3B8", linewidth=0.7, alpha=0.96, zorder=2.5,
    ))
    items_row1 = [
        ("patch", MS["WATER_ACTIVE"], MS["WATER_ACTIVE_EDGE"], "-", None, "Active water"),
        ("patch", MS["ISLAND_CHAR"], MS["ISLAND_CHAR_EDGE"], "-", None, "Island / char"),
        ("line", MS["LEFT_BANK"], None, "-", 1.4, "Left bank"),
        ("line", MS["RIGHT_BANK"], None, "-", 1.4, "Right bank"),
        ("line", MS["CENTERLINE"], None, "--", 1.0, "Centerline"),
        ("patch", MS["HAND_BARRIER"], "#334155", "-", "///", "HAND barrier"),
    ]
    items_row2 = [
        ("patch", MS["NODATA_VOID"], "#475569", "-", "xxx", "Nodata void"),
        ("patch", MS["DELTA_REMOVED"], MS["DELTA_REMOVED_EDGE"], DOTTED_LS, None, "Removed / cut"),
        ("patch", MS["DELTA_ADDED"], MS["DELTA_ADDED_EDGE"], "-", None, "Added / weld"),
        ("patch", MS["HLS_INFILL"], "#FFFFFF", "-", None, "HLS infill"),
        ("line", MS["TILE_SEAM"], None, "--", 1.2, "Tile seam"),
        ("line", MS["DEFECT_CHORD"], None, "--", 1.4, "Chord defect"),
    ]
    cw = (w - 2.4) / 6.0
    for r_idx, row in enumerate([items_row1, items_row2]):
        ry = y + h * (0.71 if r_idx == 0 else 0.29)
        for c_idx, (kind, fc, ec, ls, hatch_or_lw, lbl) in enumerate(row):
            ix = x + 1.4 + c_idx * cw
            if kind == "patch":
                ax.add_patch(Rectangle(
                    (ix, ry - 0.72), 2.55, 1.44,
                    facecolor=fc, edgecolor=ec, lw=0.82, ls=ls,
                    hatch=hatch_or_lw, zorder=4,
                ))
            else:
                ax.plot([ix, ix + 2.55], [ry, ry], color=fc, lw=hatch_or_lw, ls=ls,
                        solid_capstyle="round", zorder=4)
            ax.text(ix + 3.05, ry, lbl, ha="left", va="center",
                    fontsize=6.5, color="#1E293B", zorder=4)


# ---------------------------------------------------------------------------
# Main Builder
# ---------------------------------------------------------------------------
def build_figure(out_stem: Path) -> None:
    fs.apply_style("ems", base_fontsize=7.0, min_fontsize=MIN_PT)

    fig, ax = plt.subplots(figsize=(FIG_W_IN, FIG_H_IN))
    fig.subplots_adjust(left=0.0, right=1.0, top=1.0, bottom=0.0)
    ax.set_xlim(0, WORLD_W)
    ax.set_ylim(0, WORLD_H)
    ax.set_aspect("equal")
    ax.axis("off")

    fs.draw_river_cartography_bg(ax, WORLD_W, WORLD_H, seed_offset=0.4)

    # Title Cartouche
    ax.add_patch(FancyBboxPatch(
        (1.6, 119.7), WORLD_W - 3.2, 7.5,
        boxstyle="round,pad=0.0,rounding_size=1.2",
        facecolor=fs.RIVER_CERULEAN_DARK, edgecolor="none", zorder=2,
    ))
    xh = np.linspace(2.2, WORLD_W - 2.2, 160)
    for off, amp, alpha, lw in [(1.8, 0.9, 0.16, 2.2), (0.0, 0.7, 0.11, 1.4), (-1.9, 0.8, 0.14, 1.6)]:
        ax.plot(xh, 123.45 + off + amp * np.sin(0.08 * xh),
                color=MS["WATER_ACTIVE"], alpha=alpha, lw=lw, zorder=2.2)
    ax.text(WORLD_W * 0.5, 124.5,
            "RiverAnalysisTool: Optical-to-Bankline Extraction Workflow",
            ha="center", va="center", fontsize=11.0, fontweight="bold", color="#FFFFFF", zorder=4)
    ax.text(WORLD_W * 0.5, 121.45,
            "Phase 1: Optical Conditioning & Classification  ·  Phase 2: 10-Step Polygon-First Topology  ·  Mega-Corridor Stitching",
            ha="center", va="center", fontsize=6.7, color="#D8EEF7", zorder=4)

    # -----------------------------------------------------------------------
    # INPUTS & PRE-2016 SENSOR MODE GATE (y = 109.6 .. 118.2)
    # -----------------------------------------------------------------------
    b_in = _card(
        ax, 1.8, 109.6, 42.2, 8.6,
        "Inputs & Reach Specification",
        "Guide polyline · Corridor · Year/Season · Opt. DEM & exclusions",
        accent=P1_BAR, icon_box=(2.9, 113.4, 40.0, 3.6),
        title_fs=6.8, body_fs=6.5,
    )
    _icon_inputs(ax, b_in)

    fs.draw_meandering_channel_arrow(ax, [(44.0, 113.9), (47.2, 113.9)],
                                     head_len=3.2, head_w=2.0, wash_lw=2.8)

    _diamond(ax, 58.0, 113.9, 10.6, 4.1, "Year < 2016\nor LS-only?",
             ec=fs.RIVER_CERULEAN_DARK, fc=fs.ALLUVIAL_TINT, fs_pt=6.5)

    # Split pills — BOTH enter Phase 1 (1a-2b -> 3a/3b); LS-primary skips ONLY the S2 gate!
    _pill(ax, 72.4, 114.6, 25.8, 3.5, "Yes: Primary Landsat C2 L2",
          fc="#EFE3D5", ec=MS["LANDSAT"], tc="#4B2E14", fs_pt=6.5)
    _pill(ax, 72.4, 109.8, 25.8, 3.5, "No (2016+): Primary Sentinel-2",
          fc="#DCECE0", ec=MS["SENTINEL2"], tc="#1B3A23", fs_pt=6.5)
    fs.draw_ortho_river_connector(ax, [(68.6, 113.9), (70.5, 113.9), (70.5, 116.35), (72.4, 116.35)],
                                  core_color=MS["LANDSAT"], core_lw=0.9, show_wash=False, head_len=2.8, head_w=1.8)
    fs.draw_ortho_river_connector(ax, [(68.6, 113.9), (70.5, 113.9), (70.5, 111.55), (72.4, 111.55)],
                                  core_color=MS["SENTINEL2"], core_lw=0.9, show_wash=False, head_len=2.8, head_w=1.8)

    # Clean merge bar right above Phase 1 (explicitly noting LS-primary skips only the S2 gate!)
    ax.plot([98.2, 98.9, 98.9], [116.35, 116.35, 108.6], color=MS["LANDSAT"], lw=0.85, ls="--", zorder=2.5)
    ax.plot([85.3, 85.3], [109.8, 108.6], color=MS["SENTINEL2"], lw=0.95, zorder=2.5)
    ax.plot([50.0, 98.9], [108.6, 108.6], color=fs.RIVER_CERULEAN_DARK, lw=1.0, zorder=2.5)
    ax.text(72.0, 108.6, "Both → 1a–2b (LS-primary skips S2 gate)", ha="center", va="center",
            fontsize=6.5, color="#334155", fontweight="bold",
            bbox=dict(boxstyle="round,pad=0.08", facecolor="#FFFFFF", edgecolor="#94A3B8", lw=0.45), zorder=8)
    fs.draw_ortho_river_connector(ax, [(50.0, 108.6), (50.0, 107.6)],
                                  core_color=fs.RIVER_CERULEAN_DARK, core_lw=1.05, show_wash=False, head_len=2.6, head_w=1.7)

    # -----------------------------------------------------------------------
    # PHASE 1 BANNER (y = 104.4 .. 107.6)
    # -----------------------------------------------------------------------
    fs.draw_river_banner(
        ax, 1.8, 104.4, WORLD_W - 3.6, 3.2,
        "PHASE 1", "Optical Conditioning & Water Classification",
        "Stages 1–3 · All 3 Observation Branches",
        color=fs.RIVER_CERULEAN_DARK, accent=MS["WATER_ACTIVE"],
    )

    # Clean exit stub from PHASE 1 banner bottom into 1a
    fs.draw_ortho_river_connector(
        ax, [(13.2, 104.4), (13.2, 102.0)],
        core_color=fs.RIVER_CERULEAN_DARK, core_lw=1.05, show_wash=False, head_len=2.6, head_w=1.7,
    )

    # Row A: Stages 1a, 1b, 2a, 2b (y = 89.0 .. 102.0, h = 13.0 — taller open top gutter y=102..104.4!)
    cw1, gap1 = 22.8, 1.73
    x1_list = [1.8 + i * (cw1 + gap1) for i in range(4)]
    p1_specs = [
        ("1a", "50 km Guide Tiling", "Local UTM grids\n5 km overlap seam", _icon_stage1a_tiling),
        ("1b", "Radiometric Calib.", "PB 04.00 BOA offset\nguard (baseline align)", _icon_stage1b_boa),
        ("2a", "Cloud & Shadow Mask", "S2 SCL / LS QA_PIXEL\nBilinear · nearest QA", _icon_stage2a_cloud),
        ("2b", "Median Composite", "Chunked median stack\nUp to $K_{\\max}=5$ dates", _icon_stage2b_stack),
    ]
    for i, (bdg, t, bd, ic_fn) in enumerate(p1_specs):
        xx = x1_list[i]
        b = _card(
            ax, xx, 89.0, cw1, 13.0, t, bd,
            accent=P1_BAR, badge=bdg, badge_side="left",
            icon_box=(xx + 1.0, 96.2, cw1 - 2.0, 4.6),
            title_fs=6.65, body_fs=6.5,
        )
        ic_fn(ax, b)
        if i < 3:
            fs.draw_meandering_channel_arrow(
                ax, [(xx + cw1, 95.5), (xx + cw1 + gap1, 95.5)],
                head_len=2.7, head_w=1.7, wash_lw=2.4,
            )

    # Drop from 2b into Early-Stop Gate (open horizontal gutter y = 87.75)
    x2b_c = x1_list[3] + cw1 * 0.5
    fs.draw_ortho_river_connector(
        ax, [(x2b_c, 89.0), (x2b_c, 87.75), (12.8, 87.75), (12.8, 85.4)],
        core_color=P1_BAR, core_lw=1.0, wash_lw=2.6, head_len=2.8, head_w=1.8,
    )

    # Row B: Early-Stop Gate + 3 Observation Branches (y = 75.0 .. 86.1)
    _diamond(
        ax, 12.8, 80.5, 10.6, 4.9,
        "Cov > 99% & $n \\geq 2$\nOR  $n = K_{\\max}$?",
        ec=P1_BAR, fc=fs.ALLUVIAL_TINT, fs_pt=6.5,
    )
    # Calm amber dashed loop-back arrow (distinct from DELTA_REMOVED!) inside generous top gutter y = 103.35
    fs.draw_ortho_river_connector(
        ax, [(12.8, 75.6), (12.8, 74.1), (0.85, 74.1), (0.85, 103.35), (x2b_c, 103.35), (x2b_c, 102.0)],
        core_color=LOOP_AMBER, core_lw=0.95, ls=(0, (2.2, 1.6)), show_wash=False, head_len=2.7, head_w=1.7,
    )
    ax.text(12.2, 74.1, "No ($n<K_{\\max}$): next scene", ha="center", va="center",
            fontsize=6.5, color="#78350F", fontweight="bold",
            bbox=dict(boxstyle="round,pad=0.10", facecolor="#FFFBEB", edgecolor=LOOP_AMBER, lw=0.55, ls="--"), zorder=8)

    # 3 Explicit Branch Cards (calm cohesive bar accent, colored icons!)
    bw_br, bg_br = 22.6, 1.8
    xb_list = [26.8 + i * (bw_br + bg_br) for i in range(3)]
    br_specs = [
        ("B1", "S2 Sufficient", "Missing < 0.5%\nSkip Landsat → Stage 3", _icon_branch1_clean, "#F4FBF8"),
        ("B2", "S2 Gaps ≥ 0.5%", "HLS L5/7/8/9 infill\n$\\leq 2$ scenes · $n_{\\mathrm{obs}}=0$", _icon_branch2_hls, "#F8F5FC"),
        ("B3", "Zero S2 / Void", "3a: $n_{\\mathrm{S2}}=0$ → LS primary\n3b: $n_{\\mathrm{obs}}=0$ masked & logged", _icon_branch3_void, "#F6F8FA"),
    ]
    for i, (bdg, t, bd, ic_fn, fc_c) in enumerate(br_specs):
        xx = xb_list[i]
        b = _card(
            ax, xx, 75.0, bw_br, 11.1, t, bd,
            accent=P1_BAR, fc=fc_c, edge="#94A3B8", badge=bdg, badge_side="left",
            icon_box=(xx + 1.0, 81.1, bw_br - 2.0, 3.9),
            title_fs=6.6, body_fs=6.5,
        )
        ic_fn(ax, b)

    # Fork bus from Early-Stop Gate to all 3 branches
    ax.plot([23.4, 25.0, 25.0], [80.5, 80.5, 87.05], color=P1_BAR, lw=0.95, zorder=4)
    ax.plot([25.0, xb_list[2] + bw_br * 0.5], [87.05, 87.05], color=P1_BAR, lw=0.95, zorder=4)
    for i in range(3):
        xc = xb_list[i] + bw_br * 0.5
        fs.draw_ortho_river_connector(ax, [(xc, 87.05), (xc, 86.1)], core_color=P1_BAR,
                                      core_lw=0.95, show_wash=False, head_len=2.4, head_w=1.6)

    # Balanced converging merge bus dropping STRAIGHT into 3a top center (x = 25.3!)
    for i in range(3):
        xc = xb_list[i] + bw_br * 0.5
        ax.plot([xc, xc], [75.0, 73.2], color=P1_BAR, lw=0.9, zorder=4)
    ax.plot([25.3, xb_list[2] + bw_br * 0.5], [73.2, 73.2], color=P1_BAR, lw=1.0, zorder=4)
    fs.draw_ortho_river_connector(ax, [(25.3, 73.2), (25.3, 71.8)], core_color=P1_BAR,
                                  core_lw=1.05, wash_lw=2.8, head_len=2.8, head_w=1.8)

    # Row C: Stage 3a & Stage 3b (y = 61.4 .. 71.8, h = 10.4)
    b3a = _card(
        ax, 1.8, 61.4, 47.0, 10.4,
        "4 Spectral Indices (+ SWIR16 Guard)",
        "MNDWI · NDWI · NDVI · $\\mathrm{AWEI}_{\\mathrm{sh}}^*$  (B11 seed/edge check)",
        accent=P1_BAR, badge="3a", badge_side="left",
        icon_box=(2.9, 65.9, 44.8, 4.7),
        title_fs=6.75, body_fs=6.5,
    )
    _icon_stage3a_indices(ax, b3a)

    b3b = _card(
        ax, 51.2, 61.4, 47.0, 10.4,
        "Corridor-Seeded Clamped Otsu & Hysteresis",
        "256-bin seeded $T_w$ rails → 2-tier 8-conn. mask",
        accent=P1_BAR, badge="3b", badge_side="left",
        icon_box=(52.3, 65.9, 44.8, 4.7),
        title_fs=6.75, body_fs=6.5,
    )
    _icon_stage3b_otsu(ax, b3b)

    fs.draw_meandering_channel_arrow(ax, [(48.8, 66.6), (51.2, 66.6)],
                                     head_len=3.0, head_w=1.9, wash_lw=2.8)

    # Drop spine Stage 3b -> TOP of PHASE 2 banner
    fs.draw_ortho_river_connector(
        ax, [(74.7, 61.4), (74.7, 60.2), (50.0, 60.2), (50.0, 59.1)],
        core_color=fs.RIVER_CERULEAN_DARK, core_lw=1.1, wash_lw=2.9, head_len=2.8, head_w=1.8,
    )

    # -----------------------------------------------------------------------
    # PHASE 2 BANNER (y = 55.9 .. 59.1)
    # -----------------------------------------------------------------------
    fs.draw_river_banner(
        ax, 1.8, 55.9, WORLD_W - 3.6, 3.2,
        "PHASE 2", "Polygon-First Topology Reconstruction",
        "All 10 Individual Steps · Zero Collapsed Steps",
        color=P2_BAR, accent=MS["ISLAND_CHAR"],
    )

    # Clean exit stub from PHASE 2 banner bottom into Step 1
    fs.draw_ortho_river_connector(
        ax, [(10.85, 55.9), (10.85, 54.4)],
        core_color=P2_BAR, core_lw=1.05, show_wash=False, head_len=2.6, head_w=1.7,
    )

    # Row 1: Steps 1–5 (y = 40.0 .. 54.4, h = 14.4)
    cw2, gap2 = 18.1, 1.475
    x2_list = [1.8 + i * (cw2 + gap2) for i in range(5)]
    row1_steps = [
        ("S1", "Raw Water", "Vectorize &\nopen $r(\\Delta x)$", _icon_step1_raw, "-", "#FFFFFF", "#CBD5E1"),
        ("S2", "Reach Filter", "Span & lateral\nponds removed", _icon_step2_ponds, "-", "#FFFFFF", "#CBD5E1"),
        ("S3", "Island Fill", "Fill $\\leq A_{\\max}$;\nkeep chars", _icon_step3_islands, "-", "#FFFFFF", "#CBD5E1"),
        ("S4", "HAND Barrier", "GLO-30 relief\n$\\Delta Z_{\\mathrm{thr}}$ wall", _icon_step4_hand, "--", "#F5F7FA", MS["HAND_BARRIER"]),
        ("S5", "Cut & Weld", "Canal cut, braid\n& dam weld", _icon_step5_weld, "-", "#FFFFFF", "#CBD5E1"),
    ]
    for i, (bdg, t, bd, ic_fn, ls, fcc, edg) in enumerate(row1_steps):
        xx = x2_list[i]
        b = _card(
            ax, xx, 40.0, cw2, 14.4, t, bd,
            accent=P2_BAR if ls == "-" else MS["HAND_BARRIER"],
            fc=fcc, edge=edg, ls=ls, lw=0.95 if ls == "--" else 0.72,
            badge=bdg, badge_side="left",
            icon_box=(xx + 0.85, 47.4, cw2 - 1.7, 5.7),
            title_fs=6.6, body_fs=6.5,
        )
        ic_fn(ax, b)
        if ls == "--":
            ax.text(xx + cw2 - 0.55, 54.45, "opt-in", ha="right", va="center",
                    fontsize=6.5, fontweight="bold", color="#FFFFFF", zorder=6,
                    bbox=dict(boxstyle="round,pad=0.12,rounding_size=0.22",
                              facecolor=MS["HAND_BARRIER"], edgecolor="white", lw=0.45))
        if i < 4:
            fs.draw_meandering_channel_arrow(
                ax, [(xx + cw2, 47.2), (xx + cw2 + gap2, 47.2)],
                head_len=2.5, head_w=1.6, wash_lw=2.2,
            )

    # Clean rounded channel connector from Step 5 down & back to Step 6
    x5_c = x2_list[4] + cw2 * 0.5
    x6_c = x2_list[0] + cw2 * 0.5
    fs.draw_ortho_river_connector(
        ax, [(x5_c, 40.0), (x5_c, 38.75), (x6_c, 38.75), (x6_c, 37.4)],
        core_color=P2_BAR, core_lw=1.1, wash_lw=2.8, head_len=2.7, head_w=1.7,
    )

    # Row 2: Steps 6–10 (y = 23.0 .. 37.4, h = 14.4)
    row2_steps = [
        ("S6", "Belt Closing", "Adaptive close\n& stub prune", _icon_step6_belt),
        ("S7", "Voronoi Split", "Medial axis &\nL/R bank assign", _icon_step7_voronoi),
        ("S8", "Terminal Trim", "End-cap crop &\nspan clip", _icon_step8_trim),
        ("S9", "Loop Prune", "Hybrid trib. /\nhairpin cut", _icon_step9_loop),
        ("S10", "Smooth/Guard", "Snap, spur cut\n& 0-crossing", _icon_step10_smooth),
    ]
    for i, (bdg, t, bd, ic_fn) in enumerate(row2_steps):
        xx = x2_list[i]
        b = _card(
            ax, xx, 23.0, cw2, 14.4, t, bd,
            accent=P2_BAR, badge=bdg, badge_side="left",
            icon_box=(xx + 0.85, 30.4, cw2 - 1.7, 5.7),
            title_fs=6.6, body_fs=6.5,
        )
        ic_fn(ax, b)
        if i < 4:
            fs.draw_meandering_channel_arrow(
                ax, [(xx + cw2, 30.2), (xx + cw2 + gap2, 30.2)],
                head_len=2.5, head_w=1.6, wash_lw=2.2,
            )

    # Drop river spine Step 10 -> TOP of OUTPUT banner
    x10_c = x2_list[4] + cw2 * 0.5
    fs.draw_ortho_river_connector(
        ax, [(x10_c, 23.0), (x10_c, 21.85), (50.0, 21.85), (50.0, 20.9)],
        core_color=OUT_BAR, core_lw=1.1, wash_lw=2.8, head_len=2.7, head_w=1.7,
    )

    # -----------------------------------------------------------------------
    # POST-STEP BANNER (y = 17.7 .. 20.9)
    # -----------------------------------------------------------------------
    fs.draw_river_banner(
        ax, 1.8, 17.7, WORLD_W - 3.6, 3.2,
        "OUTPUT", "Mega-Corridor Stitching & Archival Products",
        "Corridors > 1,000 km · Topology Guaranteed",
        color=OUT_BAR, accent=MS["TILE_SEAM"],
    )

    fs.draw_ortho_river_connector(
        ax, [(10.3, 17.7), (10.3, 16.4)],
        core_color=OUT_BAR, core_lw=1.05, show_wash=False, head_len=2.5, head_w=1.6,
    )

    # Post-Step Row (y = 8.4 .. 16.6, h = 8.2 — generous bottom padding around bypass pill!)
    _diamond(ax, 10.3, 12.6, 8.4, 3.7, "Corridor\n> 1,000 km?",
             ec=OUT_BAR, fc=fs.ALLUVIAL_TINT, fs_pt=6.5)

    bsp = _card(
        ax, 20.8, 8.6, 23.8, 8.0,
        "Valley-Following Splice", "Geodesic chunk join",
        accent=OUT_BAR, icon_box=(21.7, 12.5, 22.0, 3.1),
        title_fs=6.6, body_fs=6.5,
    )
    _icon_post_splice(ax, bsp)

    bgr = _card(
        ax, 46.6, 8.6, 22.4, 8.0,
        "Spur & Crossing Guard", "Re-verify 0 crossings",
        accent=OUT_BAR, icon_box=(47.5, 12.5, 20.6, 3.1),
        title_fs=6.6, body_fs=6.5,
    )
    _icon_post_guard(ax, bgr)

    bout = _card(
        ax, 71.0, 8.4, 27.2, 8.2,
        "Final Archival Outputs", "Channel Poly · LB · RB · CL · Chars",
        accent=MS["ISLAND_CHAR_EDGE"], fc=fs.ALLUVIAL_TINT, edge=MS["ISLAND_CHAR_EDGE"], lw=1.05,
        icon_box=(71.9, 12.4, 25.4, 3.2),
        title_fs=6.7, body_fs=6.5, title_color="#3D2E0E",
    )
    _icon_post_outputs(ax, bout)

    fs.draw_meandering_channel_arrow(ax, [(18.7, 12.6), (20.8, 12.6)], core_color=MS["DELTA_ADDED"],
                                     head_len=2.6, head_w=1.7, show_wash=False)
    fs.draw_meandering_channel_arrow(ax, [(44.6, 12.6), (46.6, 12.6)], head_len=2.6, head_w=1.7, wash_lw=2.2)
    fs.draw_meandering_channel_arrow(ax, [(69.0, 12.6), (71.0, 12.6)], head_len=2.6, head_w=1.7, wash_lw=2.2)

    # No bypass underneath with generous bottom breathing room (y = 7.05)
    fs.draw_ortho_river_connector(
        ax, [(10.3, 8.9), (10.3, 7.05), (84.6, 7.05), (84.6, 8.4)],
        core_color="#64748B", core_lw=0.85, ls="--", show_wash=False, head_len=2.6, head_w=1.7,
    )
    ax.text(47.4, 7.05, "No (≤ 1,000 km): single-chunk export", ha="center", va="center",
            fontsize=6.5, color="#475569", fontweight="bold",
            bbox=dict(boxstyle="round,pad=0.12", facecolor="#FFFFFF", edgecolor="#94A3B8", lw=0.45), zorder=8)

    # Bottom Visual Symbology Legend Strip (y = 0.8 .. 5.7)
    _draw_legend_strip(ax, 1.8, 0.8, WORLD_W - 3.6, 4.9)

    n_adj = fs.enforce_print_font_floor(fig, target_width_in=FIG_W_IN, min_pt=MIN_PT)
    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved Fig 1 Workflow V2 (font-floor adjusted={n_adj}): {[str(p) for p in written]}")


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
