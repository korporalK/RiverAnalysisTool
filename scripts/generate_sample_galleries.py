# -*- coding: utf-8 -*-
"""
generate_sample_galleries.py

Generates 4x5 thumbnail galleries showing the top 20 by area for:
1. Candidate ARTIFICIAL features (canals, linear drains, borrow pits)
2. UNCERTAIN features (off-corridor oxbows, wetland depressions, floodplain ponds)

Each thumbnail overlays the feature on real high-resolution satellite imagery,
annotated with OID, Area (ha), Width (m), Straightness, and Fired Proofs.
Outputs saved to outputs/figures/ and mirrored to artifact directory.
"""

import os
import sys
import csv
import shutil
import math
import arcpy
import pyproj
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from PIL import Image
from shapely.geometry import shape, Polygon, MultiPolygon, box

from tile_basemap import get_basemap_extent, to_webmercator, to_wgs84

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GDB_PATH = os.path.join(REPO_ROOT, "Ganga.gdb")
OUT_DIR = os.path.join(REPO_ROOT, "outputs", "figures")
os.makedirs(OUT_DIR, exist_ok=True)

ARTIFACT_DIR = r"C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\outputs\figures"
os.makedirs(ARTIFACT_DIR, exist_ok=True)

fc_s1 = os.path.join(GDB_PATH, "Ganga_2022_Stage1_Raw_Water_Polygons")

to_4326 = pyproj.Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True).transform

def load_top_features(csv_path, top_n=20):
    rows = []
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for r in reader:
            rows.append({
                "oid": int(r["Orig_Feature_ID"]),
                "area_ha": float(r["Area_ha"]),
                "mean_width": float(r["Mean_Width_m"]),
                "straightness": float(r["Straightness"]),
                "dist_belt": float(r["Dist_Active_Belt_m"]),
                "score": float(r["Score"]),
                "proofs": r["Proofs_Fired"],
                "reason": r["Reason_Code"]
            })
    rows.sort(key=lambda x: x["area_ha"], reverse=True)
    top = rows[:top_n]
    
    # Load geometries from fc_s1
    oids_set = set(x["oid"] for x in top)
    geom_map = {}
    with arcpy.da.SearchCursor(fc_s1, ["OBJECTID", "SHAPE@"]) as cur:
        for oid, shp in cur:
            if oid in oids_set:
                geom_map[oid] = shape(shp.__geo_interface__)
                
    for r in top:
        r["geom"] = geom_map.get(r["oid"], None)
        
    return [r for r in top if r["geom"] is not None]

def render_gallery(features, title, fill_color, border_color, out_filename):
    print(f"\nRendering gallery: {title} ({len(features)} items)...")
    fig, axes = plt.subplots(4, 5, figsize=(22, 18), dpi=180)
    axes = axes.flatten()
    
    for idx, (ax, f) in enumerate(zip(axes, features)):
        g = f["geom"]
        minx, miny, maxx, maxy = g.bounds
        cx, cy = (minx + maxx) / 2.0, (miny + maxy) / 2.0
        span = max(maxx - minx, maxy - miny)
        r = max(span * 0.9, 400.0)
        
        # Basemap
        bg_img, bg_extent = get_basemap_extent(cx - r, cy - r, cx + r, cy + r, zoom=14)
        ax.imshow(bg_img, extent=bg_extent, zorder=1)
        
        # Plot Polygon
        geoms = g.geoms if hasattr(g, "geoms") else [g]
        for part in geoms:
            if isinstance(part, Polygon):
                coords = np.array(part.exterior.coords)
                ax.fill(coords[:,0], coords[:,1], color=fill_color, alpha=0.55, zorder=5)
                ax.plot(coords[:,0], coords[:,1], color=border_color, linewidth=2.0, zorder=6)
                
        lon, lat = to_4326(cx, cy)
        ax.set_title(f"#{idx+1} | OID {f['oid']} ({f['area_ha']:.1f} ha)\nW={f['mean_width']:.0f}m | Str={f['straightness']:.2f}\n{lon:.4f}°E, {lat:.4f}°N",
                     fontsize=8.5, weight="bold")
        
        # Label proofs
        proof_text = f["proofs"] if f["proofs"] and f["proofs"] != "None" else f["reason"]
        ax.text(0.5, 0.04, proof_text[:32], transform=ax.transAxes,
                fontsize=7.5, weight="bold", color="white", ha="center",
                bbox=dict(boxstyle="round,pad=0.2", facecolor="black", alpha=0.75, edgecolor="none"), zorder=10)
        
        ax.set_xlim(cx - r, cx + r)
        ax.set_ylim(cy - r, cy + r)
        ax.set_xticks([])
        ax.set_yticks([])
        
    plt.suptitle(title, fontsize=15, weight="bold", y=0.99)
    plt.tight_layout()
    
    out_file = os.path.join(OUT_DIR, out_filename)
    plt.savefig(out_file, bbox_inches="tight", dpi=180)
    plt.close(fig)
    
    # Mirror to artifact directory
    artifact_copy = os.path.join(ARTIFACT_DIR, out_filename)
    shutil.copyfile(out_file, artifact_copy)
    
    print(f"  Successfully saved: {out_file}")
    return out_file

def main():
    art_csv = os.path.join(REPO_ROOT, "scripts", "exported_artificial_features.csv")
    unc_csv = os.path.join(REPO_ROOT, "scripts", "exported_uncertain_features.csv")
    
    art_top = load_top_features(art_csv, 20)
    unc_top = load_top_features(unc_csv, 20)
    
    render_gallery(art_top, "Top 20 Candidate ARTIFICIAL Features by Area (Overlaid on Sentinel-2 / Imagery Basemap)",
                   fill_color="#E0115F", border_color="#FFD700", out_filename="top_artificial_features_gallery.png")
                   
    render_gallery(unc_top, "Top 20 Ambiguous UNCERTAIN Features by Area (Overlaid on Sentinel-2 / Imagery Basemap)",
                   fill_color="#FFA500", border_color="#00FFFF", out_filename="top_uncertain_features_gallery.png")

if __name__ == "__main__":
    main()
