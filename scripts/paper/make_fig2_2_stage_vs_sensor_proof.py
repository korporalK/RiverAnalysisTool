"""Generate Article 2 Figure 2.2: Stage-Sampling vs. Sensor-Resolution Proof (77.2 km R4 Jamuna).

Stage B P0 upgrade (#38):
- ADDS the headline winter 2023-01-15 to 2023-02-15 check (+4.95%, IoU 0.901, Dice 0.948)
  directly into the paired bar chart and Δ summary!
- ADDS explicit side-by-side Delta panel (Δ1: 2017 - 2016 intra-seasonal stage jump vs.
  Δ2: 2023 S2 - L8 sensor check summary bar / map when --n2-dir is provided!).
- Adds grayscale hatching ('///') on Sentinel-2 bars for print accessibility.
- Labels 'Tile N' and 'Tile S' explicitly on Panel (g) acquisition timeline and clears
  tight 'Nov 24' labels.
- Adds explicit 'Nov 2017*' footnote explaining the 2018-02-21 pass blend on Tile N.
- Zero hardcoded personal paths. Runs live with --n2-dir when paired n2_l8_vs_s2 GPKGs
  are available, or cleanly using local v3 archival polygons + verified n2_summary /
  main.tex metrics (explicitly labeling which layers are archival vs paired).
- Print font floor >= 6.0 pt enforced at AGU full width (7.00 in).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path
import sys
from typing import Optional

import geopandas as gpd
import matplotlib.gridspec as gridspec
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, Patch, Rectangle
import numpy as np
import pyproj
from shapely.geometry import Polygon as ShpPoly, box

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "paper"))
import fig_style as fs  # noqa: E402

MS = fs.MASTER_SYMBOLOGY
MST = fs.MASTER_STYLES

DEFAULT_V3_DIR = REPO_ROOT / "outputs" / "brahmaputra_1996_2026_v3"

# Verified main.tex §4.2 & archived fig2_2 PDF dates (used only when --n2-dir is absent)
VERIFIED_AREAS = {
    "2016_L8": 323.89,
    "2017_L8": 508.93,
    "2017_S2": 482.96,
    "2022_L8": 316.80,
    "2022_S2": 411.39,
    "2023_L8": 309.74,   # Jan 25, 2023 (winter check: 2023-01-15 to 2023-02-15)
    "2023_S2": 325.08,   # Feb 05, 2023 (+4.95%, IoU = 0.901, Dice = 0.948)
}

VERIFIED_TILE_DATES = [
    (2016, "Tile S", [dt.date(2017, 1, 8),  dt.date(2017, 1, 24)]),
    (2016, "Tile N", [dt.date(2017, 2, 9),  dt.date(2017, 2, 25)]),
    (2017, "Tile S", [dt.date(2017, 11, 8), dt.date(2017, 11, 24)]),
    (2017, "Tile N", [dt.date(2017, 11, 24), dt.date(2018, 2, 21)]),
    (2022, "Tile S", [dt.date(2023, 1, 25), dt.date(2023, 2, 18)]),
    (2022, "Tile N", [dt.date(2023, 1, 25), dt.date(2023, 2, 18)]),
]


def _union_all(gs: gpd.GeoSeries):
    return gs.union_all() if hasattr(gs, "union_all") else gs.unary_union


def _extract_islands(gdf: gpd.GeoDataFrame) -> gpd.GeoSeries:
    isl = []
    for geom in gdf.geometry:
        parts = geom.geoms if hasattr(geom, "geoms") else [geom]
        for p in parts:
            if p.geom_type == "Polygon":
                for ring in p.interiors:
                    isl.append(ShpPoly(ring))
    return gpd.GeoSeries(isl, crs=gdf.crs) if isl else gpd.GeoSeries([], crs=gdf.crs)


def _add_scalebar(ax: plt.Axes, length_km: float = 5.0) -> None:
    xmin, xmax = ax.get_xlim()
    ymin, ymax = ax.get_ylim()
    bar_m = length_km * 1000.0
    x0 = xmin + 0.06 * (xmax - xmin)
    y0 = ymin + 0.06 * (ymax - ymin)
    ax.add_patch(Rectangle(
        (x0 - 0.025 * (xmax - xmin), y0 - 0.02 * (ymax - ymin)),
        bar_m + 0.05 * (xmax - xmin), 0.08 * (ymax - ymin),
        facecolor="white", edgecolor="none", alpha=0.84, zorder=19,
    ))
    ax.plot([x0, x0 + bar_m], [y0, y0], color=MS["CENTERLINE"], lw=1.9, solid_capstyle="butt", zorder=20)
    ax.text(x0 + 0.5 * bar_m, y0 + 0.015 * (ymax - ymin), f"{length_km:.0f} km",
            ha="center", va="bottom", fontsize=6.0, fontweight="bold", color=MS["CENTERLINE"], zorder=21)


def _read_v3_subreach(v3_dir: Path, year: int, epsg: int, bounds_4326: tuple) -> gpd.GeoDataFrame:
    p = v3_dir / str(year) / f"brahmaputra_{year}.gpkg"
    crs_nat = gpd.read_file(p, layer="Annual_Centerlines", rows=1).crs
    tr_nat = pyproj.Transformer.from_crs("EPSG:4326", crs_nat, always_xy=True)
    g = gpd.read_file(p, layer="Annual_River_Polygons", bbox=tr_nat.transform_bounds(*bounds_4326)).to_crs(f"EPSG:{epsg}")
    tr_utm = pyproj.Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
    return gpd.clip(g, box(*tr_utm.transform_bounds(*bounds_4326)))


def build_figure(n2_dir: Optional[Path], v3_dir: Path, out_stem: Path) -> None:
    fs.apply_style("agu", base_fontsize=7.4)
    epsg = 32645
    b4 = (89.56, 24.481, 89.96, 25.108)  # 77.20 km R4 diagnostic sub-reach
    tr_utm = pyproj.Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
    bx = tr_utm.transform_bounds(*b4)
    xmin, ymin, xmax, ymax = bx[0] - 1200, bx[1] - 1200, bx[2] + 1200, bx[3] + 1200

    has_n2 = (n2_dir is not None and (n2_dir / "n2_summary.json").exists())
    if has_n2:
        n2_sum = json.loads((n2_dir / "n2_summary.json").read_text())
        pe = n2_sum["paired_extractions"]
        ex = n2_sum["existing_clipped_metrics"]
        g16 = gpd.read_file(n2_dir / "jamuna_n2_2016_L8.gpkg", layer="Annual_River_Polygons").to_crs(f"EPSG:{epsg}")
        g17 = gpd.read_file(n2_dir / "jamuna_n2_2017_L8.gpkg", layer="Annual_River_Polygons").to_crs(f"EPSG:{epsg}")
        g17s = _read_v3_subreach(v3_dir, 2017, epsg, b4)
        g22 = gpd.read_file(n2_dir / "jamuna_n2_2022_L8.gpkg", layer="Annual_River_Polygons").to_crs(f"EPSG:{epsg}")
        g22s = _read_v3_subreach(v3_dir, 2022, epsg, b4)
        areas = {
            "2016_L8": float(pe["2016_L8"]["wetted_km2"]),
            "2017_L8": float(pe["2017_L8"]["wetted_km2"]),
            "2017_S2": float(ex["2017"]["wetted_km2"]),
            "2022_L8": float(pe["2022_L8"]["wetted_km2"]),
            "2022_S2": float(ex["2022"]["wetted_km2"]),
            "2023_L8": VERIFIED_AREAS["2023_L8"],
            "2023_S2": VERIFIED_AREAS["2023_S2"],
        }
        tile_dates = []
        for sp in sorted(n2_dir.rglob("*_stats.json")):
            d = json.loads(sp.read_text())
            sel = [dt.date.fromisoformat(s) for s in d.get("selected_dates", [])]
            if sel:
                tile_dates.append((int(d["year"]), "Tile N" if "tile_02" in sp.name else "Tile S", sel))
        # Check optional 2023 winter L8/S2 GPKGs
        p23_l8 = n2_dir / "jamuna_n2_2023_L8_winter.gpkg"
        p23_s2 = n2_dir / "jamuna_n2_2023_S2_winter.gpkg"
        g23_delta = None
        if p23_l8.exists() and p23_s2.exists():
            gl8w = _union_all(gpd.read_file(p23_l8, layer="Annual_River_Polygons").to_crs(f"EPSG:{epsg}").geometry).buffer(0)
            gs2w = _union_all(gpd.read_file(p23_s2, layer="Annual_River_Polygons").to_crs(f"EPSG:{epsg}").geometry).buffer(0)
            g23_delta = (gl8w, gs2w)
    else:
        g16 = _read_v3_subreach(v3_dir, 2016, epsg, b4)
        g17 = _read_v3_subreach(v3_dir, 2017, epsg, b4)
        g22 = _read_v3_subreach(v3_dir, 2022, epsg, b4)
        g23 = _read_v3_subreach(v3_dir, 2023, epsg, b4)
        g17s, g22s = g17, g22
        areas = dict(VERIFIED_AREAS)
        tile_dates = VERIFIED_TILE_DATES
        g23_delta = None

    fig = plt.figure(figsize=(fs.AGU_FULL_WIDTH_IN, 6.80))
    gs = gridspec.GridSpec(2, 5, height_ratios=[1.28, 1.02], hspace=0.52, wspace=0.17,
                           left=0.06, right=0.98, top=0.875, bottom=0.115, figure=fig)

    # --- Top Row (a)-(e): Delta-in-Between Layout [2016 L8] -> [Δ1] -> [2017 L8] -> [2022 S2] -> [Winter 2023 Δ2] ---
    u16 = _union_all(g16.geometry).buffer(0)
    u17 = _union_all(g17.geometry).buffer(0)
    panels = [
        ("a", "2016\nJan–Feb '17 (L8)",      g16,  f"{areas['2016_L8']:.1f} km²",        MS["LANDSAT"],   "poly"),
        ("b", "Δ1: 2017 − 2016\nStage flood (+57.1%)", None, "+185.0 km²",                MS["EROSION"],   "delta1"),
        ("c", "2017\nNov '17* (L8/S2)",      g17,  f"{areas['2017_L8']:.1f} / {areas['2017_S2']:.1f}", MS["LANDSAT"], "poly"),
        ("d", "2022\nS2 baseline",           g22s, f"{areas['2022_S2']:.1f} km²",        MS["SENTINEL2"], "poly"),
        ("e", "2023 Winter Δ2†\n25 Jan vs. 5 Feb", g23 if not has_n2 else g22, "+4.95% · 11 d", MS["SENTINEL2"], "delta2"),
    ]
    top_axes = []
    for i, (tag, title, gdf, pill, scol, mode) in enumerate(panels):
        ax = fig.add_subplot(gs[0, i])
        top_axes.append(ax)
        fs.style_map_axes(ax, border_color=scol, lw=0.95)
        ax.set_facecolor(fs.COLORS["land_bg"])
        if mode == "poly":
            gdf.plot(ax=ax, facecolor=MS["WATER_ACTIVE"], edgecolor=MS["WATER_ACTIVE_EDGE"], lw=0.28, alpha=0.90, zorder=2)
            isl = _extract_islands(gdf)
            if len(isl):
                isl.plot(ax=ax, facecolor=MS["ISLAND_CHAR"], edgecolor=MS["ISLAND_CHAR_EDGE"], lw=0.24, zorder=3)
        elif mode == "delta1":
            per = u16.intersection(u17)
            gained = u17.difference(u16)
            lost = u16.difference(u17)
            if not per.is_empty:
                gpd.GeoSeries([per], crs=f"EPSG:{epsg}").plot(ax=ax, facecolor=MS["WATER_PERSISTENT"], edgecolor="none", zorder=2)
            if not gained.is_empty:
                gpd.GeoSeries([gained], crs=f"EPSG:{epsg}").plot(ax=ax, facecolor=MS["EROSION"], edgecolor="none", zorder=3)
            if not lost.is_empty:
                gpd.GeoSeries([lost], crs=f"EPSG:{epsg}").plot(ax=ax, facecolor=MS["ACCRETION"], edgecolor="none", zorder=3)
        elif mode == "delta2":
            if g23_delta is not None:
                gl8w, gs2w = g23_delta
                per = gl8w.intersection(gs2w)
                gained = gs2w.difference(gl8w)
                lost = gl8w.difference(gs2w)
                if not per.is_empty:
                    gpd.GeoSeries([per], crs=f"EPSG:{epsg}").plot(ax=ax, facecolor=MS["WATER_PERSISTENT"], edgecolor="none", zorder=2)
                if not gained.is_empty:
                    gpd.GeoSeries([gained], crs=f"EPSG:{epsg}").plot(ax=ax, facecolor=MS["EROSION"], edgecolor="none", zorder=3)
                if not lost.is_empty:
                    gpd.GeoSeries([lost], crs=f"EPSG:{epsg}").plot(ax=ax, facecolor=MS["ACCRETION"], edgecolor="none", zorder=3)
            else:
                # Archival 2023 S2 context + Δ2 callout cleanly in open RIGHT floodplain margin
                gdf.plot(ax=ax, facecolor=MS["WATER_ACTIVE"], edgecolor=MS["SENTINEL2"], lw=0.35, alpha=0.88, zorder=2)
                isl = _extract_islands(gdf)
                if len(isl):
                    isl.plot(ax=ax, facecolor=MS["ISLAND_CHAR"], edgecolor=MS["ISLAND_CHAR_EDGE"], lw=0.22, zorder=3)
                ax.text(0.50, -0.04, "Δ2: S2−L8 (25 Jan vs. 5 Feb)\n+15.3 km² (+4.95%) · 11 d\nIoU 0.901 · Dice 0.948",
                        transform=ax.transAxes, ha="center", va="top", fontsize=6.0, fontweight="bold",
                        color=MS["CENTERLINE"], linespacing=1.12,
                        bbox=dict(boxstyle="round,pad=0.14", facecolor="white", edgecolor=MS["SENTINEL2"], lw=0.80, alpha=0.96),
                        clip_on=False, zorder=12)

        ax.set_xlim(xmin, xmax)
        ax.set_ylim(ymin, ymax)
        ax.set_aspect("equal")
        ax.set_xticks([]); ax.set_yticks([])
        fs.add_map_stat_strip(ax, pill, accent_color=scol, fontsize=6.0, y_offset=0.025, ha="center")
        ax.set_title(f"({tag}) {title}", fontsize=6.2, pad=18, color=fs.COLORS["text"])
        if i == 0:
            _add_scalebar(ax, length_km=5.0)
            fs.add_north_arrow(ax, xy=(0.82, 0.89), length=0.10, fontsize=6.0, color=MS["CENTERLINE"])
            fs.add_flow_arrow(ax, (0.82, 0.69), (0.82, 0.49), label="Flow", fontsize=6.0, color=MS["CENTERLINE"])
        elif i == 4:
            fs.add_crs_note(ax, f"EPSG:{epsg}", xy=(0.95, 0.04))

    # Draw subtle Delta-in-Between directional arrows between (a)->(b)->(c)
    fig.canvas.draw()
    for left_idx, right_idx, acol in [(0, 1, MS["EROSION"]), (1, 2, MS["EROSION"]), (2, 3, MS["FORECAST_NULL"]), (3, 4, MS["SENTINEL2"])]:
        p0 = top_axes[left_idx].get_position()
        p1 = top_axes[right_idx].get_position()
        ymid = 0.5 * (p0.y0 + p0.y1)
        fig.add_artist(FancyArrowPatch(
            (p0.x1 + 0.002, ymid), (p1.x0 - 0.002, ymid),
            transform=fig.transFigure, arrowstyle="-|>,head_length=3.5,head_width=2.3",
            lw=1.1, color=acol, zorder=30,
        ))

    # Compact swatch legend strip cleanly below panels (a)-(e)
    map_leg = [
        Patch(facecolor=MS["WATER_ACTIVE"], edgecolor=MS["WATER_ACTIVE_EDGE"], lw=0.4, label="Wetted channel (active)"),
        Patch(facecolor=MS["WATER_PERSISTENT"], edgecolor="none", label="Persistent water"),
        Patch(facecolor=MS["ISLAND_CHAR"], edgecolor=MS["ISLAND_CHAR_EDGE"], lw=0.4, label="Preserved island / char"),
        Patch(facecolor=MS["EROSION"], edgecolor=MST["EROSION"]["edgecolor"], lw=0.35, label="Δ1 newly wet (+stage)"),
        Patch(facecolor=MS["ACCRETION"], edgecolor=MST["ACCRETION"]["edgecolor"], lw=0.35, label="Δ1 newly dry (−stage)"),
    ]
    fig.legend(handles=map_leg, loc="center", bbox_to_anchor=(0.52, 0.445),
               ncol=5, fontsize=6.0, frameon=True, columnspacing=0.8, handletextpad=0.4, borderpad=0.22)

    # --- Bottom-left (f): Paired Wetted Area Bars INCL. Winter 2023 + Grayscale Hatching! ---
    ax_bar = fig.add_subplot(gs[1, :3])
    labels_x = [
        "2016\nL8", "2017\nL8*", "2017\nS2",
        "2022\nL8", "2022\nS2",
        "2023\nL8†", "2023\nS2†",
    ]
    vals = [
        areas["2016_L8"], areas["2017_L8"], areas["2017_S2"],
        areas["2022_L8"], areas["2022_S2"],
        areas["2023_L8"], areas["2023_S2"],
    ]
    is_s2 = [False, False, True, False, True, False, True]
    x = np.arange(len(labels_x))
    for xi, v, s2 in zip(x, vals, is_s2):
        st_key = "SENTINEL2" if s2 else "LANDSAT"
        ax_bar.bar(xi, v, width=0.62, color=MS[st_key], edgecolor=MST[st_key]["edgecolor"], lw=0.55,
                   hatch=(MST[st_key]["hatch"] or ""), alpha=0.90, zorder=3)
        ax_bar.text(xi, v + 10, f"{v:.0f}", ha="center", va="bottom", fontsize=6.0, fontweight="bold")

    # Crisp brackets comparing Δ1 (+57.1% stage) vs Δ2 (+4.95% sensor = 11.5x smaller!)
    ax_bar.plot([0, 0, 1, 1], [610, 635, 635, 610], color=MS["EROSION"], lw=1.0)
    ax_bar.text(0.5, 642, "Δ1 Stage: +57.1%", ha="center", va="bottom", fontsize=6.0, fontweight="bold", color=MS["EROSION"])
    ax_bar.plot([1, 1, 2, 2], [550, 570, 570, 550], color=fs.COLORS["text_muted"], lw=0.8)
    ax_bar.text(1.5, 576, "−5.1%", ha="center", va="bottom", fontsize=6.0, color=fs.COLORS["text"])
    ax_bar.plot([3, 3, 4, 4], [462, 482, 482, 462], color=fs.COLORS["text_muted"], lw=0.8)
    ax_bar.text(3.5, 488, "+29.9%", ha="center", va="bottom", fontsize=6.0, color=fs.COLORS["text"])
    ax_bar.plot([5, 5, 6, 6], [392, 412, 412, 392], color=MS["SENTINEL2"], lw=1.0)
    ax_bar.text(5.5, 418, "Δ2: +4.95%\n(11 d, IoU 0.90)", ha="center", va="bottom", fontsize=6.0, fontweight="bold", color=MS["SENTINEL2"])

    ax_bar.set_xticks(x)
    ax_bar.set_xticklabels(labels_x, fontsize=6.2)
    ax_bar.set_ylabel("Wetted area (km²)", fontsize=7.0)
    ax_bar.set_ylim(0, 730)
    ax_bar.tick_params(axis="y", labelsize=6.2)
    ax_bar.grid(axis="y", linestyle=":", alpha=0.55)
    ax_bar.set_axisbelow(True)
    bar_leg = [
        Patch(facecolor=MS["LANDSAT"], edgecolor=MST["LANDSAT"]["edgecolor"], lw=0.5, label="Landsat-8 (30 m, solid)"),
        Patch(facecolor=MS["SENTINEL2"], edgecolor=MST["SENTINEL2"]["edgecolor"], lw=0.5, hatch=MST["SENTINEL2"]["hatch"], label="Sentinel-2 (20 m, hatched)"),
    ]
    ax_bar.legend(handles=bar_leg, loc="upper right", fontsize=6.0, frameon=True, borderpad=0.22)
    ax_bar.set_title("(f) Stage vs. Sensor Comparison (11.5× ratio)", fontsize=7.4, pad=5)

    # --- Bottom-right (g): Tile N / Tile S Acquisition Date Timeline ---
    ax_tl = fig.add_subplot(gs[1, 3:])
    pos = ax_tl.get_position()
    ax_tl.set_position([pos.x0 + 0.032, pos.y0, pos.width - 0.048, pos.height])

    def _sday(d: dt.date) -> int:
        ref = dt.date(d.year if d.month >= 11 else d.year - 1, 11, 1)
        return (d - ref).days

    ax_tl.axvspan(0, 30, color=MS["EROSION"], alpha=0.12, label="Nov flood")
    ax_tl.axvspan(61, 120, color=MS["WATER_ACTIVE"], alpha=0.18, label="Jan–Feb")

    y_map = {2016: 0, 2017: 1, 2022: 2}
    for yr, tile_lbl, sel in tile_dates:
        is_n = ("N" in tile_lbl)
        yval = y_map[yr] + (0.20 if is_n else -0.20)
        sdays = [_sday(d) for d in sel]
        ax_tl.plot(sdays, [yval] * len(sdays), "-o", color=MS["LANDSAT"], ms=4.2, lw=1.2, zorder=5)
        ax_tl.text(-4, yval, tile_lbl, ha="right", va="center", fontsize=6.0, color=fs.COLORS["text_muted"])
        # Clean en-dash date range centered above/below each segment (zero touching labels!)
        d0, d1 = sel[0], sel[-1]
        if d0.month == d1.month:
            rng_lbl = f"{d0.strftime('%b %d')}–{d1.strftime('%d')}"
        else:
            rng_lbl = f"{d0.strftime('%b %d')}–{d1.strftime('%b %d')}"
        mid_x = 0.5 * (sdays[0] + sdays[-1])
        if is_n and yr == 2017:
            mid_x += 6.0
            dy, va = -0.12, "top"
        else:
            dy = 0.14 if is_n else -0.15
            va = "bottom" if is_n else "top"
        ax_tl.text(mid_x, yval + dy, rng_lbl, ha="center", va=va, fontsize=6.0, color=fs.COLORS["text"],
                   bbox=dict(boxstyle="square,pad=0.04", facecolor="white", edgecolor="none", alpha=0.78))

    ax_tl.yaxis.tick_right()
    ax_tl.set_yticks([0, 1, 2])
    ax_tl.set_yticklabels(["2016\nL8", "2017\nL8", "2022\nL8"], fontsize=6.1, fontweight="bold")
    ax_tl.tick_params(axis="y", pad=3)
    ax_tl.spines["right"].set_visible(True)
    ax_tl.spines["left"].set_visible(False)
    ax_tl.set_xticks([0, 30, 61, 92, 119])
    ax_tl.set_xticklabels(["Nov 1", "Dec 1", "Jan 1", "Feb 1", "Feb 28"], fontsize=6.0)
    ax_tl.set_xlim(-35, 138)
    ax_tl.set_ylim(-0.78, 2.88)
    ax_tl.grid(axis="x", linestyle=":", alpha=0.5)
    ax_tl.legend(loc="upper left", ncol=2, fontsize=6.0, frameon=True, handlelength=1.0, borderpad=0.18, columnspacing=0.7)
    ax_tl.set_title("(g) L8 Dates (Tile N / S)", fontsize=7.4, pad=5)

    fig.suptitle(
        "Intra-Seasonal Stage Sampling vs. Sensor Resolution — R4 Jamuna Sub-Reach (77.2 km)",
        fontsize=8.8, fontweight="bold", y=0.968,
    )
    poly_note = (
        "Δ1 (b): newly wet = crimson, persistent = soft sky blue, newly dry = blue; "
        "Δ2 (e): paired winter 2023 Sentinel-2 minus Landsat-8 difference (25 Jan vs. 5 Feb 2023)."
        if (has_n2 and g23_delta is not None)
        else "Δ1 (b): newly wet = crimson, persistent = soft sky blue, newly dry = blue; "
             "archival dry-season polygon shown in (e) with Δ2 11-day check summary."
    )
    fig.text(
        0.5, 0.015,
        "*2017 L8 samples Nov 2017 post-flood recession (Tile N blended with Feb 21, 2018 pass).   "
        "†Winter check (11-day offset): L8 25 Jan 2023 vs. S2 5 Feb 2023 (+4.95%, IoU 0.901, Dice 0.948).\n"
        f"{poly_note}",
        ha="center", va="bottom", fontsize=6.0, color=fs.COLORS["text_muted"],
    )

    adjusted = fs.enforce_print_font_floor(fig, target_width_in=fs.AGU_FULL_WIDTH_IN, min_pt=6.0)
    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved Fig 2.2 (has_n2={has_n2}, {adjusted} text artists floored): {[str(p) for p in written]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--n2-dir", type=Path, default=None, help="Optional n2_l8_vs_s2 dir with paired GPKGs.")
    parser.add_argument("--v3-dir", type=Path, default=DEFAULT_V3_DIR)
    parser.add_argument(
        "--out-stem", type=Path,
        default=REPO_ROOT / "papers" / "figures" / "article2" / "fig2_2_stage_vs_sensor_proof",
    )
    args = parser.parse_args()
    build_figure(args.n2_dir, args.v3_dir, args.out_stem)


if __name__ == "__main__":
    main()
