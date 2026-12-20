# -*- coding: utf-8 -*-
"""
scripts/maintenance/generate_step_case_studies.py
================================================
Empirical Step-by-Step Case Study Atlas Generator (Good, Bad/Challenging, Edge Cases)
across Part 1 (Steps 1-9, 24-layer FileGDBs), Part 2 (Tools 2.1-2.4), and Part 3 (Tools 3.1-3.2).

Zero ArcPy. Uses osgeo.ogr, shapely, pyproj, matplotlib, and river_analysis.
Runs Part 2 -> Part 3 on sample_data/ strictly inside tempfile.TemporaryDirectory().
"""

from __future__ import annotations

import gc
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import matplotlib

matplotlib.use("Agg")
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pyproj
import shapely
from matplotlib.lines import Line2D
from matplotlib.patches import PathPatch
from matplotlib.path import Path as MplPath
from osgeo import gdal, ogr
from shapely import STRtree, wkb
from shapely.geometry import LineString, Polygon, box

from river_analysis.pipeline import RiverPipeline

REPO_ROOT = Path(__file__).resolve().parents[3]
OUT_FIG_DIR = REPO_ROOT / "docs" / "figures" / "audit"

# Keep OGR warning noise quiet while preserving ring topology
ogr.DontUseExceptions()

plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 8.5,
        "axes.titlesize": 10.0,
        "axes.titleweight": "bold",
        "axes.labelsize": 8.5,
        "figure.facecolor": "white",
        "axes.facecolor": "#f8fafc",
        "axes.grid": True,
        "grid.alpha": 0.25,
        "grid.linestyle": "--",
        "savefig.dpi": 300,
    }
)


# ---------------------------------------------------------------------------
# Coordinate & Geometry Helpers
# ---------------------------------------------------------------------------
def ll2m(lon: float, lat: float) -> Tuple[float, float]:
    x = lon * 20037508.342789244 / 180.0
    y = float(np.log(np.tan((90.0 + lat) * np.pi / 360.0)) * 20037508.342789244 / np.pi)
    return x, y


def m2ll(x: float, y: float) -> Tuple[float, float]:
    lon = x * 180.0 / 20037508.342789244
    lat = float(np.degrees(2.0 * np.arctan(np.exp(y * np.pi / 20037508.342789244)) - np.pi / 2.0))
    return lon, lat


def win_3857(lon_min: float, lat_min: float, lon_max: float, lat_max: float) -> Polygon:
    x1, y1 = ll2m(lon_min, lat_min)
    x2, y2 = ll2m(lon_max, lat_max)
    return box(x1, y1, x2, y2)


def proj_geom(geom: Any, transformer: pyproj.Transformer) -> Any:
    if geom is None or geom.is_empty:
        return geom
    return shapely.transform(
        geom,
        lambda coords: np.column_stack(transformer.transform(coords[:, 0], coords[:, 1])),
    )


def iter_polys(geom: Any) -> List[Polygon]:
    if geom is None or geom.is_empty:
        return []
    gt = geom.geom_type
    if gt == "Polygon":
        return [geom]
    if gt == "MultiPolygon":
        return list(geom.geoms)
    if gt == "GeometryCollection":
        out: List[Polygon] = []
        for g in geom.geoms:
            out.extend(iter_polys(g))
        return out
    return []


def iter_lines(geom: Any) -> List[LineString]:
    if geom is None or geom.is_empty:
        return []
    gt = geom.geom_type
    if gt == "LineString":
        return [geom]
    if gt == "MultiLineString":
        return list(geom.geoms)
    if gt == "GeometryCollection":
        out: List[LineString] = []
        for g in geom.geoms:
            out.extend(iter_lines(g))
        return out
    return []


def load_clipped_features(
    gdb_path: Path,
    layer_name: str,
    clip_3857: Optional[Polygon],
    target_epsg: int,
    fields: Optional[Sequence[str]] = None,
) -> List[Tuple[Any, Dict[str, Any]]]:
    """Reads OGR layer, clips in EPSG:3857, and projects to local UTM (km coordinates optional at plot time)."""
    ds = ogr.Open(str(gdb_path))
    if ds is None:
        raise FileNotFoundError(f"Cannot open {gdb_path}")
    lyr = ds.GetLayerByName(layer_name)
    if lyr is None:
        ds = None
        raise KeyError(f"Layer {layer_name!r} missing in {gdb_path}")
    if clip_3857 is not None:
        minx, miny, maxx, maxy = clip_3857.bounds
        lyr.SetSpatialFilterRect(minx, miny, maxx, maxy)

    tf = pyproj.Transformer.from_crs("EPSG:3857", f"EPSG:{target_epsg}", always_xy=True)
    out: List[Tuple[Any, Dict[str, Any]]] = []
    for feat in lyr:
        gref = feat.GetGeometryRef()
        if gref is None:
            continue
        g = wkb.loads(bytes(gref.ExportToWkb()))
        if not g.is_valid:
            g = shapely.make_valid(g)
        if clip_3857 is not None:
            if not g.intersects(clip_3857):
                continue
            try:
                g = g.intersection(clip_3857)
            except Exception:
                g = shapely.make_valid(g.buffer(0)).intersection(clip_3857)
            if g.is_empty:
                continue
        gu = proj_geom(g, tf)
        attrs: Dict[str, Any] = {}
        if fields:
            for fn in fields:
                if feat.GetFieldIndex(fn) >= 0:
                    attrs[fn] = feat.GetField(fn)
        out.append((gu, attrs))
    ds = None
    return out


def poly_to_mpl_patch(
    poly: Polygon,
    facecolor: Any,
    edgecolor: Any,
    lw: float = 0.6,
    alpha: float = 1.0,
    hatch: Optional[str] = None,
    zorder: int = 2,
    km_scale: float = 1000.0,
) -> Optional[PathPatch]:
    if poly.is_empty or poly.exterior is None:
        return None
    rings = [np.asarray(poly.exterior.coords)[:, :2] / km_scale]
    for interior in poly.interiors:
        rings.append(np.asarray(interior.coords)[:, :2] / km_scale)

    verts_list: List[np.ndarray] = []
    codes_list: List[np.ndarray] = []
    for ring in rings:
        if len(ring) < 3:
            continue
        codes = np.full(len(ring), MplPath.LINETO, dtype=np.uint8)
        codes[0] = MplPath.MOVETO
        codes[-1] = MplPath.CLOSEPOLY
        verts_list.append(ring)
        codes_list.append(codes)

    if not verts_list:
        return None
    path = MplPath(np.vstack(verts_list), np.concatenate(codes_list))
    return PathPatch(
        path,
        facecolor=facecolor,
        edgecolor=edgecolor,
        linewidth=lw,
        alpha=alpha,
        hatch=hatch,
        zorder=zorder,
    )


def plot_polys(
    ax: plt.Axes,
    items: Sequence[Tuple[Any, Dict[str, Any]]],
    facecolor: Any,
    edgecolor: Any = "none",
    lw: float = 0.4,
    alpha: float = 0.8,
    hatch: Optional[str] = None,
    zorder: int = 2,
) -> None:
    for geom, _ in items:
        for p in iter_polys(geom):
            patch = poly_to_mpl_patch(p, facecolor, edgecolor, lw=lw, alpha=alpha, hatch=hatch, zorder=zorder)
            if patch is not None:
                ax.add_patch(patch)


def plot_lines(
    ax: plt.Axes,
    items: Sequence[Tuple[Any, Dict[str, Any]]],
    color: Any,
    lw: float = 1.4,
    ls: str = "-",
    alpha: float = 1.0,
    zorder: int = 5,
    km_scale: float = 1000.0,
) -> None:
    for geom, _ in items:
        for ln in iter_lines(geom):
            xy = np.asarray(ln.coords)[:, :2] / km_scale
            ax.plot(xy[:, 0], xy[:, 1], color=color, linewidth=lw, linestyle=ls, alpha=alpha, zorder=zorder)


def set_utm_window(
    ax: plt.Axes,
    lon_min: float,
    lat_min: float,
    lon_max: float,
    lat_max: float,
    epsg: int,
) -> Tuple[float, float, float, float]:
    tf = pyproj.Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
    xs, ys = tf.transform([lon_min, lon_max, lon_min, lon_max], [lat_min, lat_min, lat_max, lat_max])
    xmin, xmax = min(xs) / 1000.0, max(xs) / 1000.0
    ymin, ymax = min(ys) / 1000.0, max(ys) / 1000.0
    ax.set_xlim(xmin, xmax)
    ax.set_ylim(ymin, ymax)
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlabel(f"UTM Zone EPSG:{epsg} Easting (km)")
    ax.set_ylabel("Northing (km)")
    return xmin, ymin, xmax, ymax


def add_utm_scalebar(ax: plt.Axes, length_km: float, x_frac: float = 0.05, y_frac: float = 0.06) -> None:
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    sx = x0 + x_frac * (x1 - x0)
    sy = y0 + y_frac * (y1 - y0)
    ax.plot([sx, sx + length_km], [sy, sy], color="#0f172a", lw=3.0, solid_capstyle="butt", zorder=20)
    ax.text(
        sx + length_km / 2.0,
        sy + 0.02 * (y1 - y0),
        f"{length_km:g} km",
        ha="center",
        va="bottom",
        fontsize=7.5,
        fontweight="bold",
        color="#0f172a",
        bbox=dict(boxstyle="round,pad=0.18", fc="white", ec="none", alpha=0.82),
        zorder=21,
    )


def add_callout_box(ax: plt.Axes, text: str, loc: str = "upper left", fc: str = "#ffffff", ec: str = "#334155") -> None:
    pos = {
        "upper left": (0.025, 0.975, "left", "top"),
        "upper right": (0.975, 0.975, "right", "top"),
        "lower left": (0.025, 0.025, "left", "bottom"),
        "lower right": (0.975, 0.025, "right", "bottom"),
    }[loc]
    ax.text(
        pos[0],
        pos[1],
        text,
        transform=ax.transAxes,
        ha=pos[2],
        va=pos[3],
        fontsize=7.6,
        color="#0f172a",
        bbox=dict(boxstyle="round,pad=0.35", facecolor=fc, edgecolor=ec, alpha=0.92, lw=0.9),
        zorder=25,
    )


# ---------------------------------------------------------------------------
# Global GDB Inventory & Wet-Edge Audit
# ---------------------------------------------------------------------------
def collect_gdb_summary(gdb_path: Path) -> Dict[str, Any]:
    ds = ogr.Open(str(gdb_path))
    if ds is None:
        raise FileNotFoundError(gdb_path)
    out: Dict[str, Any] = {}
    area_layers = [
        "Step1_Raw_Water_Polygons",
        "Step2_Reach_Span_Filtered",
        "Diff1_Discarded_OffChannel_Ponds",
        "Step3_HoleFilled_Channel_Polygons",
        "Diff2_Filled_Islands_and_Sandbars",
        "Step4b_Topographic_Barrier",
        "Step4_Unified_Corridor_Envelope",
        "Diff3_Corridor_Bridge_Connectors",
        "Step5_Pruned_Channel_Envelope",
        "Diff4_Pruned_Lateral_Stubs",
        "Step4c_Identified_Canals_Tributaries",
    ]
    for lname in area_layers:
        lyr = ds.GetLayerByName(lname)
        areas = [float(f.GetField("Area_km2") or 0.0) for f in lyr]
        out[lname] = {
            "count": lyr.GetFeatureCount(),
            "area_km2": round(sum(areas), 2),
            "max_km2": round(max(areas), 4) if areas else 0.0,
        }
    for lname in [
        "Step6_Raw_Left_Bank",
        "Step6_Raw_Right_Bank",
        "Step6_Raw_Centerline",
        "Diff8_Severed_Confluence_Loops_LB",
        "Diff8_Severed_Confluence_Loops_RB",
        "Step8_Pruned_Left_Bank",
        "Step8_Pruned_Right_Bank",
        "Step9_Final_Smoothed_Centerline",
    ]:
        lyr = ds.GetLayerByName(lname)
        lens = [float(f.GetField("Length_km") or 0.0) for f in lyr]
        out[lname] = {"count": lyr.GetFeatureCount(), "length_km": round(sum(lens), 2)}
    for lname in ["Diff6_Snipped_Hairpin_Macro_Loops_LB", "Diff6_Snipped_Hairpin_Macro_Loops_RB"]:
        lyr = ds.GetLayerByName(lname)
        lens_m = [float(f.GetField("Length_m") or 0.0) for f in lyr]
        out[lname] = {"count": lyr.GetFeatureCount(), "length_m": round(sum(lens_m), 1)}
    for side in ["LB", "RB"]:
        lyr = ds.GetLayerByName(f"Step9_Final_Smoothed_{side}")
        feat = lyr.GetNextFeature()
        out[f"Step9_{side}_attr"] = {
            "Length_UTM_km": feat.GetField("Length_UTM_km"),
            "WaterEdge_P50_m": feat.GetField("WaterEdge_P50_m"),
            "WaterEdge_P90_m": feat.GetField("WaterEdge_P90_m"),
            "Max_Seg_m": feat.GetField("Max_Seg_m"),
            "N_Tentacles": feat.GetField("N_Tentacles"),
            "Is_Simple": feat.GetField("Is_Simple"),
        }
    ds = None
    return out


def compute_wet_edge_quantiles(gdb_path: Path) -> Dict[str, Dict[str, float]]:
    ds = ogr.Open(str(gdb_path))
    s2_lyr = ds.GetLayerByName("Step2_Reach_Span_Filtered")
    exteriors: List[LineString] = []
    for f in s2_lyr:
        g = wkb.loads(bytes(f.GetGeometryRef().ExportToWkb()))
        for p in iter_polys(g):
            if p.exterior is not None:
                exteriors.append(LineString(p.exterior.coords))
    tree = STRtree(exteriors)
    res: Dict[str, Dict[str, float]] = {}
    for side in ["LB", "RB"]:
        feat = ds.GetLayerByName(f"Step9_Final_Smoothed_{side}").GetNextFeature()
        g_3857 = wkb.loads(bytes(feat.GetGeometryRef().ExportToWkb()))
        dists_gnd: List[float] = []
        dists_3857: List[float] = []
        worst_pt = (0.0, 0.0, 0.0)
        for line in iter_lines(g_3857):
            n = max(2, int(np.ceil(line.length / 250.0)) + 1)
            for frac in np.linspace(0.0, 1.0, n):
                pt = line.interpolate(frac, normalized=True)
                idx = int(tree.nearest(pt))
                d3 = float(pt.distance(exteriors[idx]))
                lon, lat = m2ll(pt.x, pt.y)
                dg = d3 * float(np.cos(np.radians(lat)))
                dists_3857.append(d3)
                dists_gnd.append(dg)
                if dg > worst_pt[0]:
                    worst_pt = (dg, lon, lat)
        ag = np.asarray(dists_gnd)
        a3 = np.asarray(dists_3857)
        res[side] = {
            "n_pts": int(len(ag)),
            "gnd_p50_m": round(float(np.percentile(ag, 50)), 2),
            "gnd_p90_m": round(float(np.percentile(ag, 90)), 2),
            "gnd_p95_m": round(float(np.percentile(ag, 95)), 2),
            "gnd_max_m": round(float(ag.max()), 2),
            "gnd_pct_le_50m": round(float((ag <= 50.0).mean() * 100.0), 2),
            "gnd_pct_le_100m": round(float((ag <= 100.0).mean() * 100.0), 2),
            "m3857_p50_m": round(float(np.percentile(a3, 50)), 2),
            "m3857_p90_m": round(float(np.percentile(a3, 90)), 2),
            "worst_lon": round(worst_pt[1], 4),
            "worst_lat": round(worst_pt[2], 4),
        }
    ds = None
    return res


# ---------------------------------------------------------------------------
# Figure 1: Steps 1-2 (Yangtze Ponds Good vs Edge Floodplain Pocket)
# ---------------------------------------------------------------------------
def build_fig01(yangtze_gdb: Path, y_summary: Dict[str, Any]) -> Dict[str, Any]:
    fig = plt.figure(figsize=(15.5, 8.2), dpi=300)
    gs = fig.add_gridspec(2, 2, height_ratios=[4.4, 1.25], hspace=0.32, wspace=0.20)
    ax1 = fig.add_subplot(gs[0, 0])
    ax2 = fig.add_subplot(gs[0, 1])
    ax_bar = fig.add_subplot(gs[1, :])

    # Left panel: Jiayu / Honghu aquaculture belt
    w1_ll = (113.78, 29.98, 114.02, 30.18)
    w1_clip = win_3857(*w1_ll)
    s2_1 = load_clipped_features(yangtze_gdb, "Step2_Reach_Span_Filtered", w1_clip, 32649, ["Area_km2", "Span_m"])
    d1_1 = load_clipped_features(yangtze_gdb, "Diff1_Discarded_OffChannel_Ponds", w1_clip, 32649, ["Area_km2", "Reason"])
    d1_pond = [(g, a) for g, a in d1_1 if "Off-channel pond" in str(a.get("Reason", ""))]
    d1_out = [(g, a) for g, a in d1_1 if "Off-channel pond" not in str(a.get("Reason", ""))]

    plot_polys(ax1, s2_1, facecolor="#2563eb", edgecolor="#1e3a8a", lw=0.45, alpha=0.82, zorder=3)
    plot_polys(ax1, d1_pond, facecolor="#f97316", edgecolor="#c2410c", lw=0.35, alpha=0.85, zorder=4)
    plot_polys(ax1, d1_out, facecolor="#ef4444", edgecolor="#991b1b", lw=0.35, alpha=0.65, zorder=2)

    set_utm_window(ax1, *w1_ll, epsg=32649)
    add_utm_scalebar(ax1, 5.0, x_frac=0.05, y_frac=0.05)
    ax1.set_title("GOOD CASE — Yangtze Jiayu Aquaculture (113.78°–114.02°E)", fontsize=9.3)

    # Zoomed inset over aquaculture ponds (113.86..113.92E, 30.05..30.11N)
    ax1_in = ax1.inset_axes([0.58, 0.04, 0.40, 0.40])
    plot_polys(ax1_in, s2_1, facecolor="#2563eb", edgecolor="#1e3a8a", lw=0.5, alpha=0.85, zorder=3)
    plot_polys(ax1_in, d1_pond, facecolor="#f97316", edgecolor="#9a3412", lw=0.45, alpha=0.9, zorder=4)
    plot_polys(ax1_in, d1_out, facecolor="#ef4444", edgecolor="#991b1b", lw=0.4, alpha=0.65, zorder=2)
    z1_x0, z1_y0, z1_x1, z1_y1 = set_utm_window(ax1_in, 113.86, 30.05, 113.92, 30.11, epsg=32649)
    ax1_in.set_xlabel("")
    ax1_in.set_ylabel("")
    ax1_in.tick_params(labelsize=6.5)
    ax1_in.set_title("Zoom: Aquaculture Ponds", fontsize=7.4, pad=2, bbox=dict(fc="white", ec="none", alpha=0.85, pad=1.0))
    rect1 = mpatches.Rectangle((z1_x0, z1_y0), z1_x1 - z1_x0, z1_y1 - z1_y0, fill=False, ec="#0f172a", lw=1.1, ls="--", zorder=15)
    ax1.add_patch(rect1)

    w1_s2_area = sum(a.get("Area_km2", 0.0) for _, a in s2_1)
    w1_d1_area = sum(a.get("Area_km2", 0.0) for _, a in d1_1)
    add_callout_box(
        ax1,
        f"Window Counts (Step 1 -> Step 2):\n"
        f"• Retained Step 2: {len(s2_1)} polys ({w1_s2_area:.1f} km²)\n"
        f"• Rejected Diff1: {len(d1_1)} polys ({w1_d1_area:.1f} km²)\n"
        f"   - Span < 300 m ponds: {len(d1_pond)}\n"
        f"   - Outside corridor: {len(d1_out)}",
        loc="upper left",
    )

    # Right panel: Jiujiang near-corridor floodplain pocket edge case
    w2_ll = (115.88, 29.63, 115.99, 29.74)
    w2_clip = win_3857(*w2_ll)
    s2_2 = load_clipped_features(yangtze_gdb, "Step2_Reach_Span_Filtered", w2_clip, 32650, ["Area_km2", "Span_m"])
    d1_2 = load_clipped_features(yangtze_gdb, "Diff1_Discarded_OffChannel_Ponds", w2_clip, 32650, ["Area_km2", "Reason"])
    s2_main = [(g, a) for g, a in s2_2 if (a.get("Area_km2") or 0.0) >= 20.0]
    s2_pocket = [(g, a) for g, a in s2_2 if 1.0 <= (a.get("Area_km2") or 0.0) < 20.0]
    s2_minor = [(g, a) for g, a in s2_2 if (a.get("Area_km2") or 0.0) < 1.0]

    plot_polys(ax2, s2_main, facecolor="#2563eb", edgecolor="#1e3a8a", lw=0.5, alpha=0.82, zorder=3)
    plot_polys(ax2, s2_pocket, facecolor="#06b6d4", edgecolor="#0e7490", lw=1.1, alpha=0.88, hatch="///", zorder=4)
    plot_polys(ax2, s2_minor, facecolor="#38bdf8", edgecolor="#0284c7", lw=0.4, alpha=0.75, zorder=3)
    plot_polys(ax2, d1_2, facecolor="#f97316", edgecolor="#9a3412", lw=0.4, alpha=0.85, zorder=5)

    set_utm_window(ax2, *w2_ll, epsg=32650)
    add_utm_scalebar(ax2, 2.0, x_frac=0.05, y_frac=0.05)
    ax2.set_title("EDGE CASE — Jiujiang Floodplain Pocket in Step 2 (115.88°–115.99°E)", fontsize=9.3)

    top_pockets = sorted([(a.get("Area_km2", 0.0), a.get("Span_m", 0.0), g.centroid) for g, a in s2_pocket], reverse=True)
    if top_pockets:
        a0, sp0, c0 = top_pockets[0]
        ax2.annotate(
            f"Retained Pocket\n{a0:.2f} km² | Span={sp0:.0f} m\n(>=300 m threshold)",
            xy=(c0.x / 1000.0, c0.y / 1000.0),
            xytext=(c0.x / 1000.0 - 4.2, c0.y / 1000.0 + 1.8),
            fontsize=7.6,
            fontweight="bold",
            color="#0f172a",
            bbox=dict(boxstyle="round,pad=0.3", fc="#ecfeff", ec="#0891b2", lw=1.0),
            arrowprops=dict(arrowstyle="-|>", color="#0e7490", lw=1.4),
            zorder=20,
        )
    add_callout_box(
        ax2,
        f"Boundary Behavior:\n"
        f"• Mainstem (222.3 km²) + {len(s2_pocket)} large pocket(s)\n"
        f"  survive Step 2 because Span >= 300 m\n"
        f"  inside adaptive corridor.\n"
        f"• Deferred to Step 5/8 pruning rather than\n"
        f"  prematurely dropping true side channels.",
        loc="lower right",
    )

    legend_handles = [
        mpatches.Patch(fc="#2563eb", ec="#1e3a8a", label="Step 2: Retained Active Mainstem"),
        mpatches.Patch(fc="#06b6d4", ec="#0e7490", hatch="///", label="Step 2 Edge: Retained Floodplain Pocket (Span >= 300 m)"),
        mpatches.Patch(fc="#f97316", ec="#c2410c", label="Diff 1: Rejected Off-Channel Pond (Span < 300 m)"),
        mpatches.Patch(fc="#ef4444", ec="#991b1b", label="Diff 1: Rejected Outside Adaptive Corridor"),
    ]
    ax1.legend(handles=legend_handles, loc="lower left", bbox_to_anchor=(0.0, 0.13), fontsize=7.2, framealpha=0.92)

    # Global Diff1 breakdown on bottom panel
    ds_y = ogr.Open(str(yangtze_gdb))
    lyr_d1 = ds_y.GetLayerByName("Diff1_Discarded_OffChannel_Ponds")
    n_pond, a_pond, n_out, a_out = 0, 0.0, 0, 0.0
    for f in lyr_d1:
        r = str(f.GetField("Reason") or "")
        a = float(f.GetField("Area_km2") or 0.0)
        if "Off-channel pond" in r:
            n_pond += 1
            a_pond += a
        else:
            n_out += 1
            a_out += a
    ds_y = None

    cats = [
        f"Step 1 Raw Water\n(n={y_summary['Step1_Raw_Water_Polygons']['count']:,})",
        f"Step 2 Active Retained\n(n={y_summary['Step2_Reach_Span_Filtered']['count']:,})",
        f"Diff 1: Off-Channel Ponds\n(n={n_pond:,})",
        f"Diff 1: Outside Corridor\n(n={n_out:,})",
    ]
    vals = [
        y_summary["Step1_Raw_Water_Polygons"]["area_km2"],
        y_summary["Step2_Reach_Span_Filtered"]["area_km2"],
        round(a_pond, 2),
        round(a_out, 2),
    ]
    cols = ["#475569", "#2563eb", "#f97316", "#ef4444"]
    bars = ax_bar.barh(cats[::-1], vals[::-1], color=cols[::-1], edgecolor="#0f172a", lw=0.6, height=0.58)
    for bar, v in zip(bars, vals[::-1]):
        ax_bar.text(v + 90.0, bar.get_y() + bar.get_height() / 2.0, f"{v:,.2f} km²", va="center", fontsize=8.3, fontweight="bold")
    ax_bar.set_xlim(0, max(vals) * 1.15)
    ax_bar.set_xlabel("Full-Corridor Yangtze 2022 Water Area (km²)")
    ax_bar.set_title("Yangtze Full-Corridor Accounting (Steps 1–2): 88.1% of Raw Polygons (49.3% of Area) Cleanly Rejected Before Skeletonization", fontsize=9.5)

    fig.suptitle("Empirical Case Study 1 — Steps 1–2: Corridor-Seeded Water Filtering & Off-Channel Pond Rejection (Yangtze 2022)", fontsize=12, fontweight="bold", y=0.98)
    out_path = OUT_FIG_DIR / "audit_fig01_step1_step2_ponds_good_vs_edge.png"
    fig.savefig(out_path, bbox_inches="tight", dpi=300)
    plt.close(fig)
    return {
        "w1_step2_n": len(s2_1),
        "w1_step2_km2": round(w1_s2_area, 2),
        "w1_diff1_n": len(d1_1),
        "w1_diff1_km2": round(w1_d1_area, 2),
        "w1_diff1_ponds_n": len(d1_pond),
        "w1_diff1_outside_n": len(d1_out),
        "yangtze_diff1_ponds_n": n_pond,
        "yangtze_diff1_ponds_km2": round(a_pond, 2),
        "yangtze_diff1_outside_n": n_out,
        "yangtze_diff1_outside_km2": round(a_out, 2),
        "w2_top_pocket_km2": round(top_pockets[0][0], 3) if top_pockets else None,
        "w2_top_pocket_span_m": round(top_pockets[0][1], 1) if top_pockets else None,
    }


# ---------------------------------------------------------------------------
# Figure 2: Steps 3-4 (Brahmaputra Majuli vs Yangtze Gezhouba Weld & Barriers)
# ---------------------------------------------------------------------------
def build_fig02(brahma_ng_gdb: Path, yangtze_gdb: Path) -> Dict[str, Any]:
    fig = plt.figure(figsize=(15.5, 7.8), dpi=300)
    gs = fig.add_gridspec(1, 2, wspace=0.20)
    ax1 = fig.add_subplot(gs[0, 0])
    ax2 = fig.add_subplot(gs[0, 1])

    # Left panel: Brahmaputra Majuli Island Step 3 & Step 4
    w_maj = (93.92, 26.76, 94.52, 27.14)
    clip_maj = win_3857(*w_maj)
    s2_m = load_clipped_features(brahma_ng_gdb, "Step2_Reach_Span_Filtered", clip_maj, 32646, ["Area_km2"])
    d2_m = load_clipped_features(brahma_ng_gdb, "Diff2_Filled_Islands_and_Sandbars", clip_maj, 32646, ["Area_km2"])
    s4_m = load_clipped_features(brahma_ng_gdb, "Step4_Unified_Corridor_Envelope", clip_maj, 32646, ["Area_km2"])

    # Load Majuli negative control mask if present
    nc_path = REPO_ROOT / "rivers" / "brahmaputra_jamuna" / "negative_control_masks.geojson"
    nc_items: List[Tuple[Any, Dict[str, Any]]] = []
    if nc_path.exists():
        ds_nc = ogr.Open(str(nc_path))
        lyr_nc = ds_nc.GetLayer(0)
        tf_nc = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:32646", always_xy=True)
        for f in lyr_nc:
            g = wkb.loads(bytes(f.GetGeometryRef().ExportToWkb()))
            nc_items.append((proj_geom(g, tf_nc), {}))
        ds_nc = None

    plot_polys(ax1, s4_m, facecolor="#dbeafe", edgecolor="#1e40af", lw=0.9, alpha=0.55, zorder=1)
    plot_polys(ax1, s2_m, facecolor="#2563eb", edgecolor="#1e3a8a", lw=0.35, alpha=0.82, zorder=2)
    plot_polys(ax1, d2_m, facecolor="#f59e0b", edgecolor="#b45309", lw=0.45, alpha=0.88, zorder=3)
    if nc_items:
        plot_polys(ax1, nc_items, facecolor="#dcfce7", edgecolor="#15803d", lw=1.4, alpha=0.72, hatch="///", zorder=4)

    set_utm_window(ax1, *w_maj, epsg=32646)
    add_utm_scalebar(ax1, 10.0, x_frac=0.05, y_frac=0.05)
    ax1.set_title("GOOD / BRAIDED — Brahmaputra Step 3–4 at Majuli (93.92°–94.52°E)", fontsize=9.3)

    d2_areas = [float(a.get("Area_km2") or 0.0) for _, a in d2_m]
    # Annotate large preserved holes & Majuli
    if nc_items:
        c_nc = nc_items[0][0].centroid
        ax1.annotate(
            "Protected Majuli Core\n(460.15 km² Dry Landmass\n0 violations)",
            xy=(c_nc.x / 1000.0, c_nc.y / 1000.0),
            xytext=(629.0, 2995.0),
            fontsize=7.3,
            fontweight="bold",
            color="#14532d",
            bbox=dict(boxstyle="round,pad=0.3", fc="#f0fdf4", ec="#15803d", lw=1.0),
            arrowprops=dict(arrowstyle="-|>", color="#15803d", lw=1.4),
            zorder=20,
        )
    ax1.annotate(
        "Preserved Mega-Island Holes\nin Step 4 (40.6 & 32.0 km²)",
        xy=(614.0, 2972.0),
        xytext=(593.0, 2967.0),
        fontsize=7.2,
        fontweight="bold",
        color="#1e3a8a",
        bbox=dict(boxstyle="round,pad=0.25", fc="#eff6ff", ec="#1d4ed8", lw=0.9),
        arrowprops=dict(arrowstyle="-|>", color="#1d4ed8", lw=1.2),
        zorder=20,
    )
    add_callout_box(
        ax1,
        f"Majuli Window Metrics:\n"
        f"• Diff 2 Filled Sandbars: {len(d2_m)} ({sum(d2_areas):.1f} km², max {max(d2_areas):.2f} km²)\n"
        f"• Full River Diff 2: 1,891 bars = 2,298.3 km²\n"
        f"• Islands > max_island_area_m² preserved as holes",
        loc="upper left",
    )
    h1 = [
        mpatches.Patch(fc="#2563eb", ec="#1e3a8a", label="Step 2: Active Braided Water"),
        mpatches.Patch(fc="#f59e0b", ec="#b45309", label="Diff 2: Filled Sandbars / Mid-Channel Bars"),
        mpatches.Patch(fc="#dbeafe", ec="#1e40af", label="Step 4: Unified Envelope (Preserves Mega-Holes)"),
        mpatches.Patch(fc="#dcfce7", ec="#15803d", hatch="///", label="Negative Control: Majuli Core (460.15 km²)"),
    ]
    ax1.legend(handles=h1, loc="lower right", fontsize=7.1, framealpha=0.92)

    # Right panel: Yangtze Gezhouba Dam Section 5 weld + Step4b barrier + wide braid inset
    w_gz = (111.23, 30.695, 111.315, 30.765)
    clip_gz = win_3857(*w_gz)
    s4b_gz = load_clipped_features(yangtze_gdb, "Step4b_Topographic_Barrier", clip_gz, 32649, ["Area_km2"])
    s4_gz = load_clipped_features(yangtze_gdb, "Step4_Unified_Corridor_Envelope", clip_gz, 32649, ["Area_km2"])
    s2_gz = load_clipped_features(yangtze_gdb, "Step2_Reach_Span_Filtered", clip_gz, 32649, ["Area_km2"])
    d3_gz = load_clipped_features(yangtze_gdb, "Diff3_Corridor_Bridge_Connectors", clip_gz, 32649, ["Gap_Length_m", "Connector_Type", "Area_km2"])

    plot_polys(ax2, s4b_gz, facecolor="#d6d3d1", edgecolor="#78716c", lw=0.4, alpha=0.65, hatch="...", zorder=1)
    plot_polys(ax2, s4_gz, facecolor="#bfdbfe", edgecolor="#1d4ed8", lw=1.0, alpha=0.72, zorder=2)
    plot_polys(ax2, s2_gz, facecolor="#2563eb", edgecolor="#1e3a8a", lw=0.4, alpha=0.85, zorder=3)
    plot_polys(ax2, d3_gz, facecolor="#ec4899", edgecolor="#9d174d", lw=1.1, alpha=0.95, zorder=5)

    set_utm_window(ax2, *w_gz, epsg=32649)
    add_utm_scalebar(ax2, 2.0, x_frac=0.05, y_frac=0.05)
    ax2.set_title("LANDMARK CASE — Yangtze Gezhouba Weld & Barriers (111.23°–111.315°E)", fontsize=9.3)

    # Inset 1: zoomed over Gezhouba Dam spillway connectors
    ax2_in1 = ax2.inset_axes([0.58, 0.56, 0.40, 0.39])
    plot_polys(ax2_in1, s4b_gz, facecolor="#d6d3d1", edgecolor="#78716c", lw=0.4, alpha=0.65, zorder=1)
    plot_polys(ax2_in1, s4_gz, facecolor="#bfdbfe", edgecolor="#1d4ed8", lw=0.9, alpha=0.75, zorder=2)
    plot_polys(ax2_in1, s2_gz, facecolor="#2563eb", edgecolor="#1e3a8a", lw=0.45, alpha=0.88, zorder=3)
    plot_polys(ax2_in1, d3_gz, facecolor="#ec4899", edgecolor="#831843", lw=1.2, alpha=0.98, zorder=5)
    zx0, zy0, zx1, zy1 = set_utm_window(ax2_in1, 111.268, 30.730, 111.290, 30.742, epsg=32649)
    ax2_in1.set_xlabel("")
    ax2_in1.set_ylabel("")
    ax2_in1.tick_params(labelsize=6.3)
    ax2_in1.set_title("Gezhouba Spillway Weld (12.6 & 79.7 m)", fontsize=7.0, pad=2, bbox=dict(fc="white", ec="none", alpha=0.85, pad=1.0))
    ax2.add_patch(mpatches.Rectangle((zx0, zy0), zx1 - zx0, zy1 - zy0, fill=False, ec="#9d174d", lw=1.2, ls="--", zorder=15))

    # Inset 2: Wide anabranch braid bridge at Lower Yangtze Nanjing (119.07..119.16E, 32.19..32.31N)
    ax2_in2 = ax2.inset_axes([0.58, 0.05, 0.40, 0.41])
    w_nj = (119.07, 32.19, 119.16, 32.31)
    clip_nj = win_3857(*w_nj)
    s2_nj = load_clipped_features(yangtze_gdb, "Step2_Reach_Span_Filtered", clip_nj, 32650, ["Area_km2"])
    s4_nj = load_clipped_features(yangtze_gdb, "Step4_Unified_Corridor_Envelope", clip_nj, 32650, ["Area_km2"])
    d3_nj = load_clipped_features(yangtze_gdb, "Diff3_Corridor_Bridge_Connectors", clip_nj, 32650, ["Gap_Length_m"])
    plot_polys(ax2_in2, s4_nj, facecolor="#bfdbfe", edgecolor="#1d4ed8", lw=0.8, alpha=0.65, zorder=2)
    plot_polys(ax2_in2, s2_nj, facecolor="#2563eb", edgecolor="#1e3a8a", lw=0.4, alpha=0.82, zorder=3)
    plot_polys(ax2_in2, d3_nj, facecolor="#ec4899", edgecolor="#831843", lw=0.9, alpha=0.9, zorder=5)
    set_utm_window(ax2_in2, *w_nj, epsg=32650)
    ax2_in2.set_xlabel("")
    ax2_in2.set_ylabel("")
    ax2_in2.tick_params(labelsize=6.3)
    nj_gaps = [float(a.get("Gap_Length_m") or 0.0) for _, a in d3_nj]
    ax2_in2.set_title(f"Wide Anabranch Bridges (max {max(nj_gaps):.0f} m)", fontsize=7.0, pad=2, bbox=dict(fc="white", ec="none", alpha=0.85, pad=1.0))

    add_callout_box(
        ax2,
        f"Gezhouba Engineering Weld:\n"
        f"• Reservoir (32.51 km²) & tailraces\n"
        f"  welded across 12.6 & 79.7 m gaps\n"
        f"  without cutting Step 4b walls\n"
        f"• Global Diff 3: 1,516 bridges (428.1 km²)",
        loc="upper left",
    )
    h2 = [
        mpatches.Patch(fc="#d6d3d1", ec="#78716c", hatch="...", label="Step 4b: Topographic Barrier (Gorge/Hillslope)"),
        mpatches.Patch(fc="#bfdbfe", ec="#1d4ed8", label="Step 4: Unified Corridor Envelope (Single Poly)"),
        mpatches.Patch(fc="#ec4899", ec="#9d174d", label="Diff 3: Synthetic Bridge Connectors"),
    ]
    ax2.legend(handles=h2, loc="lower left", bbox_to_anchor=(0.0, 0.13), fontsize=7.0, framealpha=0.92)

    fig.suptitle("Empirical Case Study 2 — Steps 3–4: Island Infill & Whole-Corridor Bridge Fusion (Brahmaputra & Yangtze 2022)", fontsize=12, fontweight="bold", y=0.98)
    out_path = OUT_FIG_DIR / "audit_fig02_step3_step4_islands_bridges_dam_weld.png"
    fig.savefig(out_path, bbox_inches="tight", dpi=300)
    plt.close(fig)
    return {
        "majuli_diff2_count": len(d2_m),
        "majuli_diff2_km2": round(sum(d2_areas), 2),
        "majuli_diff2_max_km2": round(max(d2_areas), 2) if d2_areas else 0.0,
        "gezhouba_diff3_gaps_m": [round(float(a.get("Gap_Length_m") or 0.0), 1) for _, a in d3_gz],
        "nanjing_diff3_max_gap_m": round(max(nj_gaps), 1) if nj_gaps else 0.0,
    }


# ---------------------------------------------------------------------------
# Figure 3: Steps 5, 6, 8 Loop Pruning (Yangtze Tributary Good vs Ucayali Oxbow Edge)
# ---------------------------------------------------------------------------
def build_fig03(yangtze_gdb: Path, ucayali_gdb: Path) -> Dict[str, Any]:
    fig = plt.figure(figsize=(15.5, 7.8), dpi=300)
    gs = fig.add_gridspec(1, 2, wspace=0.20)
    ax1 = fig.add_subplot(gs[0, 0])
    ax2 = fig.add_subplot(gs[0, 1])

    # Left: Yangtze Wuhan Han River clean tributary resection (114.16..114.32E, 30.35..30.50N)
    w_wh = (114.16, 30.35, 114.32, 30.50)
    clip_wh = win_3857(*w_wh)
    s5_wh = load_clipped_features(yangtze_gdb, "Step5_Pruned_Channel_Envelope", clip_wh, 32650)
    d4_wh = load_clipped_features(yangtze_gdb, "Diff4_Pruned_Lateral_Stubs", clip_wh, 32650, ["Area_km2"])
    s4c_wh = load_clipped_features(yangtze_gdb, "Step4c_Identified_Canals_Tributaries", clip_wh, 32650, ["Area_km2", "Xi"])
    s6_lb_wh = load_clipped_features(yangtze_gdb, "Step6_Raw_Left_Bank", clip_wh, 32650)
    s6_rb_wh = load_clipped_features(yangtze_gdb, "Step6_Raw_Right_Bank", clip_wh, 32650)
    d8_lb_wh = load_clipped_features(yangtze_gdb, "Diff8_Severed_Confluence_Loops_LB", clip_wh, 32650, ["Length_km", "Mouth_m", "Xi", "Eta"])
    d8_rb_wh = load_clipped_features(yangtze_gdb, "Diff8_Severed_Confluence_Loops_RB", clip_wh, 32650, ["Length_km", "Mouth_m", "Xi", "Eta"])
    s8_lb_wh = load_clipped_features(yangtze_gdb, "Step8_Pruned_Left_Bank", clip_wh, 32650)
    s8_rb_wh = load_clipped_features(yangtze_gdb, "Step8_Pruned_Right_Bank", clip_wh, 32650)
    cl_wh = load_clipped_features(yangtze_gdb, "Step9_Final_Smoothed_Centerline", clip_wh, 32650)

    plot_polys(ax1, s5_wh, facecolor="#dbeafe", edgecolor="#93c5fd", lw=0.6, alpha=0.65, zorder=1)
    plot_polys(ax1, d4_wh, facecolor="#fb7185", edgecolor="#be123c", lw=0.5, alpha=0.78, zorder=2)
    plot_polys(ax1, s4c_wh, facecolor="#99f6e4", edgecolor="#0f766e", lw=0.8, alpha=0.65, hatch="///", zorder=2)
    plot_lines(ax1, s6_lb_wh + s6_rb_wh, color="#64748b", lw=1.0, ls=":", zorder=4)
    plot_lines(ax1, d8_lb_wh + d8_rb_wh, color="#dc2626", lw=1.8, ls="-", zorder=6)
    plot_lines(ax1, s8_lb_wh, color="#1e3a8a", lw=2.0, ls="-", zorder=7)
    plot_lines(ax1, s8_rb_wh, color="#0284c7", lw=2.0, ls="-", zorder=7)
    plot_lines(ax1, cl_wh, color="#0f172a", lw=1.2, ls="--", zorder=8)

    set_utm_window(ax1, *w_wh, epsg=32650)
    add_utm_scalebar(ax1, 3.0, x_frac=0.05, y_frac=0.05)
    ax1.set_title("GOOD CASE — Yangtze Wuhan Clean Tributary Resection (114.16°–114.32°E)")

    d8_all_wh = [(a.get("Length_km", 0.0), a.get("Mouth_m", 0.0), a.get("Xi", 0.0), a.get("Eta", 0.0), g.centroid) for g, a in (d8_lb_wh + d8_rb_wh)]
    d8_all_wh.sort(reverse=True)
    if d8_all_wh:
        lk, mm, xi, et, ct = d8_all_wh[0]
        ax1.annotate(
            f"Severed Tributary Loop\nL={lk:.1f} km | Mouth={mm:.0f} m\nξ={xi:.3f}, η={et:.3f}",
            xy=(ct.x / 1000.0, ct.y / 1000.0),
            xytext=(ct.x / 1000.0 - 4.8, ct.y / 1000.0 + 3.0),
            fontsize=7.5,
            fontweight="bold",
            color="#7f1d1d",
            bbox=dict(boxstyle="round,pad=0.3", fc="#fef2f2", ec="#dc2626", lw=1.0),
            arrowprops=dict(arrowstyle="-|>", color="#dc2626", lw=1.4),
            zorder=20,
        )
    add_callout_box(
        ax1,
        f"Wuhan Confluence Window:\n"
        f"• Diff 4 Lateral Stubs: {len(d4_wh)}\n"
        f"• Step 4c Canals/Tribs: {len(s4c_wh)}\n"
        f"• Diff 8 Severed Loops: {len(d8_lb_wh)} LB + {len(d8_rb_wh)} RB\n"
        f"• Step 8 clean chord bridges mouth cleanly",
        loc="lower right",
    )

    # Right: Ucayali oxbow & macro-paleochannel edge case (-74.85..-74.74, -6.06..-5.96)
    w_uc = (-74.85, -6.06, -74.74, -5.96)
    clip_uc = win_3857(*w_uc)
    s5_uc = load_clipped_features(ucayali_gdb, "Step5_Pruned_Channel_Envelope", clip_uc, 32718)
    d4_uc = load_clipped_features(ucayali_gdb, "Diff4_Pruned_Lateral_Stubs", clip_uc, 32718, ["Area_km2"])
    s4c_uc = load_clipped_features(ucayali_gdb, "Step4c_Identified_Canals_Tributaries", clip_uc, 32718, ["Area_km2", "Xi"])
    s6_lb_uc = load_clipped_features(ucayali_gdb, "Step6_Raw_Left_Bank", clip_uc, 32718)
    s6_rb_uc = load_clipped_features(ucayali_gdb, "Step6_Raw_Right_Bank", clip_uc, 32718)
    d8_lb_uc = load_clipped_features(ucayali_gdb, "Diff8_Severed_Confluence_Loops_LB", clip_uc, 32718, ["Length_km", "Mouth_m", "Xi", "Eta"])
    d8_rb_uc = load_clipped_features(ucayali_gdb, "Diff8_Severed_Confluence_Loops_RB", clip_uc, 32718, ["Length_km", "Mouth_m", "Xi", "Eta"])
    d6_lb_uc = load_clipped_features(ucayali_gdb, "Diff6_Snipped_Hairpin_Macro_Loops_LB", clip_uc, 32718, ["Length_m", "Type"])
    d6_rb_uc = load_clipped_features(ucayali_gdb, "Diff6_Snipped_Hairpin_Macro_Loops_RB", clip_uc, 32718, ["Length_m", "Type"])
    s8_lb_uc = load_clipped_features(ucayali_gdb, "Step8_Pruned_Left_Bank", clip_uc, 32718)
    s8_rb_uc = load_clipped_features(ucayali_gdb, "Step8_Pruned_Right_Bank", clip_uc, 32718)
    cl_uc = load_clipped_features(ucayali_gdb, "Step9_Final_Smoothed_Centerline", clip_uc, 32718)

    plot_polys(ax2, s5_uc, facecolor="#dbeafe", edgecolor="#93c5fd", lw=0.6, alpha=0.65, zorder=1)
    plot_polys(ax2, d4_uc, facecolor="#fb7185", edgecolor="#be123c", lw=0.5, alpha=0.78, zorder=2)
    plot_polys(ax2, s4c_uc, facecolor="#99f6e4", edgecolor="#0f766e", lw=0.8, alpha=0.65, hatch="///", zorder=2)
    plot_lines(ax2, s6_lb_uc + s6_rb_uc, color="#64748b", lw=1.0, ls=":", zorder=4)
    plot_lines(ax2, d8_lb_uc + d8_rb_uc, color="#dc2626", lw=1.7, ls="-", zorder=6)
    plot_lines(ax2, d6_lb_uc + d6_rb_uc, color="#9333ea", lw=2.1, ls="-", zorder=7)
    plot_lines(ax2, s8_lb_uc, color="#1e3a8a", lw=2.0, ls="-", zorder=8)
    plot_lines(ax2, s8_rb_uc, color="#0284c7", lw=2.0, ls="-", zorder=8)
    plot_lines(ax2, cl_uc, color="#0f172a", lw=1.2, ls="--", zorder=9)

    set_utm_window(ax2, *w_uc, epsg=32718)
    add_utm_scalebar(ax2, 2.0, x_frac=0.05, y_frac=0.05)
    ax2.set_title("EDGE CASE — Ucayali Tight Meander & Macro-Paleochannel Snipping (-74.85° to -74.74°W)")

    d6_all_uc = [(float(a.get("Length_m") or 0.0), str(a.get("Type") or ""), g.centroid) for g, a in (d6_lb_uc + d6_rb_uc)]
    d6_all_uc.sort(reverse=True)
    if d6_all_uc:
        lm, tp, ct = d6_all_uc[0]
        ax2.annotate(
            f"Diff 6: {tp}\nSnipped {lm/1000:.2f} km loop",
            xy=(ct.x / 1000.0, ct.y / 1000.0),
            xytext=(ct.x / 1000.0 - 4.0, ct.y / 1000.0 - 2.6),
            fontsize=7.5,
            fontweight="bold",
            color="#581c87",
            bbox=dict(boxstyle="round,pad=0.3", fc="#faf5ff", ec="#9333ea", lw=1.0),
            arrowprops=dict(arrowstyle="-|>", color="#9333ea", lw=1.4),
            zorder=20,
        )
    add_callout_box(
        ax2,
        f"Ucayali Meander/Oxbow Window:\n"
        f"• Diff 4 Lateral Stubs: {len(d4_uc)}\n"
        f"• Diff 8 Confluence Loops: {len(d8_lb_uc)} LB + {len(d8_rb_uc)} RB\n"
        f"• Diff 6 Hairpin/Macro Loops: {len(d6_lb_uc)} LB + {len(d6_rb_uc)} RB\n"
        f"• Tension: severing oxbow vs preserving tight bend",
        loc="upper left",
    )

    h = [
        mpatches.Patch(fc="#dbeafe", ec="#93c5fd", label="Step 5: Pruned Channel Envelope"),
        mpatches.Patch(fc="#fb7185", ec="#be123c", label="Diff 4: Pruned Lateral Stubs"),
        mpatches.Patch(fc="#99f6e4", ec="#0f766e", hatch="///", label="Step 4c: Identified Canals / Tributaries"),
        Line2D([0], [0], color="#64748b", lw=1.2, ls=":", label="Step 6: Raw Medial-Axis Banks"),
        Line2D([0], [0], color="#dc2626", lw=1.8, label="Diff 8: Severed Confluence Loops (LB/RB)"),
        Line2D([0], [0], color="#9333ea", lw=2.0, label="Diff 6: Snipped Hairpin / Macro-Paleochannel"),
        Line2D([0], [0], color="#1e3a8a", lw=2.0, label="Step 8: Pruned Left Bank (Right = Sky Blue)"),
        Line2D([0], [0], color="#0f172a", lw=1.2, ls="--", label="Step 9: Final Centerline"),
    ]
    fig.legend(handles=h, loc="lower center", ncol=4, fontsize=7.5, framealpha=0.94, bbox_to_anchor=(0.5, -0.02))

    fig.suptitle("Empirical Case Study 3 — Steps 5–8: Tributary Resection (Good) vs. Oxbow/Macro-Loop Snipping (Edge)", fontsize=12, fontweight="bold", y=0.98)
    out_path = OUT_FIG_DIR / "audit_fig03_step5_step6_step8_loop_pruning.png"
    fig.savefig(out_path, bbox_inches="tight", dpi=300)
    plt.close(fig)
    return {
        "wuhan_diff4": len(d4_wh),
        "wuhan_step4c": len(s4c_wh),
        "wuhan_diff8_lb": len(d8_lb_wh),
        "wuhan_diff8_rb": len(d8_rb_wh),
        "wuhan_top_diff8_km": round(d8_all_wh[0][0], 2) if d8_all_wh else 0.0,
        "wuhan_top_diff8_mouth_m": round(d8_all_wh[0][1], 1) if d8_all_wh else 0.0,
        "ucayali_diff4": len(d4_uc),
        "ucayali_diff8_total": len(d8_lb_uc) + len(d8_rb_uc),
        "ucayali_diff6_total": len(d6_lb_uc) + len(d6_rb_uc),
        "ucayali_top_diff6_m": round(d6_all_uc[0][0], 1) if d6_all_uc else 0.0,
        "ucayali_top_diff6_type": d6_all_uc[0][1] if d6_all_uc else "",
    }


# ---------------------------------------------------------------------------
# Figure 4: Step 9 Wet-Edge Alignment (Good Ucayali vs Bad/Challenging Brahmaputra)
# ---------------------------------------------------------------------------
def build_fig04(
    ucayali_gdb: Path,
    brahma_ng_gdb: Path,
    brahma_ge_gdb: Path,
    wet_stats: Dict[str, Dict[str, Dict[str, float]]],
) -> Dict[str, Any]:
    fig = plt.figure(figsize=(15.5, 9.6), dpi=300)
    gs = fig.add_gridspec(2, 2, hspace=0.28, wspace=0.20)
    ax1 = fig.add_subplot(gs[0, 0])
    ax2 = fig.add_subplot(gs[0, 1])
    ax3 = fig.add_subplot(gs[1, 0])
    ax4 = fig.add_subplot(gs[1, 1])

    # Panel A (Good): Ucayali Pucallpa/Contamana clean reach (-75.20..-75.09, -6.97..-6.84)
    w_uc = (-75.20, -6.97, -75.09, -6.84)
    clip_uc = win_3857(*w_uc)
    s2_uc = load_clipped_features(ucayali_gdb, "Step2_Reach_Span_Filtered", clip_uc, 32718)
    lb_uc = load_clipped_features(ucayali_gdb, "Step9_Final_Smoothed_LB", clip_uc, 32718)
    rb_uc = load_clipped_features(ucayali_gdb, "Step9_Final_Smoothed_RB", clip_uc, 32718)
    cl_uc = load_clipped_features(ucayali_gdb, "Step9_Final_Smoothed_Centerline", clip_uc, 32718)

    plot_polys(ax1, s2_uc, facecolor="#93c5fd", edgecolor="#2563eb", lw=0.45, alpha=0.80, zorder=2)
    plot_lines(ax1, lb_uc, color="#dc2626", lw=1.9, zorder=5)
    plot_lines(ax1, rb_uc, color="#0f766e", lw=1.9, zorder=5)
    plot_lines(ax1, cl_uc, color="#0f172a", lw=1.1, ls="--", zorder=6)
    set_utm_window(ax1, *w_uc, epsg=32718)
    add_utm_scalebar(ax1, 2.0, x_frac=0.05, y_frac=0.05)
    ax1.set_title("GOOD CASE — Ucayali Wet-Edge Snapping (-75.20° to -75.09°W)")
    us = wet_stats["Ucayali_NoGEE"]
    add_callout_box(
        ax1,
        f"Full Ucayali (True Ground UTM):\n"
        f"• LB P50 = {us['LB']['gnd_p50_m']:.2f} m | P90 = {us['LB']['gnd_p90_m']:.2f} m ({us['LB']['gnd_pct_le_50m']:.1f}% <= 50 m)\n"
        f"• RB P50 = {us['RB']['gnd_p50_m']:.2f} m | P90 = {us['RB']['gnd_p90_m']:.2f} m ({us['RB']['gnd_pct_le_50m']:.1f}% <= 50 m)\n"
        f"• Single-thread banks hug Step 2 water pixels tightly",
        loc="upper left",
        fc="#f0fdf4",
        ec="#15803d",
    )

    # Panel B (Challenging): Brahmaputra Goalpara emergent sandbar / paleochannel chord (90.84..91.05E, 26.06..26.17N)
    w_bg = (90.84, 26.06, 91.05, 26.17)
    clip_bg = win_3857(*w_bg)
    s2_bg_ng = load_clipped_features(brahma_ng_gdb, "Step2_Reach_Span_Filtered", clip_bg, 32646)
    lb_bg_ng = load_clipped_features(brahma_ng_gdb, "Step9_Final_Smoothed_LB", clip_bg, 32646)
    rb_bg_ng = load_clipped_features(brahma_ng_gdb, "Step9_Final_Smoothed_RB", clip_bg, 32646)
    lb_bg_ge = load_clipped_features(brahma_ge_gdb, "Step9_Final_Smoothed_LB", clip_bg, 32646)
    d6_bg_ng = load_clipped_features(brahma_ng_gdb, "Diff6_Snipped_Hairpin_Macro_Loops_LB", clip_bg, 32646, ["Length_m", "Type"])

    plot_polys(ax2, s2_bg_ng, facecolor="#93c5fd", edgecolor="#2563eb", lw=0.4, alpha=0.78, zorder=2)
    plot_lines(ax2, d6_bg_ng, color="#9333ea", lw=1.4, ls=":", zorder=4)
    plot_lines(ax2, lb_bg_ng, color="#dc2626", lw=2.0, zorder=6)
    plot_lines(ax2, lb_bg_ge, color="#f59e0b", lw=1.6, ls="--", zorder=7)
    plot_lines(ax2, rb_bg_ng, color="#0f766e", lw=1.8, zorder=5)
    set_utm_window(ax2, *w_bg, epsg=32646)
    add_utm_scalebar(ax2, 3.0, x_frac=0.05, y_frac=0.05)
    ax2.set_title("CHALLENGING CASE — Brahmaputra Goalpara Emergent Sandbar Chord (90.84°–91.05°E)")

    tf46 = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:32646", always_xy=True)
    wx, wy = tf46.transform(90.9274, 26.1284)
    ax2.annotate(
        "Worst Wet-Edge Offset\n3,115.6 m (NoGEE) / 3,165.9 m (GEE)\n(31.1 km Diff 6 chord across bar)",
        xy=(wx / 1000.0, wy / 1000.0),
        xytext=(wx / 1000.0 - 5.5, wy / 1000.0 - 3.6),
        fontsize=7.4,
        fontweight="bold",
        color="#7f1d1d",
        bbox=dict(boxstyle="round,pad=0.3", fc="#fef2f2", ec="#dc2626", lw=1.0),
        arrowprops=dict(arrowstyle="-|>", color="#dc2626", lw=1.4),
        zorder=20,
    )
    add_callout_box(
        ax2,
        "Why Wet-Edge Offset Spikes Here:\n"
        "• Macro-paleochannel pruner snips 31.06 km side-chute\n"
        "• Straightened Step 9 chord crosses dry bar/floodplain,\n"
        "  leaving LB 3.12 km away from active Step 2 water.",
        loc="upper left",
    )

    # Panel C (Bad / Divergence): Bangladesh Jamuna NoGEE vs GEE 6.09 km LB split (89.64..89.84E, 24.96..25.11N)
    w_jm = (89.64, 24.96, 89.84, 25.11)
    clip_jm = win_3857(*w_jm)
    s2_jm_ng = load_clipped_features(brahma_ng_gdb, "Step2_Reach_Span_Filtered", clip_jm, 32645)
    s2_jm_ge = load_clipped_features(brahma_ge_gdb, "Step2_Reach_Span_Filtered", clip_jm, 32645)
    lb_jm_ng = load_clipped_features(brahma_ng_gdb, "Step9_Final_Smoothed_LB", clip_jm, 32645)
    lb_jm_ge = load_clipped_features(brahma_ge_gdb, "Step9_Final_Smoothed_LB", clip_jm, 32645)
    rb_jm_ng = load_clipped_features(brahma_ng_gdb, "Step9_Final_Smoothed_RB", clip_jm, 32645)

    plot_polys(ax3, s2_jm_ng, facecolor="#93c5fd", edgecolor="#2563eb", lw=0.35, alpha=0.65, zorder=2)
    plot_polys(ax3, s2_jm_ge, facecolor="none", edgecolor="#f59e0b", lw=0.45, alpha=0.7, zorder=3)
    plot_lines(ax3, lb_jm_ng, color="#dc2626", lw=2.2, zorder=6)
    plot_lines(ax3, lb_jm_ge, color="#d97706", lw=2.2, ls="--", zorder=7)
    plot_lines(ax3, rb_jm_ng, color="#0f766e", lw=1.8, zorder=5)
    set_utm_window(ax3, *w_jm, epsg=32645)
    add_utm_scalebar(ax3, 3.0, x_frac=0.05, y_frac=0.05)
    ax3.set_title("BAD / DIVERGENCE CASE — Jamuna NoGEE vs. GEE Braid Split (89.64°–89.84°E)")

    tf45 = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:32645", always_xy=True)
    dx_ng, dy_ng = tf45.transform(89.7241, 25.0395)
    # Find nearest point on GEE LB in UTM 45N
    gee_u45 = lb_jm_ge[0][0]
    from shapely.geometry import Point as ShpPoint
    from shapely.ops import nearest_points
    p_ng = ShpPoint(dx_ng, dy_ng)
    _, p_ge = nearest_points(p_ng, gee_u45)
    div_m = float(p_ng.distance(p_ge))
    ax3.plot([p_ng.x / 1000.0, p_ge.x / 1000.0], [p_ng.y / 1000.0, p_ge.y / 1000.0], color="#0f172a", lw=2.0, ls="-.", zorder=15)
    ax3.scatter([p_ng.x / 1000.0, p_ge.x / 1000.0], [p_ng.y / 1000.0, p_ge.y / 1000.0], c=["#dc2626", "#d97706"], s=35, zorder=16)
    ax3.annotate(
        f"Max Track Divergence\n{div_m:,.1f} m (UTM 45N)\nNoGEE = outer eastern braid\nGEE = inner mainstem edge",
        xy=((p_ng.x + p_ge.x) / 2000.0, (p_ng.y + p_ge.y) / 2000.0),
        xytext=((p_ng.x + p_ge.x) / 2000.0 - 6.0, (p_ng.y + p_ge.y) / 2000.0 - 4.0),
        fontsize=7.4,
        fontweight="bold",
        color="#0f172a",
        bbox=dict(boxstyle="round,pad=0.3", fc="#fffbeb", ec="#d97706", lw=1.0),
        arrowprops=dict(arrowstyle="-|>", color="#0f172a", lw=1.3),
        zorder=20,
    )

    h_lines = [
        mpatches.Patch(fc="#93c5fd", ec="#2563eb", label="Step 2 Active Water (NoGEE)"),
        Line2D([0], [0], color="#dc2626", lw=2.0, label="Step 9 Left Bank (NoGEE)"),
        Line2D([0], [0], color="#d97706", lw=2.0, ls="--", label="Step 9 Left Bank (GEE)"),
        Line2D([0], [0], color="#0f766e", lw=1.8, label="Step 9 Right Bank (NoGEE)"),
        Line2D([0], [0], color="#9333ea", lw=1.4, ls=":", label="Diff 6 Snipped Macro-Paleochannel"),
    ]
    ax3.legend(handles=h_lines, loc="lower right", fontsize=6.9, framealpha=0.94)

    # Panel D: Quantitative Wet-Edge Alignment Comparison across 4 GDBs
    tracks = ["Ucayali_NoGEE", "Yangtze_NoGEE", "Brahmaputra_NoGEE", "Brahmaputra_GEE"]
    labels = ["Ucayali\n(NoGEE)", "Yangtze\n(NoGEE)", "Brahmaputra\n(NoGEE)", "Brahmaputra\n(GEE)"]
    x = np.arange(len(tracks))
    w = 0.24
    lb_p50 = [wet_stats[t]["LB"]["gnd_p50_m"] for t in tracks]
    lb_p90 = [wet_stats[t]["LB"]["gnd_p90_m"] for t in tracks]
    rb_p90 = [wet_stats[t]["RB"]["gnd_p90_m"] for t in tracks]
    pct50 = [0.5 * (wet_stats[t]["LB"]["gnd_pct_le_50m"] + wet_stats[t]["RB"]["gnd_pct_le_50m"]) for t in tracks]

    b1 = ax4.bar(x - w, lb_p50, width=w, color="#10b981", edgecolor="#065f46", label="LB P50 Ground Offset (m)")
    b2 = ax4.bar(x, lb_p90, width=w, color="#f59e0b", edgecolor="#92400e", label="LB P90 Ground Offset (m)")
    b3 = ax4.bar(x + w, rb_p90, width=w, color="#ef4444", edgecolor="#991b1b", label="RB P90 Ground Offset (m)")
    for bars in (b1, b2, b3):
        for bar in bars:
            hval = bar.get_height()
            ax4.text(bar.get_x() + bar.get_width() / 2.0, hval + 3.0, f"{hval:.1f}", ha="center", va="bottom", fontsize=7.0, fontweight="bold")

    ax4_r = ax4.twinx()
    ax4_r.plot(x, pct50, color="#1d4ed8", marker="o", lw=2.2, ms=6.5, label="Mean % Vertices <= 50 m")
    for xi, pv in zip(x, pct50):
        ax4_r.text(xi, pv + 2.0, f"{pv:.1f}%", ha="center", va="bottom", fontsize=7.8, fontweight="bold", color="#1e3a8a")
    ax4_r.set_ylim(55, 114)
    ax4_r.set_ylabel("Vertices Within 50 m of Step 2 Water (%)", color="#1e3a8a")

    ax4.set_xticks(x)
    ax4.set_xticklabels(labels, fontsize=8.3, fontweight="bold")
    ax4.set_ylim(0, max(lb_p90 + rb_p90) * 1.42)
    ax4.set_ylabel("True Ground Wet-Edge Offset (m)")
    ax4.set_title("Cross-River Wet-Edge Quantiles (True Ground m, cos φ Corrected)")
    l1, lb1 = ax4.get_legend_handles_labels()
    l2, lb2 = ax4_r.get_legend_handles_labels()
    ax4.legend(l1 + l2, lb1 + lb2, loc="upper right", ncol=2, fontsize=6.7, framealpha=0.94)

    fig.suptitle("Empirical Case Study 4 — Step 9: Wet-Edge Snapping Fidelity vs. Mega-Braid Offsets & NoGEE/GEE Divergence", fontsize=12, fontweight="bold", y=0.98)
    out_path = OUT_FIG_DIR / "audit_fig04_step9_wet_edge_good_vs_bad.png"
    fig.savefig(out_path, bbox_inches="tight", dpi=300)
    plt.close(fig)
    return {"jamuna_div_utm45n_m": round(div_m, 2)}


# ---------------------------------------------------------------------------
# Figure 5: Parts 2-3 on sample_data/ Yamuna (2013-2022 -> 2050)
# ---------------------------------------------------------------------------
def build_fig05() -> Dict[str, Any]:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        pipe = RiverPipeline(tmp, output_format="gpkg")
        res = pipe.run_post_extraction_suite(
            left_bank=str(REPO_ROOT / "sample_data" / "left_bank.shp"),
            right_bank=str(REPO_ROOT / "sample_data" / "right_bank.shp"),
            date_field="DSAS_date",
            transect_spacing=100.0,
            forecast_horizons="2026;2030;2035;2040;2050",
            model_family="Gradient Boosting (HistGBR)",
        )
        ds = ogr.Open(pipe.default_container)

        # Read baseline, transects, forecast banklines & corridors
        feat_base = ds.GetLayerByName("baseline").GetNextFeature()
        base_g = wkb.loads(bytes(feat_base.GetGeometryRef().ExportToWkb()))

        lyr_t = ds.GetLayerByName("river_change_statistics")
        t_records: List[Dict[str, Any]] = []
        for f in lyr_t:
            g = wkb.loads(bytes(f.GetGeometryRef().ExportToWkb()))
            t_records.append(
                {
                    "TransectID": int(f.GetField("TransectID")),
                    "geom": g,
                    "cx": g.centroid.x,
                    "cy": g.centroid.y,
                    "Rc_W": float(f.GetField("Hickin_Rc_W") or 0.0),
                    "Mig_m": float(f.GetField("Migration_2013_2022_m") or 0.0),
                    "W_curr": float(f.GetField("W_curr_m") or 0.0),
                    "Hazard": str(f.GetField("Stability_Hazard_2013_2022") or ""),
                    "Regime": str(f.GetField("Fluvial_Regime_2013_2022") or ""),
                }
            )
        df_t = pd.DataFrame(t_records).sort_values("TransectID").reset_index(drop=True)
        df_t["step_dist_m"] = np.sqrt(df_t["cx"].diff() ** 2 + df_t["cy"].diff() ** 2)

        fc_banks: Dict[Tuple[int, str], Any] = {}
        lyr_fb = ds.GetLayerByName("Forecast_Banklines")
        for f in lyr_fb:
            fc_banks[(int(f.GetField("Year")), str(f.GetField("Bank_Side")))] = wkb.loads(
                bytes(f.GetGeometryRef().ExportToWkb())
            )

        fc_corr: Dict[int, Tuple[Any, float]] = {}
        lyr_fc = ds.GetLayerByName("Forecast_Uncertainty_Corridors")
        for f in lyr_fc:
            if "Cumulative" not in str(f.GetField("Hazard_Zone")):
                fc_corr[int(f.GetField("Year"))] = (
                    wkb.loads(bytes(f.GetGeometryRef().ExportToWkb())),
                    float(f.GetField("Buffer_m")),
                )

        # Read 2013 & 2022 historical banks
        def load_hist(shp_path: Path) -> Dict[str, Any]:
            ds_s = ogr.Open(str(shp_path))
            lyr_s = ds_s.GetLayer(0)
            out_h = {}
            for f in lyr_s:
                out_h[str(f.GetField("DSAS_date"))] = wkb.loads(bytes(f.GetGeometryRef().ExportToWkb()))
            ds_s = None
            return out_h

        hist_l = load_hist(REPO_ROOT / "sample_data" / "left_bank.shp")
        hist_r = load_hist(REPO_ROOT / "sample_data" / "right_bank.shp")
        bench_df = res["forecast"].benchmark_df.copy()

        # Summary horizon stats
        lyr_sp = ds.GetLayerByName("Summary_Stats_Forecast_Projections")
        proj_rows = []
        fnames = [lyr_sp.GetLayerDefn().GetFieldDefn(i).GetName() for i in range(lyr_sp.GetLayerDefn().GetFieldCount())]
        for f in lyr_sp:
            proj_rows.append({fn: f.GetField(fn) for fn in fnames})
        df_proj = pd.DataFrame(proj_rows)

        ds = None
        gc.collect()

    # Build 2x2 figure
    fig = plt.figure(figsize=(15.5, 9.6), dpi=300)
    gs = fig.add_gridspec(2, 2, hspace=0.30, wspace=0.22)
    ax1 = fig.add_subplot(gs[0, 0])
    ax2 = fig.add_subplot(gs[0, 1])
    ax3 = fig.add_subplot(gs[1, 0])
    ax4 = fig.add_subplot(gs[1, 1])

    # Bend window around TransectID 155..205 (cx ~710.0..713.3 km, cy ~3210.0..3213.1 km)
    b_xmin, b_xmax = 710.0, 713.3
    b_ymin, b_ymax = 3210.0, 3213.1
    b_clip = box(b_xmin * 1000.0, b_ymin * 1000.0, b_xmax * 1000.0, b_ymax * 1000.0)

    # Panel A: Non-crossing transects + greedy pruning ray fan gap
    for yr_key, col, ls in [("26/11/2013", "#94a3b8", ":"), ("15/10/2022", "#1d4ed8", "-")]:
        for ln in iter_lines(hist_l[yr_key].intersection(b_clip)):
            xy = np.asarray(ln.coords)[:, :2] / 1000.0
            ax1.plot(xy[:, 0], xy[:, 1], color=col, lw=1.6, ls=ls, zorder=4)
        for ln in iter_lines(hist_r[yr_key].intersection(b_clip)):
            xy = np.asarray(ln.coords)[:, :2] / 1000.0
            ax1.plot(xy[:, 0], xy[:, 1], color=col, lw=1.6, ls=ls, zorder=4)
    for ln in iter_lines(base_g.intersection(b_clip)):
        xy = np.asarray(ln.coords)[:, :2] / 1000.0
        ax1.plot(xy[:, 0], xy[:, 1], color="#0f172a", lw=1.5, ls="-.", zorder=5)

    haz_cols = {"Critical Hazard": "#dc2626", "High Hazard": "#f97316", "Moderate Hazard": "#38bdf8"}
    sub_t = df_t[(df_t["cx"] / 1000.0 >= b_xmin) & (df_t["cx"] / 1000.0 <= b_xmax) & (df_t["cy"] / 1000.0 >= b_ymin) & (df_t["cy"] / 1000.0 <= b_ymax)]
    for _, row in sub_t.iterrows():
        for ln in iter_lines(row["geom"]):
            xy = np.asarray(ln.coords)[:, :2] / 1000.0
            ax1.plot(xy[:, 0], xy[:, 1], color=haz_cols.get(row["Hazard"], "#64748b"), lw=0.85, alpha=0.85, zorder=3)

    # Highlight Transect 174 gap and Transect 196 tight Rc/W=0.39
    r174 = df_t[df_t["TransectID"] == 174].iloc[0]
    r196 = df_t[df_t["TransectID"] == 196].iloc[0]
    ax1.annotate(
        f"Greedy Pruning Gap\nTID 174: step={r174['step_dist_m']:.1f} m\n(vs 100 m nominal)",
        xy=(r174["cx"] / 1000.0, r174["cy"] / 1000.0),
        xytext=(710.15, 3211.15),
        fontsize=7.3,
        fontweight="bold",
        color="#7c2d12",
        bbox=dict(boxstyle="round,pad=0.25", fc="#fff7ed", ec="#ea580c", lw=0.9),
        arrowprops=dict(arrowstyle="-|>", color="#ea580c", lw=1.2),
        zorder=20,
    )
    ax1.annotate(
        f"Tight Bend Retardation\nTID 196: Rc/W = {r196['Rc_W']:.2f}\n({r196['Hazard']})",
        xy=(r196["cx"] / 1000.0, r196["cy"] / 1000.0),
        xytext=(711.85, 3210.22),
        fontsize=7.3,
        fontweight="bold",
        color="#7f1d1d",
        bbox=dict(boxstyle="round,pad=0.25", fc="#fef2f2", ec="#dc2626", lw=0.9),
        arrowprops=dict(arrowstyle="-|>", color="#dc2626", lw=1.2),
        zorder=20,
    )
    ax1.set_xlim(b_xmin, b_xmax)
    ax1.set_ylim(b_ymin, b_ymax)
    ax1.set_aspect("equal", adjustable="box")
    ax1.set_xlabel("UTM Zone 43N Easting (km)")
    ax1.set_ylabel("Northing (km)")
    ax1.set_title("EDGE CASE — Part 2 Non-Crossing Transects on Tight Bend (TID 155–205)")
    add_utm_scalebar(ax1, 0.5, x_frac=0.05, y_frac=0.05)
    h_p1 = [
        Line2D([0], [0], color="#94a3b8", lw=1.6, ls=":", label="2013 Observed Banks"),
        Line2D([0], [0], color="#1d4ed8", lw=1.6, label="2022 Observed Banks"),
        Line2D([0], [0], color="#0f172a", lw=1.5, ls="-.", label="Baseline (Right Offset)"),
        Line2D([0], [0], color="#dc2626", lw=1.4, label="Critical Hazard Transect (41/442)"),
        Line2D([0], [0], color="#f97316", lw=1.4, label="High Hazard Transect (196/442)"),
        Line2D([0], [0], color="#38bdf8", lw=1.4, label="Moderate Hazard Transect (205/442)"),
    ]
    ax1.legend(handles=h_p1, loc="upper right", fontsize=6.8, framealpha=0.92)

    # Panel B: Along-reach Hickin-Nanson Rc/W & Migration trace across all 442 transects
    tid_arr = df_t["TransectID"].to_numpy()
    rcw_arr = np.clip(df_t["Rc_W"].to_numpy(), 0.2, 25.0)
    mig_abs = np.abs(df_t["Mig_m"].to_numpy())
    ax2.axhspan(2.0, 3.0, color="#fef08a", alpha=0.55, label="Hickin–Nanson Peak Erosion Band (Rc/W = 2–3)")
    ax2.axhline(1.0, color="#dc2626", lw=1.0, ls="--", label="Tight Bend Retardation Threshold (Rc/W < 1)")
    ax2.plot(tid_arr, rcw_arr, color="#0284c7", lw=1.1, alpha=0.85, label="Local Curvature Ratio Rc/W (clipped 25)")
    c_haz = [haz_cols.get(h, "#64748b") for h in df_t["Hazard"]]
    ax2.scatter(tid_arr, rcw_arr, c=c_haz, s=11, zorder=5)
    ax2_r = ax2.twinx()
    ax2_r.plot(tid_arr, mig_abs, color="#7c3aed", lw=0.95, alpha=0.65, label="|Centerline Migration 2013–2022| (m)")
    ax2_r.set_ylabel("Absolute 9-yr Centerline Migration (m)", color="#5b21b6")
    ax2_r.set_ylim(0, max(mig_abs) * 1.18)
    ax2.set_ylim(0, 26)
    ax2.set_xlabel("Transect ID (Upstream -> Downstream, 1 to 442)")
    ax2.set_ylabel("Hickin–Nanson Ratio Rc / W")
    ax2.set_title("GOOD / INSIGHT — Along-Reach Hickin–Nanson Rc/W & Stability Hazard (442 Transects)")
    l1, lb1 = ax2.get_legend_handles_labels()
    l2, lb2 = ax2_r.get_legend_handles_labels()
    ax2.legend(l1 + l2, lb1 + lb2, loc="upper right", fontsize=6.7, framealpha=0.92)

    # Panel C: Part 3 Forecast Banklines (2026, 2030/2050 saturated) + 95% CI Corridors on same bend
    for yr, col, al in [(2050, "#fed7aa", 0.55), (2026, "#dbeafe", 0.65)]:
        cg, buf_m = fc_corr[yr]
        clipped_cg = cg.intersection(b_clip)
        for p in iter_polys(clipped_cg):
            ptch = poly_to_mpl_patch(p, facecolor=col, edgecolor="#ea580c" if yr == 2050 else "#3b82f6", lw=0.8, alpha=al, zorder=1)
            if ptch is not None:
                ax3.add_patch(ptch)
    for ln in iter_lines(hist_l["15/10/2022"].intersection(b_clip)) + iter_lines(hist_r["15/10/2022"].intersection(b_clip)):
        xy = np.asarray(ln.coords)[:, :2] / 1000.0
        ax3.plot(xy[:, 0], xy[:, 1], color="#1e293b", lw=1.7, zorder=4)
    for side in ["Left", "Right"]:
        for ln in iter_lines(fc_banks[(2026, side)].intersection(b_clip)):
            xy = np.asarray(ln.coords)[:, :2] / 1000.0
            ax3.plot(xy[:, 0], xy[:, 1], color="#0284c7", lw=1.7, ls="--", zorder=5)
        for ln in iter_lines(fc_banks[(2050, side)].intersection(b_clip)):
            xy = np.asarray(ln.coords)[:, :2] / 1000.0
            ax3.plot(xy[:, 0], xy[:, 1], color="#dc2626", lw=1.9, ls="-", zorder=6)

    ax3.set_xlim(b_xmin, b_xmax)
    ax3.set_ylim(b_ymin, b_ymax)
    ax3.set_aspect("equal", adjustable="box")
    ax3.set_xlabel("UTM Zone 43N Easting (km)")
    ax3.set_ylabel("Northing (km)")
    ax3.set_title("EDGE / LIMITATION — Part 3 Coupled Forecasts & 95% CI Corridors (2026–2050)")
    add_utm_scalebar(ax3, 0.5, x_frac=0.05, y_frac=0.05)
    add_callout_box(
        ax3,
        f"Two Empirical Limitations Exposed:\n"
        f"1) HistGBR Horizon Saturation:\n"
        f"   dt_train <= 9 yr -> 2030, 2035, 2040, 2050\n"
        f"   predict identical LB (63.05 km, 17.61 km²);\n"
        f"   only CI buffer grows (396.1 -> 514.9 m cap).\n"
        f"2) 1D Ray Fanning on Curved Bends:\n"
        f"   LB jumps +6.82 km (56.23 -> 63.05 km).",
        loc="upper right",
        fc="#fffbeb",
        ec="#d97706",
    )
    h_p3 = [
        Line2D([0], [0], color="#1e293b", lw=1.7, label="2022 Observed Banks"),
        Line2D([0], [0], color="#0284c7", lw=1.7, ls="--", label="2026 Forecast Banks (56.23 / 55.35 km)"),
        Line2D([0], [0], color="#dc2626", lw=1.9, label="2030=2035=2040=2050 Banks (63.05 / 61.56 km)"),
        mpatches.Patch(fc="#fed7aa", ec="#ea580c", alpha=0.6, label="2050 95% CI Corridor (Buffer = 514.9 m)"),
    ]
    ax3.legend(handles=h_p3, loc="lower left", bbox_to_anchor=(0.0, 0.13), fontsize=6.8, framealpha=0.92)

    # Panel D: 6-model holdout benchmark on 4-epoch Yamuna
    short_names = [
        m.replace("Persistence (Velocity Extrapolation)", "Persistence")
        .replace("Gradient Boosting (HistGBR)", "HistGBR")
        .replace("Kinematic Kalman Filter (KF)", "Kalman Filter")
        .replace("Multi-Layer Perceptron (MLP)", "MLP")
        .replace("Ridge Regression", "Ridge")
        .replace("Random Forest", "Random Forest")
        for m in bench_df["Model"]
    ]
    x4 = np.arange(len(short_names))
    w4 = 0.36
    c_r2 = bench_df["Centerline_R2"].to_numpy()
    w_r2 = bench_df["Width_R2"].to_numpy()
    b_c = ax4.bar(x4 - w4 / 2, c_r2, width=w4, color="#2563eb", edgecolor="#1e3a8a", label="Centerline R²")
    b_w = ax4.bar(x4 + w4 / 2, w_r2, width=w4, color="#ef4444", edgecolor="#991b1b", label="Width R² (All Negative!)")
    ax4.axhline(0.0, color="#0f172a", lw=1.0)
    for bar in b_c:
        v = bar.get_height()
        ax4.text(bar.get_x() + bar.get_width() / 2.0, v + (0.06 if v >= 0 else -0.18), f"{v:.2f}", ha="center", fontsize=7.1, fontweight="bold", color="#1e3a8a")
    for bar in b_w:
        v = bar.get_height()
        ax4.text(bar.get_x() + bar.get_width() / 2.0, v - 0.18, f"{v:.2f}", ha="center", fontsize=7.1, fontweight="bold", color="#991b1b")
    ax4.set_xticks(x4)
    ax4.set_xticklabels(short_names, rotation=15, ha="right", fontsize=8.0, fontweight="bold")
    ax4.set_ylim(-3.15, 1.38)
    ax4.set_ylabel("Out-of-Sample Holdout R² (2019 -> 2022)")
    ax4.set_title("GOOD vs. BAD — 6-Model Benchmark on Short 4-Epoch Yamuna Series")
    ax4.legend(loc="upper right", ncol=2, fontsize=7.4, framealpha=0.94)
    add_callout_box(
        ax4,
        "Short-Time-Series Insight (4 Epochs = 2 Train Intervals):\n"
        "• Centerline position generalizes (Ridge R²=0.755, HistGBR R²=0.672, Hausdorff=551.6 m).\n"
        "• Channel width (Width R² = -1.76 to -2.01) fails under 1-interval holdout -> needs >=6 epochs.",
        loc="lower left",
    )

    fig.suptitle("Empirical Case Study 5 — Parts 2–3 (Sample Yamuna 2013–2022 -> 2050): Transects, Regimes & Forecasting Limits", fontsize=12, fontweight="bold", y=0.98)
    out_path = OUT_FIG_DIR / "audit_fig05_part2_part3_transects_regimes_forecast.png"
    fig.savefig(out_path, bbox_inches="tight", dpi=300)
    plt.close(fig)

    return {
        "n_transects": int(len(df_t)),
        "hazard_counts": df_t["Hazard"].value_counts().to_dict(),
        "step_dist_max_m": round(float(df_t["step_dist_m"].max()), 2),
        "rcw_min": round(float(df_t[df_t["Rc_W"] > 0]["Rc_W"].min()), 3),
        "rcw_median": round(float(df_t["Rc_W"].median()), 2),
        "benchmark": bench_df.to_dict(orient="records"),
        "forecast_projections": df_proj.to_dict(orient="records"),
    }


def main() -> None:
    OUT_FIG_DIR.mkdir(parents=True, exist_ok=True)
    gdbs = {
        "Brahmaputra_NoGEE": REPO_ROOT / "outputs" / "brahmaputra_jamuna" / "2022" / "Brahmaputra_2022_NoGEE.gdb",
        "Brahmaputra_GEE": REPO_ROOT / "outputs" / "brahmaputra_jamuna" / "2022" / "Brahmaputra_2022_GEE.gdb",
        "Yangtze_NoGEE": REPO_ROOT / "outputs" / "yangtze" / "2022" / "Yangtze_2022_NoGEE.gdb",
        "Ucayali_NoGEE": REPO_ROOT / "outputs" / "ucayali" / "2022" / "Ucayali_2022_NoGEE.gdb",
    }

    print("[1/5] Collecting 24-layer FileGDB summaries...", flush=True)
    summaries = {k: collect_gdb_summary(p) for k, p in gdbs.items()}

    print("[2/5] Computing true-ground Step 9 wet-edge quantiles...", flush=True)
    wet_stats = {k: compute_wet_edge_quantiles(p) for k, p in gdbs.items()}

    print("[3/5] Generating Fig 01 (Steps 1-2) & Fig 02 (Steps 3-4)...", flush=True)
    f1_stats = build_fig01(gdbs["Yangtze_NoGEE"], summaries["Yangtze_NoGEE"])
    f2_stats = build_fig02(gdbs["Brahmaputra_NoGEE"], gdbs["Yangtze_NoGEE"])

    print("[4/5] Generating Fig 03 (Steps 5-8) & Fig 04 (Step 9)...", flush=True)
    f3_stats = build_fig03(gdbs["Yangtze_NoGEE"], gdbs["Ucayali_NoGEE"])
    f4_stats = build_fig04(gdbs["Ucayali_NoGEE"], gdbs["Brahmaputra_NoGEE"], gdbs["Brahmaputra_GEE"], wet_stats)

    print("[5/5] Running Part 2 -> Part 3 on sample_data/ Yamuna and generating Fig 05...", flush=True)
    f5_stats = build_fig05()

    audit_payload = {
        "gdb_summaries": summaries,
        "wet_edge_quantiles": wet_stats,
        "fig01": f1_stats,
        "fig02": f2_stats,
        "fig03": f3_stats,
        "fig04": f4_stats,
        "fig05": f5_stats,
    }
    print("=== EMPIRICAL_AUDIT_JSON_START ===")
    print(json.dumps(audit_payload, indent=2, default=str))
    print("=== EMPIRICAL_AUDIT_JSON_END ===")

    for fn in sorted(OUT_FIG_DIR.glob("audit_fig*.png")):
        print(f"FILE {fn.name}: {fn.stat().st_size:,} bytes")


if __name__ == "__main__":
    main()
