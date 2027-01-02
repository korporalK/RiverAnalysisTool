"""Generate Article 1 Figure 4: Global 10-River AOI Overview + 4 Geomorphic Zooms.

Upgraded for EMS publication:
- Uses baseflow-refined (BR) extracted lengths directly from global_v2_summary.csv
  and real corridor geometry from outputs/global_v1/ (or --global-dir).
- Projects Natural Earth 1:50m countries directly to Equal Earth via pyproj
  (cached in system temp dir; zero Cartopy dependency; credit matches exact scale!).
- Uniform '(a)'–'(e)' panel labels, clean EPSG badges placed away from banklines,
  stat strips above zoom neatlines, clearly separated Brahmaputra & Ganga callouts,
  and >= 6.0 pt print font floor at EMS double-column width (7.48 in).
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import tempfile

import geopandas as gpd
import matplotlib.gridspec as gridspec
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
import numpy as np
import pandas as pd
import pyproj
import requests
from shapely.geometry import Polygon as ShpPoly, box

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "paper"))
import fig_style as fs  # noqa: E402

FP = fs.FLOWCHART_PALETTE
NE_50M_URL = (
    "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/"
    "master/geojson/ne_50m_admin_0_countries.geojson"
)
NE_110M_URL = (
    "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/"
    "master/geojson/ne_110m_admin_0_countries.geojson"
)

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

# Carefully separated callout offsets (lon deg, lat deg) — keeps Brahmaputra & Ganga far apart!
LABEL_OFFSETS = {
    "amazon": (34.0, -3.5),
    "brahmaputra": (11.5, 20.5),
    "danube": (20.0, 12.0),
    "ganga": (0.0, -21.0),
    "loire": (-27.0, 6.5),
    "mississippi": (19.0, -8.5),
    "murray": (-22.0, 12.5),
    "nile": (15.5, -18.5),
    "po": (-18.0, -16.0),
    "yangtze": (23.5, 3.0),
}

# 4 archetype zoom windows: (river_id, lon, lat, half_km, subtitle, epsg_loc, flow_start, flow_end)
ZOOM_SPECS = [
    ("brahmaputra", 89.70, 25.18, 16.0, "Brahmaputra\n(braided)", "upper right", (0.14, 0.72), (0.14, 0.49)),
    ("amazon", -60.55, -3.28, 14.0, "Amazon\n(anastomosing)", "upper right", (0.16, 0.80), (0.39, 0.80)),
    ("mississippi", -91.02, 32.18, 8.5, "Mississippi\n(meandering)", "upper left", (0.20, 0.67), (0.12, 0.45)),
    ("danube", 27.95, 45.18, 8.0, "Danube\n(confined/eng.)", "upper left", (0.14, 0.36), (0.14, 0.60)),
]


def _pick_gpkg(global_dir: Path, river_id: str) -> Path:
    candidates = sorted((global_dir / river_id / "2022").glob("*.gpkg"))
    if not candidates:
        raise FileNotFoundError(f"No 2022 GPKG found for {river_id} under {global_dir}")
    return candidates[0]


def _utm_epsg(lon: float, lat: float) -> int:
    zone = int((lon + 180.0) / 6.0) + 1
    return (32600 if lat >= 0 else 32700) + zone


def _load_world_countries() -> tuple[gpd.GeoDataFrame, str]:
    cache_dir = Path(tempfile.gettempdir()) / "rat_ne_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    for label, fname, url in (
        ("Natural Earth 1:50m", "ne_50m_admin_0_countries.geojson", NE_50M_URL),
        ("Natural Earth 1:110m", "ne_110m_admin_0_countries.geojson", NE_110M_URL),
    ):
        target = cache_dir / fname
        if not target.exists():
            try:
                r = requests.get(url, timeout=30)
                if r.status_code == 200 and len(r.content) > 50_000:
                    target.write_bytes(r.content)
            except Exception:
                continue
        if target.exists():
            return gpd.read_file(target), label
    raise RuntimeError("Could not download Natural Earth countries GeoJSON.")


def _add_metric_scalebar(ax, length_m: float, label: str, x_frac: float = 0.05, y_frac: float = 0.065) -> None:
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    sx = x0 + x_frac * (x1 - x0)
    sy = y0 + y_frac * (y1 - y0)
    half = length_m * 0.5
    bh = 0.022 * (y1 - y0)
    ax.add_patch(plt.Rectangle((sx - 0.015 * (x1 - x0), sy - 0.025 * (y1 - y0)), length_m + 0.030 * (x1 - x0), bh + 0.088 * (y1 - y0), facecolor="white", edgecolor="none", alpha=0.88, zorder=17))
    ax.add_patch(plt.Rectangle((sx, sy), half, bh, facecolor="#111111", edgecolor="#111111", lw=0.5, zorder=18))
    ax.add_patch(plt.Rectangle((sx + half, sy), half, bh, facecolor="white", edgecolor="#111111", lw=0.5, zorder=18))
    ax.text(sx + half, sy + bh + 0.012 * (y1 - y0), label, ha="center", va="bottom", fontsize=6.0, fontweight="bold", color="#111111", zorder=19)


def build_figure(global_dir: Path, br_summary_csv: Path, out_stem: Path) -> None:
    fs.apply_style("ems", base_fontsize=7.2, min_fontsize=6.0)

    world_ll, ne_label = _load_world_countries()
    eq_crs = "+proj=eqearth +datum=WGS84 +units=m +no_defs"
    world_eq = world_ll.to_crs(eq_crs)
    tr_eq = pyproj.Transformer.from_crs("EPSG:4326", eq_crs, always_xy=True)

    br_df = pd.read_csv(br_summary_csv)
    br_len_km = dict(zip(br_df["river_id"].astype(str), br_df["cl_km"].astype(float)))
    br_res_m = dict(zip(br_df["river_id"].astype(str), br_df["res_m"].astype(float)))

    fig = plt.figure(figsize=(fs.EMS_DOUBLE_COL_IN, 6.70))
    gs = gridspec.GridSpec(
        2, 4,
        height_ratios=[1.62, 1.05],
        hspace=0.34,
        wspace=0.14,
        figure=fig,
    )

    # --- Panel (a): Equal Earth 10-river global overview ---
    ax_map = fig.add_subplot(gs[0, :])
    fs.style_map_axes(ax_map)
    ax_map.set_facecolor(fs.COLORS["ocean_bg"])

    # Clip view extent in Equal Earth meters matching [-125, 165] x [-52, 65]
    xs_ext, ys_ext = tr_eq.transform(
        [-125.0, 165.0, 165.0, -125.0, -125.0, 165.0],
        [-52.0, -52.0, 65.0, 65.0, 0.0, 0.0],
    )
    xmin, xmax = min(xs_ext), max(xs_ext)
    ymin, ymax = min(ys_ext), max(ys_ext)

    # Subtle graticule lines (projected lat/lon parallels & meridians)
    lon_ticks = range(-120, 180, 30)
    lat_ticks = range(-40, 80, 20)
    lats_dense = np.linspace(-55, 68, 120)
    lons_dense = np.linspace(-130, 170, 160)
    for lo in lon_ticks:
        gx, gy = tr_eq.transform(np.full_like(lats_dense, lo), lats_dense)
        ax_map.plot(gx, gy, color=fs.COLORS["gridline"], lw=0.35, ls="--", alpha=0.65, zorder=1)
    for la in lat_ticks:
        gx, gy = tr_eq.transform(lons_dense, np.full_like(lons_dense, la))
        ax_map.plot(gx, gy, color=fs.COLORS["gridline"], lw=0.35, ls="--", alpha=0.65, zorder=1)

    world_eq.plot(
        ax=ax_map, facecolor=fs.COLORS["land_bg"], edgecolor=fs.COLORS["border"],
        linewidth=0.30, zorder=2,
    )

    total_km = 0.0
    for rid, (label, arch, _) in RIVER_ARCHETYPES.items():
        gpkg = _pick_gpkg(global_dir, rid)
        cl_ll = gpd.read_file(gpkg, layer="Annual_Centerlines").to_crs("EPSG:4326")
        cl_ll["geometry"] = cl_ll.geometry.simplify(0.02, preserve_topology=False)
        cl_eq = cl_ll.to_crs(eq_crs)
        color = fs.MORPHOLOGY_COLORS[arch]
        cl_eq.plot(ax=ax_map, color=color, linewidth=1.85, zorder=5)

        r_km = br_len_km.get(rid, 0.0)
        res_tag = f" · {int(br_res_m[rid])} m" if rid in br_res_m and br_res_m[rid] == 10.0 else ""
        total_km += r_km

        mid_pt = cl_ll.geometry.iloc[0].interpolate(0.5, normalized=True)
        mx_ll, my_ll = float(mid_pt.x), float(mid_pt.y)
        dx, dy = LABEL_OFFSETS[rid]
        mx, my = tr_eq.transform(mx_ll, my_ll)
        tx, ty = tr_eq.transform(mx_ll + dx, my_ll + dy)

        ax_map.scatter([mx], [my], s=20, color=color, edgecolor="white", linewidth=0.55, zorder=6)
        ax_map.annotate(
            f"{label}\n({r_km:,.0f} km{res_tag})",
            xy=(mx, my),
            xytext=(tx, ty),
            fontsize=6.15,
            fontweight="bold",
            color=fs.COLORS["text"],
            ha="center",
            va="center",
            bbox=dict(boxstyle="round,pad=0.18", facecolor="white", edgecolor=color, linewidth=0.65, alpha=0.95),
            arrowprops=dict(arrowstyle="-", color=color, linewidth=0.75, shrinkA=0, shrinkB=2.5),
            zorder=8,
        )

    # Mark the 4 zoom inset centers
    for _, z_lon, z_lat, _, _, _, _, _ in ZOOM_SPECS:
        zx, zy = tr_eq.transform(z_lon, z_lat)
        ax_map.scatter([zx], [zy], s=42, marker="s", facecolors="none", edgecolors="#111111", linewidths=0.95, zorder=9)

    ax_map.set_xlim(xmin, xmax)
    ax_map.set_ylim(ymin, ymax)
    ax_map.set_aspect("equal")

    # Clean geographic tick labels on left/bottom borders
    x_tpos, x_tlbl = [], []
    for lo in (-90, -60, -30, 0, 30, 60, 90, 120, 150):
        px, _ = tr_eq.transform(lo, 0.0)
        if xmin < px < xmax:
            x_tpos.append(px)
            x_tlbl.append(f"{abs(lo)}°{'W' if lo < 0 else ('E' if lo > 0 else '')}")
    y_tpos, y_tlbl = [], []
    for la in (-40, -20, 0, 20, 40, 60):
        _, py = tr_eq.transform(0.0, la)
        if ymin < py < ymax:
            y_tpos.append(py)
            y_tlbl.append(f"{abs(la)}°{'S' if la < 0 else ('N' if la > 0 else '')}")
    ax_map.set_xticks(x_tpos)
    ax_map.set_xticklabels(x_tlbl, fontsize=6.4, color=fs.COLORS["text_muted"])
    ax_map.set_yticks(y_tpos)
    ax_map.set_yticklabels(y_tlbl, fontsize=6.4, color=fs.COLORS["text_muted"])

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
        framealpha=0.95,
        borderpad=0.32,
        handlelength=1.6,
    )
    ax_map.set_title(
        f"(a) Global 10-River Validation Suite (BR Extracted Total: {total_km:,.0f} km, 6 Continents)",
        fontsize=8.6,
        fontweight="bold",
        pad=16,
        color=FP["deep_channel"],
    )
    fs.add_map_stat_strip(
        ax_map,
        "2022 dry-season composites · 3×10 m (Po, Loire, Murray) & 7×20 m · Open squares = zoom panels (b)–(e)",
        accent_color=FP["river_teal"],
        fontsize=6.0,
        y_offset=0.012,
        ha="center",
    )
    fs.add_crs_note(ax_map, f"Equal Earth | {ne_label}", xy=(0.992, 0.02))

    # --- Panels (b)–(e): 4 real-data geomorphic archetype zoom windows ---
    zoom_legend_handles = [
        fs.make_legend_handles([("Wetted channel", fs.COLORS["wetted_water"], fs.COLORS["wetted_water_deep"])])[0],
        fs.make_legend_handles([("Preserved island", fs.COLORS["preserved_island"], "#997A2E")])[0],
        Line2D([0], [0], color=fs.COLORS["left_bank"], lw=1.5, label="Left bank"),
        Line2D([0], [0], color=fs.COLORS["right_bank"], lw=1.5, label="Right bank"),
        Line2D([0], [0], color=fs.COLORS["centerline"], lw=0.95, ls="--", label="Centerline"),
    ]

    for idx, (rid, lon_c, lat_c, half_km, subtitle, epsg_loc, f0, f1) in enumerate(ZOOM_SPECS):
        ax = fig.add_subplot(gs[1, idx])
        fs.style_map_axes(ax)
        ax.set_facecolor(fs.COLORS["land_bg"])
        epsg = _utm_epsg(lon_c, lat_c)
        tr = pyproj.Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
        cx, cy = tr.transform(lon_c, lat_c)
        half_m = half_km * 1000.0
        clip_poly = box(cx - half_m, cy - half_m, cx + half_m, cy + half_m)

        gpkg = _pick_gpkg(global_dir, rid)
        poly = gpd.read_file(gpkg, layer="Annual_River_Polygons").to_crs(f"EPSG:{epsg}")
        poly_c = gpd.clip(poly, clip_poly)
        if not poly_c.empty:
            poly_c.plot(
                ax=ax, facecolor=fs.COLORS["wetted_water"],
                edgecolor=fs.COLORS["wetted_water_deep"], linewidth=0.35, alpha=0.88, zorder=2,
            )
            islands = []
            for geom in poly_c.geometry:
                for part in (geom.geoms if hasattr(geom, "geoms") else [geom]):
                    if part.geom_type == "Polygon":
                        for ring in part.interiors:
                            islands.append(ShpPoly(ring))
            if islands:
                gpd.GeoSeries(islands, crs=f"EPSG:{epsg}").plot(
                    ax=ax, facecolor=fs.COLORS["preserved_island"], edgecolor="#997A2E", linewidth=0.35, zorder=3,
                )

        lb = gpd.clip(gpd.read_file(gpkg, layer="Annual_Left_Banks").to_crs(f"EPSG:{epsg}"), clip_poly)
        rb = gpd.clip(gpd.read_file(gpkg, layer="Annual_Right_Banks").to_crs(f"EPSG:{epsg}"), clip_poly)
        cl = gpd.clip(gpd.read_file(gpkg, layer="Annual_Centerlines").to_crs(f"EPSG:{epsg}"), clip_poly)

        if not lb.empty:
            lb.plot(ax=ax, color=fs.COLORS["left_bank"], linewidth=1.35, zorder=5)
        if not rb.empty:
            rb.plot(ax=ax, color=fs.COLORS["right_bank"], linewidth=1.35, zorder=5)
        if not cl.empty:
            cl.plot(ax=ax, color=fs.COLORS["centerline"], linewidth=0.85, linestyle="--", zorder=6)

        ax.set_xlim(cx - half_m, cx + half_m)
        ax.set_ylim(cy - half_m, cy + half_m)
        ax.set_aspect("equal")
        ax.set_xticks([])
        ax.set_yticks([])

        panel_tag = chr(ord("b") + idx)
        ax.set_title(f"({panel_tag}) {subtitle}", fontsize=7.2, fontweight="bold", pad=16, color=FP["deep_channel"])
        fs.add_map_stat_strip(ax, f"EPSG:{epsg}", accent_color=fs.COLORS["gridline"], fontsize=6.0, y_offset=0.018, ha="center")

        bar_km = 5 if half_km >= 12.0 else 2
        sb_x = 0.63 if rid == "mississippi" else 0.05
        _add_metric_scalebar(ax, length_m=bar_km * 1000.0, label=f"{bar_km} km", x_frac=sb_x, y_frac=0.065)
        fs.add_north_arrow(ax, xy=(0.90, 0.87), length=0.11, fontsize=6.1)
        fs.add_flow_arrow(ax, f0, f1, label="Flow", fontsize=6.0)

    fig.legend(
        handles=zoom_legend_handles,
        loc="lower center",
        bbox_to_anchor=(0.5, -0.025),
        ncol=5,
        fontsize=6.4,
        frameon=True,
        handlelength=1.8,
    )

    n_adj = fs.enforce_print_font_floor(fig, target_width_in=fs.EMS_DOUBLE_COL_IN, min_pt=6.0)
    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved Fig 4 Global AOI Map ({ne_label}, font-floor adjusted={n_adj}): {[str(p) for p in written]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--global-dir", type=Path, default=REPO_ROOT / "outputs" / "global_v1")
    parser.add_argument(
        "--summary-csv",
        type=Path,
        default=REPO_ROOT / "experiments" / "global_v2_full_rivers" / "analysis" / "global_v2_summary.csv",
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
