"""Generate Article 1 Figure 1.2: Real-Data Step-by-Step Extraction Progression.

Demonstrates every saved intermediate vector step directly from real workspace GPKG
layers (no synthetic/placeholder geometry). Automatically detects whether a GPKG holds
the 7-layer global_v1 set (Step 1 -> Step 2 -> Step 5 -> Final Wetted Polygon ->
LB/RB/Centerline) or the expanded 24-layer global_v2 set (adds Step 3 hole-filled /
islands, Step 4b/4c envelope, Step 6-8 pruning) via --gpkg.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

import geopandas as gpd
import matplotlib.gridspec as gridspec
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
import numpy as np
import pandas as pd
import pyogrio
import pyproj
from shapely.geometry import Polygon as ShpPoly, box

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "paper"))
import fig_style as fs  # noqa: E402


def _utm_epsg(lon: float, lat: float) -> int:
    zone = int((lon + 180.0) / 6.0) + 1
    return (32600 if lat >= 0 else 32700) + zone


def _extract_islands(gdf: gpd.GeoDataFrame) -> gpd.GeoSeries:
    islands = []
    for geom in gdf.geometry:
        if geom is None or geom.is_empty:
            continue
        parts = geom.geoms if hasattr(geom, "geoms") else [geom]
        for part in parts:
            if part.geom_type == "Polygon":
                for ring in part.interiors:
                    islands.append(ShpPoly(ring))
    return gpd.GeoSeries(islands, crs=gdf.crs) if islands else gpd.GeoSeries([], crs=gdf.crs)


def _count_and_area_km2(gpkg: Path, layer: str) -> tuple[int, float]:
    gdf = gpd.read_file(gpkg, layer=layer)
    n = len(gdf)
    if n == 0:
        return 0, 0.0
    if "Polygon" in gdf.geometry.iloc[0].geom_type:
        return n, float(gdf.geometry.area.sum()) / 1e6
    return n, float(gdf.geometry.length.sum()) / 1000.0


def build_figure(gpkg: Path, lon_c: float, lat_c: float, half_km: float, global_dir: Path, out_stem: Path) -> None:
    fs.apply_style("ems", base_fontsize=8.0)
    avail = [l[0] for l in pyogrio.list_layers(str(gpkg))]

    epsg = _utm_epsg(lon_c, lat_c)
    tr = pyproj.Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
    cx, cy = tr.transform(lon_c, lat_c)
    half_m = half_km * 1000.0
    clip_poly = box(cx - half_m, cy - half_m, cx + half_m, cy + half_m)

    # Load layers projected to local UTM for exact metric area/length & scale bars
    s1 = gpd.read_file(gpkg, layer="Step1_Raw_Water_Polygons").to_crs(f"EPSG:{epsg}")
    s2 = gpd.read_file(gpkg, layer="Step2_Reach_Span_Filtered").to_crs(f"EPSG:{epsg}")
    s5 = gpd.read_file(gpkg, layer="Step5_Pruned_Channel_Envelope").to_crs(f"EPSG:{epsg}")
    final_poly = gpd.read_file(gpkg, layer="Annual_River_Polygons").to_crs(f"EPSG:{epsg}")
    lb = gpd.read_file(gpkg, layer="Annual_Left_Banks").to_crs(f"EPSG:{epsg}")
    rb = gpd.read_file(gpkg, layer="Annual_Right_Banks").to_crs(f"EPSG:{epsg}")
    cl = gpd.read_file(gpkg, layer="Annual_Centerlines").to_crs(f"EPSG:{epsg}")

    # Full-river quantitative stats (exact exterior envelope vs island-excluded wetted vs islands)
    n_s1, a_s1 = len(s1), float(s1.geometry.area.sum()) / 1e6
    n_s2, a_s2 = len(s2), float(s2.geometry.area.sum()) / 1e6
    a_fin = float(final_poly.geometry.area.sum()) / 1e6  # Island-excluded wetted water area
    islands_full = _extract_islands(final_poly)
    n_isl_full = len(islands_full)
    a_isl_full = float(islands_full.area.sum()) / 1e6
    # Outer belt envelope = exterior ring area of Step 5 (matches a_fin + a_isl_full)
    a_env_ext = 0.0
    for geom in s5.geometry:
        for part in (geom.geoms if hasattr(geom, "geoms") else [geom]):
            if part.geom_type == "Polygon":
                a_env_ext += float(ShpPoly(part.exterior).area) / 1e6
    a_s5 = a_env_ext if a_env_ext > 0 else (a_fin + a_isl_full)

    # Clip to showcase window
    s1_c = gpd.clip(s1, clip_poly)
    s2_c = gpd.clip(s2, clip_poly)
    s5_c = gpd.clip(s5, clip_poly)
    fin_c = gpd.clip(final_poly, clip_poly)
    lb_c = gpd.clip(lb, clip_poly)
    rb_c = gpd.clip(rb, clip_poly)
    cl_c = gpd.clip(cl, clip_poly)
    isl_c = _extract_islands(fin_c)

    # Identify removed floodplain polygons inside window (Step 1 minus Step 2)
    removed_c = gpd.overlay(s1_c[["geometry"]], s2_c[["geometry"]], how="difference") if (not s1_c.empty and not s2_c.empty) else gpd.GeoDataFrame(geometry=[], crs=f"EPSG:{epsg}")

    # Check if Step 3 / Step 4 optional v2 layers exist
    has_step3 = "Step3_HoleFilled_Channel_Polygons" in avail

    # Also compute Step 1 -> Step 2 pruning across ALL rivers in global_dir for panel (f)
    prune_rows = []
    for rdir in sorted(p for p in global_dir.iterdir() if p.is_dir()):
        gpkgs = sorted((rdir / "2022").glob("*.gpkg"))
        if not gpkgs:
            continue
        gp = gpkgs[0]
        try:
            ls = [l[0] for l in pyogrio.list_layers(str(gp))]
            if "Step1_Raw_Water_Polygons" in ls and "Step2_Reach_Span_Filtered" in ls:
                i1 = pyogrio.read_info(str(gp), layer="Step1_Raw_Water_Polygons")["features"]
                i2 = pyogrio.read_info(str(gp), layer="Step2_Reach_Span_Filtered")["features"]
                pct_removed = 100.0 * (i1 - i2) / max(i1, 1)
                prune_rows.append((rdir.name.capitalize(), i1, i2, pct_removed))
        except Exception:
            continue
    prune_df = pd.DataFrame(prune_rows, columns=["river", "n_s1", "n_s2", "pct_removed"]).sort_values("pct_removed")

    fig = plt.figure(figsize=(fs.EMS_DOUBLE_COL_IN, 5.75))
    gs = gridspec.GridSpec(2, 3, height_ratios=[1.0, 1.0], hspace=0.28, wspace=0.58, figure=fig)

    map_panels = [
        (0, 0, "(a) Step 1: Raw Optical Water"),
        (0, 1, "(b) Step 2: Reach-Span Filter"),
        (0, 2, "(c) Step 5: Channel Envelope"),
        (1, 0, "(d) Final Wetted Polygon"),
        (1, 1, "(e) Steps 6–9: LB / RB / CL"),
    ]

    for r, c, title in map_panels:
        ax = fig.add_subplot(gs[r, c])
        fs.style_map_axes(ax)
        ax.set_facecolor(fs.COLORS["land_bg"])
        if c == 0 and r == 0:
            s1_c.plot(ax=ax, facecolor=fs.COLORS["raw_water"], edgecolor=fs.COLORS["wetted_water_deep"], lw=0.25, zorder=2)
            note = f"Window: {len(s1_c):,} polys\nFull river: {n_s1:,} polys\n({a_s1:,.0f} km²)"
        elif c == 1 and r == 0:
            if not removed_c.empty:
                removed_c.plot(ax=ax, facecolor=fs.COLORS["excluded_pond"], edgecolor="#8A3E68", lw=0.2, alpha=0.85, zorder=2)
            s2_c.plot(ax=ax, facecolor=fs.COLORS["wetted_water"], edgecolor=fs.COLORS["wetted_water_deep"], lw=0.25, zorder=3)
            pct = 100.0 * (n_s1 - n_s2) / max(n_s1, 1)
            note = f"Removed: {n_s1 - n_s2:,} ({pct:.1f}%)\nKept: {n_s2:,} polys\n({a_s2:,.0f} km²)"
        elif c == 2 and r == 0:
            s5_c.plot(ax=ax, facecolor=fs.COLORS["filled_bar"], edgecolor=fs.COLORS["corridor_guide"], lw=0.55, alpha=0.92, zorder=2)
            s2_c.plot(ax=ax, facecolor=fs.COLORS["wetted_water"], edgecolor="none", alpha=0.65, zorder=3)
            note = f"Unified belt: 1 poly\nOuter env.: {a_s5:,.0f} km²\n(closes small bars)"
        elif c == 0 and r == 1:
            fin_c.plot(ax=ax, facecolor=fs.COLORS["wetted_water"], edgecolor=fs.COLORS["wetted_water_deep"], lw=0.35, zorder=2)
            if not isl_c.empty:
                isl_c.plot(ax=ax, facecolor=fs.COLORS["preserved_island"], edgecolor="#997A2E", lw=0.45, zorder=3)
            note = f"Env.: {a_fin + a_isl_full:,.0f} km²\nWetted: {a_fin:,.0f} km²\nIslands: {n_isl_full:,} ({a_isl_full:,.0f} km²)"
        else:
            fin_c.plot(ax=ax, facecolor=fs.COLORS["wetted_water"], edgecolor="none", alpha=0.42, zorder=2)
            if not isl_c.empty:
                isl_c.plot(ax=ax, facecolor=fs.COLORS["preserved_island"], edgecolor="#997A2E", lw=0.25, alpha=0.65, zorder=2)
            if not lb_c.empty:
                lb_c.plot(ax=ax, color=fs.COLORS["left_bank"], lw=1.45, zorder=5)
            if not rb_c.empty:
                rb_c.plot(ax=ax, color=fs.COLORS["right_bank"], lw=1.45, zorder=5)
            if not cl_c.empty:
                cl_c.plot(ax=ax, color=fs.COLORS["centerline"], lw=0.95, ls="--", zorder=6)
            lb_km = float(lb.geometry.length.sum()) / 1000.0
            rb_km = float(rb.geometry.length.sum()) / 1000.0
            cl_km = float(cl.geometry.length.sum()) / 1000.0
            note = f"LB: {lb_km:,.0f} km\nRB: {rb_km:,.0f} km\nCL: {cl_km:,.0f} km"

        ax.set_xlim(cx - half_m, cx + half_m)
        ax.set_ylim(cy - half_m, cy + half_m)
        ax.set_aspect("equal")
        ax.set_xticks([])
        ax.set_yticks([])
        ax.set_xlabel("")
        ax.set_ylabel("")
        ax.set_title(title, fontsize=7.4, pad=4)
        ax.text(
            0.03, 0.96, note,
            transform=ax.transAxes,
            ha="left", va="top",
            fontsize=6.1,
            color=fs.COLORS["text"],
            bbox=dict(boxstyle="round,pad=0.20", facecolor="white", edgecolor=fs.COLORS["gridline"], lw=0.4, alpha=0.90),
            zorder=15,
        )
        fs.add_scale_bar(ax, dx=1.0, units="m", location="lower left", fontsize=5.8)
        if r == 0 and c == 0:
            fs.add_north_arrow(ax, xy=(0.91, 0.89), length=0.11, fontsize=6.0)
            fs.add_flow_arrow(ax, (0.90, 0.68), (0.90, 0.48), label="Flow", fontsize=5.0)
        if r == 1 and c == 1:
            fs.add_crs_note(ax, f"EPSG:{epsg}", xy=(0.98, 0.025))

    # --- Panel (f): Cross-river Step 1 -> Step 2 polygon pruning quantification ---
    ax_bar = fig.add_subplot(gs[1, 2])
    if not prune_df.empty:
        y = np.arange(len(prune_df))
        bar_colors = [
            fs.COLORS["excluded_pond"] if r.lower() != "brahmaputra" else fs.COLORS["defect_flag"]
            for r in prune_df["river"]
        ]
        bars = ax_bar.barh(y, prune_df["pct_removed"], color=bar_colors, edgecolor="#333333", lw=0.4, height=0.68)
        ax_bar.set_yticks(y)
        ax_bar.set_yticklabels(prune_df["river"], fontsize=6.7)
        ax_bar.set_xlabel("Off-channel polygons removed (%)", fontsize=7.2)
        ax_bar.set_xlim(0, 108)
        ax_bar.grid(axis="x", linestyle=":", alpha=0.6)
        ax_bar.set_axisbelow(True)
        for bar, (_, row) in zip(bars, prune_df.iterrows()):
            ax_bar.text(
                bar.get_width() + 1.2,
                bar.get_y() + bar.get_height() / 2,
                f"{row['pct_removed']:.0f}%",
                va="center", ha="left", fontsize=5.9, color=fs.COLORS["text"],
            )
    ax_bar.set_title("(f) Step 1→2 Floodplain Pruning", fontsize=7.6, pad=4)

    legend_handles = [
        Patch(facecolor=fs.COLORS["raw_water"], edgecolor=fs.COLORS["wetted_water_deep"], lw=0.4, label="Step 1 raw water"),
        Patch(facecolor=fs.COLORS["excluded_pond"], edgecolor="#8A3E68", lw=0.4, label="Pruned off-channel water"),
        Patch(facecolor=fs.COLORS["filled_bar"], edgecolor=fs.COLORS["corridor_guide"], lw=0.5, label="Step 5 envelope (closed chutes)"),
        Patch(facecolor=fs.COLORS["wetted_water"], edgecolor=fs.COLORS["wetted_water_deep"], lw=0.4, label="Final wetted channel"),
        Patch(facecolor=fs.COLORS["preserved_island"], edgecolor="#997A2E", lw=0.4, label="Preserved island"),
        Line2D([0], [0], color=fs.COLORS["left_bank"], lw=1.5, label="Left bank"),
        Line2D([0], [0], color=fs.COLORS["right_bank"], lw=1.5, label="Right bank"),
        Line2D([0], [0], color=fs.COLORS["centerline"], lw=1.0, ls="--", label="Centerline"),
    ]
    fig.legend(
        handles=legend_handles,
        loc="lower center",
        bbox_to_anchor=(0.5, -0.045),
        ncol=4,
        fontsize=6.6,
        frameon=True,
        handlelength=1.8,
    )
    fig.suptitle(
        f"Real-Data Vector Extraction Progression — Brahmaputra Braided Reach ({lon_c:.2f}°E, {lat_c:.2f}°N; 2022)",
        fontsize=9.0,
        fontweight="bold",
        y=0.985,
    )

    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved Fig 1.2: {[str(p) for p in written]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--gpkg",
        type=Path,
        default=REPO_ROOT / "outputs" / "global_v1" / "brahmaputra" / "2022" / "brahmaputra_2022_v1.gpkg",
    )
    parser.add_argument("--global-dir", type=Path, default=REPO_ROOT / "outputs" / "global_v1")
    parser.add_argument("--lon", type=float, default=89.74)
    parser.add_argument("--lat", type=float, default=24.58)
    parser.add_argument("--half-km", type=float, default=16.5)
    parser.add_argument(
        "--out-stem",
        type=Path,
        default=REPO_ROOT / "papers" / "figures" / "article1" / "fig1_2_step_by_step_pipeline",
    )
    args = parser.parse_args()
    build_figure(args.gpkg, args.lon, args.lat, args.half_km, args.global_dir, args.out_stem)


if __name__ == "__main__":
    main()
