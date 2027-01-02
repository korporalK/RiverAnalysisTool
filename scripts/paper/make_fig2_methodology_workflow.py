"""Generate Article 2 Figure 2: River-Themed Analytical Workflow (fig2_methodology_workflow).

V2 — Polished after @visual-critic review:
- Full-page AGU layout (7.00 x 8.60 in, 1:1 print scale)
- LOCKED Master Symbology Namespace from fig_style.py (100% consistent palette)
- Calm cohesive track bars (Track A cerulean, Track B river-teal, Stage 3 slate /
  CQR slate-plum); red/blue/orange/emerald reserved strictly inside icons!
- Smooth x=25.3 alignment from A+B merge -> STAGE 3 banner -> 3.1 card
- Fixed B2 label ("25 rays (±3 W̄_n)"), upgraded A2 (displacement vectors),
  A4 (translucent blue curved river bend + R_c), 3.3 (model-family colors, zero
  LB/RB lookalikes), 3.1 (L8/S2 hairline ticks + -> divider), dotted legend swatch.
- ZERO hardcoded empirical results or raw Python kwargs.
- Enforces >= 6.5 pt print font floor at 7.00 in width.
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

FIG_W_IN = fs.AGU_FULL_WIDTH_IN  # 7.00 in
FIG_H_IN = 8.60
WORLD_W = 100.0
WORLD_H = WORLD_W * (FIG_H_IN / FIG_W_IN)  # 122.857

MIN_PT = 6.5
DOTTED_LS = (0, (1.4, 1.4))

# Cohesive calm track/stage top bar colors
S1_BAR = fs.RIVER_CERULEAN_DARK  # "#0B4F6C"
TA_BAR = fs.RIVER_CERULEAN       # "#126782"
TB_BAR = "#0B6B70"
S3_BAR = "#1B4353"


# ---------------------------------------------------------------------------
# Card, Mini-Graphic & Drawing Helpers
# ---------------------------------------------------------------------------
def _card(
    ax: plt.Axes,
    x: float,
    y: float,
    w: float,
    h: float,
    title: str,
    body: str = "",
    accent: str = TA_BAR,
    fc: str = "#FFFFFF",
    edge: str = "#CBD5E1",
    ls: str = "-",
    lw: float = 0.72,
    top_bar: bool = True,
    badge: str | None = None,
    badge_fc: str | None = None,
    title_fs: float = 6.7,
    body_fs: float = 6.5,
    title_color: str = "#0F172A",
    body_color: str = "#334155",
    icon_box: tuple[float, float, float, float] | None = None,
    body_ha: str = "center",
    zorder: float = 3.0,
) -> tuple[float, float, float, float] | None:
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
        ax.text(
            x + 0.60, y + h + 0.05, badge,
            ha="left", va="center", fontsize=6.5, fontweight="bold",
            color="#FFFFFF", zorder=zorder + 2.0,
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
        text_top = iy - 0.30
        text_bot = y + 0.42
        span = text_top - text_bot
        cx = x + w * 0.5
        if body:
            ax.text(cx, text_top - span * 0.24, title, ha="center", va="center",
                    fontsize=title_fs, fontweight="bold", color=title_color,
                    linespacing=1.05, zorder=zorder + 1.0)
            bx = (x + 0.9) if body_ha == "left" else cx
            ax.text(bx, text_bot + span * 0.33, body, ha=body_ha, va="center",
                    fontsize=body_fs, color=body_color, linespacing=1.10, zorder=zorder + 1.0)
        else:
            ax.text(cx, 0.5 * (text_top + text_bot), title, ha="center", va="center",
                    fontsize=title_fs, fontweight="bold", color=title_color,
                    linespacing=1.05, zorder=zorder + 1.0)
        return (ix, iy, iw, ih)

    cx = x + w * 0.5
    if body:
        ax.text(cx, y + h * 0.67, title, ha="center", va="center",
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


def _poly(ax, b, coords, fc, ec="none", lw=0.5, ls="-", alpha=1.0, hatch=None, z=5.0):
    ax.add_patch(MplPolygon(
        _pts_box(b, coords), closed=True, facecolor=fc, edgecolor=ec,
        linewidth=lw, linestyle=ls, alpha=alpha, hatch=hatch, zorder=z,
    ))


def _line(ax, b, coords, color, lw=0.9, ls="-", alpha=1.0, z=6.0):
    xs = [b[0] + u * b[2] for u, _ in coords]
    ys = [b[1] + v * b[3] for _, v in coords]
    ax.plot(xs, ys, color=color, lw=lw, ls=ls, alpha=alpha,
            solid_capstyle="round", solid_joinstyle="round", zorder=z)


def _diamond(ax, cx, cy, rx, ry, text, ec=S3_BAR, fc=fs.ALLUVIAL_TINT, fs_pt=6.5, z=5.0):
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
            fontweight="bold", color="#0F172A", linespacing=1.05, zorder=z + 0.6)


# ---------------------------------------------------------------------------
# Bespoke Mini-Graphic Illustrations (MASTER_SYMBOLOGY)
# ---------------------------------------------------------------------------
def _icon_archive(ax, b):
    for u0, u1, col, al in [(0.05, 0.56, MS["LANDSAT"], 0.72), (0.60, 0.95, MS["SENTINEL2"], 0.78)]:
        _poly(ax, b, [(u0, 0.22), (u1, 0.22), (u1, 0.78), (u0, 0.78)],
              fc=col, ec="#1E293B", lw=0.45, alpha=al)
    _poly(ax, b, [(0.16, 0.22), (0.23, 0.22), (0.23, 0.78), (0.16, 0.78)],
          fc=MS["NODATA_VOID"], ec="#475569", lw=0.5, hatch="xxx", z=6.2)
    _line(ax, b, [(0.05, 0.46), (0.28, 0.58), (0.55, 0.42), (0.78, 0.56), (0.95, 0.48)],
          color=MS["WATER_ACTIVE"], lw=2.0, z=6.6)
    _line(ax, b, [(0.05, 0.46), (0.28, 0.58), (0.55, 0.42), (0.78, 0.56), (0.95, 0.48)],
          color="#FFFFFF", lw=0.55, ls="--", z=6.8)


def _icon_datum(ax, b):
    t = np.linspace(0.06, 0.94, 40)
    v = 0.50 + 0.18 * np.sin((t - 0.06) * 2.0 * np.pi / 0.88)
    for gx in np.linspace(0.14, 0.86, 6):
        _line(ax, b, [(gx, 0.12), (gx, 0.88)], color="#94A3B8", lw=0.4, alpha=0.55)
    for gy in (0.25, 0.50, 0.75):
        _line(ax, b, [(0.06, gy), (0.94, gy)], color="#94A3B8", lw=0.4, alpha=0.55)
    for i, col in enumerate([MS["REACH_R1"], MS["REACH_R2"], MS["REACH_R3"], MS["REACH_R4"]]):
        s0, s1 = i * 10, min((i + 1) * 10 + 1, len(t))
        _line(ax, b, list(zip(t[s0:s1], v[s0:s1])), color=col, lw=2.1, z=6.8)
    _poly(ax, b, [(0.34, 0.68), (0.44, 0.68), (0.44, 0.84), (0.34, 0.84)],
          fc=MS["HAND_BARRIER"], ec="#334155", lw=0.45, hatch="///", z=6.5)


def _icon_a1_transects(ax, b):
    t = np.linspace(0.06, 0.94, 30)
    cy = 0.50 + 0.12 * np.sin((t - 0.06) * np.pi / 0.88)
    lb, rb = cy + 0.20, cy - 0.20
    _poly(ax, b, list(zip(t, lb)) + list(zip(t[::-1], rb[::-1])),
          fc=MS["WATER_PERSISTENT"], ec="none", alpha=0.72)
    _line(ax, b, list(zip(t, lb)), color=MS["LEFT_BANK"], lw=1.25, z=6.5)
    _line(ax, b, list(zip(t, rb)), color=MS["RIGHT_BANK"], lw=1.25, z=6.5)
    for idx in (4, 10, 15, 21, 26):
        _line(ax, b, [(t[idx], rb[idx] - 0.12), (t[idx], lb[idx] + 0.12)],
              color="#475569", lw=0.75, z=6.8)


def _icon_a2_scale(ax, b):
    # Crisp directional ↑/↓ displacement vectors (NO map-pin triangles!)
    _line(ax, b, [(0.10, 0.66), (0.90, 0.66)], color=MS["DELTA_KEPT"], lw=1.0, ls=":")
    _line(ax, b, [(0.10, 0.30), (0.90, 0.30)], color=MS["DELTA_KEPT"], lw=1.0, ls=":")
    _line(ax, b, [(0.10, 0.84), (0.90, 0.84)], color=MS["LEFT_BANK"], lw=1.35)
    _line(ax, b, [(0.10, 0.12), (0.90, 0.12)], color=MS["RIGHT_BANK"], lw=1.35)
    # Erosion retreat vector (up/outward red) & Accretion advance vector (up/inward blue)
    ax.add_patch(FancyArrowPatch(_pt_box(b, 0.36, 0.66), _pt_box(b, 0.36, 0.84),
                                 arrowstyle="-|>,head_length=2.8,head_width=1.8",
                                 color=MS["EROSION"], lw=1.2, zorder=7.3))
    ax.add_patch(FancyArrowPatch(_pt_box(b, 0.64, 0.30), _pt_box(b, 0.64, 0.12),
                                 arrowstyle="-|>,head_length=2.8,head_width=1.8",
                                 color=MS["ACCRETION"], lw=1.2, zorder=7.3))


def _icon_a3_lod(ax, b):
    _poly(ax, b, [(0.06, 0.34), (0.94, 0.34), (0.94, 0.66), (0.06, 0.66)],
          fc=MS["DELTA_KEPT"], ec="#64748B", lw=0.45, ls="--", alpha=0.72)
    _line(ax, b, [(0.06, 0.50), (0.94, 0.50)], color="#475569", lw=0.6, ls=":")
    pts = [(0.12, 0.54), (0.28, 0.44), (0.46, 0.84), (0.62, 0.52), (0.78, 0.16), (0.90, 0.46)]
    _line(ax, b, pts, color=MS["LEFT_BANK"], lw=0.95, z=6.6)
    for u, v, col in [(0.46, 0.84, MS["EROSION"]), (0.78, 0.16, MS["ACCRETION"]), (0.28, 0.44, "#64748B")]:
        px, py = _pt_box(b, u, v)
        ax.add_patch(Circle((px, py), 0.08 * min(b[2], b[3]), fc=col, ec="white", lw=0.45, zorder=7.2))


def _icon_a4_morpho(ax, b):
    # Translucent sky-blue curved river bend + center dot + dashed R_c radius
    ang = np.linspace(0.14 * np.pi, 0.86 * np.pi, 32)
    u_o, v_o = 0.50 + 0.42 * np.cos(ang), 0.18 + 0.64 * np.sin(ang)
    u_i, v_i = 0.50 + 0.27 * np.cos(ang), 0.18 + 0.41 * np.sin(ang)
    _poly(ax, b, list(zip(u_o, v_o)) + list(zip(u_i[::-1], v_i[::-1])),
          fc=MS["WATER_ACTIVE"], ec=MS["WATER_ACTIVE_EDGE"], lw=0.45, alpha=0.68, z=6.1)
    u_c, v_c = 0.50 + 0.345 * np.cos(ang), 0.18 + 0.525 * np.sin(ang)
    _line(ax, b, list(zip(u_c, v_c)), color=MS["LEFT_BANK"], lw=1.2, z=6.6)
    _line(ax, b, [(0.50, 0.18), (0.73, 0.60)], color=MS["CENTERLINE"], lw=0.85, ls="--", z=6.8)
    px, py = _pt_box(b, 0.50, 0.18)
    ax.add_patch(Circle((px, py), 0.055 * min(b[2], b[3]), fc=MS["CENTERLINE"], ec="white", lw=0.45, zorder=7.2))


def _icon_b1_area(ax, b):
    _poly(ax, b, [(0.08, 0.20), (0.92, 0.20), (0.92, 0.80), (0.08, 0.80)],
          fc=MS["WATER_ACTIVE"], ec=MS["WATER_ACTIVE_EDGE"], lw=0.55, alpha=0.88)
    _poly(ax, b, [(0.26, 0.36), (0.58, 0.34), (0.66, 0.60), (0.40, 0.68), (0.22, 0.52)],
          fc=MS["ISLAND_CHAR"], ec=MS["ISLAND_CHAR_EDGE"], lw=0.7, z=6.5)


def _icon_b2_braiding(ax, b):
    for v_ch in (0.28, 0.52, 0.74):
        _poly(ax, b, [(0.06, v_ch - 0.06), (0.94, v_ch - 0.04),
                      (0.94, v_ch + 0.06), (0.06, v_ch + 0.04)],
              fc=MS["WATER_ACTIVE"], ec=MS["WATER_ACTIVE_EDGE"], lw=0.35, alpha=0.92)
    for rx in (0.24, 0.50, 0.76):
        _line(ax, b, [(rx, 0.10), (rx, 0.90)], color=MS["DELTA_ADDED"], lw=1.15, z=6.8)


def _icon_b3_disk(ax, b):
    _poly(ax, b, [(0.06, 0.18), (0.94, 0.18), (0.94, 0.58), (0.06, 0.58)],
          fc=MS["WATER_PERSISTENT"], ec=MS["WATER_ACTIVE_EDGE"], lw=0.5, alpha=0.88)
    _poly(ax, b, [(0.16, 0.58), (0.68, 0.58), (0.68, 0.68), (0.16, 0.68)],
          fc=MS["DELTA_REMOVED"], ec=MS["DELTA_REMOVED_EDGE"], lw=0.8, ls=DOTTED_LS, alpha=0.9, z=6.6)
    px, py = _pt_box(b, 0.76, 0.63)
    ax.add_patch(Circle((px, py), 0.21 * min(b[2], b[3]), fc="#FFFFFF",
                        ec=fs.RIVER_CERULEAN_DARK, lw=1.0, ls="--", alpha=0.92, zorder=7.0))
    ax.add_patch(Circle((px, py), 0.04 * min(b[2], b[3]), fc=fs.RIVER_CERULEAN_DARK, ec="none", zorder=7.3))


def _icon_b4_budget(ax, b):
    _line(ax, b, [(0.50, 0.12), (0.50, 0.88)], color="#0F172A", lw=0.95, z=6.5)
    for vy, ero, acc in [(0.68, 0.34, 0.26), (0.44, 0.20, 0.34), (0.20, 0.16, 0.22)]:
        px_e, py = _pt_box(b, 0.50 - ero, vy)
        ax.add_patch(Rectangle((px_e, py), ero * b[2], 0.15 * b[3],
                               facecolor=MS["EROSION"], edgecolor="#6E0F1C", lw=0.45, zorder=6.2))
        px_a, _ = _pt_box(b, 0.50, vy)
        ax.add_patch(Rectangle((px_a, py), acc * b[2], 0.15 * b[3],
                               facecolor=MS["ACCRETION"], edgecolor="#133E68", lw=0.45, zorder=6.2))


def _icon_31_forensics(ax, b):
    # Paired L8 (umber top hairline) -> S2 (green top hairline) + spillover crimson blob
    _poly(ax, b, [(0.05, 0.20), (0.44, 0.20), (0.44, 0.78), (0.05, 0.78)],
          fc="#EFE3D5", ec=MS["LANDSAT"], lw=0.55, alpha=0.82)
    _line(ax, b, [(0.05, 0.78), (0.44, 0.78)], color=MS["LANDSAT"], lw=1.6, z=6.5)
    _poly(ax, b, [(0.05, 0.38), (0.44, 0.44), (0.44, 0.62), (0.05, 0.56)],
          fc=MS["WATER_ACTIVE"], ec=MS["WATER_ACTIVE_EDGE"], lw=0.4)
    # Tiny divider arrow
    ax.add_patch(FancyArrowPatch(_pt_box(b, 0.46, 0.50), _pt_box(b, 0.54, 0.50),
                                 arrowstyle="-|>,head_length=2.4,head_width=1.6",
                                 color="#334155", lw=0.9, zorder=7.2))
    _poly(ax, b, [(0.56, 0.20), (0.95, 0.20), (0.95, 0.78), (0.56, 0.78)],
          fc="#DCECE0", ec=MS["SENTINEL2"], lw=0.55, alpha=0.82)
    _line(ax, b, [(0.56, 0.78), (0.95, 0.78)], color=MS["SENTINEL2"], lw=1.6, z=6.5)
    _poly(ax, b, [(0.56, 0.44), (0.95, 0.38), (0.95, 0.56), (0.56, 0.62)],
          fc=MS["WATER_ACTIVE"], ec=MS["WATER_ACTIVE_EDGE"], lw=0.4)
    _poly(ax, b, [(0.64, 0.61), (0.87, 0.61), (0.83, 0.75), (0.68, 0.74)],
          fc=MS["DELTA_REMOVED"], ec=MS["DELTA_REMOVED_EDGE"], lw=0.75, ls=DOTTED_LS, z=6.8)


def _icon_32_hotspots(ax, b):
    _line(ax, b, [(0.06, 0.45), (0.94, 0.45)], color=MS["TILE_SEAM"], lw=0.85, ls="--")
    _line(ax, b, [(0.08, 0.28), (0.24, 0.36), (0.38, 0.78), (0.52, 0.34)],
          color=MS["LEFT_BANK"], lw=1.15, z=6.6)
    _poly(ax, b, [(0.55, 0.16), (0.64, 0.16), (0.64, 0.84), (0.55, 0.84)],
          fc=MS["NODATA_VOID"], ec="#64748B", lw=0.45, hatch="xxx", z=6.2)
    _line(ax, b, [(0.67, 0.32), (0.80, 0.68), (0.92, 0.30)],
          color=MS["LEFT_BANK"], lw=1.15, z=6.6)
    for u, v in [(0.38, 0.78), (0.80, 0.68)]:
        px, py = _pt_box(b, u, v)
        ax.add_patch(Circle((px, py), 0.085 * min(b[2], b[3]), fc=MS["EROSION"], ec="white", lw=0.45, zorder=7.2))


def _icon_33_models(ax, b):
    # Single historical centerline branching into 3 model-family trajectories (ZERO LB/RB lookalikes!)
    _line(ax, b, [(0.07, 0.48), (0.38, 0.48)], color=MS["CENTERLINE"], lw=1.35, z=6.5)
    _line(ax, b, [(0.38, 0.48), (0.93, 0.48)], color=MS["FORECAST_NULL"], lw=1.05, ls="--", z=6.6)
    _line(ax, b, [(0.38, 0.48), (0.93, 0.76)], color=MS["CONFIG_BR"], lw=1.15, z=6.6)
    _line(ax, b, [(0.38, 0.48), (0.93, 0.24)], color=MS["CQR_CORRIDOR"], lw=1.15, z=6.6)
    px, py = _pt_box(b, 0.38, 0.48)
    ax.add_patch(Circle((px, py), 0.065 * min(b[2], b[3]), fc=fs.RIVER_CERULEAN_DARK, ec="white", lw=0.45, zorder=7.2))


def _icon_34_cqr(ax, b):
    _poly(ax, b, [(0.36, 0.50), (0.94, 0.88), (0.94, 0.12)],
          fc=MS["CQR_PI95"], ec=MS["CQR_CORRIDOR"], lw=0.7, ls="--", z=6.0)
    _poly(ax, b, [(0.36, 0.50), (0.94, 0.70), (0.94, 0.30)],
          fc=MS["CQR_PI68"], ec=MS["CQR_CORRIDOR"], lw=0.6, z=6.3)
    _line(ax, b, [(0.06, 0.38), (0.20, 0.48), (0.36, 0.50)],
          color=MS["CENTERLINE"], lw=1.35, z=6.8)
    _line(ax, b, [(0.36, 0.50), (0.94, 0.53)],
          color=MS["CQR_CORRIDOR"], lw=1.25, ls="--", z=6.9)
    px, py = _pt_box(b, 0.36, 0.50)
    ax.add_patch(Circle((px, py), 0.06 * min(b[2], b[3]), fc=MS["CQR_CORRIDOR"], ec="white", lw=0.45, zorder=7.3))


# ---------------------------------------------------------------------------
# Bottom Visual Symbology Legend Strip (Shared MASTER_SYMBOLOGY)
# ---------------------------------------------------------------------------
def _draw_legend_strip(ax: plt.Axes, x: float, y: float, w: float, h: float) -> None:
    ax.add_patch(FancyBboxPatch(
        (x, y), w, h,
        boxstyle="round,pad=0.0,rounding_size=0.8",
        facecolor="#FFFFFF", edgecolor="#94A3B8", linewidth=0.7, alpha=0.96, zorder=2.5,
    ))
    row1 = [
        ("patch", MS["WATER_ACTIVE"], MS["WATER_ACTIVE_EDGE"], "-", None, "Active water"),
        ("patch", MS["ISLAND_CHAR"], MS["ISLAND_CHAR_EDGE"], "-", None, "Island / char"),
        ("line", MS["LEFT_BANK"], None, "-", 1.4, "Left bank"),
        ("line", MS["RIGHT_BANK"], None, "-", 1.4, "Right bank"),
        ("patch", MS["EROSION"], "#6E0F1C", "-", None, "Erosion"),
        ("patch", MS["ACCRETION"], "#133E68", "-", None, "Accretion"),
    ]
    row2 = [
        ("patch", MS["DELTA_REMOVED"], MS["DELTA_REMOVED_EDGE"], DOTTED_LS, None, "Sliver / cut"),
        ("patch", MS["NODATA_VOID"], "#475569", "-", "xxx", "Nodata void"),
        ("patch", MS["LANDSAT"], "#4B2E14", "-", None, "Landsat 30 m"),
        ("patch", MS["SENTINEL2"], "#1F3B25", "-", "///", "Sentinel-2"),
        ("patch", MS["CQR_PI95"], MS["CQR_CORRIDOR"], "--", None, "CQR 68/95%"),
        ("line", MS["FORECAST_NULL"], None, "--", 1.2, "Null fallback"),
    ]
    cw = (w - 2.4) / 6.0
    for r_idx, row in enumerate([row1, row2]):
        ry = y + h * (0.71 if r_idx == 0 else 0.29)
        for c_idx, (kind, fc, ec, ls, h_or_lw, lbl) in enumerate(row):
            ix = x + 1.3 + c_idx * cw
            if kind == "patch":
                ax.add_patch(Rectangle(
                    (ix, ry - 0.72), 2.5, 1.44,
                    facecolor=fc, edgecolor=ec, lw=0.82, ls=ls,
                    hatch=h_or_lw, zorder=4,
                ))
            else:
                ax.plot([ix, ix + 2.5], [ry, ry], color=fc, lw=h_or_lw, ls=ls,
                        solid_capstyle="round", zorder=4)
            ax.text(ix + 2.95, ry, lbl, ha="left", va="center",
                    fontsize=6.5, color="#1E293B", zorder=4)


# ---------------------------------------------------------------------------
# Main Builder
# ---------------------------------------------------------------------------
def build_figure(out_stem: Path) -> None:
    fs.apply_style("agu", base_fontsize=7.0, min_fontsize=MIN_PT)

    fig, ax = plt.subplots(figsize=(FIG_W_IN, FIG_H_IN))
    fig.subplots_adjust(left=0.0, right=1.0, top=1.0, bottom=0.0)
    ax.set_xlim(0, WORLD_W)
    ax.set_ylim(0, WORLD_H)
    ax.set_aspect("equal")
    ax.axis("off")

    fs.draw_river_cartography_bg(ax, WORLD_W, WORLD_H, seed_offset=1.6)

    # Title Cartouche
    ax.add_patch(FancyBboxPatch(
        (1.6, 114.2), WORLD_W - 3.2, 7.6,
        boxstyle="round,pad=0.0,rounding_size=1.2",
        facecolor=S1_BAR, edgecolor="none", zorder=2,
    ))
    xh = np.linspace(2.2, WORLD_W - 2.2, 160)
    for off, amp, alpha, lw in [(1.8, 0.9, 0.16, 2.2), (0.0, 0.7, 0.11, 1.4), (-1.9, 0.8, 0.14, 1.6)]:
        ax.plot(xh, 118.0 + off + amp * np.sin(0.08 * xh + 0.8),
                color=MS["WATER_ACTIVE"], alpha=alpha, lw=lw, zorder=2.2)
    ax.text(WORLD_W * 0.5, 119.1,
            "Brahmaputra–Yarlung–Jamuna Analytical & Forecasting Workflow",
            ha="center", va="center", fontsize=10.6, fontweight="bold", color="#FFFFFF", zorder=4)
    ax.text(WORLD_W * 0.5, 116.0,
            "Stage 1: Annual Archive & Datum  ·  Stage 2: 2-Way Parallel Fork (Tracks A & B)  ·  Stage 3: Forensics, Forecast & CQR",
            ha="center", va="center", fontsize=6.6, color="#D8EEF7", zorder=4)

    # =======================================================================
    # STAGE 1: Annual Optical Archive & Corridor Datum
    # =======================================================================
    fs.draw_river_banner(
        ax, 1.8, 109.2, WORLD_W - 3.6, 3.3,
        "STAGE 1", "Annual Optical Archive & Geodetic Datum",
        "1996–2025 · Continuous TM CRS",
        color=S1_BAR, accent=MS["WATER_ACTIVE"],
    )

    b_s1a = _card(
        ax, 1.8, 95.8, 46.8, 12.0,
        "Annual Optical Archive (1996–2025)",
        "30 annual composites · Landsat 30 m & S2 20 m\nResidual 1999 void masked & flagged ($n_{\\mathrm{obs}}=0$)",
        accent=S1_BAR, icon_box=(3.0, 102.0, 44.4, 4.7),
        title_fs=6.8, body_fs=6.5,
    )
    _icon_archive(ax, b_s1a)

    b_s1b = _card(
        ax, 51.4, 95.8, 46.8, 12.0,
        "Corridor Transverse Mercator Datum",
        "4 reaches (R1–R4) · Local linear $k$ & areal $k_A$\nBedrock control scatter datum at R2 gorge",
        accent=S1_BAR, icon_box=(52.6, 102.0, 44.4, 4.7),
        title_fs=6.8, body_fs=6.5,
    )
    _icon_datum(ax, b_s1b)

    fs.draw_meandering_channel_arrow(ax, [(48.6, 101.8), (51.4, 101.8)],
                                     head_len=2.9, head_w=1.8, wash_lw=2.8)

    fs.draw_ortho_river_connector(
        ax, [(74.8, 95.8), (74.8, 94.5), (50.0, 94.5), (50.0, 93.3)],
        core_color=S1_BAR, core_lw=1.1, wash_lw=2.9, head_len=2.8, head_w=1.8,
    )

    # =======================================================================
    # STAGE 2: True 2-Way Parallel Fork (Track A | Track B)
    # =======================================================================
    fs.draw_river_banner(
        ax, 1.8, 90.0, WORLD_W - 3.6, 3.3,
        "STAGE 2", "Two-Way Parallel Measurement Fork",
        "Track A (Transects)  ‖  Track B (Mass Balance)",
        color=TB_BAR, accent=MS["ISLAND_CHAR"],
    )

    ax.text(2.4, 87.3, "Track A — Orthogonal Transect Kinematics",
            ha="left", va="center", fontsize=6.6, fontweight="bold", color=TA_BAR,
            bbox=dict(boxstyle="round,pad=0.18", facecolor="#E8F3F7", edgecolor=TA_BAR, lw=0.6), zorder=4)
    ax.text(2.4, 67.6, "Track B — Polygon Mass Balance & Braiding",
            ha="left", va="center", fontsize=6.6, fontweight="bold", color=TB_BAR,
            bbox=dict(boxstyle="round,pad=0.18", facecolor="#E6F4F3", edgecolor=TB_BAR, lw=0.6), zorder=4)

    # Left symmetric 2-way parallel split bus exiting bottom of STAGE 2 banner
    ax.plot([0.85, 0.85], [89.2, 58.4], color=S1_BAR, lw=1.05, zorder=2.5)
    ax.plot([0.85, 13.0], [89.2, 89.2], color=S1_BAR, lw=1.05, zorder=2.5)
    ax.plot([13.0, 13.0], [90.0, 89.2], color=S1_BAR, lw=1.05, zorder=2.5)
    fs.draw_ortho_river_connector(ax, [(0.85, 78.0), (2.2, 78.0)], core_color=TA_BAR,
                                  core_lw=1.0, show_wash=False, head_len=2.5, head_w=1.6)
    fs.draw_ortho_river_connector(ax, [(0.85, 58.4), (2.2, 58.4)], core_color=TB_BAR,
                                  core_lw=1.0, show_wash=False, head_len=2.5, head_w=1.6)

    # Track A (cohesive cerulean top bars!)
    cw_t, gap_t = 22.0, 2.0
    xt = [2.2 + i * (cw_t + gap_t) for i in range(4)]
    track_a = [
        ("A1", "200 m Transects", "Orthogonal LB, RB\n& CL rays", _icon_a1_transects),
        ("A2", "Local Scale $k$", "Ellipsoidal $k$ & sign\n$\\mathrm{NBM}_L, \\mathrm{NBM}_R, \\Delta W$", _icon_a2_scale),
        ("A3", "$\\mathrm{LoD}_{95}$ Screen", "Sensor-pair $|\\Delta d| >$\n$\\mathrm{LoD}_{95}$ noise band", _icon_a3_lod),
        ("A4", "Morphometrics", "EPR, LRR, $\\kappa$, $R_c/W_n$\n& fluvial regimes", _icon_a4_morpho),
    ]
    for i, (tag, t, bd, ic_fn) in enumerate(track_a):
        xx = xt[i]
        b = _card(
            ax, xx, 70.6, cw_t, 14.8, t, bd,
            accent=TA_BAR, badge=tag,
            icon_box=(xx + 1.0, 78.2, cw_t - 2.0, 5.7),
            title_fs=6.65, body_fs=6.5,
        )
        ic_fn(ax, b)
        if i < 3:
            fs.draw_meandering_channel_arrow(ax, [(xx + cw_t, 78.0), (xx + cw_t + gap_t, 78.0)],
                                             core_color=TA_BAR, head_len=2.7, head_w=1.7, wash_lw=2.2)

    # Track B (cohesive river-teal top bars! Fixed B2 label: "25 rays (±3 W̄_n)")
    track_b = [
        ("B1", "Area $k_A$ & $W_{\\mathrm{eff}}$", "Ellipsoidal $k_A$;\n$A_{\\mathrm{env}}, A_{\\mathrm{wet}}, A_{\\mathrm{isl}}$", _icon_b1_area),
        ("B2", "Local Braiding", "25 rays ($\\pm 3\\,\\overline{W}_n$)\n5–95% reach axis", _icon_b2_braiding),
        ("B3", "Disk $\\mathrm{LoD}/2$ Open", "Rolling circle trims\nthin sliver noise", _icon_b3_disk),
        ("B4", "Turnover Budget", "Erosion / accretion\n& net mass balance", _icon_b4_budget),
    ]
    for i, (tag, t, bd, ic_fn) in enumerate(track_b):
        xx = xt[i]
        b = _card(
            ax, xx, 51.0, cw_t, 14.8, t, bd,
            accent=TB_BAR, badge=tag,
            icon_box=(xx + 1.0, 58.6, cw_t - 2.0, 5.7),
            title_fs=6.65, body_fs=6.5,
        )
        ic_fn(ax, b)
        if i < 3:
            fs.draw_meandering_channel_arrow(ax, [(xx + cw_t, 58.4), (xx + cw_t + gap_t, 58.4)],
                                             core_color=TB_BAR, head_len=2.7, head_w=1.7, wash_lw=2.2)

    # Right merge collector aligned to x = 25.3 (exact same x as exit into 3.1!)
    ax.plot([96.2, 98.4, 98.4], [78.0, 78.0, 58.4], color=S1_BAR, lw=1.05, zorder=2.5)
    ax.plot([96.2, 98.4], [58.4, 58.4], color=S1_BAR, lw=1.05, zorder=2.5)
    ax.text(98.4, 68.2, "A+B", ha="center", va="center", fontsize=6.5, fontweight="bold",
            color="#FFFFFF", zorder=6,
            bbox=dict(boxstyle="round,pad=0.14", facecolor=S1_BAR, edgecolor="white", lw=0.45))
    fs.draw_ortho_river_connector(
        ax, [(98.4, 58.4), (98.4, 49.65), (25.3, 49.65), (25.3, 48.5)],
        core_color=S3_BAR, core_lw=1.1, wash_lw=2.9, head_len=2.8, head_w=1.8,
    )

    # =======================================================================
    # STAGE 3: Sequential Forensics, Screening & Probabilistic Forecasting
    # =======================================================================
    fs.draw_river_banner(
        ax, 1.8, 45.2, WORLD_W - 3.6, 3.3,
        "STAGE 3", "Forensics, Screening & Probabilistic Forecasting",
        "Strict-OOS Validation · Screening Envelopes to 2050",
        color=S3_BAR, accent=MS["CQR_PI68"],
    )

    # Exact x = 25.3 continuity exiting STAGE 3 banner bottom into 3.1!
    fs.draw_ortho_river_connector(
        ax, [(25.3, 45.2), (25.3, 43.6)],
        core_color=S3_BAR, core_lw=1.05, show_wash=False, head_len=2.6, head_w=1.7,
    )

    b31 = _card(
        ax, 1.8, 29.0, 47.0, 14.6,
        "Stage-vs-Sensor & Floodplain-Spillover Forensics",
        "Paired L8 / S2 winter audit · intra-winter drift\nLateral-band spillover & residual void separation",
        accent=S3_BAR, badge="3.1",
        icon_box=(3.0, 36.2, 44.6, 6.0),
        title_fs=6.65, body_fs=6.5,
    )
    _icon_31_forensics(ax, b31)

    b32 = _card(
        ax, 51.2, 29.0, 47.0, 14.6,
        "Quality Rules, Jumps, Trends & Hotspots",
        "Quality flags · jumps · Hamed–Rao MK · Pettitt break\nGap-broken $G_i^*$ hotspots (FDR, Bartlett $N_{\\mathrm{eff}}$)",
        accent=S3_BAR, badge="3.2",
        icon_box=(52.4, 36.2, 44.6, 6.0),
        title_fs=6.65, body_fs=6.5,
    )
    _icon_32_hotspots(ax, b32)

    fs.draw_meandering_channel_arrow(ax, [(48.8, 36.3), (51.2, 36.3)],
                                     core_color=S3_BAR, head_len=2.9, head_w=1.8, wash_lw=2.8)

    fs.draw_ortho_river_connector(
        ax, [(74.7, 29.0), (74.7, 27.3), (17.2, 27.3), (17.2, 25.2)],
        core_color=S3_BAR, core_lw=1.1, wash_lw=2.9,
    )

    b33 = _card(
        ax, 1.8, 8.4, 30.8, 16.8,
        "Coupled Forecasting",
        "Targets: $(\\Delta C,\\,\\Delta \\ln W_n)$\n10 models in 3 families:\nNull/Kin. · Lin./ML · State/Hyb.\n4-axis causal CV ($t_1 \\geq 2016$)",
        accent=S3_BAR, badge="3.3",
        icon_box=(2.9, 18.6, 28.6, 5.1),
        title_fs=6.65, body_fs=6.5,
    )
    _icon_33_models(ax, b33)

    fs.draw_meandering_channel_arrow(ax, [(32.6, 16.8), (34.4, 16.8)],
                                     core_color=S3_BAR, head_len=2.5, head_w=1.6, wash_lw=2.2)

    _diamond(
        ax, 43.2, 16.8, 8.6, 5.1,
        "$\\mathrm{SS}_{\\mathrm{zero}} > 0$\n&\nST-CV $> 0$?",
        ec=S3_BAR, fc=fs.ALLUVIAL_TINT, fs_pt=6.5,
    )

    _card(
        ax, 54.0, 18.8, 15.8, 6.2,
        "Retain Model", "Active forecast",
        accent=MS["DELTA_ADDED"], fc="#EFFAF5", edge=MS["DELTA_ADDED"],
        title_fs=6.6, body_fs=6.5, title_color=MS["DELTA_ADDED_EDGE"],
    )
    _card(
        ax, 54.0, 8.6, 15.8, 6.2,
        "Fallback Null", "Zero-shift persist.",
        accent=MS["FORECAST_NULL"], fc="#F3F4F6", edge=MS["FORECAST_NULL"], ls="--",
        title_fs=6.6, body_fs=6.5, title_color="#374151",
    )

    fs.draw_ortho_river_connector(ax, [(51.8, 16.8), (52.9, 16.8), (52.9, 21.9), (54.0, 21.9)],
                                  core_color=MS["DELTA_ADDED"], core_lw=0.95, show_wash=False, head_len=2.5, head_w=1.6)
    ax.text(52.2, 23.8, "Yes", ha="center", va="center", fontsize=6.5, fontweight="bold",
            color="#FFFFFF", zorder=8,
            bbox=dict(boxstyle="round,pad=0.10", facecolor=MS["DELTA_ADDED"], edgecolor="white", lw=0.4))

    fs.draw_ortho_river_connector(ax, [(43.2, 11.7), (43.2, 7.6), (52.9, 7.6), (52.9, 11.7), (54.0, 11.7)],
                                  core_color=MS["FORECAST_NULL"], core_lw=0.9, ls="--", show_wash=False, head_len=2.5, head_w=1.6)
    ax.text(48.0, 7.6, "No", ha="center", va="center", fontsize=6.5, fontweight="bold",
            color="#FFFFFF", zorder=8,
            bbox=dict(boxstyle="round,pad=0.10", facecolor=MS["FORECAST_NULL"], edgecolor="white", lw=0.4))

    b34 = _card(
        ax, 72.0, 8.4, 26.2, 16.8,
        "Strict-OOS CQR",
        "68% & 95% PI to 2050\nBlock-OOS · Winkler check\n(screening envelope;\nnot setback / flood line)",
        accent=MS["CQR_CORRIDOR"], fc="#F9F7FB", edge=MS["CQR_CORRIDOR"], lw=1.0, badge="3.4",
        icon_box=(73.1, 18.6, 24.0, 5.1),
        title_fs=6.65, body_fs=6.5, title_color="#3E3249",
    )
    _icon_34_cqr(ax, b34)

    fs.draw_meandering_channel_arrow(ax, [(69.8, 21.9), (72.0, 21.9)],
                                     core_color=MS["DELTA_ADDED"], head_len=2.5, head_w=1.6, show_wash=False)
    fs.draw_meandering_channel_arrow(ax, [(69.8, 11.7), (72.0, 11.7)],
                                     core_color=MS["FORECAST_NULL"], ls="--", head_len=2.5, head_w=1.6, show_wash=False)

    # Bottom Visual Symbology Legend Strip
    _draw_legend_strip(ax, 1.8, 0.8, WORLD_W - 3.6, 5.0)

    n_adj = fs.enforce_print_font_floor(fig, target_width_in=FIG_W_IN, min_pt=MIN_PT)
    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved Fig 2 Workflow V2 (font-floor adjusted={n_adj}): {[str(p) for p in written]}")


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
