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
from typing import Optional, Sequence, Tuple

import matplotlib as mpl
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap, TwoSlopeNorm
from matplotlib.patches import FancyArrowPatch, Patch
from matplotlib_scalebar.scalebar import ScaleBar
import numpy as np

# ---------------------------------------------------------------------------
# 1. Journal Print Widths (inches)
# ---------------------------------------------------------------------------
EMS_SINGLE_COL_IN: float = 3.54   # 90 mm
EMS_1_5_COL_IN: float = 5.51      # 140 mm
EMS_DOUBLE_COL_IN: float = 7.48   # 190 mm

AGU_SINGLE_COL_IN: float = 3.50   # ~89 mm (95 mm max)
AGU_FULL_WIDTH_IN: float = 7.00   # ~178 mm (190 mm max)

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
def apply_style(journal: str = "agu", base_fontsize: float = 8.5) -> None:
    """Configure matplotlib rcParams for journal-grade vector PDF + 600-DPI PNG.

    Parameters
    ----------
    journal : {"agu", "ems"}
        Minor styling alignment; both use clean sans-serif typography,
        TrueType PDF embedding (fonttype 42), and uncluttered axes.
    base_fontsize : float
        Nominal body/label font size in points (default 8.5 pt).
    """
    journal = journal.lower().strip()
    if journal not in {"agu", "ems"}:
        raise ValueError(f"Unsupported journal profile {journal!r}; choose 'agu' or 'ems'.")

    mpl.rcParams.update({
        # Typography (clean sans-serif works cleanly on arXiv pdflatex & print)
        "font.family": "sans-serif",
        "font.sans-serif": ["DejaVu Sans", "Arial", "Helvetica"],
        "font.size": base_fontsize,
        "axes.titlesize": base_fontsize + 1.0,
        "axes.titleweight": "bold",
        "axes.labelsize": base_fontsize,
        "axes.labelcolor": COLORS["text"],
        "xtick.labelsize": base_fontsize - 0.8,
        "ytick.labelsize": base_fontsize - 0.8,
        "xtick.color": COLORS["text"],
        "ytick.color": COLORS["text"],
        "legend.fontsize": base_fontsize - 0.8,
        "legend.title_fontsize": base_fontsize - 0.4,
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
) -> ScaleBar:
    """Add an accurate metric scale bar to projected axes (never decimal degrees)."""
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


def add_crs_note(ax: plt.Axes, text: str, xy: Tuple[float, float] = (0.985, 0.02)) -> None:
    """Place a subtle CRS / projection note in the corner of a map panel."""
    ax.text(
        xy[0], xy[1], text,
        transform=ax.transAxes,
        ha="right", va="bottom",
        fontsize=6.2,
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
# 5. Dual Vector PDF + 600-DPI PNG Export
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
