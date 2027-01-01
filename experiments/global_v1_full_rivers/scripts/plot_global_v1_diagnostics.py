#!/usr/bin/env python3
"""Publication-ready 300-DPI diagnostic figures for global_v1_full_rivers."""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import matplotlib.lines as mlines
import numpy as np
import pyproj
from shapely.ops import substring, transform as shp_transform, unary_union
from shapely.strtree import STRtree

REPO_ROOT = Path(__file__).resolve().parents[3]
EXP_ROOT = REPO_ROOT / "experiments" / "global_v1_full_rivers"
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


def _plot_scorecard(summary_csv: Path, out_png: Path) -> None:
    rows = list(csv.DictReader(open(summary_csv, encoding="utf-8")))
    if not rows:
        return
    rows.sort(key=lambda r: float(r["river0_sword_w_p50_m"] or 0.0))

    names = [r["river_id"].title() for r in rows]
    sw = [float(r["river0_sword_w_p50_m"] or 0.0) for r in rows]
    s2 = [float(r["river0_step2_w_p50_m"] or 0.0) for r in rows]
    bf = [float(r.get("river0_wetted_w_p50_m") or r.get("river0_bankfull_w_p50_m") or 0.0) for r in rows]
    s2_err = [float(r["river0_step2_rel_err_pct"] or 0.0) for r in rows]
    bf_err = [float(r.get("river0_wetted_rel_err_pct") or r.get("river0_bankfull_rel_err_pct") or 0.0) for r in rows]
    cov = [float(r["longitudinal_cov_pct"] or 0.0) for r in rows]

    x = np.arange(len(names))
    w = 0.26

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(15, 5.8), dpi=300)

    ax1.bar(x - w, sw, width=w, color="#2b2d42", label="SWORD v17c (P50)")
    ax1.bar(x, s2, width=w, color="#0096c7", label="Step 2 Open-Water (P50)")
    ax1.bar(x + w, bf, width=w, color="#f77f00", label="Wetted Envelope LB-RB (P50)")
    ax1.set_xticks(x)
    ax1.set_xticklabels(names, rotation=25, ha="right")
    ax1.set_ylabel("Median Channel Width (m)")
    ax1.set_title("A. Covered River Widths (lakeflag = 0)")
    ax1.grid(axis="y", alpha=0.25)
    ax1.legend(frameon=True, fontsize=8.5)

    ax2_cov = ax2.twinx()
    b1 = ax2.bar(x - 0.18, s2_err, width=0.34, color="#0096c7", label="Step 2 Open-Water Rel Err (%)")
    b2 = ax2.bar(x + 0.18, bf_err, width=0.34, color="#f77f00", label="Wetted Envelope Rel Err (%)")
    l1 = ax2_cov.plot(x, cov, color="#2a9d8f", marker="o", lw=2.2, label="Longitudinal Coverage (%)")
    ax2.set_xticks(x)
    ax2.set_xticklabels(names, rotation=25, ha="right")
    ax2.set_ylabel("Median Relative Width Error (%)")
    ax2_cov.set_ylabel("Longitudinal Coverage (%)", color="#2a9d8f")
    ax2_cov.set_ylim(0, 108)
    ax2.set_title("B. Width Error vs Longitudinal Coverage")
    ax2.grid(axis="y", alpha=0.25)
    handles = [b1, b2, l1[0]]
    labels = [h.get_label() for h in handles]
    ax2.legend(handles, labels, loc="upper left", frameon=True, fontsize=8.5)

    fig.suptitle("Global Version 1 (20 m) — SWORD v17c Cross-Continent Scorecard", fontsize=13, fontweight="bold")
    fig.tight_layout()
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png, dpi=300)
    plt.close(fig)


def _plot_geom(ax, geom, **kwargs):
    if geom is None or geom.is_empty:
        return
    if geom.geom_type == "Polygon":
        xs, ys = geom.exterior.xy
        ax.fill(xs, ys, **kwargs)
    elif geom.geom_type == "MultiPolygon":
        for pg in geom.geoms:
            xs, ys = pg.exterior.xy
            ax.fill(xs, ys, **kwargs)
    elif geom.geom_type == "LineString":
        xs, ys = geom.xy
        ax.plot(xs, ys, **kwargs)
    elif geom.geom_type == "MultiLineString":
        for ln in geom.geoms:
            xs, ys = ln.xy
            ax.plot(xs, ys, **kwargs)


def _plot_archetype_zooms(manifest_path: Path, out_png: Path) -> None:
    from river_analysis.io import read_vector

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    archetypes: List[Tuple[str, float, float, str]] = [
        ("danube", 950.0, 1000.0, "Danube 950-1000 km (Alluvial Match 6.3%)"),
        ("ganga", 1750.0, 1800.0, "Ganga 1750-1800 km (Braided Barbelt 2.06x)"),
        ("amazon", 2500.0, 2550.0, "Amazon 2500-2550 km (Anabranching Mainstem)"),
        ("nile", 1450.0, 1500.0, "Nile 1450-1500 km (Alluvial Match 9.9%)"),
        ("loire", 0.0, 50.0, "Loire 0-50 km (Headwater Truncation)"),
        ("mississippi", 0.0, 50.0, "Mississippi 0-50 km (Headwater Truncation)"),
        ("murray", 950.0, 1000.0, "Murray 950-1000 km (Semi-Arid Dry Gap)"),
        ("brahmaputra", 1930.0, 1985.0, "Brahmaputra 1930-1985 km (Seam 2 Repaired, cross=0)"),
    ]

    fig, axes = plt.subplots(2, 4, figsize=(20, 10), dpi=300)
    for ax, (rid, s0, s1, title) in zip(axes.ravel(), archetypes):
        gpkg = REPO_ROOT / "outputs" / "global_v1" / rid / "2022" / f"{rid}_2022_v1.gpkg"
        if not gpkg.exists():
            legacy_gpkg = EXP_ROOT / "runs" / rid / "2022" / f"{rid}_2022_v1.gpkg"
            if legacy_gpkg.exists():
                gpkg = legacy_gpkg
        if not gpkg.exists():
            ax.set_title(f"{title} [pending]")
            ax.axis("off")
            continue
        lb_vl = read_vector(str(gpkg), layer="Annual_Left_Banks")
        rb = read_vector(str(gpkg), layer="Annual_Right_Banks").geometries[0]
        lb = lb_vl.geometries[0]
        env_polys = read_vector(str(gpkg), layer="Step5_Pruned_Channel_Envelope").geometries
        s2_polys = read_vector(str(gpkg), layer="Step2_Reach_Span_Filtered").geometries
        s1_polys = read_vector(str(gpkg), layer="Step1_Raw_Water_Polygons").geometries

        cl_wgs = unary_union(read_vector(str(REPO_ROOT / manifest["rivers"][rid]["centerline_geojson"]), target_crs="EPSG:4326").geometries)
        tf = pyproj.Transformer.from_crs("EPSG:4326", lb_vl.crs, always_xy=True).transform
        cl = shp_transform(tf, cl_wgs)
        sub = substring(cl, s0 * 1000.0, min(cl.length, s1 * 1000.0))
        minx, miny, maxx, maxy = sub.buffer(4500.0).bounds
        win = sub.buffer(6000.0)

        for tree, polys, kw in [
            (STRtree(s1_polys), s1_polys, dict(facecolor="#bde0fe", edgecolor="none", alpha=0.55, zorder=1)),
            (STRtree(s2_polys), s2_polys, dict(facecolor="#0077b6", edgecolor="none", alpha=0.70, zorder=2)),
            (STRtree(env_polys), env_polys, dict(facecolor="#ffd166", edgecolor="#b07d00", alpha=0.35, lw=0.8, zorder=3)),
        ]:
            if polys:
                for idx in tree.query(win):
                    _plot_geom(ax, polys[int(idx)], **kw)

        _plot_geom(ax, lb.intersection(win), color="#ef476f", lw=1.6, zorder=4)
        _plot_geom(ax, rb.intersection(win), color="#06d6a0", lw=1.6, zorder=4)
        _plot_geom(ax, sub, color="#111111", lw=1.1, ls="--", zorder=5)

        ax.set_xlim(minx, maxx)
        ax.set_ylim(miny, maxy)
        ax.set_aspect("equal", adjustable="box")
        ax.set_xticks([])
        ax.set_yticks([])
        ax.set_title(title, fontsize=9.5, fontweight="bold")

    legend_handles = [
        mpatches.Patch(facecolor="#bde0fe", alpha=0.6, label="Step 1 Raw Water"),
        mpatches.Patch(facecolor="#0077b6", alpha=0.75, label="Step 2 Active River"),
        mpatches.Patch(facecolor="#ffd166", edgecolor="#b07d00", alpha=0.45, label="Step 5 Channel Envelope"),
        mlines.Line2D([], [], color="#ef476f", lw=1.8, label="Left Bank"),
        mlines.Line2D([], [], color="#06d6a0", lw=1.8, label="Right Bank"),
        mlines.Line2D([], [], color="#111111", lw=1.2, ls="--", label="SWORD Centerline"),
    ]
    fig.legend(handles=legend_handles, loc="lower center", ncol=6, frameon=True, fontsize=9)
    fig.suptitle("Global Version 1 — Diagnostic 50 km Reach Archetypes", fontsize=13, fontweight="bold")
    fig.tight_layout(rect=[0, 0.04, 1, 0.96])
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png, dpi=300)
    plt.close(fig)


def main() -> int:
    summary_csv = EXP_ROOT / "analysis" / "global_v1_summary.csv"
    manifest_path = EXP_ROOT / "MANIFEST.json"
    fig_dir = EXP_ROOT / "figures"
    if summary_csv.exists():
        _plot_scorecard(summary_csv, fig_dir / "global_v1_sword_scorecard.png")
    _plot_archetype_zooms(manifest_path, fig_dir / "global_v1_archetype_zooms.png")
    print("[OK] Generated diagnostic figures in", fig_dir, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
