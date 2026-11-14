# -*- coding: utf-8 -*-
"""
generate_crosstab_overlays.py

Generates high-resolution satellite imagery overlay galleries for the Top 15 features in each off-diagonal cell:
1. top_recovered_features_gallery.png (Legacy REMOVED -> New Domain 1)
2. top_newly_excluded_features_gallery.png (Legacy RETAINED -> New Domain 0)
"""

import os, sys, json, shutil
import arcpy, pyproj
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
from matplotlib.lines import Line2D
from shapely import wkt
from shapely.geometry import Polygon, MultiPolygon
from tile_basemap import get_basemap_extent

REPO_ROOT = r'c:\Attic\Projects\Spatial\RiverAnalysisTool'
GDB_PATH = os.path.join(REPO_ROOT, "Ganga.gdb")
OUT_DIR = os.path.join(REPO_ROOT, "outputs", "figures")
os.makedirs(OUT_DIR, exist_ok=True)
ARTIFACT_DIR = r"C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\outputs\figures"
os.makedirs(ARTIFACT_DIR, exist_ok=True)

raw_fc = os.path.join(GDB_PATH, "Ganga_2022_Stage1_Raw_Water_Polygons")

def generate_gallery(json_path, out_name, title_prefix, color, label_text):
    with open(json_path, 'r') as f:
        items = json.load(f)[:15]
        
    fig, axes = plt.subplots(5, 3, figsize=(24, 32), dpi=130)
    axes = axes.flatten()
    
    for idx, item in enumerate(items):
        ax = axes[idx]
        toid = item['oid']
        
        with arcpy.da.SearchCursor(raw_fc, ['OBJECTID', 'SHAPE@WKT'], f'OBJECTID = {toid}') as cur:
            p_raw = wkt.loads(next(cur)[1])
        if isinstance(p_raw, MultiPolygon):
            p_raw = max(p_raw.geoms, key=lambda g: g.area)
            
        minx, miny, maxx, maxy = p_raw.bounds
        pad = max(800.0, max(maxx - minx, maxy - miny) * 0.35)
        ext_wm = (minx - pad, miny - pad, maxx + pad, maxy + pad)
        
        img, (img_minx, img_miny, img_maxx, img_maxy) = get_basemap_extent(*ext_wm, zoom=14)
        ax.imshow(img, extent=(img_minx, img_maxx, img_miny, img_maxy), origin="upper")
        
        xp, yp = p_raw.exterior.xy
        ax.fill(xp, yp, color=color, alpha=0.55)
        ax.plot(xp, yp, color='yellow' if color != 'yellow' else 'blue', linewidth=2.0)
        
        ax.set_xlim(img_minx, img_maxx)
        ax.set_ylim(img_miny, img_maxy)
        
        ax.set_title(f"Rank {idx+1}: OID {toid} ({item['class']})\nArea: {item['ground_area_ha']:.1f} ha ground ({item['area_3857_ha']:.1f} ha 3857)", fontsize=10, fontweight="bold", pad=4)
        
        leg_info = f"Legacy: {item.get('legacy_status', 'N/A')}\nNew Domain: {item.get('domain', 'N/A')}\nSub-Type: {item['sub_type']}"
        ax.text(0.03, 0.04, leg_info, transform=ax.transAxes, fontsize=8.5,
                bbox=dict(boxstyle="round,pad=0.3", facecolor="#ffffff", edgecolor="#333333", alpha=0.85),
                verticalalignment="bottom")
        ax.set_xticks([])
        ax.set_yticks([])
        
    legend_elements = [Patch(facecolor=color, edgecolor='black', alpha=0.6, label=label_text)]
    fig.legend(handles=legend_elements, loc="upper center", ncol=1, fontsize=13, framealpha=0.9, bbox_to_anchor=(0.5, 0.995))
    plt.tight_layout(rect=[0, 0, 1, 0.985])
    
    out_path = os.path.join(OUT_DIR, out_name)
    fig.savefig(out_path, dpi=130, bbox_inches="tight")
    plt.close(fig)
    shutil.copy2(out_path, os.path.join(ARTIFACT_DIR, out_name))
    print(f"Saved {out_path} and mirrored to artifacts!")

print("Generating Gallery 1: Top Recovered Water (Legacy Removed -> New Domain 1)...")
generate_gallery(
    'outputs/tables/top30_recovered_legacy_removed_new_domain1.json',
    'top_recovered_features_gallery.png',
    'Recovered Fluvial Channel',
    '#00ffff',
    'Recovered Fluvial Channel (Legacy Removed -> New Domain 1 [ACTIVE BANKLINE DOMAIN])'
)

print("Generating Gallery 2: Top Newly Excluded Water (Legacy Retained -> New Domain 0)...")
generate_gallery(
    'outputs/tables/top30_newly_excluded_legacy_retained_new_domain0.json',
    'top_newly_excluded_features_gallery.png',
    'Newly Excluded Defect Water',
    '#ff00ff',
    'Newly Excluded Non-Fluvial / Off-Corridor Water (Legacy Retained -> New Domain 0 [EXCLUDED])'
)
