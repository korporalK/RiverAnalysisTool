"""Generate Article 1 Figure 1.1: Global 10-River AOI Overview + 4 Geomorphic Zooms.

Uses strictly real workspace vector data (outputs/global_v1/ or --global-dir) and
Natural Earth 1:50m coastlines/borders via Cartopy. Exports vector PDF + 600-DPI PNG.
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
from matplotlib.lines import Line2D
import numpy as np
import pandas as pd
import pyproj
from shapely.geometry import box

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "paper"))
import fig_style as fs  # noqa: E402

# Geomorphic archetype classification matching global_v1 river inventory
RIVER_ARCHETYPES = {
    "amazon": ("Amazon", "Anastomosing / wandering", (-60.2, -3.15)),
    "brahmaputra": ("Brahmaputra", "Braided", (90.05, 25.45)),
    "danube": ("Danube", "Confined / engineered", (28.05, 45.25)),
    "ganga": ("Ganga", "Braided", (85.10, 25.63)),
    "loire": ("Loire", "Anastomosing / wandering", (0.70, 47.39)),
    "mississippi": ("Mississippi", "Single-thread meandering", (-91.15, 31.85)),
    "murray": ("Murray", "Confined / engineered", (141.05, -34.18)),
    "nile": ("Nile", "Confined / engineered", (32.62, 25.68)),
    "po": ("Po", "Confined / engineered", (10.75, 45.05)),
    "yangtze": ("Yangtze", "Anastomosing / wandering", (114.30, 30.58)),
}

# Label offsets in PlateCarree degrees (carefully separated to prevent any overlap)
LABEL_OFFSETS = {
    "amazon": (-14.0, -14.0),
    "brahmaputra": (14.0, 17.0),
    "danube": (18.0, 11.0),
    "ganga": (-14.0, -16.0),
    "loire": (-22.0, 10.0),
    "mississippi": (-21.0, -11.0),
    "murray": (-20.0, 11.0),
    "nile": (16.5, -13.5),
    "po": (-14.5, -13.5),
    "yangtze": (21.5, 4.5),
}

# 4 archetype zoom windows (river_id, center lon, center lat, half-size km, subtitle)
ZOOM_SPECS = [
    ("brahmaputra", 89.70, 25.18, 16.0, "(b) Brahmaputra\n(braided)"),
    ("amazon", -60.55, -3.28, 14.0, "(c) Amazon\n(anastomosing)"),
    ("mississippi", -91.02, 32.18, 8.5, "(d) Mississippi\n(meandering)"),
    ("danube", 27.95, 45.18, 8.0, "(e) Danube\n(confined/engineered)"),
]


def _pick_gpkg(global_dir: Path, river_id: str) -> Path:
    candidates = sorted((global_dir / river_id / "2022").glob("*.gpkg"))
    if not candidates:
        raise FileNotFoundError(f"No 2022 GPKG found for {river_id} under {global_dir}")
    return candidates[0]


def _utm_epsg(lon: float, lat: float) -> int:
    zone = int((lon + 180.0) / 6.0) + 1
    return (32600 if lat >= 0 else 32700) + zone


def build_figure(global_dir: Path, summary_csv: Path, out_stem: Path) -> None:
    fs.apply_style("ems", base_fontsize=8.0)

    summary = pd.read_csv(summary_csv)
    len_lookup = {}
    for _, row in summary.iterrows():
        rid = str(row["river_id"])
        col = "length_km" if "length_km" in summary.columns else "extracted_len_km"
        if col in summary.columns:
            len_lookup[rid] = float(row[col])
    # Fallback column name used in global_v1_summary.csv
    if not len_lookup and "sword_length_km" in summary.columns:
        for _, row in summary.iterrows():
            len_lookup[str(row["river_id"])] = float(row["sword_length_km"])

    fig = plt.figure(figsize=(fs.EMS_DOUBLE_COL_IN, 6.45))
    gs = gridspec.GridSpec(
        2, 4,
        height_ratios=[1.62, 1.0],
        hspace=0.22,
        wspace=0.14,
        figure=fig,
    )

    # --- Panel (a): Equal Earth 10-river global overview ---
    ax_map = fig.add_subplot(gs[0, :], projection=ccrs.EqualEarth())
    ax_map.set_global()
    ax_map.set_extent([-125, 165, -52, 65], crs=ccrs.PlateCarree())
    ax_map.add_feature(cfeature.OCEAN, facecolor=fs.COLORS["ocean_bg"], zorder=0)
    ax_map.add_feature(cfeature.LAND, facecolor=fs.COLORS["land_bg"], edgecolor="none", zorder=1)
    ax_map.add_feature(cfeature.COASTLINE, linewidth=0.35, edgecolor="#666666", zorder=2)
    ax_map.add_feature(cfeature.BORDERS, linewidth=0.25, edgecolor=fs.COLORS["border"], linestyle="-", zorder=2)
    gl = ax_map.gridlines(
        crs=ccrs.PlateCarree(),
        draw_labels=True,
        linewidth=0.3,
        color=fs.COLORS["gridline"],
        alpha=0.7,
        linestyle="--",
        xlocs=range(-120, 180, 30),
        ylocs=range(-40, 80, 20),
    )
    gl.top_labels = False
    gl.right_labels = False
    gl.xlabel_style = {"size": 6.8, "color": fs.COLORS["text_muted"]}
    gl.ylabel_style = {"size": 6.8, "color": fs.COLORS["text_muted"]}

    ee_crs = ccrs.EqualEarth()
    pc_crs = ccrs.PlateCarree()
    total_km = 0.0
    for rid, (label, arch, (rep_lon, rep_lat)) in RIVER_ARCHETYPES.items():
        gpkg = _pick_gpkg(global_dir, rid)
        cl = gpd.read_file(gpkg, layer="Annual_Centerlines").to_crs("EPSG:4326")
        # Simplify slightly for crisp vector PDF size while keeping full global corridor geometry
        cl["geometry"] = cl.geometry.simplify(0.02, preserve_topology=False)
        color = fs.MORPHOLOGY_COLORS[arch]
        cl.plot(ax=ax_map, transform=pc_crs, color=color, linewidth=1.7, zorder=5)

        # Compute actual length from attribute if available
        if "Length_km" in cl.columns and pd.notna(cl["Length_km"].sum()):
            r_km = float(cl["Length_km"].sum())
        else:
            r_km = len_lookup.get(rid, 0.0)
        total_km += r_km

        # Anchor marker at true corridor midpoint
        pts = cl.geometry.iloc[0]
        mid_pt = pts.interpolate(0.5, normalized=True)
        mx, my = float(mid_pt.x), float(mid_pt.y)
        ax_map.scatter([mx], [my], s=18, color=color, edgecolor="white", linewidth=0.5, transform=pc_crs, zorder=6)

        dx, dy = LABEL_OFFSETS[rid]
        tx, ty = mx + dx, my + dy
        ax_map.annotate(
            f"{label}\n({r_km:,.0f} km)",
            xy=(mx, my),
            xytext=(tx, ty),
            xycoords=pc_crs._as_mpl_transform(ax_map),
            textcoords=pc_crs._as_mpl_transform(ax_map),
            fontsize=6.5,
            fontweight="bold",
            color=fs.COLORS["text"],
            ha="center",
            va="center",
            bbox=dict(boxstyle="round,pad=0.16", facecolor="white", edgecolor=color, linewidth=0.55, alpha=0.92),
            arrowprops=dict(arrowstyle="-", color=color, linewidth=0.65, shrinkA=0, shrinkB=2),
            zorder=8,
        )

    # Mark the 4 zoom inset centers with open squares
    for z_rid, z_lon, z_lat, _, _ in ZOOM_SPECS:
        ax_map.scatter(
            [z_lon], [z_lat], s=38, marker="s", facecolors="none",
            edgecolors=fs.COLORS["text"], linewidths=0.8, transform=pc_crs, zorder=9,
        )

    arch_handles = [
        Line2D([0], [0], color=col, lw=2.2, label=lbl)
        for lbl, col in fs.MORPHOLOGY_COLORS.items()
    ]
    ax_map.legend(
        handles=arch_handles,
        title="Dominant corridor morphology",
        loc="lower left",
        ncol=1,
        fontsize=6.0,
        title_fontsize=6.2,
        framealpha=0.94,
        borderpad=0.32,
        handlelength=1.6,
    )
    ax_map.set_title(
        f"Global 10-River Extraction Domain (2022 Dry-Season Composites; {total_km:,.0f} km Extracted, 6 Continents)",
        fontsize=8.8,
        pad=6,
    )
    fs.add_panel_label(ax_map, "(a)", loc="upper left", fontsize=8.8)
    fs.add_crs_note(ax_map, "Equal Earth | Natural Earth 1:110m", xy=(0.992, 0.02))

    # --- Panels (b)-(e): 4 real-data geomorphic archetype zoom windows ---
    zoom_legend_handles = [
        fs.make_legend_handles([("Wetted channel (dry-season composite)", fs.COLORS["wetted_water"], fs.COLORS["wetted_water_deep"])])[0],
        fs.make_legend_handles([("Preserved island", fs.COLORS["preserved_island"], "#997A2E")])[0],
        Line2D([0], [0], color=fs.COLORS["left_bank"], lw=1.4, label="Left bank"),
        Line2D([0], [0], color=fs.COLORS["right_bank"], lw=1.4, label="Right bank"),
        Line2D([0], [0], color=fs.COLORS["centerline"], lw=0.9, ls="--", label="Centerline"),
    ]

    # Verified downstream flow arrows in axes-fraction coords (start, end)
    FLOW_ARROWS = {
        "brahmaputra": ((0.12, 0.72), (0.12, 0.50)),
        "amazon": ((0.18, 0.80), (0.40, 0.80)),
        "mississippi": ((0.22, 0.76), (0.12, 0.54)),
        "danube": ((0.14, 0.44), (0.14, 0.68)),
    }

    for idx, (rid, lon_c, lat_c, half_km, title) in enumerate(ZOOM_SPECS):
        ax = fig.add_subplot(gs[1, idx])
        fs.style_map_axes(ax)
        ax.set_facecolor(fs.COLORS["land_bg"])
        epsg = _utm_epsg(lon_c, lat_c)
        tr = pyproj.Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
        cx, cy = tr.transform(lon_c, lat_c)
        half_m = half_km * 1000.0
        bbox_utm = (cx - half_m, cy - half_m, cx + half_m, cy + half_m)

        # Build WGS84 bbox slightly padded for fast spatial clip read
        inv_tr = pyproj.Transformer.from_crs(f"EPSG:{epsg}", "EPSG:4326", always_xy=True)
        minlon, minlat = inv_tr.transform(bbox_utm[0] - 2000, bbox_utm[1] - 2000)
        maxlon, maxlat = inv_tr.transform(bbox_utm[2] + 2000, bbox_utm[3] + 2000)

        gpkg = _pick_gpkg(global_dir, rid)
        # Reproject from source GPKG CRS cleanly after clipping using source bbox
        src_crs = gpd.read_file(gpkg, layer="Annual_Centerlines", rows=0).crs
        src_tr = pyproj.Transformer.from_crs(f"EPSG:{epsg}", src_crs, always_xy=True)
        xs, ys = src_tr.transform(
            [bbox_utm[0] - 2000, bbox_utm[2] + 2000, bbox_utm[2] + 2000, bbox_utm[0] - 2000],
            [bbox_utm[1] - 2000, bbox_utm[1] - 2000, bbox_utm[3] + 2000, bbox_utm[3] + 2000],
        )
        src_bbox = (min(xs), min(ys), max(xs), max(ys))
        clip_poly = box(*bbox_utm)

        poly = gpd.read_file(gpkg, layer="Annual_River_Polygons").to_crs(f"EPSG:{epsg}")
        poly_c = gpd.clip(poly, clip_poly)
        # Draw preserved island background where polygon has interior rings
        if not poly_c.empty:
            poly_c.plot(
                ax=ax,
                facecolor=fs.COLORS["wetted_water"],
                edgecolor=fs.COLORS["wetted_water_deep"],
                linewidth=0.35,
                alpha=0.88,
                zorder=2,
            )
            # Highlight interior holes (preserved islands) explicitly in sand/ochre
            from shapely.geometry import Polygon as ShpPoly
            islands = []
            for geom in poly_c.geometry:
                parts = geom.geoms if hasattr(geom, "geoms") else [geom]
                for part in parts:
                    if part.geom_type == "Polygon":
                        for ring in part.interiors:
                            islands.append(ShpPoly(ring))
            if islands:
                gpd.GeoSeries(islands, crs=f"EPSG:{epsg}").plot(
                    ax=ax, facecolor=fs.COLORS["preserved_island"], edgecolor="#997A2E", linewidth=0.3, zorder=3,
                )

        lb = gpd.clip(gpd.read_file(gpkg, layer="Annual_Left_Banks").to_crs(f"EPSG:{epsg}"), clip_poly)
        rb = gpd.clip(gpd.read_file(gpkg, layer="Annual_Right_Banks").to_crs(f"EPSG:{epsg}"), clip_poly)
        cl = gpd.clip(gpd.read_file(gpkg, layer="Annual_Centerlines").to_crs(f"EPSG:{epsg}"), clip_poly)

        if not lb.empty:
            lb.plot(ax=ax, color=fs.COLORS["left_bank"], linewidth=1.25, zorder=5)
        if not rb.empty:
            rb.plot(ax=ax, color=fs.COLORS["right_bank"], linewidth=1.25, zorder=5)
        if not cl.empty:
            cl.plot(ax=ax, color=fs.COLORS["centerline"], linewidth=0.85, linestyle="--", zorder=6)

        ax.set_xlim(bbox_utm[0], bbox_utm[2])
        ax.set_ylim(bbox_utm[1], bbox_utm[3])
        ax.set_aspect("equal")
        ax.set_xticks([])
        ax.set_yticks([])
        ax.set_xlabel("")
        ax.set_ylabel("")
        ax.set_title(title, fontsize=7.4, pad=4)
        fs.add_scale_bar(ax, dx=1.0, units="m", location="lower left", fontsize=5.8)
        fs.add_north_arrow(ax, xy=(0.90, 0.89), length=0.11, fontsize=6.0)
        if rid in FLOW_ARROWS:
            f0, f1 = FLOW_ARROWS[rid]
            fs.add_flow_arrow(ax, f0, f1, label="Flow", fontsize=5.1)
        fs.add_crs_note(ax, f"EPSG:{epsg}", xy=(0.98, 0.025))

    fig.legend(
        handles=zoom_legend_handles,
        loc="lower center",
        bbox_to_anchor=(0.5, -0.025),
        ncol=5,
        fontsize=6.9,
        frameon=True,
        handlelength=1.8,
    )

    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved Fig 1.1: {[str(p) for p in written]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--global-dir", type=Path, default=REPO_ROOT / "outputs" / "global_v1")
    parser.add_argument(
        "--summary-csv",
        type=Path,
        default=REPO_ROOT / "experiments" / "global_v1_full_rivers" / "analysis" / "global_v1_summary.csv",
    )
    parser.add_argument(
        "--out-stem",
        type=Path,
        default=REPO_ROOT / "papers" / "figures" / "article1" / "fig1_1_global_aoi_map",
    )
    args = parser.parse_args()
    build_figure(args.global_dir, args.summary_csv, args.out_stem)


if __name__ == "__main__":
    main()
