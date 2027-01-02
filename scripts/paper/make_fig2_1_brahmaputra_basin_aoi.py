"""Generate Article 2 Figure 2.1: Brahmaputra-Yarlung-Jamuna 4-Reach Basin AOI Map.

Stage B polish (#38):
- Adds labeled zoom boxes '(b)' (R2 gorge) and '(c)' (R4 Jamuna) PLUS labeled
  '77.2 km R4 diagnostic sub-reach' box on Panel (a) (NO forward jump to Fig. 3!).
- Moves stat boxes into fig_style.add_map_stat_strip() ABOVE neatlines of (b) and (c)
  so zero river channel is covered!
- Adds north arrows on ALL 3 panels (a, b, c) and a clear legend for water, preserved
  islands, LB, and RB below (b)/(c).
- Works with Cartopy (full Natural Earth 1:50m context) when installed, AND includes
  a clean projected vector fallback when Cartopy is unavailable (e.g., arcgispro-py3).
- Zero hardcoded personal paths; print font floor >= 6.0 pt enforced at 7.00 in width.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Optional

import geopandas as gpd
import matplotlib.gridspec as gridspec
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch, Rectangle
import numpy as np
import pandas as pd
import pyproj
from shapely.geometry import Polygon as ShpPoly, box

try:
    import cartopy.crs as ccrs
    import cartopy.feature as cfeature
    HAS_CARTOPY = True
except ImportError:
    HAS_CARTOPY = False

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "paper"))
import fig_style as fs  # noqa: E402

MS = fs.MASTER_SYMBOLOGY
MST = fs.MASTER_STYLES
REACH_MS = {
    "R1_Yarlung_Plateau":     MS["REACH_R1"],
    "R2_Tsangpo_Siang_Gorge": MS["REACH_R2"],
    "R3_Assam_Valley":        MS["REACH_R3"],
    "R4_Bangladesh_Jamuna":   MS["REACH_R4"],
}

DEFAULT_REACH_GPKG = REPO_ROOT / "outputs" / "brahmaputra_1996_2025_analysis_v1" / "reach_segments.gpkg"
DEFAULT_V3_2025_GPKG = REPO_ROOT / "outputs" / "brahmaputra_1996_2026_v3" / "2025" / "brahmaputra_2025.gpkg"
DEFAULT_MERGED_GPKG = REPO_ROOT / "outputs" / "brahmaputra_1996_2026_v3" / "brahmaputra_1996_2025_merged.gpkg"

# Verified physical landmark coordinates (fallback when --landmarks-csv not passed)
VERIFIED_LANDMARKS = [
    ("Jamuna_Bangabandhu_Bridge", 89.79, 24.40),
    ("Guwahati_Pandu_Narrows",    91.67, 26.18),
    ("Majuli_Island_Reach",       94.18, 26.95),
    ("Bogibeel_Bridge",           94.76, 27.41),
    ("Dibrugarh_Bank_Protection", 94.91, 27.48),
]

LANDMARK_DISPLAY = {
    "Jamuna_Bangabandhu_Bridge": ("Jamuna Bridge\n(1998)", (-2.25, -0.35)),
    "Bogibeel_Bridge":           ("Bogibeel Bridge\n(2018)", (0.95, -1.05)),
    "Guwahati_Pandu_Narrows":    ("Guwahati / Pandu\nbedrock narrows", (0.95, -1.25)),
    "Majuli_Island_Reach":       ("Majuli Island\n(erosion hotspot)", (-2.35, 0.15)),
    "Dibrugarh_Bank_Protection": ("Dibrugarh\n(revetments)", (-2.05, 1.25)),
}


def _union_all(gs: gpd.GeoSeries):
    return gs.union_all() if hasattr(gs, "union_all") else gs.unary_union


def _utm_epsg(lon: float, lat: float) -> int:
    return 32600 + int((lon + 180.0) / 6.0) + 1


def _extract_islands(gdf: gpd.GeoDataFrame) -> gpd.GeoSeries:
    isl = []
    for geom in gdf.geometry:
        parts = geom.geoms if hasattr(geom, "geoms") else [geom]
        for p in parts:
            if p.geom_type == "Polygon":
                for ring in p.interiors:
                    isl.append(ShpPoly(ring))
    return gpd.GeoSeries(isl, crs=gdf.crs) if isl else gpd.GeoSeries([], crs=gdf.crs)


def _add_metric_scalebar(ax: plt.Axes, length_km: float = 5.0, loc_xy: tuple[float, float] = (0.05, 0.06)) -> None:
    if fs.ScaleBar is not None:
        fs.add_scale_bar(ax, dx=1.0, units="m", location="lower left", fontsize=6.0)
        return
    xmin, xmax = ax.get_xlim()
    ymin, ymax = ax.get_ylim()
    bar_m = length_km * 1000.0
    x0 = xmin + loc_xy[0] * (xmax - xmin)
    y0 = ymin + loc_xy[1] * (ymax - ymin)
    pad = 0.022 * (xmax - xmin)
    ax.add_patch(Rectangle(
        (x0 - pad * 0.4, y0 - pad * 0.45), bar_m + pad * 0.8, (ymax - ymin) * 0.11,
        facecolor="white", edgecolor="none", alpha=0.85, zorder=19,
    ))
    ax.plot([x0, x0 + bar_m], [y0, y0], color=MS["CENTERLINE"], lw=2.0, solid_capstyle="butt", zorder=20)
    ax.text(x0 + 0.5 * bar_m, y0 + (ymax - ymin) * 0.024, f"{length_km:.0f} km",
            ha="center", va="bottom", fontsize=6.0, fontweight="bold", color=MS["CENTERLINE"], zorder=21)


def _load_landmarks_df(landmarks_csv: Optional[Path]) -> pd.DataFrame:
    if landmarks_csv is not None and landmarks_csv.exists():
        return pd.read_csv(landmarks_csv)
    return pd.DataFrame(VERIFIED_LANDMARKS, columns=["Landmark", "Lon", "Lat"])


def _read_2025_layer(gpkg: Path, layer: str, is_merged: bool, bounds_4326: Optional[tuple] = None) -> gpd.GeoDataFrame:
    kw = {"where": "Year=2025"} if is_merged else {}
    if bounds_4326 is not None:
        crs_nat = gpd.read_file(gpkg, layer="Annual_Centerlines", rows=1).crs
        tr_nat = pyproj.Transformer.from_crs("EPSG:4326", crs_nat, always_xy=True)
        kw["bbox"] = tr_nat.transform_bounds(*bounds_4326)
    return gpd.read_file(gpkg, layer=layer, **kw)


def build_figure(
    reach_gpkg: Path,
    channel_gpkg: Path,
    landmarks_csv: Optional[Path],
    out_stem: Path,
) -> None:
    fs.apply_style("agu", base_fontsize=7.6)
    is_merged = "merged" in channel_gpkg.name.lower()

    reaches = gpd.read_file(reach_gpkg).to_crs("EPSG:4326")
    id_col = next(c for c in ["reach_id", "Reach_ID", "id", "name"] if c in reaches.columns)
    cl_2025 = _read_2025_layer(channel_gpkg, "Annual_Centerlines", is_merged).to_crs("EPSG:4326")
    landmarks = _load_landmarks_df(landmarks_csv)

    fig = plt.figure(figsize=(fs.AGU_FULL_WIDTH_IN, 6.45))
    gs = gridspec.GridSpec(2, 2, height_ratios=[1.52, 1.0], hspace=0.52, wspace=0.26,
                           left=0.06, right=0.98, top=0.92, bottom=0.09, figure=fig)

    # --- Panel (a): Full Brahmaputra-Yarlung-Jamuna Corridor ---
    if HAS_CARTOPY:
        ax = fig.add_subplot(gs[0, :], projection=ccrs.PlateCarree())
        ax.set_extent([81.0, 97.3, 22.8, 30.8], crs=ccrs.PlateCarree())
        ax.add_feature(cfeature.OCEAN, facecolor=fs.COLORS["ocean_bg"], zorder=0)
        ax.add_feature(cfeature.LAND, facecolor=fs.COLORS["land_bg"], edgecolor="none", zorder=1)
        ax.add_feature(cfeature.COASTLINE, lw=0.45, edgecolor=fs.COLORS["text_muted"], zorder=2)
        ax.add_feature(cfeature.BORDERS, lw=0.45, edgecolor=fs.COLORS["border"], ls="-.", zorder=2)
        ax.add_feature(cfeature.RIVERS.with_scale("50m"), lw=0.35, edgecolor=MS["WATER_PERSISTENT"], alpha=0.75, zorder=2)
        gl = ax.gridlines(draw_labels=True, lw=0.3, color=fs.COLORS["gridline"], ls="--", alpha=0.75)
        gl.top_labels = False
        gl.right_labels = False
        gl.xlabel_style = {"size": 6.4, "color": fs.COLORS["text_muted"]}
        gl.ylabel_style = {"size": 6.4, "color": fs.COLORS["text_muted"]}
        plot_kw = {"transform": ccrs.PlateCarree()}
    else:
        ax = fig.add_subplot(gs[0, :])
        fs.style_map_axes(ax)
        ax.set_facecolor(fs.COLORS["land_bg"])
        ax.set_xlim(81.0, 97.3)
        ax.set_ylim(22.8, 30.8)
        ax.set_aspect(1.0 / np.cos(np.radians(26.8)))
        ax.set_xticks([82, 84, 86, 88, 90, 92, 94, 96])
        ax.set_xticklabels([f"{x}°E" for x in [82, 84, 86, 88, 90, 92, 94, 96]], fontsize=6.4, color=fs.COLORS["text_muted"])
        ax.set_yticks([24, 26, 28, 30])
        ax.set_yticklabels([f"{y}°N" for y in [24, 26, 28, 30]], fontsize=6.4, color=fs.COLORS["text_muted"])
        ax.grid(True, linestyle="--", lw=0.35, color=fs.COLORS["gridline"], alpha=0.8)
        plot_kw = {}

    order = ["R1_Yarlung_Plateau", "R2_Tsangpo_Siang_Gorge", "R3_Assam_Valley", "R4_Bangladesh_Jamuna"]
    reach_handles = []
    for rid in order:
        sub = reaches[reaches[id_col] == rid]
        if sub.empty:
            continue
        col = REACH_MS[rid]
        sub.plot(ax=ax, facecolor=col, edgecolor=col, alpha=0.20, lw=0.7, zorder=3, **plot_kw)
        clipped = gpd.clip(cl_2025, _union_all(sub.geometry))
        if not clipped.empty:
            clipped.geometry = clipped.geometry.simplify(0.002, preserve_topology=False)
            clipped.plot(ax=ax, color=col, lw=2.1, zorder=5, **plot_kw)
        reach_handles.append(Patch(facecolor=col, edgecolor=col, alpha=0.80, label=fs.REACH_SHORT_LABELS[rid]))

    # Plot 5 verified landmarks
    for _, row in landmarks.iterrows():
        key = str(row["Landmark"])
        lon, lat = float(row["Lon"]), float(row["Lat"])
        lbl, (dx, dy) = LANDMARK_DISPLAY.get(key, (key, (0.3, 0.3)))
        ax.scatter([lon], [lat], s=28, marker="o", color="white", edgecolor=MS["CENTERLINE"], lw=1.0, zorder=8)
        ax.annotate(
            lbl, xy=(lon, lat), xytext=(lon + dx, lat + dy),
            fontsize=6.0, fontweight="bold", color=fs.COLORS["text"], ha="center", va="center",
            bbox=dict(boxstyle="round,pad=0.14", facecolor="white", edgecolor=fs.COLORS["border"], lw=0.45, alpha=0.92),
            arrowprops=dict(arrowstyle="-", color=fs.COLORS["text_muted"], lw=0.65, shrinkA=0, shrinkB=2),
            zorder=9,
        )

    # Labeled zoom boxes for (b) and (c) + labeled 77.2 km R4 diagnostic sub-reach (NO forward Fig ref!)
    zoom_boxes = [
        (95.02, 28.25, 0.16, 0.16, "(b)", 0.28, 0.0, "left"),
        (89.78, 25.05, 0.16, 0.16, "(c)", 0.28, 0.05, "left"),
    ]
    for zlon, zlat, hx, hy, ztag, tx_off, ty_off, ha in zoom_boxes:
        ax.add_patch(Rectangle(
            (zlon - hx, zlat - hy), 2 * hx, 2 * hy,
            fill=False, edgecolor=MS["CENTERLINE"], lw=1.05, ls="-", zorder=7,
        ))
        ax.text(zlon + tx_off, zlat + ty_off, ztag, ha=ha, va="center", fontsize=6.0, fontweight="bold",
                color=MS["CENTERLINE"], bbox=dict(boxstyle="square,pad=0.06", facecolor="white", edgecolor=MS["CENTERLINE"], lw=0.4), zorder=10)

    # 77.2 km R4 diagnostic sub-reach box (24.481 - 25.108 N)
    ax.add_patch(Rectangle(
        (89.52, 24.481), 0.50, 25.108 - 24.481,
        fill=False, edgecolor=MS["REACH_R4"], lw=1.0, ls="--", zorder=6,
    ))
    ax.annotate(
        "77.2 km R4\ndiagnostic sub-reach",
        xy=(89.52, 24.80), xytext=(86.75, 25.15),
        ha="center", va="center", fontsize=6.0, fontweight="bold", color=MS["REACH_R4"],
        bbox=dict(boxstyle="round,pad=0.10", facecolor="white", edgecolor=MS["REACH_R4"], lw=0.55, alpha=0.92),
        arrowprops=dict(arrowstyle="->", color=MS["REACH_R4"], lw=0.65),
        zorder=10,
    )

    # Regional locator inset (Cartopy when available)
    if HAS_CARTOPY:
        ax_in = fig.add_axes([0.115, 0.640, 0.165, 0.22], projection=ccrs.PlateCarree())
        ax_in.set_extent([62, 118, 5, 42], crs=ccrs.PlateCarree())
        ax_in.add_feature(cfeature.OCEAN, facecolor=fs.COLORS["ocean_bg"], zorder=0)
        ax_in.add_feature(cfeature.LAND, facecolor=fs.COLORS["land_bg"], edgecolor="none", zorder=1)
        ax_in.add_feature(cfeature.COASTLINE, lw=0.35, edgecolor=fs.COLORS["text_muted"], zorder=2)
        ax_in.add_feature(cfeature.BORDERS, lw=0.25, edgecolor=fs.COLORS["border"], zorder=2)
        ax_in.plot([81, 97.3, 97.3, 81, 81], [22.8, 22.8, 30.8, 30.8, 22.8], color=MS["EROSION"], lw=1.1, zorder=5)
        for sp in ax_in.spines.values():
            sp.set_edgecolor(fs.COLORS["text"]); sp.set_linewidth(0.75)

    # Approximate metric scale bar at 26.5 N (1 deg lon ~ 99.6 km)
    ax.plot([82.0, 84.0], [23.60, 23.60], color=fs.COLORS["text"], lw=2.0, zorder=10)
    ax.text(83.0, 23.82, "≈ 200 km (26.5°N)", ha="center", va="bottom", fontsize=6.0, fontweight="bold",
            bbox=dict(boxstyle="square,pad=0.07", facecolor="white", edgecolor="none", alpha=0.80))

    ax.legend(
        handles=reach_handles, loc="lower center", bbox_to_anchor=(0.50, -0.255),
        ncol=4, fontsize=6.0, title="Analyzed reaches (14,701 transects @ 200 m)",
        title_fontsize=6.1, framealpha=0.95, handlelength=1.3, columnspacing=0.9,
    )
    ax.set_title("Brahmaputra–Yarlung–Jamuna Longitudinal Study Corridor (1996–2025, 30 Annual Epochs)", fontsize=8.8, pad=6)
    fs.add_panel_label(ax, "(a)", loc="upper right", fontsize=8.5)
    fs.add_north_arrow(ax, xy=(0.955, 0.78), length=0.11, fontsize=6.4)
    crs_txt = "Natural Earth 1:50m | WGS 84" if HAS_CARTOPY else "Equirectangular display | WGS 84"
    fs.add_crs_note(ax, crs_txt, xy=(0.992, 0.02))

    # --- Panels (b) & (c): R2 Gorge Static Datum vs R4 Jamuna Mega-Braided ---
    zooms = [
        (0, 95.02, 28.25, 16.0, "(b) R2 Tsangpo–Siang Gorge (2025)",
         "MAD σ₁ₑₚ = 11.8 m (L) / 8.6 m (S2) · 2016→17 bias −0.49 m",
         REACH_MS["R2_Tsangpo_Siang_Gorge"]),
        (1, 89.78, 25.05, 16.0, "(c) R4 Bangladesh Jamuna (2025)",
         "1996→2025: 1,236.5→1,542.0 km² · braided belt",
         REACH_MS["R4_Bangladesh_Jamuna"]),
    ]
    for col_idx, zlon, zlat, half_km, title, strip, acc in zooms:
        ax_z = fig.add_subplot(gs[1, col_idx])
        fs.style_map_axes(ax_z)
        ax_z.set_facecolor(fs.COLORS["land_bg"])
        epsg = _utm_epsg(zlon, zlat)
        tr = pyproj.Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
        cx, cy = tr.transform(zlon, zlat)
        hm = half_km * 1000.0
        cbox = box(cx - hm, cy - hm, cx + hm, cy + hm)
        pad_deg = (zlon - 0.28, zlat - 0.28, zlon + 0.28, zlat + 0.28)

        p_z = gpd.clip(_read_2025_layer(channel_gpkg, "Annual_River_Polygons", is_merged, pad_deg).to_crs(f"EPSG:{epsg}"), cbox)
        l_z = gpd.clip(_read_2025_layer(channel_gpkg, "Annual_Left_Banks", is_merged, pad_deg).to_crs(f"EPSG:{epsg}"), cbox)
        r_z = gpd.clip(_read_2025_layer(channel_gpkg, "Annual_Right_Banks", is_merged, pad_deg).to_crs(f"EPSG:{epsg}"), cbox)
        if not p_z.empty:
            p_z.plot(ax=ax_z, facecolor=MS["WATER_ACTIVE"], edgecolor=MS["WATER_ACTIVE_EDGE"], lw=0.35, alpha=0.88, zorder=2)
            isl = _extract_islands(p_z)
            if len(isl):
                isl.plot(ax=ax_z, facecolor=MS["ISLAND_CHAR"], edgecolor=MS["ISLAND_CHAR_EDGE"], lw=0.3, zorder=3)
        if not l_z.empty:
            l_z.plot(ax=ax_z, color=MS["LEFT_BANK"], lw=MST["LEFT_BANK"]["lw"], ls=MST["LEFT_BANK"]["ls"], zorder=5)
        if not r_z.empty:
            r_z.plot(ax=ax_z, color=MS["RIGHT_BANK"], lw=MST["RIGHT_BANK"]["lw"], ls=MST["RIGHT_BANK"]["ls"], zorder=5)

        ax_z.set_xlim(cx - hm, cx + hm)
        ax_z.set_ylim(cy - hm, cy + hm)
        ax_z.set_aspect("equal")
        ax_z.set_xticks([]); ax_z.set_yticks([])

        fs.add_map_stat_strip(ax_z, strip, accent_color=acc, fontsize=6.0, y_offset=0.025, ha="center")
        ax_z.set_title(title, fontsize=7.3, pad=18)
        _add_metric_scalebar(ax_z, length_km=5.0)
        fs.add_north_arrow(ax_z, xy=(0.88, 0.88), length=0.11, fontsize=6.2)
        fs.add_flow_arrow(ax_z, (0.88, 0.66), (0.88, 0.44), label="Flow", fontsize=6.0)
        fs.add_crs_note(ax_z, f"EPSG:{epsg}", xy=(0.98, 0.025))

    zoom_legend = [
        Patch(facecolor=MS["WATER_ACTIVE"], edgecolor=MS["WATER_ACTIVE_EDGE"], lw=0.4, label="2025 wetted water"),
        Patch(facecolor=MS["ISLAND_CHAR"], edgecolor=MS["ISLAND_CHAR_EDGE"], lw=0.4, label="Preserved islands / bars"),
        Line2D([0], [0], color=MS["LEFT_BANK"], lw=MST["LEFT_BANK"]["lw"], ls=MST["LEFT_BANK"]["ls"], label="Left bank (LB)"),
        Line2D([0], [0], color=MS["RIGHT_BANK"], lw=MST["RIGHT_BANK"]["lw"], ls=MST["RIGHT_BANK"]["ls"], label="Right bank (RB)"),
    ]
    fig.legend(handles=zoom_legend, loc="lower center", bbox_to_anchor=(0.5, 0.005),
               ncol=4, fontsize=6.0, frameon=True, columnspacing=1.1)

    adjusted = fs.enforce_print_font_floor(fig, target_width_in=fs.AGU_FULL_WIDTH_IN, min_pt=6.0)
    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved Fig 2.1 (cartopy={HAS_CARTOPY}, {adjusted} text artists floored): {[str(p) for p in written]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reach-gpkg", type=Path, default=DEFAULT_REACH_GPKG)
    parser.add_argument("--merged-gpkg", type=Path, default=None)
    parser.add_argument("--landmarks-csv", type=Path, default=None)
    parser.add_argument(
        "--out-stem", type=Path,
        default=REPO_ROOT / "papers" / "figures" / "article2" / "fig2_1_brahmaputra_basin_aoi",
    )
    args = parser.parse_args()
    gpkg = args.merged_gpkg or (DEFAULT_V3_2025_GPKG if DEFAULT_V3_2025_GPKG.exists() else DEFAULT_MERGED_GPKG)
    build_figure(args.reach_gpkg, gpkg, args.landmarks_csv, args.out_stem)


if __name__ == "__main__":
    main()
