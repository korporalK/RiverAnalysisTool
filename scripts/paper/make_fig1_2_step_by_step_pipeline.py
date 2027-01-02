"""Generate Article 1 Figure 3: 4x3 Real-Data Polygon-First Topology Matrix (Before | After | Delta).

Replaces the legacy 6-panel plot (which skipped HAND/Step5_Unpruned/deltas, buried
channels under white stat boxes, and colored Brahmaputra in defect red; the 10-river
bar chart now lives cleanly in fig1_5_step2_pruning_bars).

Uses 100% REAL local workspace data (Brahmaputra 2022 v3 GPKG + Copernicus GLO-30 DEM VRT):
  Row 1 (Step 1 -> Step 2, braided Jamuna 89.74°E, 24.58°N):
    (a) Raw vectorized water | (b) Reach-span filtered | (c) Δ Removed floodplain ponds
  Row 2 (Step 3 -> Step 4, Tsangpo-Siang Gorge 94.96°E, 28.80°N, REAL Copernicus GLO-30 DEM!):
    (d) Channel water & relief | (e) Flow-conditioned HAND barrier (λ=5, ΔZ=30 m) | (f) Δ Blocked valley walls
  Row 3 (Step 5 -> Step 6, braided Jamuna 89.74°E, 24.58°N):
    (g) Step5_Unpruned envelope | (h) Step5_Pruned envelope | (i) Δ Closed chutes vs. pruned stubs
  Row 4 (Step 7 -> Step 10, braided Jamuna 89.74°E, 24.58°N):
    (j) Envelope boundary (pre-snap) | (k) Final LB/RB/CL + preserved islands | (l) Δ Wet-edge snap & prune shift
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

import geopandas as gpd
import matplotlib.gridspec as gridspec
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
import numpy as np
import pyproj
import rasterio
from rasterio.enums import Resampling
from rasterio.features import rasterize
from rasterio.transform import from_bounds
from rasterio.vrt import WarpedVRT
from scipy import sparse
from scipy.sparse.csgraph import dijkstra
from shapely.geometry import Polygon as ShpPoly, box
from shapely.ops import unary_union

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "paper"))
import fig_style as fs  # noqa: E402

FP = fs.FLOWCHART_PALETTE
DEFAULT_GPKG = REPO_ROOT / "outputs" / "brahmaputra_1996_2026_v3" / "2022" / "brahmaputra_2022.gpkg"
DEFAULT_DEM_VRT = REPO_ROOT / "data" / "dem" / "brahmaputra_copernicus_glo30.vrt"


def _extract_islands(gdf: gpd.GeoDataFrame) -> gpd.GeoSeries:
    islands = []
    for geom in gdf.geometry:
        if geom is None or geom.is_empty:
            continue
        for part in (geom.geoms if hasattr(geom, "geoms") else [geom]):
            if part.geom_type == "Polygon":
                for ring in part.interiors:
                    islands.append(ShpPoly(ring))
    return gpd.GeoSeries(islands, crs=gdf.crs) if islands else gpd.GeoSeries([], crs=gdf.crs)


def _compute_hand_barrier(dem: np.ndarray, water_mask: np.ndarray, dz_thr: float = 30.0, lam: float = 5.0) -> np.ndarray:
    """Exact asymmetric 8-neighbor Dijkstra HAND relief with divide-crossing penalty lam."""
    h, w = dem.shape
    n = h * w
    # Build sparse directed edge list (u -> v) where cost = max(0, dv - du) + lam * max(0, du - dv)
    # Wait: walking OUT from river seeds (u -> v), climbing uphill costs (dv - du),
    # descending over a saddle into a neighboring valley costs lam * (du - dv)!
    rows_list, cols_list, data_list = [], [], []
    dem_f = np.nan_to_num(dem, nan=float(np.nanmedian(dem)))
    for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)):
        r0 = max(0, -dr)
        r1 = min(h, h - dr)
        c0 = max(0, -dc)
        c1 = min(w, w - dc)
        rr, cc = np.mgrid[r0:r1, c0:c1]
        u = (rr * w + cc).ravel()
        v = ((rr + dr) * w + (cc + dc)).ravel()
        dz = dem_f[(rr + dr), (cc + dc)].ravel() - dem_f[rr, cc].ravel()
        # Uphill climb: dz; downhill divide-crossing penalty: lam * (-dz)
        cost = np.where(dz >= 0.0, dz, lam * (-dz)) + 1e-4
        rows_list.append(u)
        cols_list.append(v)
        data_list.append(cost.astype(np.float32))
    graph = sparse.csr_matrix(
        (np.concatenate(data_list), (np.concatenate(rows_list), np.concatenate(cols_list))),
        shape=(n, n),
    )
    seeds = np.flatnonzero(water_mask.ravel())
    if seeds.size == 0:
        return np.zeros_like(dem_f)
    # Multi-source shortest path from river seed pixels
    dist = dijkstra(graph, directed=True, indices=seeds, min_only=True)
    return dist.reshape((h, w))


def _add_metric_scalebar(ax, length_m: float, label: str) -> None:
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    sx = x0 + 0.04 * (x1 - x0)
    sy = y0 + 0.06 * (y1 - y0)
    half = length_m * 0.5
    bh = 0.025 * (y1 - y0)
    ax.add_patch(plt.Rectangle((sx - 0.015 * (x1 - x0), sy - 0.025 * (y1 - y0)), length_m + 0.030 * (x1 - x0), bh + 0.095 * (y1 - y0), facecolor="white", edgecolor="none", alpha=0.88, zorder=17))
    ax.add_patch(plt.Rectangle((sx, sy), half, bh, facecolor="#111111", edgecolor="#111111", lw=0.4, zorder=18))
    ax.add_patch(plt.Rectangle((sx + half, sy), half, bh, facecolor="white", edgecolor="#111111", lw=0.4, zorder=18))
    ax.text(sx + half, sy + bh + 0.012 * (y1 - y0), label, ha="center", va="bottom", fontsize=6.0, fontweight="bold", color="#111111", zorder=19)


def build_figure(gpkg: Path, dem_vrt: Path, out_stem: Path) -> None:
    fs.apply_style("ems", base_fontsize=7.0, min_fontsize=6.0)
    if not gpkg.exists():
        raise FileNotFoundError(f"GPKG not found: {gpkg}")
    if not dem_vrt.exists():
        raise FileNotFoundError(f"DEM VRT not found: {dem_vrt}")

    crs_m = gpd.read_file(gpkg, layer="Annual_River_Polygons", rows=0).crs
    tr = pyproj.Transformer.from_crs("EPSG:4326", crs_m, always_xy=True)

    # Braided Jamuna showcase window (89.74E, 24.58N, ±12 km)
    jx, jy = tr.transform(89.74, 24.58)
    j_half = 12000.0
    j_bb = (jx - j_half, jy - j_half, jx + j_half, jy + j_half)
    j_box = box(*j_bb)

    s1_j = gpd.clip(gpd.read_file(gpkg, layer="Step1_Raw_Water_Polygons", bbox=j_bb), j_box)
    s2_j = gpd.clip(gpd.read_file(gpkg, layer="Step2_Reach_Span_Filtered", bbox=j_bb), j_box)
    s5u_j = gpd.clip(gpd.read_file(gpkg, layer="Step5_Unpruned_Channel_Envelope", bbox=j_bb), j_box)
    s5p_j = gpd.clip(gpd.read_file(gpkg, layer="Step5_Pruned_Channel_Envelope", bbox=j_bb), j_box)
    fin_raw = gpd.read_file(gpkg, layer="Annual_River_Polygons", bbox=j_bb)
    fin_j = gpd.clip(fin_raw, j_box)
    lb_j = gpd.clip(gpd.read_file(gpkg, layer="Annual_Left_Banks", bbox=j_bb), j_box)
    rb_j = gpd.clip(gpd.read_file(gpkg, layer="Annual_Right_Banks", bbox=j_bb), j_box)
    cl_j = gpd.clip(gpd.read_file(gpkg, layer="Annual_Centerlines", bbox=j_bb), j_box)
    # Extract interior rings BEFORE clipping so large multi-km chars intersecting box edge are preserved!
    isl_all = _extract_islands(fin_raw)
    isl_j = gpd.clip(isl_all, j_box) if not isl_all.empty else isl_all

    # Compute exact vector deltas for Jamuna rows
    u_s1 = unary_union(s1_j.geometry)
    u_s2 = unary_union(s2_j.geometry)
    rm_s12 = u_s1.difference(u_s2)

    u_s5u = unary_union(s5u_j.geometry)
    u_s5p = unary_union(s5p_j.geometry)
    rm_s5 = u_s5u.difference(u_s5p)     # Pruned stubs / chutes removed
    add_s5 = u_s5p.difference(u_s2)     # Chutes / bars closed relative to Step 2

    u_fin = unary_union(fin_j.geometry)
    # Compare Step 5 Unpruned belt vs Final cleaned output (shows stubs excised + islands carved!)
    snap_rm = u_s5u.difference(u_fin)
    snap_add = u_fin.difference(u_s2)
    isl_area_km2 = float(isl_j.area.sum()) / 1e6 if not isl_j.empty else 0.0

    # Gorge showcase window for REAL Copernicus GLO-30 HAND Barrier (94.96E, 28.78N, ±9 km)
    gx, gy = tr.transform(94.96, 28.78)
    g_half = 9000.0
    g_bb = (gx - g_half, gy - g_half, gx + g_half, gy + g_half)
    g_box = box(*g_bb)
    s2_g = gpd.clip(gpd.read_file(gpkg, layer="Step2_Reach_Span_Filtered", bbox=g_bb), g_box)

    # Read DEM at ~120 m working resolution (150x150 grid -> exact Dijkstra <0.5 s!)
    gw, gh = 150, 150
    g_tf = from_bounds(*g_bb, gw, gh)
    with rasterio.open(dem_vrt) as src:
        with WarpedVRT(src, crs=crs_m, transform=g_tf, width=gw, height=gh, resampling=Resampling.bilinear) as vrt:
            dem_g = vrt.read(1).astype(np.float32)

    with rasterio.Env(GDAL_MEM_ENABLE_OPEN="YES"):
        water_g = rasterize(
            [(geom, 1) for geom in s2_g.geometry if geom is not None and not geom.is_empty],
            out_shape=(gh, gw), transform=g_tf, fill=0, dtype=np.uint8,
        ).astype(bool)
    hand_g = _compute_hand_barrier(dem_g, water_g, dz_thr=30.0, lam=5.0)
    barrier_mask = hand_g > 30.0
    # Naive flat elevation mask (relative to min water elev) to show Δ valley-wall protection!
    dem_min_w = float(np.nanpercentile(dem_g[water_g], 10)) if water_g.any() else float(np.nanmin(dem_g))
    blocked_pct = 100.0 * float(barrier_mask.mean())
    rel_elev = dem_g - dem_min_w

    fig = plt.figure(figsize=(fs.EMS_DOUBLE_COL_IN, 8.75))
    gs = gridspec.GridSpec(4, 3, hspace=0.45, wspace=0.14, figure=fig)

    def _prep(r: int, c: int, title: str, strip: str, accent: str) -> plt.Axes:
        ax = fig.add_subplot(gs[r, c])
        fs.style_map_axes(ax)
        ax.set_facecolor(fs.COLORS["land_bg"])
        ax.set_xticks([])
        ax.set_yticks([])
        ax.set_title(title, fontsize=6.8, fontweight="bold", pad=16, color=FP["deep_channel"])
        fs.add_map_stat_strip(ax, strip, accent_color=accent, fontsize=6.0, y_offset=0.018, ha="center")
        return ax

    def _set_win(ax: plt.Axes, bb: tuple[float, float, float, float]) -> None:
        ax.set_xlim(bb[0], bb[2])
        ax.set_ylim(bb[1], bb[3])
        ax.set_aspect("equal")

    # === ROW 1: Step 1 -> Step 2 (Raw water -> Reach-span filter -> Δ Removed ponds) ===
    ax = _prep(0, 0, "(a) Step 1: Raw Water", f"{len(s1_j)} polys · {u_s1.area/1e6:.1f} km²", FP["river_teal"])
    s1_j.plot(ax=ax, facecolor=fs.COLORS["raw_water"], edgecolor=FP["deep_channel"], lw=0.35, zorder=2)
    _set_win(ax, j_bb)
    _add_metric_scalebar(ax, 5000.0, "5 km")
    fs.add_north_arrow(ax, xy=(0.90, 0.86), length=0.12, fontsize=6.0)

    ax = _prep(0, 1, "(b) Step 2: Span Filter", f"{len(s2_j)} kept · {u_s2.area/1e6:.1f} km²", FP["ok_forest"])
    s2_j.plot(ax=ax, facecolor=fs.COLORS["wetted_water"], edgecolor=fs.COLORS["wetted_water_deep"], lw=0.35, zorder=2)
    _set_win(ax, j_bb)

    ax = _prep(0, 2, "(c) Δ Removed Ponds", f"−{rm_s12.area/1e6:.1f} km² off-channel", FP["oxbow_coral"])
    s2_j.plot(ax=ax, facecolor="#CBD5E1", edgecolor="#94A3B8", lw=0.25, alpha=0.65, zorder=1)
    if rm_s12 and not rm_s12.is_empty:
        gpd.GeoSeries([rm_s12], crs=crs_m).plot(ax=ax, facecolor=fs.COLORS["excluded_pond"], edgecolor="#8A3E68", lw=0.35, zorder=3)
    _set_win(ax, j_bb)

    # === ROW 2: Step 3 -> Step 4 (Real Copernicus GLO-30 DEM -> HAND Barrier -> Δ Blocked) ===
    g_ext = (g_bb[0], g_bb[2], g_bb[1], g_bb[3])
    ax = _prep(1, 0, "(d) GLO-30 Relief (Gorge)", f"Relief {np.nanmax(rel_elev):.0f} m · opt-in", FP["valley_slate"])
    im_dem = ax.imshow(np.clip(rel_elev, 0, 1200), extent=g_ext, origin="upper", cmap="terrain", vmin=0, vmax=1200)
    s2_g.plot(ax=ax, facecolor=FP["river_teal"], edgecolor="#063145", lw=0.4, zorder=3)
    _set_win(ax, g_bb)
    _add_metric_scalebar(ax, 4000.0, "4 km")

    ax = _prep(1, 1, "(e) Step 4: HAND Barrier", "$\\Delta Z_{\\mathrm{thr}}$ = 30 m ($\\lambda$ = 5, log)", FP["sandbar_amber"])
    ax.imshow(np.log1p(np.clip(hand_g, 0, 2000)), extent=g_ext, origin="upper", cmap="viridis_r", vmin=0.0, vmax=np.log1p(2000))
    s2_g.plot(ax=ax, facecolor="#38BDF8", edgecolor="white", lw=0.45, zorder=3)
    _set_win(ax, g_bb)

    ax = _prep(1, 2, "(f) Δ Blocked Valley Walls", f"{blocked_pct:.1f}% masked (>30 m)", FP["oxbow_coral"])
    cmap_hand = ListedColormap(["#A7F3D0", "#64748B"])
    ax.imshow(barrier_mask.astype(np.uint8), extent=g_ext, origin="upper", cmap=cmap_hand, vmin=0, vmax=1, interpolation="nearest")
    s2_g.plot(ax=ax, facecolor=FP["deep_channel"], edgecolor="white", lw=0.35, zorder=3)
    _set_win(ax, g_bb)

    # === ROW 3: Step 5 -> Step 6 (Unpruned Envelope -> Pruned Envelope -> Δ Stubs/Chutes) ===
    ax = _prep(2, 0, "(g) Step 5–6: Unpruned", f"{s5u_j.geometry.area.sum()/1e6:.1f} km² belt", FP["river_teal"])
    s5u_j.plot(ax=ax, facecolor=fs.COLORS["filled_bar"], edgecolor=FP["deep_channel"], lw=0.5, zorder=2)
    s2_j.plot(ax=ax, facecolor=fs.COLORS["wetted_water"], edgecolor="none", alpha=0.65, zorder=3)
    _set_win(ax, j_bb)

    ax = _prep(2, 1, "(h) Step 6: Pruned Belt", f"{s5p_j.geometry.area.sum()/1e6:.1f} km² unified", FP["ok_forest"])
    s5p_j.plot(ax=ax, facecolor=fs.COLORS["filled_bar"], edgecolor=FP["ok_forest"], lw=0.6, zorder=2)
    s2_j.plot(ax=ax, facecolor=fs.COLORS["wetted_water"], edgecolor="none", alpha=0.65, zorder=3)
    _set_win(ax, j_bb)

    ax = _prep(2, 2, "(i) Δ Pruned vs. Closed", f"−{rm_s5.area/1e6:.1f} · +{add_s5.area/1e6:.1f} km²", FP["sandbar_amber"])
    s2_j.plot(ax=ax, facecolor="#CBD5E1", edgecolor="none", alpha=0.55, zorder=1)
    if add_s5 and not add_s5.is_empty:
        gpd.GeoSeries([add_s5], crs=crs_m).plot(ax=ax, facecolor=FP["sandbar_amber"], edgecolor="#7C4D00", lw=0.35, zorder=3)
    if rm_s5 and not rm_s5.is_empty:
        gpd.GeoSeries([rm_s5], crs=crs_m).plot(ax=ax, facecolor=FP["oxbow_coral"], edgecolor="#8B2E16", lw=0.45, zorder=4)
    _set_win(ax, j_bb)

    # === ROW 4: Step 7 -> Step 10 (Voronoi/Belt Boundary -> Final LB/RB/CL -> Δ Snap/Prune) ===
    ax = _prep(3, 0, "(j) Step 7: Belt Perimeter", "Pre-snap medial split", FP["valley_slate"])
    s5p_j.plot(ax=ax, facecolor="#E2E8F0", edgecolor=FP["valley_slate"], lw=0.95, ls="--", zorder=2)
    if not cl_j.empty:
        cl_j.plot(ax=ax, color=FP["valley_slate"], lw=0.85, ls=":", zorder=3)
    _set_win(ax, j_bb)

    ax = _prep(3, 1, "(k) Step 10: Final Output", f"{len(isl_j)} chars · {isl_area_km2:.1f} km² kept", FP["ok_forest"])
    fin_j.plot(ax=ax, facecolor=fs.COLORS["wetted_water"], edgecolor="none", alpha=0.65, zorder=2)
    if not isl_j.empty:
        isl_j.plot(ax=ax, facecolor=fs.COLORS["preserved_island"], edgecolor="#997A2E", lw=0.55, zorder=3)
    if not lb_j.empty:
        lb_j.plot(ax=ax, color=fs.COLORS["left_bank"], lw=1.35, zorder=5)
    if not rb_j.empty:
        rb_j.plot(ax=ax, color=fs.COLORS["right_bank"], lw=1.35, zorder=5)
    if not cl_j.empty:
        cl_j.plot(ax=ax, color=fs.COLORS["centerline"], lw=0.85, ls="--", zorder=6)
    _set_win(ax, j_bb)

    ax = _prep(3, 2, "(l) Δ Unpruned → Final", f"−{snap_rm.area/1e6:.1f} cut · {isl_area_km2:.1f} km² bars", FP["oxbow_coral"])
    fin_j.plot(ax=ax, facecolor="#CBD5E1", edgecolor="none", alpha=0.50, zorder=1)
    if not isl_j.empty:
        isl_j.plot(ax=ax, facecolor=fs.COLORS["preserved_island"], edgecolor="#997A2E", lw=0.45, alpha=0.92, zorder=2.5)
    if snap_rm and not snap_rm.is_empty:
        gpd.GeoSeries([snap_rm], crs=crs_m).plot(ax=ax, facecolor=FP["oxbow_coral"], edgecolor="#8B2E16", lw=0.35, zorder=4)
    if not lb_j.empty:
        lb_j.plot(ax=ax, color=fs.COLORS["left_bank"], lw=0.95, alpha=0.88, zorder=5)
    if not rb_j.empty:
        rb_j.plot(ax=ax, color=fs.COLORS["right_bank"], lw=0.95, alpha=0.88, zorder=5)
    _set_win(ax, j_bb)

    # Row-side concise labels on left margin
    for r_i, r_lbl in enumerate(["Steps 1 → 2\nJamuna", "Step 4 (HAND)\nSiang Gorge", "Steps 5 → 6\nJamuna", "Steps 7 → 10\nJamuna"]):
        fig.text(0.012, 0.805 - r_i * 0.215, r_lbl, rotation=90, ha="center", va="center", fontsize=6.6, fontweight="bold", color=FP["deep_channel"])

    legend_handles = [
        Patch(facecolor=fs.COLORS["excluded_pond"], edgecolor="#8A3E68", lw=0.4, label="Removed ponds (c)"),
        Patch(facecolor="#64748B", edgecolor="#334155", lw=0.4, label="HAND > 30 m wall (f)"),
        Patch(facecolor=FP["sandbar_amber"], edgecolor="#7C4D00", lw=0.4, label="Closed chutes (i)"),
        Patch(facecolor=FP["oxbow_coral"], edgecolor="#8B2E16", lw=0.4, label="Pruned / trimmed (i, l)"),
        Patch(facecolor=fs.COLORS["preserved_island"], edgecolor="#997A2E", lw=0.4, label="Preserved island (k)"),
        Line2D([0], [0], color=fs.COLORS["left_bank"], lw=1.5, label="Left bank"),
        Line2D([0], [0], color=fs.COLORS["right_bank"], lw=1.5, label="Right bank"),
        Line2D([0], [0], color=fs.COLORS["centerline"], lw=0.9, ls="--", label="Centerline"),
    ]
    fig.subplots_adjust(left=0.055, right=0.985, top=0.892, bottom=0.072)
    fig.legend(handles=legend_handles, loc="lower center", bbox_to_anchor=(0.52, 0.006), ncol=4, fontsize=6.1, frameon=True, handlelength=1.6)
    fig.suptitle(
        "Polygon-First Topology Reconstruction: Real-Data Before | After | Delta Matrix (Brahmaputra 2022 + GLO-30 DEM)",
        fontsize=8.3, fontweight="bold", y=0.968, color=FP["deep_channel"],
    )

    n_adj = fs.enforce_print_font_floor(fig, target_width_in=fs.EMS_DOUBLE_COL_IN, min_pt=6.0)
    written = fs.save_figure(fig, out_stem, formats=("pdf", "png"), dpi=fs.DEFAULT_PNG_DPI)
    print(f"Saved Fig 3 Topology Matrix (font-floor adjusted={n_adj}): {[str(p) for p in written]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--gpkg", type=Path, default=DEFAULT_GPKG)
    parser.add_argument("--dem-vrt", type=Path, default=DEFAULT_DEM_VRT)
    parser.add_argument(
        "--out-stem",
        type=Path,
        default=REPO_ROOT / "papers" / "figures" / "article1" / "fig1_2_step_by_step_pipeline",
    )
    args = parser.parse_args()
    build_figure(args.gpkg, args.dem_vrt, args.out_stem)


if __name__ == "__main__":
    main()
