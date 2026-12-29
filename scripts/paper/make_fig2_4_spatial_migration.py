"""Generate Article 2 Figure 2.4: Spatial Planform Change Maps & FDR Candidate Density.

Upgraded for Stage 4 peer review:
- Reads real 1996/2010/2025 geometries from outputs/brahmaputra_1996_2025_analysis_v3/.
- Adds verified flow-direction arrows to Panels (a)-(c).
- Adds named landmark tick markers along the longitudinal corridor x-axis in Panel (d).
- Strips internal dev jargon (no v2/v3 labels) and retains spatial-autocorrelation caveat.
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
import pyproj
from shapely.geometry import box

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "paper"))
import fig_style as fs  # noqa: E402

DEFAULT_V3 = REPO_ROOT / "outputs" / "brahmaputra_1996_2025_analysis_v3"
DEFAULT_POI_FALLBACK = REPO_ROOT / "outputs" / "brahmaputra_1996_2025_analysis_v2" / "basin_wide" / "All_Reaches_POIs_And_Anomalies.csv"


def _utm_epsg(lon: float, lat: float) -> int:
    return 32600 + int((lon + 180.0) / 6.0) + 1


def _plot_change_window(
    ax: plt.Axes,
    clipped_gpkg: Path,
    lon_c: float,
    lat_c: float,
    half_km: float,
    title: str,
    note: str,
    flow_xy: tuple[tuple[float, float], tuple[float, float]],
    show_north: bool = False,
) -> None:
    epsg = _utm_epsg(lon_c, lat_c)
    tr = pyproj.Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
    cx, cy = tr.transform(lon_c, lat_c)
    hm = half_km * 1000.0
    cbox = box(cx - hm, cy - hm, cx + hm, cy + hm)

    p96 = gpd.clip(gpd.read_file(clipped_gpkg, layer="Annual_River_Polygons", where="Year=1996").to_crs(f"EPSG:{epsg}"), cbox)
    p25 = gpd.clip(gpd.read_file(clipped_gpkg, layer="Annual_River_Polygons", where="Year=2025").to_crs(f"EPSG:{epsg}"), cbox)
    cl96 = gpd.clip(gpd.read_file(clipped_gpkg, layer="Annual_Centerlines", where="Year=1996").to_crs(f"EPSG:{epsg}"), cbox)
    cl10 = gpd.clip(gpd.read_file(clipped_gpkg, layer="Annual_Centerlines", where="Year=2010").to_crs(f"EPSG:{epsg}"), cbox)
    cl25 = gpd.clip(gpd.read_file(clipped_gpkg, layer="Annual_Centerlines", where="Year=2025").to_crs(f"EPSG:{epsg}"), cbox)

    fs.style_map_axes(ax)
    ax.set_facecolor(fs.COLORS["land_bg"])

    if not p96.empty and not p25.empty:
        g96 = p96.geometry.union_all()
        g25 = p25.geometry.union_all()
        ero = g25.difference(g96)
        acc = g96.difference(g25)
        per = g96.intersection(g25)
        if not per.is_empty:
            gpd.GeoSeries([per], crs=f"EPSG:{epsg}").plot(ax=ax, facecolor=fs.COLORS["persistent_water"], edgecolor="none", alpha=0.82, zorder=2)
        if not acc.is_empty:
            gpd.GeoSeries([acc], crs=f"EPSG:{epsg}").plot(ax=ax, facecolor=fs.COLORS["accretion"], edgecolor="none", alpha=0.82, zorder=3)
        if not ero.is_empty:
            gpd.GeoSeries([ero], crs=f"EPSG:{epsg}").plot(ax=ax, facecolor=fs.COLORS["erosion"], edgecolor="none", alpha=0.82, zorder=3)

    if not cl96.empty:
        cl96.plot(ax=ax, color="#440154", lw=0.85, ls=":", zorder=5)
    if not cl10.empty:
        cl10.plot(ax=ax, color="#21918C", lw=0.85, ls="--", zorder=5)
    if not cl25.empty:
        cl25.plot(ax=ax, color="#111111", lw=1.05, ls="-", zorder=6)

    ax.set_xlim(cx - hm, cx + hm)
    ax.set_ylim(cy - hm, cy + hm)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_xlabel("")
    ax.set_ylabel("")
    ax.set_title(title, fontsize=7.3, pad=4)
    ax.text(
        0.03, 0.96, note, transform=ax.transAxes, ha="left", va="top", fontsize=5.5,
        bbox=dict(boxstyle="round,pad=0.16", facecolor="white", edgecolor=fs.COLORS["gridline"], lw=0.45, alpha=0.92),
        zorder=15,
    )
    fs.add_scale_bar(ax, dx=1.0, units="m", location="lower left", fontsize=5.6)
    fs.add_flow_arrow(ax, flow_xy[0], flow_xy[1], label="Flow", fontsize=4.8)
    fs.add_crs_note(ax, f"EPSG:{epsg}", xy=(0.98, 0.025))
    if show_north:
        fs.add_north_arrow(ax, xy=(0.90, 0.89), length=0.11, fontsize=6.0)


def build_figure(v3_dir: Path, out_stem: Path) -> None:
    fs.apply_style("agu", base_fontsize=8.0)

    order = [
        ("R1_Yarlung_Plateau", "R1: Yarlung Plateau"),
        ("R2_Tsangpo_Siang_Gorge", "R2: Gorge"),
        ("R3_Assam_Valley", "R3: Assam Valley"),
        ("R4_Bangladesh_Jamuna", "R4: Jamuna"),
    ]

    # Prefer v3 per-reach anomalies CSVs (note: v3/basin_wide/All_Reaches_POIs_And_Anomalies.csv
    # only holds R3 while R1 anomalies/ is empty); fall back per reach only if missing in v3.
    poi_v3_basin = v3_dir / "basin_wide" / "All_Reaches_POIs_And_Anomalies.csv"
    if poi_v3_basin.exists() and poi_v3_basin.stat().st_size > 20_000_000:
        pois = pd.read_csv(poi_v3_basin, usecols=["Parent_Reach_ID", "Evidence_Level", "Station_km"])
        print(f"Fig 2.4 POI source: v3 basin_wide ({len(pois):,} rows)")
    else:
        frames = []
        v2_df = None
        sources = {}
        for rid, _ in order:
            p3 = v3_dir / rid / "anomalies" / "Summary_Stats_POIs_And_Anomalies.csv"
            if p3.exists() and p3.stat().st_size > 0:
                df_r = pd.read_csv(p3, usecols=["Evidence_Level", "Station_km"])
                df_r["Parent_Reach_ID"] = rid
                frames.append(df_r[["Parent_Reach_ID", "Evidence_Level", "Station_km"]])
                sources[rid] = f"v3({(df_r['Evidence_Level']=='TESTED_FDR').sum()})"
            else:
                if v2_df is None:
                    v2_df = pd.read_csv(DEFAULT_POI_FALLBACK, usecols=["Parent_Reach_ID", "Evidence_Level", "Station_km"])
                df_r = v2_df[v2_df["Parent_Reach_ID"] == rid].copy()
                frames.append(df_r)
                sources[rid] = f"v2_fallback({(df_r['Evidence_Level']=='TESTED_FDR').sum()})"
        pois = pd.concat(frames, ignore_index=True)
        print(f"Fig 2.4 POI sources: {sources} | total={len(pois):,} rows")
    fdr = pois[pois["Evidence_Level"] == "TESTED_FDR"].copy()
    print(f"Fig 2.4 TESTED_FDR total={len(fdr):,}")

    fig = plt.figure(figsize=(fs.AGU_FULL_WIDTH_IN, 5.65))
    gs = gridspec.GridSpec(2, 3, height_ratios=[1.32, 1.0], hspace=0.36, wspace=0.16, figure=fig)

    _plot_change_window(
        fig.add_subplot(gs[0, 0]),
        v3_dir / "R3_Assam_Valley" / "R3_Assam_Valley_clipped.gpkg",
        lon_c=91.67, lat_c=26.18, half_km=10.0,
        title="(a) R3: Guwahati Bedrock Narrows",
        note="CL SD = 26.7 m\n(pinned control)",
        flow_xy=((0.42, 0.72), (0.20, 0.72)),
        show_north=True,
    )
    _plot_change_window(
        fig.add_subplot(gs[0, 1]),
        v3_dir / "R3_Assam_Valley" / "R3_Assam_Valley_clipped.gpkg",
        lon_c=94.18, lat_c=26.95, half_km=15.0,
        title="(b) R3: Majuli Island Reach",
        note="W SD = 2,421 m\nCL SD = 1,210 m",
        flow_xy=((0.55, 0.76), (0.33, 0.76)),
    )
    _plot_change_window(
        fig.add_subplot(gs[0, 2]),
        v3_dir / "R4_Bangladesh_Jamuna" / "R4_Bangladesh_Jamuna_clipped.gpkg",
        lon_c=89.70, lat_c=25.05, half_km=15.0,
        title="(c) R4: Bangladesh Jamuna",
        note="Net +305.5 km²*\n(1996→2025)",
        flow_xy=((0.82, 0.74), (0.82, 0.52)),
    )

    starts = [0, 1680, 2285, 2970]
    ax_d = fig.add_subplot(gs[1, :])

    for (rid, lbl), s0 in zip(order, starts):
        sub = fdr[fdr["Parent_Reach_ID"] == rid]
        if sub.empty:
            continue
        vals = pd.to_numeric(sub["Station_km"], errors="coerce").dropna().to_numpy(float)
        if len(vals) == 0:
            continue
        local_max = max(float(vals.max()), 1.0)
        bins = np.linspace(0, local_max, max(8, int(round(local_max / 30.0))))
        hist, edges = np.histogram(vals, bins=bins)
        centers = s0 + 0.5 * (edges[:-1] + edges[1:])
        ax_d.fill_between(centers, 0, hist, color=fs.REACH_COLORS[rid], alpha=0.55, zorder=3)
        ax_d.plot(centers, hist, color=fs.REACH_COLORS[rid], lw=1.05, label=f"{lbl} (n={len(sub):,})", zorder=4)
        ax_d.axvline(s0, color="#666666", ls=":", lw=0.7, zorder=1)

    # Landmark tick markers along along-corridor distance (from verified landmark_offsets_and_direction.csv)
    lm_ticks = [
        (2285 + 69.6, "Dibrugarh", 345, "right", -12),
        (2285 + 88.2, "Bogibeel", 345, "left", 12),
        (2285 + 429.6, "Guwahati", 345, "center", 0),
        (2970 + 230.4, "Jamuna Br.", 345, "center", 0),
    ]
    for km_pos, lm_lbl, y_top, ha, dx in lm_ticks:
        ax_d.axvline(km_pos, color="#222222", ls="-.", lw=0.55, alpha=0.55, zorder=2)
        if dx != 0:
            ax_d.annotate(
                lm_lbl, xy=(km_pos, y_top - 6), xytext=(km_pos + dx, y_top + 6),
                ha=ha, va="bottom", fontsize=4.6, color="#222222",
                bbox=dict(boxstyle="square,pad=0.05", facecolor="white", edgecolor="none", alpha=0.85),
                arrowprops=dict(arrowstyle="-", color="#444444", lw=0.45),
                zorder=6,
            )
        else:
            ax_d.text(
                km_pos, y_top, lm_lbl, ha=ha, va="bottom", fontsize=4.6, color="#222222",
                bbox=dict(boxstyle="square,pad=0.05", facecolor="white", edgecolor="none", alpha=0.85),
                zorder=6,
            )

    ax_d.set_xlim(0, 3285)
    ax_d.set_ylim(0, 425)
    ax_d.set_xlabel("Approximate along-corridor distance (km, Yarlung source → Jamuna outlet)", fontsize=7.3)
    ax_d.set_ylabel("FDR-flagged count\nper ~30 km bin", fontsize=7.0)
    ax_d.grid(axis="y", linestyle=":", alpha=0.5)
    ax_d.set_axisbelow(True)
    ax_d.legend(loc="upper left", ncol=4, fontsize=5.6, frameon=True, columnspacing=0.8, handlelength=1.3)
    ax_d.set_title(f"(d) Longitudinal Density of FDR-Flagged Screening Candidates (n = {len(fdr):,} total)", fontsize=7.7, pad=5)

    handles = [
        Patch(facecolor=fs.COLORS["erosion"], alpha=0.82, label="1996→2025 newly wetted (erosion / stage)"),
        Patch(facecolor=fs.COLORS["accretion"], alpha=0.82, label="1996→2025 newly dry (accretion / bar)"),
        Patch(facecolor=fs.COLORS["persistent_water"], alpha=0.82, label="Persistent wetted channel"),
        Line2D([0], [0], color="#440154", lw=1.0, ls=":", label="1996 CL"),
        Line2D([0], [0], color="#21918C", lw=1.0, ls="--", label="2010 CL"),
        Line2D([0], [0], color="#111111", lw=1.1, ls="-", label="2025 CL"),
    ]
    fig.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.5, -0.055), ncol=3, fontsize=5.9, frameon=True)

    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved Fig 2.4: {[str(p) for p in written]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--v3-dir", type=Path, default=DEFAULT_V3)
    parser.add_argument(
        "--out-stem", type=Path,
        default=REPO_ROOT / "papers" / "figures" / "article2" / "fig2_4_spatial_migration_and_hotspots",
    )
    args = parser.parse_args()
    build_figure(args.v3_dir, args.out_stem)


if __name__ == "__main__":
    main()
