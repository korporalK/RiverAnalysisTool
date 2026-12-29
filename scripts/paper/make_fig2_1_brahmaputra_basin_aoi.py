"""Generate Article 2 Figure 2.1: Brahmaputra-Yarlung-Jamuna 4-Reach Basin AOI Map.

Uses strictly real workspace data:
- outputs/brahmaputra_1996_2025_analysis_v1/reach_segments.gpkg (R1-R4 polygons)
- outputs/brahmaputra_1996_2026_v3/brahmaputra_1996_2025_merged.gpkg (2025 channel)
- scratch/article2_diagnostics/e5_brahmaputra_landmarks.csv (5 physical landmarks)
- Natural Earth 1:50m coastlines/borders via Cartopy for regional context & locator inset.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

import cartopy.crs as ccrs
import cartopy.feature as cfeature
import geopandas as gpd
import matplotlib.gridspec as gridspec
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
import numpy as np
import pandas as pd
import pyproj
from shapely.geometry import Polygon as ShpPoly, box

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "paper"))
import fig_style as fs  # noqa: E402

DEFAULT_LANDMARKS = Path(
    r"C:\Users\aadil\AppData\Local\Programs\MultiGravity\profiles\Alpha\home\.gemini"
    r"\antigravity\brain\01cea1c4-6710-4298-a8d8-d16c2dd640a2\scratch\article2_diagnostics\e5_brahmaputra_landmarks.csv"
)

LANDMARK_DISPLAY = {
    "Jamuna_Bangabandhu_Bridge": ("Jamuna Bridge\n(1998)", (-1.85, -0.35)),
    "Bogibeel_Bridge": ("Bogibeel Bridge\n(2018)", (0.55, -1.15)),
    "Guwahati_Pandu_Narrows": ("Guwahati / Pandu\nbedrock narrows", (0.50, -1.35)),
    "Majuli_Island_Reach": ("Majuli Island\n(erosion hotspot)", (-1.80, 0.85)),
    "Dibrugarh_Bank_Protection": ("Dibrugarh\n(revetments)", (0.55, 0.92)),
}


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


def build_figure(
    reach_gpkg: Path,
    merged_gpkg: Path,
    landmarks_csv: Path,
    out_stem: Path,
) -> None:
    fs.apply_style("agu", base_fontsize=8.0)

    reaches = gpd.read_file(reach_gpkg).to_crs("EPSG:4326")
    # Identify reach ID column
    id_col = next(c for c in ["reach_id", "Reach_ID", "id", "name"] if c in reaches.columns)
    cl_2025 = gpd.read_file(merged_gpkg, layer="Annual_Centerlines", where="Year=2025").to_crs("EPSG:4326")
    poly_2025 = gpd.read_file(merged_gpkg, layer="Annual_River_Polygons", where="Year=2025")
    lb_2025 = gpd.read_file(merged_gpkg, layer="Annual_Left_Banks", where="Year=2025")
    rb_2025 = gpd.read_file(merged_gpkg, layer="Annual_Right_Banks", where="Year=2025")
    landmarks = pd.read_csv(landmarks_csv)

    fig = plt.figure(figsize=(fs.AGU_FULL_WIDTH_IN, 6.15))
    gs = gridspec.GridSpec(2, 2, height_ratios=[1.58, 1.0], hspace=0.50, wspace=0.28, figure=fig)

    # --- Panel (a): Full Brahmaputra-Yarlung-Jamuna Basin & 4 Reaches ---
    ax = fig.add_subplot(gs[0, :], projection=ccrs.PlateCarree())
    ax.set_extent([81.0, 97.3, 22.8, 30.8], crs=ccrs.PlateCarree())
    ax.add_feature(cfeature.OCEAN, facecolor=fs.COLORS["ocean_bg"], zorder=0)
    ax.add_feature(cfeature.LAND, facecolor=fs.COLORS["land_bg"], edgecolor="none", zorder=1)
    ax.add_feature(cfeature.COASTLINE, lw=0.4, edgecolor="#666666", zorder=2)
    ax.add_feature(cfeature.BORDERS, lw=0.45, edgecolor=fs.COLORS["border"], ls="-.", zorder=2)
    ax.add_feature(cfeature.RIVERS.with_scale("50m"), lw=0.35, edgecolor="#9ECAE1", alpha=0.7, zorder=2)

    gl = ax.gridlines(draw_labels=True, lw=0.3, color=fs.COLORS["gridline"], ls="--", alpha=0.75)
    gl.top_labels = False
    gl.right_labels = False
    gl.xlabel_style = {"size": 6.8, "color": fs.COLORS["text_muted"]}
    gl.ylabel_style = {"size": 6.8, "color": fs.COLORS["text_muted"]}

    # Draw reach polygons gently shaded + crisp colored centerline segments
    reach_handles = []
    order = ["R1_Yarlung_Plateau", "R2_Tsangpo_Siang_Gorge", "R3_Assam_Valley", "R4_Bangladesh_Jamuna"]
    for rid in order:
        sub = reaches[reaches[id_col] == rid]
        if sub.empty:
            continue
        col = fs.REACH_COLORS[rid]
        sub.plot(ax=ax, facecolor=col, edgecolor=col, alpha=0.20, lw=0.7, transform=ccrs.PlateCarree(), zorder=3)
        clipped = gpd.clip(cl_2025, sub.geometry.union_all())
        if not clipped.empty:
            clipped.geometry = clipped.geometry.simplify(0.002, preserve_topology=False)
            clipped.plot(ax=ax, color=col, lw=2.0, transform=ccrs.PlateCarree(), zorder=5)
        reach_handles.append(Patch(facecolor=col, edgecolor=col, alpha=0.75, label=fs.REACH_SHORT_LABELS[rid]))

    # Plot 5 verified landmarks
    for _, row in landmarks.iterrows():
        key = str(row["Landmark"])
        lon, lat = float(row["Lon"]), float(row["Lat"])
        lbl, (dx, dy) = LANDMARK_DISPLAY.get(key, (key, (0.3, 0.3)))
        ax.scatter([lon], [lat], s=26, marker="o", color="white", edgecolor="#111111", lw=1.0, zorder=8)
        ax.annotate(
            lbl, xy=(lon, lat), xytext=(lon + dx, lat + dy),
            fontsize=6.0, fontweight="bold", color=fs.COLORS["text"], ha="center", va="center",
            bbox=dict(boxstyle="round,pad=0.14", facecolor="white", edgecolor="#666666", lw=0.45, alpha=0.92),
            arrowprops=dict(arrowstyle="-", color="#444444", lw=0.65, shrinkA=0, shrinkB=2),
            zorder=9,
        )

    # Mark zoom window boxes for panels (b) and (c)
    for zlon, zlat, zh in [(95.02, 28.25, 0.22), (89.78, 25.05, 0.20)]:
        rect_x = [zlon - zh, zlon + zh, zlon + zh, zlon - zh, zlon - zh]
        rect_y = [zlat - zh, zlat - zh, zlat + zh, zlat + zh, zlat - zh]
        ax.plot(rect_x, rect_y, color="#111111", lw=1.0, ls="-", zorder=7)

    # Regional South/East Asia locator inset (upper-left corner)
    ax_in = fig.add_axes([0.135, 0.645, 0.165, 0.22], projection=ccrs.PlateCarree())
    ax_in.set_extent([62, 118, 5, 42], crs=ccrs.PlateCarree())
    ax_in.add_feature(cfeature.OCEAN, facecolor=fs.COLORS["ocean_bg"], zorder=0)
    ax_in.add_feature(cfeature.LAND, facecolor="#E5E1D8", edgecolor="none", zorder=1)
    ax_in.add_feature(cfeature.COASTLINE, lw=0.35, edgecolor="#555555", zorder=2)
    ax_in.add_feature(cfeature.BORDERS, lw=0.25, edgecolor="#888888", zorder=2)
    ax_in.plot([81, 97.3, 97.3, 81, 81], [22.8, 22.8, 30.8, 30.8, 22.8], color=fs.COLORS["defect_flag"], lw=1.1, zorder=5)
    for spine in ax_in.spines.values():
        spine.set_edgecolor("#222222")
        spine.set_linewidth(0.75)

    # Approximate metric scale bar at ~26.5 N (1 deg lon ≈ 99.6 km)
    ax.plot([82.0, 84.0], [23.65, 23.65], color="#222222", lw=2.0, zorder=10)
    ax.text(83.0, 23.85, "≈ 200 km (at 26.5°N)", ha="center", va="bottom", fontsize=6.0, fontweight="bold",
            bbox=dict(boxstyle="square,pad=0.08", facecolor="white", edgecolor="none", alpha=0.75))

    ax.legend(
        handles=reach_handles, loc="lower center", bbox_to_anchor=(0.50, -0.275),
        ncol=4, fontsize=6.0, title="Analyzed reaches (14,701 transects @ 200 m)",
        title_fontsize=6.1, framealpha=0.95, handlelength=1.4, columnspacing=1.0,
    )
    ax.set_title("Brahmaputra–Yarlung–Jamuna Longitudinal Study Corridor (1996–2025, 30 Annual Epochs)", fontsize=8.8, pad=6)
    fs.add_panel_label(ax, "(a)", loc="upper right", fontsize=9.0)
    fs.add_north_arrow(ax, xy=(0.96, 0.78), length=0.11, fontsize=6.8)
    fs.add_crs_note(ax, "PlateCarree display | WGS 84", xy=(0.992, 0.02))

    # --- Panels (b) & (c): Contrast R2 Gorge (Static Control) vs R4 Jamuna (Mega-Braided) ---
    zooms = [
        (0, 95.02, 28.25, 16.0, "(b) R2 Tsangpo–Siang Gorge (2025; static datum)"),
        (1, 89.78, 25.05, 16.0, "(c) R4 Bangladesh Jamuna (2025; mega-braided)"),
    ]
    for col_idx, zlon, zlat, half_km, title in zooms:
        ax_z = fig.add_subplot(gs[1, col_idx])
        fs.style_map_axes(ax_z)
        ax_z.set_facecolor(fs.COLORS["land_bg"])
        epsg = _utm_epsg(zlon, zlat)
        tr = pyproj.Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
        cx, cy = tr.transform(zlon, zlat)
        hm = half_km * 1000.0
        cbox = box(cx - hm, cy - hm, cx + hm, cy + hm)

        p_z = gpd.clip(poly_2025.to_crs(f"EPSG:{epsg}"), cbox)
        l_z = gpd.clip(lb_2025.to_crs(f"EPSG:{epsg}"), cbox)
        r_z = gpd.clip(rb_2025.to_crs(f"EPSG:{epsg}"), cbox)
        if not p_z.empty:
            p_z.plot(ax=ax_z, facecolor=fs.COLORS["wetted_water"], edgecolor=fs.COLORS["wetted_water_deep"], lw=0.35, alpha=0.88, zorder=2)
            isl = _extract_islands(p_z)
            if len(isl):
                isl.plot(ax=ax_z, facecolor=fs.COLORS["preserved_island"], edgecolor="#997A2E", lw=0.3, zorder=3)
        if not l_z.empty:
            l_z.plot(ax=ax_z, color=fs.COLORS["left_bank"], lw=1.2, zorder=5)
        if not r_z.empty:
            r_z.plot(ax=ax_z, color=fs.COLORS["right_bank"], lw=1.2, zorder=5)

        ax_z.set_xlim(cx - hm, cx + hm)
        ax_z.set_ylim(cy - hm, cy + hm)
        ax_z.set_aspect("equal")
        ax_z.set_xticks([])
        ax_z.set_yticks([])
        ax_z.set_xlabel("")
        ax_z.set_ylabel("")
        ax_z.set_title(title, fontsize=7.2, pad=4)
        fs.add_scale_bar(ax_z, dx=1.0, units="m", location="lower left", fontsize=6.0)
        fs.add_crs_note(ax_z, f"EPSG:{epsg}", xy=(0.98, 0.025))
        if col_idx == 0:
            ax_z.text(
                0.03, 0.96, "MAD σ₁ₑₚ = 11.8 m (L) / 8.6 m (S2)\n2016→17 bias = −0.49 m",
                transform=ax_z.transAxes, ha="left", va="top", fontsize=5.8,
                bbox=dict(boxstyle="round,pad=0.16", facecolor="white", edgecolor=fs.REACH_COLORS["R2_Tsangpo_Siang_Gorge"], lw=0.6, alpha=0.95),
                zorder=15,
            )
            fs.add_flow_arrow(ax_z, (0.86, 0.72), (0.86, 0.50), label="Flow", fontsize=5.1)
        else:
            ax_z.text(
                0.03, 0.96, "1996→2025: 1,236.5→1,542.0 km²\n(see Fig. 3 stage caveat)",
                transform=ax_z.transAxes, ha="left", va="top", fontsize=5.8,
                bbox=dict(boxstyle="round,pad=0.16", facecolor="white", edgecolor=fs.REACH_COLORS["R4_Bangladesh_Jamuna"], lw=0.6, alpha=0.95),
                zorder=15,
            )
            fs.add_flow_arrow(ax_z, (0.86, 0.72), (0.86, 0.50), label="Flow", fontsize=5.1)

    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved Fig 2.1: {[str(p) for p in written]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--reach-gpkg",
        type=Path,
        default=REPO_ROOT / "outputs" / "brahmaputra_1996_2025_analysis_v1" / "reach_segments.gpkg",
    )
    parser.add_argument(
        "--merged-gpkg",
        type=Path,
        default=REPO_ROOT / "outputs" / "brahmaputra_1996_2026_v3" / "brahmaputra_1996_2025_merged.gpkg",
    )
    parser.add_argument("--landmarks-csv", type=Path, default=DEFAULT_LANDMARKS)
    parser.add_argument(
        "--out-stem",
        type=Path,
        default=REPO_ROOT / "papers" / "figures" / "article2" / "fig2_1_brahmaputra_basin_aoi",
    )
    args = parser.parse_args()
    build_figure(args.reach_gpkg, args.merged_gpkg, args.landmarks_csv, args.out_stem)


if __name__ == "__main__":
    main()
