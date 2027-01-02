"""Unified, colorblind-safe publication visual system for RiverAnalysisTool papers.

Shared across BOTH Article 1 (automated wetted bankline extraction across 10 global
rivers) and Article 2 (30-year Brahmaputra migration kinematics & CQR forecasting).

Design principles:
- Single semantic color language across maps, step-by-step extraction proofs,
  analytical plots, and forecast corridors (Okabe-Ito & Paul Tol muted/bright).
- Perceptually uniform sequential/diverging palettes (cividis, viridis, RdBu_r).
- Journal-ready print widths (EMS single/double column & AGU single/full width).
- Vector PDF (editable TrueType fonttype 42) + 600-DPI PNG archival export.
- Geodetic metric scale bar, minimalist north arrow, and consistent (a)/(b)/(c) tags.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Dict, Optional, Sequence, Tuple

import matplotlib as mpl
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap, TwoSlopeNorm
from matplotlib.patches import (
    Circle,
    FancyArrowPatch,
    FancyBboxPatch,
    Patch,
    Polygon as MplPolygon,
    Rectangle,
    Wedge,
)
try:
    from matplotlib_scalebar.scalebar import ScaleBar
except ImportError:  # pragma: no cover - optional for icon-only/non-map environments
    ScaleBar = None  # type: ignore[assignment]
import numpy as np

# ---------------------------------------------------------------------------
# 1. Journal Print Widths (inches) & Print Font Floor
# ---------------------------------------------------------------------------
EMS_SINGLE_COL_IN: float = 3.54   # 90 mm
EMS_1_5_COL_IN: float = 5.51      # 140 mm
EMS_DOUBLE_COL_IN: float = 7.48   # 190 mm

AGU_SINGLE_COL_IN: float = 3.50   # ~89 mm (95 mm max)
AGU_FULL_WIDTH_IN: float = 7.00   # ~178 mm (190 mm max)

MIN_PRINT_FONT_PT: float = 6.0    # Hard floor for rendered print legibility (EMS/AGU)

DEFAULT_PNG_DPI: int = 600
DEFAULT_RASTER_DPI: int = 300

# ---------------------------------------------------------------------------
# 2. Semantic Colorblind-Safe Palette (Shared Across Both Articles)
# ---------------------------------------------------------------------------
COLORS = {
    # --- Extraction & Channel Geometry (Article 1 & Article 2) ---
    "left_bank": "#0072B2",          # Okabe-Ito blue (consistent LB identity)
    "right_bank": "#D55E00",         # Okabe-Ito vermilion (consistent RB identity)
    "centerline": "#111111",         # Crisp near-black medial centerline
    "centerline_alt": "#EE7733",     # Warm orange when overlaid on dark rasters
    "wetted_water": "#56B4E9",       # Sky blue (semi-transparent wetted polygon)
    "wetted_water_deep": "#2B83BA",  # Deeper blue for thin/small-scale overlays
    "preserved_island": "#E6C77A",   # Muted sand/ochre (large kept islands/bars)
    "filled_bar": "#A8D5E5",         # Pale cyan (small bars filled into wetted mask)
    "excluded_pond": "#CC79A7",      # Muted magenta (disconnected floodplain water)
    "dem_barrier": "#7F7F7F",        # Neutral slate grey (HAND / relief mask)
    "raw_water": "#8CC5E3",          # Light blue (Step 1 raw optical water mask)
    "corridor_guide": "#009E73",     # Bluish green (guide centerline / corridor)
    "defect_flag": "#CC3311",        # High-contrast red (tentacles / cross-bank / seam)

    # --- Change & Planform Budget Semantics (Tool 2.5 / Article 2) ---
    "erosion": "#B2182B",            # Diverging red (bank retreat / land loss)
    "accretion": "#2166AC",          # Diverging blue (bank advance / deposition)
    "reworked": "#762A83",           # Purple (eroded then re-accreted / dynamic bar)
    "persistent_water": "#92C5DE",   # Soft blue (persistent wetted channel)
    "stable_lod": "#BDBDBD",         # Neutral grey (change below physical LoD)

    # --- Reference, Parity & Uncertainty ---
    "observed": "#000000",           # Solid black (observed / reference data)
    "reference_sword": "#009E73",    # Teal-green (SWORD v17c / external ref)
    "reference_gee": "#0077BB",      # Blue (GEE track)
    "reference_nogee": "#EE7733",    # Orange (Cloud STAC / No-GEE track)
    "sensor_landsat": "#882255",     # Wine (Landsat 30 m era: 1996-2016)
    "sensor_s2": "#117733",          # Forest green (Sentinel-2 20 m/10 m: 2017-2025)

    # --- Forecasting & Conformal Corridors (Part 3 / Article 2) ---
    "forecast_median": "#CC3311",    # Tol red (primary predicted trajectory)
    "forecast_persist": "#555555",   # Dark grey (Zero-Change Persistence baseline)
    "forecast_linear": "#0077BB",    # Tol blue (linear / velocity baseline)
    "forecast_kf": "#009988",        # Tol teal (Kalman Filter family)
    "forecast_ml": "#EE7733",        # Tol orange (ML / HistGBR / RF)
    "pi_68": "#EE99AA",              # Soft rose (68% prediction interval ribbon)
    "pi_95": "#F5D0D6",              # Pale blush (95% prediction interval ribbon)
    "hmz_envelope": "#DDCC77",       # Muted gold (Historical Migration Zone)

    # --- Neutrals & UI ---
    "land_bg": "#F2EFE9",            # Warm muted parchment (cartographic land)
    "ocean_bg": "#E1EDF5",           # Pale cartographic ocean
    "border": "#888888",             # Subtle country/admin border
    "gridline": "#CCCCCC",           # Soft graticule / plot grid
    "text": "#222222",               # Primary typography
    "text_muted": "#555555",         # Secondary annotations
}

# ---------------------------------------------------------------------------
# 2b. LOCKED Master Symbology Namespace (Single Grammar Across Both Articles)
# ---------------------------------------------------------------------------
# Channel geometry
WATER_ACTIVE: str = "#56B4E9"       # Okabe-Ito sky blue (active wetted channel)
WATER_ACTIVE_EDGE: str = "#2B83BA"  # Crisp shoreline border for active water
WATER_PERSISTENT: str = "#A6D4EE"   # Soft sky blue (multi-epoch persistent water)
ISLAND_CHAR: str = "#E6D5A8"        # Warm alluvial sand (preserved island / char)
ISLAND_CHAR_EDGE: str = "#8C7335"   # Warm tan island border
LEFT_BANK: str = "#004E89"          # Deep navy (left bank, facing downstream)
RIGHT_BANK: str = "#D95F02"         # Burnt orange (right bank, facing downstream)
CENTERLINE: str = "#111111"         # Crisp black dashed medial centerline
HAND_BARRIER: str = "#64748B"       # Neutral slate rock wall (hatch '///')
NODATA_VOID: str = "#D1D5DB"        # Light grey missing data (hatch 'xxx')

# Processing delta grammar (Delta k -> k+1)
DELTA_KEPT: str = "#CBD5E1"         # Muted neutral context wash
DELTA_REMOVED: str = "#C81D25"      # High-contrast crimson (dotted dark border)
DELTA_REMOVED_EDGE: str = "#7A0C12" # Dark crimson dotted outline
DELTA_ADDED: str = "#009E73"        # Colorblind-safe emerald (solid dark border)
DELTA_ADDED_EDGE: str = "#005F45"   # Dark emerald solid outline
HLS_INFILL: str = "#7B2CBF"         # Deep violet (reserved for cross-sensor infill)
TILE_SEAM: str = "#EAB308"          # High-visibility yellow-gold dashed seam
DEFECT_CHORD: str = "#9D0208"       # Alarm maroon (thick dashed w/ halo)

# Geomorphic multi-year land budget (Article 2)
EROSION: str = "#B2182B"            # Newly wetted / land -> water / +stage
ACCRETION: str = "#2166AC"          # Newly dry / water -> land / -stage

# Reference data, configurations, sensors & forecast models
ADCP: str = "#111111"               # Observed / USGS ADCP field reference
SWORD: str = "#2A9D8F"              # SWORD v17c external reference
CONFIG_BW: str = "#6B7280"          # Broad-window 20 m baseline (slate grey)
CONFIG_BR: str = "#005F73"          # Baseflow-refined 10/20 m (deep petrol teal)
LANDSAT: str = "#7F4F24"            # Landsat 30 m era (warm umber)
SENTINEL2: str = "#386641"          # Sentinel-2 10/20 m era (forest green)
FORECAST_NULL: str = "#6B7280"      # Empirical null / persistence baseline
CQR_CORRIDOR: str = "#6C5B7B"       # Slate-plum CQR envelope (distinct from R4)
CQR_PI68: str = "#D8D1E0"           # 68% CQR prediction interval tint
CQR_PI95: str = "#EFEBF3"           # 95% CQR prediction interval tint

# River-cartography UI theme accents (flowcharts & conceptual sheets)
RIVER_CERULEAN_DARK: str = "#0B4F6C"
RIVER_CERULEAN: str = "#126782"
RIVER_MIST_BG: str = "#F3F9FC"
RIVER_RIPPLE: str = "#BFE3F2"
ALLUVIAL_TINT: str = "#FBF5E4"

MASTER_SYMBOLOGY: Dict[str, str] = {
    # Core channel geometry
    "WATER_ACTIVE": WATER_ACTIVE,
    "WATER_ACTIVE_EDGE": WATER_ACTIVE_EDGE,
    "WATER_PERSISTENT": WATER_PERSISTENT,
    "ISLAND_CHAR": ISLAND_CHAR,
    "ISLAND_CHAR_EDGE": ISLAND_CHAR_EDGE,
    "LEFT_BANK": LEFT_BANK,
    "RIGHT_BANK": RIGHT_BANK,
    "CENTERLINE": CENTERLINE,
    "HAND_BARRIER": HAND_BARRIER,
    "NODATA_VOID": NODATA_VOID,
    # Processing delta grammar
    "DELTA_KEPT": DELTA_KEPT,
    "DELTA_REMOVED": DELTA_REMOVED,
    "DELTA_REMOVED_EDGE": DELTA_REMOVED_EDGE,
    "DELTA_ADDED": DELTA_ADDED,
    "DELTA_ADDED_EDGE": DELTA_ADDED_EDGE,
    "HLS_INFILL": HLS_INFILL,
    "TILE_SEAM": TILE_SEAM,
    "DEFECT_CHORD": DEFECT_CHORD,
    # Geomorphic change grammar
    "EROSION": EROSION,
    "ACCRETION": ACCRETION,
    # Comparisons, sensors & forecasts
    "ADCP": ADCP,
    "SWORD": SWORD,
    "CONFIG_BW": CONFIG_BW,
    "CONFIG_BR": CONFIG_BR,
    "LANDSAT": LANDSAT,
    "SENTINEL2": SENTINEL2,
    "FORECAST_NULL": FORECAST_NULL,
    "CQR_CORRIDOR": CQR_CORRIDOR,
    "CQR_PI68": CQR_PI68,
    "CQR_PI95": CQR_PI95,
    # Brahmaputra reaches (Tol palette, strictly reserved for reach identity)
    "REACH_R1": "#4477AA",
    "REACH_R2": "#228833",
    "REACH_R3": "#EE6677",
    "REACH_R4": "#AA3377",
}

MASTER_STYLES: Dict[str, Dict[str, object]] = {
    "WATER_ACTIVE": {"facecolor": WATER_ACTIVE, "edgecolor": WATER_ACTIVE_EDGE, "alpha": 0.80, "lw": 0.7, "ls": "-", "hatch": None},
    "WATER_PERSISTENT": {"facecolor": WATER_PERSISTENT, "edgecolor": "none", "alpha": 0.75, "lw": 0.0, "ls": "-", "hatch": None},
    "ISLAND_CHAR": {"facecolor": ISLAND_CHAR, "edgecolor": ISLAND_CHAR_EDGE, "alpha": 1.0, "lw": 0.7, "ls": "-", "hatch": None},
    "LEFT_BANK": {"color": LEFT_BANK, "lw": 1.4, "ls": "-"},
    "RIGHT_BANK": {"color": RIGHT_BANK, "lw": 1.4, "ls": "-"},
    "CENTERLINE": {"color": CENTERLINE, "lw": 0.9, "ls": "--"},
    "HAND_BARRIER": {"facecolor": HAND_BARRIER, "edgecolor": "#334155", "alpha": 0.85, "lw": 0.6, "ls": "-", "hatch": "///"},
    "NODATA_VOID": {"facecolor": NODATA_VOID, "edgecolor": "#6B7280", "alpha": 0.90, "lw": 0.6, "ls": "-", "hatch": "xxx"},
    "DELTA_REMOVED": {"facecolor": DELTA_REMOVED, "edgecolor": DELTA_REMOVED_EDGE, "alpha": 0.85, "lw": 0.85, "ls": ":", "hatch": None},
    "DELTA_ADDED": {"facecolor": DELTA_ADDED, "edgecolor": DELTA_ADDED_EDGE, "alpha": 0.85, "lw": 0.75, "ls": "-", "hatch": None},
    "HLS_INFILL": {"facecolor": HLS_INFILL, "edgecolor": "#FFFFFF", "alpha": 0.80, "lw": 0.6, "ls": "-", "hatch": None},
    "TILE_SEAM": {"color": TILE_SEAM, "lw": 1.2, "ls": "--"},
    "DEFECT_CHORD": {"color": DEFECT_CHORD, "lw": 1.6, "ls": "--"},
    "EROSION": {"facecolor": EROSION, "edgecolor": "#6E0F1C", "alpha": 0.85, "lw": 0.6, "ls": "-", "hatch": None},
    "ACCRETION": {"facecolor": ACCRETION, "edgecolor": "#133E68", "alpha": 0.85, "lw": 0.6, "ls": "-", "hatch": None},
    "ADCP": {"color": ADCP, "marker": "D", "ls": "none"},
    "SWORD": {"color": SWORD, "marker": "D", "mfc": "none", "ls": "-"},
    "CONFIG_BW": {"facecolor": CONFIG_BW, "edgecolor": "#374151", "hatch": None},
    "CONFIG_BR": {"facecolor": CONFIG_BR, "edgecolor": "#003B47", "hatch": "/"},
    "LANDSAT": {"facecolor": LANDSAT, "edgecolor": "#4B2E14", "hatch": None},
    "SENTINEL2": {"facecolor": SENTINEL2, "edgecolor": "#1F3B25", "hatch": "///"},
    "CQR_CORRIDOR": {"facecolor": CQR_PI95, "edgecolor": CQR_CORRIDOR, "lw": 1.0, "ls": "--"},
}

# Brahmaputra 4-reach consistent palette (Article 2)
REACH_COLORS = {
    "R1_Yarlung_Plateau": "#4477AA",     # Tol bright blue (high-altitude plateau)
    "R2_Tsangpo_Siang_Gorge": "#228833", # Tol green (bedrock-confined gorge)
    "R3_Assam_Valley": "#EE6677",        # Tol coral-red (alluvial braided valley)
    "R4_Bangladesh_Jamuna": "#AA3377",   # Tol purple (mega-braided Jamuna)
}

REACH_SHORT_LABELS = {
    "R1_Yarlung_Plateau": "R1: Yarlung Plateau",
    "R2_Tsangpo_Siang_Gorge": "R2: Tsangpo-Siang Gorge",
    "R3_Assam_Valley": "R3: Assam Valley",
    "R4_Bangladesh_Jamuna": "R4: Bangladesh Jamuna",
}

# Geomorphic archetype palette (Article 1 — 10 global rivers)
MORPHOLOGY_COLORS = {
    "Single-thread meandering": "#0077BB",
    "Braided": "#EE7733",
    "Anastomosing / wandering": "#009988",
    "Confined / engineered": "#882255",
}

# Ordered categorical fallback (Paul Tol Bright, 7 colors)
TOL_BRIGHT: Tuple[str, ...] = (
    "#4477AA", "#EE6677", "#228833", "#CCBB44", "#66CCEE", "#AA3377", "#BBBBBB",
)

# Perceptually uniform colormaps
CMAP_EPOCH = "cividis"               # Sequential time (e.g., 1996 -> 2025)
CMAP_CONTINUOUS = "viridis"          # Density, error magnitude, elevation
CMAP_CHANGE = LinearSegmentedColormap.from_list(
    "rat_erosion_accretion",
    ["#B2182B", "#F4A582", "#F7F7F7", "#92C5DE", "#2166AC"],
    N=256,
)


def make_diverging_norm(vmin: float, vmax: float, vcenter: float = 0.0) -> TwoSlopeNorm:
    """Create a symmetric or asymmetric diverging norm centered at zero."""
    return TwoSlopeNorm(vmin=vmin, vcenter=vcenter, vmax=vmax)


# ---------------------------------------------------------------------------
# 3. Global Matplotlib Style Application
# ---------------------------------------------------------------------------
def apply_style(
    journal: str = "agu",
    base_fontsize: float = 8.5,
    min_fontsize: float = MIN_PRINT_FONT_PT,
) -> None:
    """Configure matplotlib rcParams for journal-grade vector PDF + 600-DPI PNG.

    Parameters
    ----------
    journal : {"agu", "ems"}
        Minor styling alignment; both use clean sans-serif typography,
        TrueType PDF embedding (fonttype 42), and uncluttered axes.
    base_fontsize : float
        Nominal body/label font size in points (default 8.5 pt).
    min_fontsize : float
        Minimum print-legible font size floor enforced on rcParams (default 6.0 pt).
    """
    journal = journal.lower().strip()
    if journal not in {"agu", "ems"}:
        raise ValueError(f"Unsupported journal profile {journal!r}; choose 'agu' or 'ems'.")

    floor = max(float(min_fontsize), MIN_PRINT_FONT_PT)
    base_fs = max(float(base_fontsize), floor)
    tick_fs = max(base_fs - 0.8, floor)
    legend_title_fs = max(base_fs - 0.4, floor)

    mpl.rcParams.update({
        # Typography (clean sans-serif works cleanly on arXiv pdflatex & print)
        "font.family": "sans-serif",
        "font.sans-serif": ["DejaVu Sans", "Arial", "Helvetica"],
        "font.size": base_fs,
        "axes.titlesize": base_fs + 1.0,
        "axes.titleweight": "bold",
        "axes.labelsize": base_fs,
        "axes.labelcolor": COLORS["text"],
        "xtick.labelsize": tick_fs,
        "ytick.labelsize": tick_fs,
        "xtick.color": COLORS["text"],
        "ytick.color": COLORS["text"],
        "legend.fontsize": tick_fs,
        "legend.title_fontsize": legend_title_fs,
        "legend.frameon": True,
        "legend.facecolor": "white",
        "legend.edgecolor": COLORS["gridline"],
        "legend.framealpha": 0.92,

        # Vector / raster fidelity
        "figure.dpi": 150,
        "savefig.dpi": DEFAULT_PNG_DPI,
        "savefig.bbox": "tight",
        "savefig.pad_inches": 0.04,
        "pdf.fonttype": 42,          # Editable TrueType text in vector PDFs
        "ps.fonttype": 42,
        "svg.fonttype": "none",

        # Clean publication axes
        "axes.linewidth": 0.6,
        "axes.edgecolor": COLORS["text"],
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": False,
        "grid.color": COLORS["gridline"],
        "grid.linewidth": 0.4,
        "grid.alpha": 0.6,
        "xtick.direction": "out",
        "ytick.direction": "out",
        "xtick.major.width": 0.6,
        "ytick.major.width": 0.6,
        "xtick.major.size": 3.0,
        "ytick.major.size": 3.0,

        # Line & patch aesthetics
        "lines.linewidth": 1.25,
        "patch.linewidth": 0.6,
        "hatch.linewidth": 0.5,
        "figure.facecolor": "white",
        "axes.facecolor": "white",
    })


def style_map_axes(ax: plt.Axes, border_color: str = "#333333", lw: float = 0.7) -> None:
    """Restore four-sided neatline frame appropriate for spatial map panels."""
    for spine in ax.spines.values():
        spine.set_visible(True)
        spine.set_edgecolor(border_color)
        spine.set_linewidth(lw)
    ax.grid(False)


# ---------------------------------------------------------------------------
# 4. Panel Labels, Scale Bars, North Arrows & Legend Helpers
# ---------------------------------------------------------------------------
def add_panel_label(
    ax: plt.Axes,
    label: str,
    loc: str = "upper left",
    x: Optional[float] = None,
    y: Optional[float] = None,
    fontsize: float = 9.0,
    boxed: bool = True,
) -> None:
    """Add consistent lowercase panel label such as '(a)', '(b)', '(c)'."""
    positions = {
        "upper left": (0.02, 0.96, "left", "top"),
        "upper right": (0.98, 0.96, "right", "top"),
        "lower left": (0.02, 0.04, "left", "bottom"),
        "lower right": (0.98, 0.04, "right", "bottom"),
    }
    px, py, ha, va = positions.get(loc, positions["upper left"])
    if x is not None:
        px = x
    if y is not None:
        py = y
    bbox = (
        dict(boxstyle="round,pad=0.18", facecolor="white", edgecolor="none", alpha=0.84)
        if boxed
        else None
    )
    ax.text(
        px, py, label,
        transform=ax.transAxes,
        ha=ha, va=va,
        fontsize=fontsize,
        fontweight="bold",
        color=COLORS["text"],
        bbox=bbox,
        zorder=20,
    )


def add_scale_bar(
    ax: plt.Axes,
    dx: float = 1.0,
    units: str = "m",
    location: str = "lower left",
    fixed_value: Optional[float] = None,
    fixed_units: Optional[str] = None,
    fontsize: float = 7.0,
) -> "ScaleBar":
    """Add an accurate metric scale bar to projected axes (never decimal degrees)."""
    if ScaleBar is None:
        raise ImportError(
            "matplotlib-scalebar is required for add_scale_bar(). "
            "Install it with `pip install matplotlib-scalebar`."
        )
    kwargs = dict(
        dx=dx,
        units=units,
        location=location,
        length_fraction=0.26,
        scale_loc="bottom",
        font_properties={"size": fontsize, "weight": "normal"},
        color=COLORS["text"],
        box_color="white",
        box_alpha=0.82,
        sep=2,
        pad=0.25,
        border_pad=0.3,
    )
    if fixed_value is not None:
        kwargs["fixed_value"] = fixed_value
    if fixed_units is not None:
        kwargs["fixed_units"] = fixed_units
    sb = ScaleBar(**kwargs)
    ax.add_artist(sb)
    return sb


def add_north_arrow(
    ax: plt.Axes,
    xy: Tuple[float, float] = (0.94, 0.90),
    length: float = 0.09,
    fontsize: float = 7.5,
    color: str = "#222222",
) -> None:
    """Draw a minimalist north arrow in axes-fraction coordinates."""
    x, y = xy
    arrow = FancyArrowPatch(
        (x, y - length), (x, y),
        transform=ax.transAxes,
        arrowstyle="-|>,head_length=4.5,head_width=2.8",
        linewidth=1.0,
        color=color,
        zorder=20,
    )
    ax.add_patch(arrow)
    ax.text(
        x, y + 0.015, "N",
        transform=ax.transAxes,
        ha="center", va="bottom",
        fontsize=fontsize,
        fontweight="bold",
        color=color,
        bbox=dict(boxstyle="square,pad=0.05", facecolor="white", edgecolor="none", alpha=0.65),
        zorder=20,
    )


def enforce_print_font_floor(
    fig: plt.Figure,
    target_width_in: Optional[float] = None,
    min_pt: float = MIN_PRINT_FONT_PT,
) -> int:
    """Raise any text artist below ``min_pt`` at ``target_width_in`` print scale.

    Parameters
    ----------
    fig : matplotlib.figure.Figure
        Target figure to inspect and clamp in place.
    target_width_in : float, optional
        Intended print column width in inches (e.g., ``EMS_DOUBLE_COL_IN = 7.48``
        or ``AGU_FULL_WIDTH_IN = 7.00``). Defaults to the figure's current width.
    min_pt : float
        Minimum physical printed font size in points (default ``6.0`` pt).

    Returns
    -------
    int
        Number of text artists adjusted upward to meet the floor.
    """
    fig_w = float(fig.get_figwidth())
    target_w = float(target_width_in) if target_width_in is not None else fig_w
    scale = (target_w / fig_w) if fig_w > 0 else 1.0
    required_fig_pt = float(min_pt) / scale if scale > 0 else float(min_pt)

    adjusted = 0
    for txt in fig.findobj(mpl.text.Text):
        if not txt.get_text():
            continue
        cur = float(txt.get_fontsize())
        if cur < required_fig_pt:
            txt.set_fontsize(required_fig_pt)
            adjusted += 1
    return adjusted


def add_map_stat_strip(
    ax: plt.Axes,
    text: str,
    accent_color: Optional[str] = None,
    fontsize: float = 6.3,
    y_offset: float = 0.015,
    pad: float = 0.24,
    bg_color: str = "#F7FAFB",
    text_color: Optional[str] = None,
    ha: str = "left",
    fontweight: str = "normal",
) -> mpl.text.Text:
    """Place a clean metric/summary strip cleanly *above* a map neatline.

    Never overlaps the river channel or polygons inside ``ax``. Call before
    ``ax.set_title(..., pad=...)`` or give titles extra ``pad`` (>= 18 pt)
    when stacking a title above the strip.
    """
    border = accent_color or COLORS["gridline"]
    fg = text_color or COLORS["text"]
    x_pos = 0.0 if ha == "left" else (0.5 if ha == "center" else 1.0)
    return ax.text(
        x_pos,
        1.0 + float(y_offset),
        text,
        transform=ax.transAxes,
        ha=ha,
        va="bottom",
        fontsize=max(float(fontsize), MIN_PRINT_FONT_PT),
        fontweight=fontweight,
        color=fg,
        bbox=dict(
            boxstyle=f"round,pad={pad},rounding_size=0.12",
            facecolor=bg_color,
            edgecolor=border,
            linewidth=0.75,
        ),
        clip_on=False,
        zorder=25,
    )


def add_crs_note(ax: plt.Axes, text: str, xy: Tuple[float, float] = (0.985, 0.02)) -> None:
    """Place a subtle CRS / projection note in the corner of a map panel."""
    ax.text(
        xy[0], xy[1], text,
        transform=ax.transAxes,
        ha="right", va="bottom",
        fontsize=max(6.2, MIN_PRINT_FONT_PT),
        color=COLORS["text_muted"],
        bbox=dict(boxstyle="round,pad=0.12", facecolor="white", edgecolor="none", alpha=0.72),
        zorder=18,
    )


def add_flow_arrow(
    ax: plt.Axes,
    start_xy: Tuple[float, float],
    end_xy: Tuple[float, float],
    label: str = "Flow",
    color: str = "#111111",
    fontsize: float = 5.4,
    in_axes: bool = True,
) -> None:
    """Draw a compact directional flow arrow with optional label."""
    kw = {"transform": ax.transAxes} if in_axes else {}
    arr = FancyArrowPatch(
        start_xy, end_xy,
        arrowstyle="-|>,head_length=3.6,head_width=2.2",
        linewidth=0.95,
        color=color,
        zorder=19,
        **kw,
    )
    ax.add_patch(arr)
    if label:
        mx = 0.5 * (start_xy[0] + end_xy[0])
        my = 0.5 * (start_xy[1] + end_xy[1])
        is_vertical = abs(end_xy[1] - start_xy[1]) > abs(end_xy[0] - start_xy[0])
        lx = mx
        ly = (max(start_xy[1], end_xy[1]) + 0.025) if (is_vertical and in_axes) else (my + (0.04 if in_axes else 0.0))
        ax.text(
            lx, ly, label,
            ha="center", va="bottom", fontsize=fontsize, fontweight="bold", color=color,
            bbox=dict(boxstyle="round,pad=0.06", facecolor="white", edgecolor="none", alpha=0.72),
            zorder=20, **kw,
        )


def make_epoch_colors(epochs: Sequence[int | float], cmap_name: str = CMAP_EPOCH) -> list:
    """Return perceptually uniform sequential colors mapped across ordered epochs."""
    vals = np.asarray(epochs, dtype=float)
    norm = mpl.colors.Normalize(vmin=float(vals.min()), vmax=float(vals.max()))
    cmap = mpl.colormaps[cmap_name]
    return [cmap(norm(v)) for v in vals]


def make_legend_handles(items: Sequence[Tuple[str, str, str]]) -> list:
    """Build compact Patch handles from (label, facecolor, edgecolor) tuples."""
    return [Patch(facecolor=fc, edgecolor=ec, linewidth=0.5, label=lbl) for lbl, fc, ec in items]


# ---------------------------------------------------------------------------
# 5. River-Themed Flowchart Symbology Kit (Colorblind-Safe Vector Icons)
# ---------------------------------------------------------------------------
FLOWCHART_PALETTE: Dict[str, str] = {
    "deep_channel": "#0D4F6C",   # Deep thalweg navy-teal (primary linework)
    "river_teal": "#0E8A8F",     # Active water / channel fill
    "shallow_aqua": "#89CED1",   # Shallow water / mask wash
    "sandbar_amber": "#E09F3E",  # Sandbars, preserved islands, DEM ridges
    "sandbar_light": "#F8E7C8",  # Soft sandbar / terrain tint
    "oxbow_coral": "#D95D39",    # Anomalies, pruned loops, alerts, right bank
    "oxbow_light": "#F9DFD6",    # Soft coral wash
    "valley_slate": "#475569",   # Terrain outlines, structural guides
    "mist_bg": "#F1F5F7",        # Subtle card / icon background
    "cloud_grey": "#CBD5E1",     # Clouds / masked pixels
    "ok_forest": "#1F7A63",      # Validated / kept / pass
}


def _icon_ctx(
    ax: plt.Axes,
    xy: Tuple[float, float],
    size: float,
    palette: Optional[Dict[str, str]],
    transform: Optional[mpl.transforms.Transform],
):
    p = {**FLOWCHART_PALETTE, **(palette or {})}
    x0, y0 = float(xy[0]), float(xy[1])
    s = float(size)
    kw = {"transform": transform} if transform is not None else {}

    def pt(u: float, v: float) -> Tuple[float, float]:
        return (x0 + u * s, y0 + v * s)

    def pts(coords: Sequence[Tuple[float, float]]) -> list[Tuple[float, float]]:
        return [pt(u, v) for u, v in coords]

    return p, pt, pts, s, kw


def _icon_frame(ax: plt.Axes, xy: Tuple[float, float], size: float, p: Dict[str, str], zorder: float, kw: dict) -> None:
    ax.add_patch(
        FancyBboxPatch(
            xy, size, size,
            boxstyle=f"round,pad=0.0,rounding_size={0.10 * size}",
            facecolor=p["mist_bg"], edgecolor="#CBD5E1", linewidth=0.55,
            zorder=zorder, **kw,
        )
    )


def draw_icon_satellite_grid(
    ax: plt.Axes,
    xy: Tuple[float, float] = (0.0, 0.0),
    size: float = 1.0,
    palette: Optional[Dict[str, str]] = None,
    zorder: float = 10.0,
    transform: Optional[mpl.transforms.Transform] = None,
) -> None:
    """Draw a satellite scanning a snapped 3x3 UTM raster grid."""
    p, pt, pts, s, kw = _icon_ctx(ax, xy, size, palette, transform)
    _icon_frame(ax, xy, s, p, zorder, kw)
    # 3x3 raster grid on lower half
    gx, gy, gw = 0.16, 0.11, 0.68
    cell = gw / 3.0
    fills = [
        p["shallow_aqua"], p["river_teal"], p["sandbar_light"],
        p["sandbar_light"], p["river_teal"], p["shallow_aqua"],
        p["sandbar_light"], p["shallow_aqua"], p["river_teal"],
    ]
    for r in range(3):
        for c in range(3):
            ax.add_patch(Rectangle(
                pt(gx + c * cell, gy + r * (cell * 0.62)),
                cell * s, cell * 0.62 * s,
                facecolor=fills[r * 3 + c], edgecolor="white", linewidth=0.55,
                zorder=zorder + 1, **kw,
            ))
    ax.add_patch(Rectangle(
        pt(gx, gy), gw * s, gw * 0.62 * s,
        facecolor="none", edgecolor=p["deep_channel"], linewidth=0.8,
        zorder=zorder + 2, **kw,
    ))
    # Scan cone
    ax.add_patch(MplPolygon(
        pts([(0.50, 0.72), (0.28, 0.53), (0.72, 0.53)]),
        closed=True, facecolor=p["shallow_aqua"], edgecolor=p["river_teal"],
        alpha=0.45, linewidth=0.55, linestyle="--", zorder=zorder + 1.5, **kw,
    ))
    # Satellite body + solar wings (tilted slightly)
    ax.add_patch(Rectangle(pt(0.43, 0.72), 0.14 * s, 0.14 * s, facecolor=p["deep_channel"], edgecolor="white", lw=0.45, zorder=zorder + 3, **kw))
    ax.add_patch(MplPolygon(pts([(0.20, 0.74), (0.41, 0.77), (0.41, 0.85), (0.20, 0.82)]), closed=True, facecolor=p["sandbar_amber"], edgecolor=p["deep_channel"], lw=0.45, zorder=zorder + 3, **kw))
    ax.add_patch(MplPolygon(pts([(0.59, 0.77), (0.80, 0.80), (0.80, 0.88), (0.59, 0.85)]), closed=True, facecolor=p["sandbar_amber"], edgecolor=p["deep_channel"], lw=0.45, zorder=zorder + 3, **kw))


def draw_icon_cloud_filter(
    ax: plt.Axes,
    xy: Tuple[float, float] = (0.0, 0.0),
    size: float = 1.0,
    palette: Optional[Dict[str, str]] = None,
    zorder: float = 10.0,
    transform: Optional[mpl.transforms.Transform] = None,
) -> None:
    """Draw a cloud-masked tile icon with coral exclusion slash."""
    p, pt, pts, s, kw = _icon_ctx(ax, xy, size, palette, transform)
    _icon_frame(ax, xy, s, p, zorder, kw)
    # Clean water swatch underneath
    ax.add_patch(Rectangle(pt(0.14, 0.14), 0.72 * s, 0.30 * s, facecolor=p["shallow_aqua"], edgecolor=p["deep_channel"], lw=0.65, zorder=zorder + 1, **kw))
    ax.add_patch(Rectangle(pt(0.14, 0.14), 0.42 * s, 0.30 * s, facecolor=p["river_teal"], edgecolor="none", zorder=zorder + 1.2, **kw))
    # Cloud puff silhouette
    for cu, cv, cr in [(0.34, 0.57, 0.13), (0.50, 0.65, 0.16), (0.66, 0.57, 0.12)]:
        ax.add_patch(Circle(pt(cu, cv), cr * s, facecolor=p["cloud_grey"], edgecolor=p["valley_slate"], lw=0.65, zorder=zorder + 2, **kw))
    ax.add_patch(Rectangle(pt(0.32, 0.46), 0.35 * s, 0.12 * s, facecolor=p["cloud_grey"], edgecolor="none", zorder=zorder + 2.1, **kw))
    u_base = [0.32, 0.67]
    ax.plot([pt(u, 0.46)[0] for u in u_base], [pt(u, 0.46)[1] for u in u_base], color=p["valley_slate"], lw=0.65, zorder=zorder + 2.3, **kw)
    # Diagonal exclusion slash
    ax.plot([pt(0.22, 0.38)[0], pt(0.78, 0.84)[0]], [pt(0.22, 0.38)[1], pt(0.78, 0.84)[1]], color=p["oxbow_coral"], lw=1.6, solid_capstyle="round", zorder=zorder + 3, **kw)


def draw_icon_otsu_hist(
    ax: plt.Axes,
    xy: Tuple[float, float] = (0.0, 0.0),
    size: float = 1.0,
    palette: Optional[Dict[str, str]] = None,
    zorder: float = 10.0,
    transform: Optional[mpl.transforms.Transform] = None,
) -> None:
    """Draw a bimodal land/water histogram with clamped Otsu threshold line."""
    p, pt, pts, s, kw = _icon_ctx(ax, xy, size, palette, transform)
    _icon_frame(ax, xy, s, p, zorder, kw)
    t = np.linspace(0.0, 1.0, 48)
    land = 0.56 * np.exp(-((t - 0.25) / 0.13) ** 2)
    water = 0.48 * np.exp(-((t - 0.74) / 0.13) ** 2)
    u = 0.12 + 0.76 * t
    base = 0.18
    ax.fill(
        [pt(ui, base + li)[0] for ui, li in zip(u, land)] + [pt(u[-1], base)[0], pt(u[0], base)[0]],
        [pt(ui, base + li)[1] for ui, li in zip(u, land)] + [pt(u[-1], base)[1], pt(u[0], base)[1]],
        facecolor=p["sandbar_amber"], edgecolor=p["valley_slate"], lw=0.6, alpha=0.85, zorder=zorder + 1, **kw,
    )
    ax.fill(
        [pt(ui, base + wi)[0] for ui, wi in zip(u, water)] + [pt(u[-1], base)[0], pt(u[0], base)[0]],
        [pt(ui, base + wi)[1] for ui, wi in zip(u, water)] + [pt(u[-1], base)[1], pt(u[0], base)[1]],
        facecolor=p["river_teal"], edgecolor=p["deep_channel"], lw=0.6, alpha=0.85, zorder=zorder + 1.5, **kw,
    )
    # Axes baseline
    ax.plot([pt(0.11, base)[0], pt(0.89, base)[0]], [pt(0.11, base)[1], pt(0.89, base)[1]], color=p["deep_channel"], lw=0.8, zorder=zorder + 2, **kw)
    # Clamped Otsu threshold vertical line
    tx = 0.50
    ax.plot([pt(tx, 0.15)[0], pt(tx, 0.84)[0]], [pt(tx, 0.15)[1], pt(tx, 0.84)[1]], color=p["oxbow_coral"], lw=1.25, ls="--", zorder=zorder + 3, **kw)
    ax.add_patch(Circle(pt(tx, 0.84), 0.04 * s, facecolor=p["oxbow_coral"], edgecolor="white", lw=0.4, zorder=zorder + 3.5, **kw))


def draw_icon_river_polygon(
    ax: plt.Axes,
    xy: Tuple[float, float] = (0.0, 0.0),
    size: float = 1.0,
    palette: Optional[Dict[str, str]] = None,
    zorder: float = 10.0,
    transform: Optional[mpl.transforms.Transform] = None,
) -> None:
    """Draw a sinuous watertight river polygon containing a preserved sandbar island."""
    p, pt, pts, s, kw = _icon_ctx(ax, xy, size, palette, transform)
    _icon_frame(ax, xy, s, p, zorder, kw)
    outer = [
        (0.10, 0.24), (0.28, 0.42), (0.48, 0.62), (0.72, 0.72), (0.90, 0.66),
        (0.90, 0.42), (0.72, 0.34), (0.50, 0.22), (0.30, 0.14), (0.10, 0.10),
    ]
    ax.add_patch(MplPolygon(pts(outer), closed=True, facecolor=p["river_teal"], edgecolor=p["deep_channel"], lw=0.85, zorder=zorder + 1, **kw))
    island = [(0.44, 0.38), (0.56, 0.47), (0.68, 0.46), (0.64, 0.36), (0.51, 0.31)]
    ax.add_patch(MplPolygon(pts(island), closed=True, facecolor=p["sandbar_amber"], edgecolor=p["deep_channel"], lw=0.65, zorder=zorder + 2, **kw))
    # Subtle water highlight ripple
    ax.plot([pt(0.18, 0.23)[0], pt(0.36, 0.38)[0]], [pt(0.18, 0.23)[1], pt(0.36, 0.38)[1]], color=p["shallow_aqua"], lw=0.75, zorder=zorder + 1.5, **kw)


def draw_icon_dem_hand(
    ax: plt.Axes,
    xy: Tuple[float, float] = (0.0, 0.0),
    size: float = 1.0,
    palette: Optional[Dict[str, str]] = None,
    zorder: float = 10.0,
    transform: Optional[mpl.transforms.Transform] = None,
) -> None:
    """Draw a valley cross-section with thalweg channel and HAND elevation bracket."""
    p, pt, pts, s, kw = _icon_ctx(ax, xy, size, palette, transform)
    _icon_frame(ax, xy, s, p, zorder, kw)
    terrain = [
        (0.08, 0.12), (0.08, 0.80), (0.24, 0.66), (0.36, 0.30),
        (0.64, 0.30), (0.76, 0.62), (0.92, 0.78), (0.92, 0.12),
    ]
    ax.add_patch(MplPolygon(pts(terrain), closed=True, facecolor=p["sandbar_light"], edgecolor=p["valley_slate"], lw=0.75, zorder=zorder + 1, **kw))
    # Water in valley floor
    ax.add_patch(MplPolygon(pts([(0.34, 0.35), (0.66, 0.35), (0.64, 0.26), (0.36, 0.26)]), closed=True, facecolor=p["river_teal"], edgecolor=p["deep_channel"], lw=0.6, zorder=zorder + 2, **kw))
    # HAND height bracket (water level -> valley wall threshold)
    ax.plot([pt(0.66, 0.35)[0], pt(0.84, 0.35)[0]], [pt(0.66, 0.35)[1], pt(0.84, 0.35)[1]], color=p["oxbow_coral"], lw=0.7, ls="--", zorder=zorder + 2.5, **kw)
    ax.plot([pt(0.75, 0.62)[0], pt(0.84, 0.62)[0]], [pt(0.75, 0.62)[1], pt(0.84, 0.62)[1]], color=p["oxbow_coral"], lw=0.7, ls="--", zorder=zorder + 2.5, **kw)
    ax.plot([pt(0.82, 0.35)[0], pt(0.82, 0.62)[0]], [pt(0.82, 0.35)[1], pt(0.82, 0.62)[1]], color=p["oxbow_coral"], lw=1.2, zorder=zorder + 3, **kw)
    ax.plot([pt(0.79, 0.35)[0], pt(0.85, 0.35)[0]], [pt(0.79, 0.35)[1], pt(0.85, 0.35)[1]], color=p["oxbow_coral"], lw=0.9, zorder=zorder + 3, **kw)
    ax.plot([pt(0.79, 0.62)[0], pt(0.85, 0.62)[0]], [pt(0.79, 0.62)[1], pt(0.85, 0.62)[1]], color=p["oxbow_coral"], lw=0.9, zorder=zorder + 3, **kw)


def draw_icon_bridge_weld(
    ax: plt.Axes,
    xy: Tuple[float, float] = (0.0, 0.0),
    size: float = 1.0,
    palette: Optional[Dict[str, str]] = None,
    zorder: float = 10.0,
    transform: Optional[mpl.transforms.Transform] = None,
) -> None:
    """Draw two disconnected water pools welded across a dam/bridge gap."""
    p, pt, pts, s, kw = _icon_ctx(ax, xy, size, palette, transform)
    _icon_frame(ax, xy, s, p, zorder, kw)
    # Left & right water pools
    ax.add_patch(FancyBboxPatch(pt(0.09, 0.30), 0.30 * s, 0.40 * s, boxstyle=f"round,pad=0,rounding_size={0.05*s}", facecolor=p["river_teal"], edgecolor=p["deep_channel"], lw=0.75, zorder=zorder + 1, **kw))
    ax.add_patch(FancyBboxPatch(pt(0.61, 0.30), 0.30 * s, 0.40 * s, boxstyle=f"round,pad=0,rounding_size={0.05*s}", facecolor=p["river_teal"], edgecolor=p["deep_channel"], lw=0.75, zorder=zorder + 1, **kw))
    # Dam structure vertical bar
    ax.add_patch(Rectangle(pt(0.45, 0.14), 0.10 * s, 0.72 * s, facecolor=p["cloud_grey"], edgecolor=p["valley_slate"], lw=0.6, zorder=zorder + 1.5, **kw))
    # Welded spillway connectors across dam
    for vy in (0.40, 0.56):
        ax.add_patch(Rectangle(pt(0.36, vy), 0.28 * s, 0.075 * s, facecolor=p["sandbar_amber"], edgecolor=p["deep_channel"], lw=0.55, zorder=zorder + 2.5, **kw))


def draw_icon_voronoi_banks(
    ax: plt.Axes,
    xy: Tuple[float, float] = (0.0, 0.0),
    size: float = 1.0,
    palette: Optional[Dict[str, str]] = None,
    zorder: float = 10.0,
    transform: Optional[mpl.transforms.Transform] = None,
) -> None:
    """Draw paired LB/RB banks, medial centerline, and Voronoi spoke ticks."""
    p, pt, pts, s, kw = _icon_ctx(ax, xy, size, palette, transform)
    _icon_frame(ax, xy, s, p, zorder, kw)
    t = np.linspace(0.08, 0.92, 32)
    cy = 0.50 + 0.17 * np.sin((t - 0.08) * 2.0 * np.pi / 0.84)
    lb_y = cy + 0.17
    rb_y = cy - 0.17
    ax.fill(
        [pt(ti, y)[0] for ti, y in zip(t, lb_y)] + [pt(ti, y)[0] for ti, y in zip(t[::-1], rb_y[::-1])],
        [pt(ti, y)[1] for ti, y in zip(t, lb_y)] + [pt(ti, y)[1] for ti, y in zip(t[::-1], rb_y[::-1])],
        facecolor=p["shallow_aqua"], edgecolor="none", alpha=0.65, zorder=zorder + 1, **kw,
    )
    # Voronoi perpendicular spokes
    for idx in (5, 11, 17, 23, 28):
        ax.plot([pt(t[idx], rb_y[idx])[0], pt(t[idx], lb_y[idx])[0]], [pt(t[idx], rb_y[idx])[1], pt(t[idx], lb_y[idx])[1]], color=p["valley_slate"], lw=0.5, alpha=0.65, zorder=zorder + 1.5, **kw)
    ax.plot([pt(ti, y)[0] for ti, y in zip(t, lb_y)], [pt(ti, y)[1] for ti, y in zip(t, lb_y)], color=p["deep_channel"], lw=1.35, zorder=zorder + 2.5, **kw)
    ax.plot([pt(ti, y)[0] for ti, y in zip(t, rb_y)], [pt(ti, y)[1] for ti, y in zip(t, rb_y)], color=p["oxbow_coral"], lw=1.35, zorder=zorder + 2.5, **kw)
    ax.plot([pt(ti, y)[0] for ti, y in zip(t, cy)], [pt(ti, y)[1] for ti, y in zip(t, cy)], color=p["sandbar_amber"], lw=0.95, ls="--", zorder=zorder + 3, **kw)


def draw_icon_loop_prune(
    ax: plt.Axes,
    xy: Tuple[float, float] = (0.0, 0.0),
    size: float = 1.0,
    palette: Optional[Dict[str, str]] = None,
    zorder: float = 10.0,
    transform: Optional[mpl.transforms.Transform] = None,
) -> None:
    """Draw a main channel with a dangling tributary/oxbow loop being excised."""
    p, pt, pts, s, kw = _icon_ctx(ax, xy, size, palette, transform)
    _icon_frame(ax, xy, s, p, zorder, kw)
    # Main channel line
    ax.plot([pt(0.10, 0.30)[0], pt(0.90, 0.30)[0]], [pt(0.10, 0.30)[1], pt(0.90, 0.30)[1]], color=p["deep_channel"], lw=1.9, solid_capstyle="round", zorder=zorder + 2, **kw)
    # Dashed oxbow / tributary detour loop
    ang = np.linspace(0.0, np.pi, 32)
    lu = 0.50 + 0.24 * np.cos(ang)
    lv = 0.44 + 0.34 * np.sin(ang)
    ax.plot([pt(u, v)[0] for u, v in zip(lu, lv)], [pt(u, v)[1] for u, v in zip(lu, lv)], color=p["oxbow_coral"], lw=1.25, ls="--", zorder=zorder + 1.5, **kw)
    # Neck segments joining main channel
    ax.plot([pt(0.26, 0.30)[0], pt(0.26, 0.44)[0]], [pt(0.26, 0.30)[1], pt(0.26, 0.44)[1]], color=p["oxbow_coral"], lw=1.15, ls="--", zorder=zorder + 1.5, **kw)
    ax.plot([pt(0.74, 0.30)[0], pt(0.74, 0.44)[0]], [pt(0.74, 0.30)[1], pt(0.74, 0.44)[1]], color=p["oxbow_coral"], lw=1.15, ls="--", zorder=zorder + 1.5, **kw)
    # Cut X mark at loop mouth
    for sx in (0.44, 0.56):
        ax.plot([pt(sx, 0.36)[0], pt(1.0 - sx, 0.48)[0]], [pt(sx, 0.36)[1], pt(1.0 - sx, 0.48)[1]], color=p["oxbow_coral"], lw=1.45, solid_capstyle="round", zorder=zorder + 3, **kw)


def draw_icon_transect_rays(
    ax: plt.Axes,
    xy: Tuple[float, float] = (0.0, 0.0),
    size: float = 1.0,
    palette: Optional[Dict[str, str]] = None,
    zorder: float = 10.0,
    transform: Optional[mpl.transforms.Transform] = None,
) -> None:
    """Draw a gently curved river baseline with evenly spaced orthogonal transect rays."""
    p, pt, pts, s, kw = _icon_ctx(ax, xy, size, palette, transform)
    _icon_frame(ax, xy, s, p, zorder, kw)
    t = np.linspace(0.10, 0.90, 32)
    cy = 0.50 + 0.10 * np.sin((t - 0.10) * np.pi / 0.80)
    lb_y = cy + 0.18
    rb_y = cy - 0.18
    ax.fill(
        [pt(ti, y)[0] for ti, y in zip(t, lb_y)] + [pt(ti, y)[0] for ti, y in zip(t[::-1], rb_y[::-1])],
        [pt(ti, y)[1] for ti, y in zip(t, lb_y)] + [pt(ti, y)[1] for ti, y in zip(t[::-1], rb_y[::-1])],
        facecolor=p["shallow_aqua"], edgecolor="none", alpha=0.55, zorder=zorder + 1, **kw,
    )
    ax.plot([pt(ti, y)[0] for ti, y in zip(t, lb_y)], [pt(ti, y)[1] for ti, y in zip(t, lb_y)], color=p["deep_channel"], lw=1.05, zorder=zorder + 2, **kw)
    ax.plot([pt(ti, y)[0] for ti, y in zip(t, rb_y)], [pt(ti, y)[1] for ti, y in zip(t, rb_y)], color=p["river_teal"], lw=1.05, zorder=zorder + 2, **kw)
    # 5 orthogonal transect rays with endpoint ticks
    for idx in (3, 9, 15, 21, 27):
        ax.plot([pt(t[idx], rb_y[idx] - 0.08)[0], pt(t[idx], lb_y[idx] + 0.08)[0]], [pt(t[idx], rb_y[idx] - 0.08)[1], pt(t[idx], lb_y[idx] + 0.08)[1]], color=p["sandbar_amber"], lw=1.05, zorder=zorder + 2.5, **kw)
        ax.add_patch(Circle(pt(t[idx], lb_y[idx]), 0.025 * s, facecolor=p["deep_channel"], edgecolor="none", zorder=zorder + 3, **kw))
        ax.add_patch(Circle(pt(t[idx], rb_y[idx]), 0.025 * s, facecolor=p["oxbow_coral"], edgecolor="none", zorder=zorder + 3, **kw))


def draw_icon_planform_budget(
    ax: plt.Axes,
    xy: Tuple[float, float] = (0.0, 0.0),
    size: float = 1.0,
    palette: Optional[Dict[str, str]] = None,
    zorder: float = 10.0,
    transform: Optional[mpl.transforms.Transform] = None,
) -> None:
    """Draw diverging erosion (left coral) vs accretion (right teal) budget bars."""
    p, pt, pts, s, kw = _icon_ctx(ax, xy, size, palette, transform)
    _icon_frame(ax, xy, s, p, zorder, kw)
    rows = [
        (0.68, 0.34, 0.28),
        (0.45, 0.22, 0.34),
        (0.22, 0.14, 0.18),
    ]
    bh = 0.14
    for vy, ero, acc in rows:
        ax.add_patch(Rectangle(pt(0.50 - ero, vy), ero * s, bh * s, facecolor=p["oxbow_coral"], edgecolor=p["valley_slate"], lw=0.45, zorder=zorder + 2, **kw))
        ax.add_patch(Rectangle(pt(0.50, vy), acc * s, bh * s, facecolor=p["river_teal"], edgecolor=p["deep_channel"], lw=0.45, zorder=zorder + 2, **kw))
    ax.plot([pt(0.50, 0.12)[0], pt(0.50, 0.88)[0]], [pt(0.50, 0.12)[1], pt(0.50, 0.88)[1]], color=p["deep_channel"], lw=1.05, zorder=zorder + 3, **kw)


def draw_icon_forecast_fan(
    ax: plt.Axes,
    xy: Tuple[float, float] = (0.0, 0.0),
    size: float = 1.0,
    palette: Optional[Dict[str, str]] = None,
    zorder: float = 10.0,
    transform: Optional[mpl.transforms.Transform] = None,
) -> None:
    """Draw historical line entering t0 and fanning into 68%/95% CQR ribbons."""
    p, pt, pts, s, kw = _icon_ctx(ax, xy, size, palette, transform)
    _icon_frame(ax, xy, s, p, zorder, kw)
    # 95% outer fan
    ax.add_patch(MplPolygon(pts([(0.44, 0.48), (0.88, 0.82), (0.88, 0.18)]), closed=True, facecolor=p["oxbow_light"], edgecolor=p["oxbow_coral"], lw=0.45, alpha=0.9, zorder=zorder + 1, **kw))
    # 68% inner fan
    ax.add_patch(MplPolygon(pts([(0.44, 0.48), (0.88, 0.68), (0.88, 0.32)]), closed=True, facecolor=p["sandbar_light"], edgecolor=p["sandbar_amber"], lw=0.45, alpha=0.95, zorder=zorder + 1.5, **kw))
    # Historical track
    hu = [0.12, 0.24, 0.35, 0.44]
    hv = [0.36, 0.45, 0.41, 0.48]
    ax.plot([pt(u, v)[0] for u, v in zip(hu, hv)], [pt(u, v)[1] for u, v in zip(hu, hv)], color=p["deep_channel"], lw=1.35, zorder=zorder + 2.5, **kw)
    # Forecast median line
    ax.plot([pt(0.44, 0.48)[0], pt(0.88, 0.51)[0]], [pt(0.44, 0.48)[1], pt(0.88, 0.51)[1]], color=p["oxbow_coral"], lw=1.25, ls="--", zorder=zorder + 2.5, **kw)
    # t0 anchor dot
    ax.add_patch(Circle(pt(0.44, 0.48), 0.048 * s, facecolor=p["deep_channel"], edgecolor="white", lw=0.55, zorder=zorder + 3, **kw))


def draw_icon_anomaly_flag(
    ax: plt.Axes,
    xy: Tuple[float, float] = (0.0, 0.0),
    size: float = 1.0,
    palette: Optional[Dict[str, str]] = None,
    zorder: float = 10.0,
    transform: Optional[mpl.transforms.Transform] = None,
) -> None:
    """Draw a signal wave with an outlier spike flagged above a dashed threshold."""
    p, pt, pts, s, kw = _icon_ctx(ax, xy, size, palette, transform)
    _icon_frame(ax, xy, s, p, zorder, kw)
    # Threshold dashed line
    ax.plot([pt(0.10, 0.52)[0], pt(0.90, 0.52)[0]], [pt(0.10, 0.52)[1], pt(0.90, 0.52)[1]], color=p["sandbar_amber"], lw=0.95, ls="--", zorder=zorder + 1.5, **kw)
    # Time series with sharp spike
    su = [0.11, 0.23, 0.34, 0.45, 0.54, 0.65, 0.77, 0.89]
    sv = [0.28, 0.34, 0.31, 0.78, 0.32, 0.27, 0.35, 0.30]
    ax.plot([pt(u, v)[0] for u, v in zip(su, sv)], [pt(u, v)[1] for u, v in zip(su, sv)], color=p["deep_channel"], lw=1.15, zorder=zorder + 2, **kw)
    # Coral spike highlight marker
    ax.add_patch(Circle(pt(0.45, 0.78), 0.068 * s, facecolor=p["oxbow_coral"], edgecolor="white", lw=0.55, zorder=zorder + 3, **kw))
    # Tiny alert flag pennant to right of spike
    ax.add_patch(MplPolygon(pts([(0.54, 0.84), (0.82, 0.75), (0.54, 0.66)]), closed=True, facecolor=p["oxbow_coral"], edgecolor=p["deep_channel"], lw=0.45, zorder=zorder + 3, **kw))
    ax.plot([pt(0.54, 0.54)[0], pt(0.54, 0.86)[0]], [pt(0.54, 0.54)[1], pt(0.54, 0.86)[1]], color=p["deep_channel"], lw=0.75, zorder=zorder + 2.8, **kw)


FLOWCHART_ICONS: Dict[str, Callable] = {
    "satellite_grid": draw_icon_satellite_grid,
    "cloud_filter": draw_icon_cloud_filter,
    "otsu_hist": draw_icon_otsu_hist,
    "river_polygon": draw_icon_river_polygon,
    "dem_hand": draw_icon_dem_hand,
    "bridge_weld": draw_icon_bridge_weld,
    "voronoi_banks": draw_icon_voronoi_banks,
    "loop_prune": draw_icon_loop_prune,
    "transect_rays": draw_icon_transect_rays,
    "planform_budget": draw_icon_planform_budget,
    "forecast_fan": draw_icon_forecast_fan,
    "anomaly_flag": draw_icon_anomaly_flag,
}


# ---------------------------------------------------------------------------
# 5b. Fluvial Cartography Backdrop & Flow Helpers (Methodology Sheets)
# ---------------------------------------------------------------------------
def draw_river_cartography_bg(
    ax: plt.Axes,
    world_w: float,
    world_h: float,
    seed_offset: float = 0.0,
) -> None:
    """Paint a subtle topographic river-water backdrop with contour ripples."""
    # Soft multi-band hydrographic wash (lightest in center, cool mist near edges)
    grad = np.linspace(0.0, 1.0, 128).reshape(-1, 1)
    top_col = np.array(mpl.colors.to_rgb("#EAF4F9"))
    mid_col = np.array(mpl.colors.to_rgb("#F7FBFE"))
    bot_col = np.array(mpl.colors.to_rgb("#EDF5F8"))
    rgb = np.where(
        grad < 0.5,
        top_col + (mid_col - top_col) * (grad * 2.0),
        mid_col + (bot_col - mid_col) * ((grad - 0.5) * 2.0),
    )
    rgb = np.repeat(rgb[:, np.newaxis, :], 64, axis=1)
    ax.imshow(
        rgb,
        extent=(0, world_w, 0, world_h),
        origin="lower",
        aspect="auto",
        zorder=-10,
        interpolation="bilinear",
    )

    # Subtle meandering floodplain contour lines running vertically behind cards
    y = np.linspace(-2.0, world_h + 2.0, 220)
    t = y / max(world_h, 1.0)
    for k in range(5):
        base_x = world_w * (0.10 + 0.20 * k)
        amp = 2.4 + 0.6 * (k % 2)
        phase = seed_offset + k * 1.15
        x = base_x + amp * np.sin(2.4 * np.pi * t + phase) + 0.9 * np.cos(5.2 * np.pi * t - phase * 0.7)
        ax.plot(x, y, color=WATER_ACTIVE, alpha=0.075, lw=1.1, zorder=-9)
        ax.plot(x + 1.1, y, color=WATER_ACTIVE_EDGE, alpha=0.045, lw=0.6, ls="--", zorder=-9)

    # Delicate horizontal hypsometric ripple bands along very top/bottom margins
    x_h = np.linspace(0.0, world_w, 200)
    for band_y, col in [(world_h - 1.2, WATER_ACTIVE), (world_h - 3.6, RIVER_RIPPLE), (1.0, RIVER_RIPPLE)]:
        wave = band_y + 0.45 * np.sin(0.14 * x_h + seed_offset)
        ax.plot(x_h, wave, color=col, alpha=0.14, lw=0.75, zorder=-8)


def draw_river_banner(
    ax: plt.Axes,
    x: float,
    y: float,
    w: float,
    h: float,
    badge: str,
    title: str,
    subtitle: str = "",
    color: str = RIVER_CERULEAN_DARK,
    accent: str = WATER_ACTIVE,
    title_fs: float = 7.4,
    sub_fs: float = 6.5,
    zorder: float = 1.5,
) -> None:
    """Draw a sleek river-cerulean phase header with subtle translucent ripples."""
    ax.add_patch(FancyBboxPatch(
        (x, y), w, h,
        boxstyle="round,pad=0.0,rounding_size=0.85",
        facecolor=color, edgecolor="none", zorder=zorder,
    ))
    # Subtle translucent flowing ripple ribbon inside right side of banner
    xr = np.linspace(x + w * 0.48, x + w - 0.8, 80)
    u = (xr - (x + w * 0.48)) / max(w * 0.52, 1e-6)
    for off, alpha, lw in [(0.0, 0.22, 1.35), (0.55, 0.14, 0.85), (-0.55, 0.12, 0.70)]:
        yr = y + h * 0.5 + off + 0.42 * np.sin(2.6 * np.pi * u)
        ax.plot(xr, yr, color=accent, alpha=alpha, lw=lw, solid_capstyle="round", zorder=zorder + 0.2)

    # Rounded badge pill on the left
    bw = max(5.8, len(badge) * 0.92 + 2.0)
    ax.add_patch(FancyBboxPatch(
        (x + 0.8, y + 0.48), bw, h - 0.96,
        boxstyle="round,pad=0.0,rounding_size=0.55",
        facecolor=accent, edgecolor="white", linewidth=0.55, alpha=0.95, zorder=zorder + 0.5,
    ))
    ax.text(
        x + 0.8 + bw * 0.5, y + h * 0.5, badge,
        ha="center", va="center", fontsize=sub_fs, fontweight="bold",
        color="#072D3F", zorder=zorder + 0.8,
    )
    ax.text(
        x + 1.8 + bw, y + h * 0.5, title,
        ha="left", va="center", fontsize=title_fs, fontweight="bold",
        color="white", zorder=zorder + 0.8,
    )
    if subtitle:
        ax.text(
            x + w - 1.2, y + h * 0.5, subtitle,
            ha="right", va="center", fontsize=sub_fs,
            color="#E2F2F8", fontweight="medium", zorder=zorder + 0.8,
        )


def draw_meandering_channel_arrow(
    ax: plt.Axes,
    pts: Sequence[Tuple[float, float]],
    water_color: str = WATER_ACTIVE,
    core_color: str = RIVER_CERULEAN_DARK,
    core_lw: float = 1.05,
    wash_lw: float = 3.0,
    ls: str = "-",
    head_len: float = 3.8,
    head_w: float = 2.4,
    zorder: float = 2.0,
    show_wash: bool = True,
) -> None:
    """Draw a smooth cubic/piecewise river-blue channel connector with arrowhead."""
    arr = np.asarray(pts, dtype=float)
    if len(arr) >= 3:
        # Catmull-Rom / quadratic-smoothed polyline for organic meandering flow
        smooth_x: list[float] = []
        smooth_y: list[float] = []
        for i in range(len(arr) - 1):
            p0 = arr[max(i - 1, 0)]
            p1 = arr[i]
            p2 = arr[i + 1]
            p3 = arr[min(i + 2, len(arr) - 1)]
            ts = np.linspace(0.0, 1.0, 18, endpoint=(i == len(arr) - 2))
            for t in ts:
                t2 = t * t
                t3 = t2 * t
                pt = 0.5 * (
                    (2.0 * p1)
                    + (-p0 + p2) * t
                    + (2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) * t2
                    + (-p0 + 3.0 * p1 - 3.0 * p2 + p3) * t3
                )
                smooth_x.append(float(pt[0]))
                smooth_y.append(float(pt[1]))
    else:
        smooth_x = [float(arr[0, 0]), float(arr[-1, 0])]
        smooth_y = [float(arr[0, 1]), float(arr[-1, 1])]

    if show_wash and ls == "-":
        ax.plot(
            smooth_x, smooth_y,
            color=water_color, alpha=0.38, lw=wash_lw,
            solid_capstyle="round", solid_joinstyle="round", zorder=zorder,
        )
    if len(smooth_x) >= 2:
        ax.plot(
            smooth_x[:-1], smooth_y[:-1],
            color=core_color, lw=core_lw, ls=ls,
            solid_capstyle="round", solid_joinstyle="round", zorder=zorder + 0.3,
        )
        p_prev = (smooth_x[-2], smooth_y[-2])
        p_end = (smooth_x[-1], smooth_y[-1])
        ax.add_patch(FancyArrowPatch(
            p_prev, p_end,
            arrowstyle=f"-|>,head_length={head_len},head_width={head_w}",
            linewidth=core_lw, linestyle=ls, color=core_color,
            shrinkA=0, shrinkB=0, zorder=zorder + 0.6,
        ))


def draw_ortho_river_connector(
    ax: plt.Axes,
    pts: Sequence[Tuple[float, float]],
    water_color: str = WATER_ACTIVE,
    core_color: str = RIVER_CERULEAN_DARK,
    core_lw: float = 1.0,
    wash_lw: float = 2.6,
    ls: str = "-",
    head_len: float = 3.5,
    head_w: float = 2.2,
    zorder: float = 2.0,
    show_wash: bool = True,
) -> None:
    """Draw a clean rounded-corner channel connector with translucent river wash."""
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    if show_wash and ls == "-":
        ax.plot(xs[:-1], ys[:-1], color=water_color, alpha=0.34, lw=wash_lw,
                solid_capstyle="round", solid_joinstyle="round", zorder=zorder)
    ax.plot(xs[:-1], ys[:-1], color=core_color, lw=core_lw, ls=ls,
            solid_capstyle="round", solid_joinstyle="round", zorder=zorder + 0.3)
    ax.add_patch(FancyArrowPatch(
        pts[-2], pts[-1],
        arrowstyle=f"-|>,head_length={head_len},head_width={head_w}",
        linewidth=core_lw, linestyle=ls, color=core_color,
        shrinkA=0, shrinkB=0, zorder=zorder + 0.6,
    ))


# ---------------------------------------------------------------------------
# 6. Dual Vector PDF + 600-DPI PNG Export
# ---------------------------------------------------------------------------
def save_figure(
    fig: plt.Figure,
    out_stem: str | Path,
    formats: Sequence[str] = ("pdf", "png"),
    dpi: int = DEFAULT_PNG_DPI,
    close: bool = True,
) -> list[Path]:
    """Save figure as vector PDF and archival 600-DPI PNG with consistent bbox."""
    stem = Path(out_stem)
    stem.parent.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for fmt in formats:
        ext = fmt.lstrip(".").lower()
        target = stem.with_suffix(f".{ext}")
        save_kwargs = {"bbox_inches": "tight", "pad_inches": 0.04}
        if ext == "png":
            save_kwargs["dpi"] = dpi
        elif ext == "pdf":
            save_kwargs["dpi"] = DEFAULT_RASTER_DPI  # Applies only to embedded raster artists
        fig.savefig(target, **save_kwargs)
        written.append(target)
    if close:
        plt.close(fig)
    return written


def _smoke_test() -> None:
    """Verify style, palette, scale bar, north arrow, and dual export cleanly."""
    import tempfile

    apply_style("agu")
    fig, ax = plt.subplots(figsize=(AGU_SINGLE_COL_IN, 2.4))
    style_map_axes(ax)
    ax.set_xlim(0, 1000)
    ax.set_ylim(0, 600)
    ax.set_aspect("equal")
    ax.fill([100, 900, 900, 100], [180, 210, 410, 390], color=COLORS["wetted_water"], alpha=0.55)
    ax.plot([100, 900], [390, 410], color=COLORS["left_bank"], lw=1.6, label="Left bank")
    ax.plot([100, 900], [180, 210], color=COLORS["right_bank"], lw=1.6, label="Right bank")
    ax.plot([100, 900], [285, 310], color=COLORS["centerline"], lw=1.0, ls="--", label="Centerline")
    add_panel_label(ax, "(a)")
    add_scale_bar(ax, dx=1.0, units="m", location="lower left")
    add_north_arrow(ax, xy=(0.93, 0.88))
    add_crs_note(ax, "Smoke test — synthetic axes")
    ax.legend(loc="lower right", frameon=True)
    with tempfile.TemporaryDirectory() as tmp:
        outs = save_figure(fig, Path(tmp) / "fig_style_smoke", formats=("pdf", "png"), dpi=150)
        sizes = {p.name: p.stat().st_size for p in outs}
    print(f"fig_style.py smoke test OK | exported={sizes}")


if __name__ == "__main__":
    _smoke_test()
