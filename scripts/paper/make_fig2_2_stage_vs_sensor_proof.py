"""Generate Article 2 Figure 2.2: Real-Data N2 Stage-Sampling vs Sensor-Resolution Proof.

Proves empirically on the 77.20 km R4 Jamuna sub-reach that the 2016->2017 jump is
caused by intra-seasonal recession-stage sampling (early_stop selecting Nov post-flood
high stage vs Jan-Feb low flow) rather than Landsat 30 m -> Sentinel-2 20 m pixel
resolution bias.

IMPORTANT: Uses paired Landsat-8 30 m runs (jamuna_n2_{2016,2017,2022}_L8.gpkg) alongside
the TRUE existing Sentinel-2 20 m polygons clipped from
outputs/brahmaputra_1996_2026_v3/brahmaputra_1996_2025_merged.gpkg (years 2017 & 2022),
avoiding the pre-fix tile-cache reuse in jamuna_n2_{2017,2022}_S2.gpkg (verified in
n2_summary.json: existing 2017_S2=482.96 km2, 2022_S2=411.39 km2).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path
import sys

import geopandas as gpd
import matplotlib.gridspec as gridspec
import matplotlib.pyplot as plt
import numpy as np
from shapely.geometry import Polygon as ShpPoly, box

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "paper"))
import fig_style as fs  # noqa: E402

DEFAULT_N2_DIR = Path(
    r"C:\Users\aadil\AppData\Local\Programs\MultiGravity\profiles\Alpha\home\.gemini"
    r"\antigravity\brain\01cea1c4-6710-4298-a8d8-d16c2dd640a2\scratch\article2_diagnostics\n2_l8_vs_s2"
)
DEFAULT_V3_GPKG = REPO_ROOT / "outputs" / "brahmaputra_1996_2026_v3" / "brahmaputra_1996_2025_merged.gpkg"


def _extract_islands(gdf: gpd.GeoDataFrame) -> gpd.GeoSeries:
    isl = []
    for geom in gdf.geometry:
        parts = geom.geoms if hasattr(geom, "geoms") else [geom]
        for p in parts:
            if p.geom_type == "Polygon":
                for ring in p.interiors:
                    isl.append(ShpPoly(ring))
    return gpd.GeoSeries(isl, crs=gdf.crs) if isl else gpd.GeoSeries([], crs=gdf.crs)


def build_figure(n2_dir: Path, v3_gpkg: Path, out_stem: Path) -> None:
    fs.apply_style("agu", base_fontsize=8.0)

    n2_sum = json.loads((n2_dir / "n2_summary.json").read_text())
    epsg = 32645

    # Read paired L8 runs and compute clip extent from the 77.20 km sub-reach
    g16_l8 = gpd.read_file(n2_dir / "jamuna_n2_2016_L8.gpkg", layer="Annual_River_Polygons").to_crs(f"EPSG:{epsg}")
    g17_l8 = gpd.read_file(n2_dir / "jamuna_n2_2017_L8.gpkg", layer="Annual_River_Polygons").to_crs(f"EPSG:{epsg}")
    g22_l8 = gpd.read_file(n2_dir / "jamuna_n2_2022_L8.gpkg", layer="Annual_River_Polygons").to_crs(f"EPSG:{epsg}")

    # Clip TRUE existing S2 20 m polygons from v3 merged GPKG to exact lat/lon band of sub-reach
    b_all = np.array([g.total_bounds for g in (g16_l8, g17_l8, g22_l8)])
    sbox = box(b_all[:, 0].min() - 1500, b_all[:, 1].min(), b_all[:, 2].max() + 1500, b_all[:, 3].max())
    g17_s2 = gpd.clip(
        gpd.read_file(v3_gpkg, layer="Annual_River_Polygons", where="Year=2017").to_crs(f"EPSG:{epsg}"), sbox,
    )
    g22_s2 = gpd.clip(
        gpd.read_file(v3_gpkg, layer="Annual_River_Polygons", where="Year=2022").to_crs(f"EPSG:{epsg}"), sbox,
    )

    # Exact verified wetted areas from n2_summary.json (corridor equal-area / geodesic basis)
    pe = n2_sum["paired_extractions"]
    ex = n2_sum["existing_clipped_metrics"]
    runs = [
        ("Landsat-8 (30 m)\n2016 · Jan–Feb 2017", g16_l8, float(pe["2016_L8"]["wetted_km2"]), fs.COLORS["sensor_landsat"]),
        ("Landsat-8 (30 m)\n2017 · Nov 2017*", g17_l8, float(pe["2017_L8"]["wetted_km2"]), fs.COLORS["sensor_landsat"]),
        ("Sentinel-2 (20 m)\n2017 · Baseline", g17_s2, float(ex["2017"]["wetted_km2"]), fs.COLORS["sensor_s2"]),
        ("Landsat-8 (30 m)\n2022 · Jan–Feb 2023", g22_l8, float(pe["2022_L8"]["wetted_km2"]), fs.COLORS["sensor_landsat"]),
        ("Sentinel-2 (20 m)\n2022 · Baseline", g22_s2, float(ex["2022"]["wetted_km2"]), fs.COLORS["sensor_s2"]),
    ]
    areas = [r[2] for r in runs]

    xmin, ymin = b_all[:, 0].min() - 1200, b_all[:, 1].min() - 1200
    xmax, ymax = b_all[:, 2].max() + 1200, b_all[:, 3].max() + 1200

    # Parse actual L8 tile acquisition dates from *_stats.json
    tile_dates = []
    for stats_path in sorted(n2_dir.rglob("*_stats.json")):
        d = json.loads(stats_path.read_text())
        yr = int(d["year"])
        sel = [dt.date.fromisoformat(s) for s in d.get("selected_dates", [])]
        if sel:
            tile_dates.append((yr, stats_path.name[:7], sel))

    fig = plt.figure(figsize=(fs.AGU_FULL_WIDTH_IN, 5.55))
    gs = gridspec.GridSpec(2, 5, height_ratios=[1.35, 1.0], hspace=0.34, wspace=0.12, figure=fig)

    # --- Top row (a)-(e): 5 real distinct wetted polygons ---
    for i, (lbl, g, area, scol) in enumerate(runs):
        ax = fig.add_subplot(gs[0, i])
        fs.style_map_axes(ax, border_color=scol, lw=0.95)
        ax.set_facecolor(fs.COLORS["land_bg"])
        g.plot(ax=ax, facecolor=fs.COLORS["wetted_water"], edgecolor=fs.COLORS["wetted_water_deep"], lw=0.28, alpha=0.9, zorder=2)
        isl = _extract_islands(g)
        if len(isl):
            isl.plot(ax=ax, facecolor=fs.COLORS["preserved_island"], edgecolor="#997A2E", lw=0.22, zorder=3)
        ax.set_xlim(xmin, xmax)
        ax.set_ylim(ymin, ymax)
        ax.set_aspect("equal")
        ax.set_xticks([])
        ax.set_yticks([])
        ax.set_xlabel("")
        ax.set_ylabel("")
        tag = chr(ord("a") + i)
        ax.set_title(f"({tag}) {lbl}", fontsize=6.4, pad=3, color=fs.COLORS["text"])
        ax.text(
            0.5, 0.035,
            f"{area:.1f} km²",
            transform=ax.transAxes, ha="center", va="bottom",
            fontsize=6.0, fontweight="bold",
            bbox=dict(boxstyle="round,pad=0.13", facecolor="white", edgecolor=scol, lw=0.55, alpha=0.92),
        )
        if i == 0:
            fs.add_scale_bar(ax, dx=1.0, units="m", location="upper left", fontsize=5.2)
            fs.add_north_arrow(ax, xy=(0.86, 0.89), length=0.11, fontsize=5.4)
            fs.add_flow_arrow(ax, (0.86, 0.70), (0.86, 0.50), label="Flow", fontsize=4.8)
        elif i == 4:
            ax.text(
                0.96, 0.96, f"EPSG:{epsg}",
                transform=ax.transAxes, ha="right", va="top",
                fontsize=5.2, color=fs.COLORS["text_muted"],
                bbox=dict(boxstyle="round,pad=0.11", facecolor="white", edgecolor="none", alpha=0.80),
                zorder=18,
            )

    # --- Bottom-left (f): Paired Wetted Area Comparison Bars ---
    ax_bar = fig.add_subplot(gs[1, :3])
    short_x = ["2016\nL8 (30 m)", "2017\nL8 (30 m)", "2017\nS2 (20 m)", "2022\nL8 (30 m)", "2022\nS2 (20 m)"]
    x = np.arange(len(short_x))
    colors = [r[3] for r in runs]
    bars = ax_bar.bar(x, areas, width=0.60, color=colors, edgecolor="#222222", lw=0.5, alpha=0.9, zorder=3)
    for bar, a in zip(bars, areas):
        ax_bar.text(bar.get_x() + bar.get_width() / 2, a + 8, f"{a:.1f}", ha="center", va="bottom", fontsize=6.1, fontweight="bold")

    d_l8 = float(n2_sum["decomposition_2016_2017"]["pure_hydrology_L8_2016_to_2017_pct"])
    d_s17 = float(n2_sum["decomposition_2016_2017"]["sensor_2017_existingS2_minus_pairedL8_pct"])
    d_s22 = float(n2_sum["decomposition_2016_2017"]["sensor_2022_existingS2_minus_pairedL8_pct"])

    # Clean non-overlapping brackets above bar labels
    ax_bar.plot([0, 0, 1, 1], [625, 645, 645, 625], color=fs.COLORS["defect_flag"], lw=0.95)
    ax_bar.text(0.5, 651, f"Pure L8 jump: +{d_l8:.1f}%", ha="center", va="bottom", fontsize=5.9, fontweight="bold", color=fs.COLORS["defect_flag"])
    ax_bar.plot([1, 1, 2, 2], [568, 582, 582, 568], color=fs.COLORS["text_muted"], lw=0.8)
    ax_bar.text(1.5, 587, f"{d_s17:+.1f}% (IoU 0.92)", ha="center", va="bottom", fontsize=5.2, color=fs.COLORS["text"])
    ax_bar.plot([3, 3, 4, 4], [462, 478, 478, 462], color=fs.COLORS["text_muted"], lw=0.8)
    ax_bar.text(3.5, 483, f"{d_s22:+.1f}% (IoU 0.76)", ha="center", va="bottom", fontsize=5.2, color=fs.COLORS["text"])

    ax_bar.set_xticks(x)
    ax_bar.set_xticklabels(short_x, fontsize=6.4)
    ax_bar.set_ylabel("Extracted wetted area (km²)", fontsize=7.3)
    ax_bar.set_ylim(0, 725)
    ax_bar.grid(axis="y", linestyle=":", alpha=0.55)
    ax_bar.set_axisbelow(True)
    ax_bar.set_title("(f) Paired Sensor Comparison (77.2 km R4 Jamuna)", fontsize=7.7, pad=5)

    # --- Bottom-right (g): Intra-Seasonal Acquisition Date Timeline ---
    gs_sub = gridspec.GridSpecFromSubplotSpec(1, 1, subplot_spec=gs[1, 3:], wspace=0.0)
    ax_tl = fig.add_subplot(gs_sub[0])
    # Shift slightly right for clean gap between y-axis label and bar plot
    pos = ax_tl.get_position()
    ax_tl.set_position([pos.x0 + 0.038, pos.y0, pos.width - 0.03, pos.height])

    def _season_day(d: dt.date) -> int:
        ref = dt.date(d.year if d.month >= 11 else d.year - 1, 11, 1)
        return (d - ref).days

    ax_tl.axvspan(0, 30, color=fs.COLORS["defect_flag"], alpha=0.12, label="Nov post-flood")
    ax_tl.axvspan(61, 120, color=fs.COLORS["wetted_water"], alpha=0.18, label="Jan–Feb baseflow")

    y_map = {2016: 0, 2017: 1, 2022: 2}
    for yr, tile, sel in tile_dates:
        yval = y_map[yr] + (0.14 if "tile_02" in tile else -0.14)
        sdays = [_season_day(d) for d in sel]
        ax_tl.plot(sdays, [yval] * len(sdays), "-o", color=fs.COLORS["sensor_landsat"], ms=4.8, lw=1.2, zorder=5)
        for k, (sd, d) in enumerate(zip(sdays, sel)):
            dy = 0.20 if "tile_02" in tile else -0.22
            ha = "right" if k == 0 else "left"
            ax_tl.text(sd, yval + dy, d.strftime("%b %d"), ha=ha, va="center", fontsize=4.8, color=fs.COLORS["text"])

    ax_tl.set_yticks([0, 1, 2])
    ax_tl.set_yticklabels(["2016\n(L8)", "2017\n(L8)", "2022\n(L8)"], fontsize=6.4)
    ax_tl.set_xticks([0, 30, 61, 92, 119])
    ax_tl.set_xticklabels(["Nov 1", "Dec 1", "Jan 1", "Feb 1", "Feb 28"], fontsize=5.8)
    ax_tl.set_xlim(-8, 128)
    ax_tl.set_ylim(-0.62, 2.65)
    ax_tl.grid(axis="x", linestyle=":", alpha=0.5)
    ax_tl.legend(loc="upper left", bbox_to_anchor=(0.0, 1.0), fontsize=5.1, frameon=True, handlelength=1.1, borderpad=0.22)
    ax_tl.set_title("(g) L8 Selected Dates in Window", fontsize=7.6, pad=5)

    fig.suptitle(
        "Intra-Seasonal Stage Sampling vs. Sensor Resolution — Jamuna Sub-Reach (R4, 77.2 km)",
        fontsize=8.8, fontweight="bold", y=1.01,
    )

    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved Fig 2.2: {[str(p) for p in written]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--n2-dir", type=Path, default=DEFAULT_N2_DIR)
    parser.add_argument("--v3-gpkg", type=Path, default=DEFAULT_V3_GPKG)
    parser.add_argument(
        "--out-stem",
        type=Path,
        default=REPO_ROOT / "papers" / "figures" / "article2" / "fig2_2_stage_vs_sensor_proof",
    )
    args = parser.parse_args()
    build_figure(args.n2_dir, args.v3_gpkg, args.out_stem)


if __name__ == "__main__":
    main()
