# -*- coding: utf-8 -*-
"""
generate_phase2_overlay_plots.py

Generates before vs after overlay comparison plots for the 5 user screenshot spots:
1. Chunar / Mirzapur
2. Mokama / Barh
3. Sirsa / Prayagraj
4. Patna / Raghopur
5. Zamania / Ghazipur
"""

import os
import sys
import math
import arcpy
import pyproj
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from shapely.geometry import shape, Polygon, MultiPolygon, LineString, box
from shapely.ops import unary_union

def generate_overlays():
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ganga_gdb = os.path.join(repo_root, "Ganga.gdb")
    scratch_dir = os.path.join(repo_root, "scratch")
    os.makedirs(scratch_dir, exist_ok=True)
    
    fc_s1 = os.path.join(ganga_gdb, "Ganga_2022_Stage1_Raw_Water_Polygons")
    fc_diag = os.path.join(ganga_gdb, "Diagnostic_2022_Removed_Water_Features")
    fc_classified = os.path.join(ganga_gdb, "Ganga_2022_Classified_Water_Features")
    fc_lb = os.path.join(ganga_gdb, "Annual_Left_Banks")
    fc_rb = os.path.join(ganga_gdb, "Annual_Right_Banks")
    
    # Spots with center coordinates (lon, lat) in WGS84 and zoom radius (m)
    spots = [
        ("Spot1_Chunar_Mirzapur", 82.2478, 25.2200, 8000.0, "Spot 1: Chunar / Mirzapur (Flank Channels Recovered)"),
        ("Spot2_Mokama_Barh", 85.7364, 25.5308, 12000.0, "Spot 2: Mokama / Barh (388.8 ha South Channel Recovered)"),
        ("Spot3_Sirsa_Prayagraj", 81.9639, 25.3186, 7000.0, "Spot 3: Sirsa / Prayagraj (31.7 ha Meander Channel Recovered)"),
        ("Spot4_Patna_Raghopur", 85.3411, 25.5728, 10000.0, "Spot 4: Patna / Raghopur (17.0 ha North Braid Recovered)"),
        ("Spot5_Zamania_Ghazipur", 83.1528, 25.4797, 8000.0, "Spot 5: Zamania / Ghazipur (33.0 ha South Meander Loop Recovered)")
    ]
    
    to_3857 = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform
    to_4326 = pyproj.Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True).transform
    
    # Load banklines (OID 2 = 2022-10-15)
    with arcpy.da.SearchCursor(fc_lb, ["OBJECTID", "SHAPE@"]) as cur:
        for oid, shp in cur:
            if oid == 2:
                legacy_lb = shape(shp.__geo_interface__)
    with arcpy.da.SearchCursor(fc_rb, ["OBJECTID", "SHAPE@"]) as cur:
        for oid, shp in cur:
            if oid == 2:
                legacy_rb = shape(shp.__geo_interface__)
                
    for spot_key, lon, lat, radius_m, title in spots:
        cx, cy = to_3857(lon, lat)
        b_box = box(cx - radius_m, cy - radius_m, cx + radius_m, cy + radius_m)
        
        # Read S1 raw water in box
        s1_geoms = []
        with arcpy.da.SearchCursor(fc_s1, ["SHAPE@"]) as cur:
            for row in cur:
                g = shape(row[0].__geo_interface__)
                if g.intersects(b_box):
                    s1_geoms.append(g.intersection(b_box))
                    
        # Read legacy removed features in box
        legacy_dropped = []
        with arcpy.da.SearchCursor(fc_diag, ["Orig_Feature_ID", "Area_ha", "REASON_CODE", "SHAPE@"]) as cur:
            for oid, a, reason, shp in cur:
                g = shape(shp.__geo_interface__)
                if g.intersects(b_box):
                    legacy_dropped.append((oid, a, reason, g.intersection(b_box)))
                    
        # Read new classified features in box
        new_kept = []
        new_pruned = []
        new_uncertain = []
        with arcpy.da.SearchCursor(fc_classified, ["Orig_Feature_ID", "CLASS", "SCORE", "SHAPE@"]) as cur:
            for oid, c, score, shp in cur:
                g = shape(shp.__geo_interface__)
                if g.intersects(b_box):
                    g_sub = g.intersection(b_box)
                    if c == "MAIN_RIVER":
                        new_kept.append((oid, score, g_sub))
                    elif c == "ARTIFICIAL":
                        new_pruned.append((oid, score, g_sub))
                    else:
                        new_uncertain.append((oid, score, g_sub))
                        
        # Plot side-by-side comparison
        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(18, 9), dpi=150)
        
        # LEFT: Before (Legacy)
        ax1.set_title(f"BEFORE: Legacy Pruning\n(Wrongly Dropped Water in Magenta)", fontsize=13, weight="bold", color="#800020")
        for g in s1_geoms:
            if isinstance(g, Polygon):
                coords = np.array(g.exterior.coords)
                ax1.fill(coords[:,0], coords[:,1], color="#206095", alpha=0.4, label="Stage 1 Raw Water" if "Stage 1" not in ax1.get_legend_handles_labels()[1] else "")
            elif isinstance(g, MultiPolygon):
                for part in g.geoms:
                    coords = np.array(part.exterior.coords)
                    ax1.fill(coords[:,0], coords[:,1], color="#206095", alpha=0.4)
                    
        for oid, a, reason, g in legacy_dropped:
            if isinstance(g, Polygon):
                coords = np.array(g.exterior.coords)
                ax1.fill(coords[:,0], coords[:,1], color="#E0115F", alpha=0.85, label="Wrongly Pruned" if "Wrongly Pruned" not in ax1.get_legend_handles_labels()[1] else "")
                if a >= 5.0:
                    ax1.text(g.centroid.x, g.centroid.y, f"OID {oid}\n{a:.1f} ha", fontsize=8, weight="bold", color="yellow", ha="center")
            elif isinstance(g, MultiPolygon):
                for part in g.geoms:
                    coords = np.array(part.exterior.coords)
                    ax1.fill(coords[:,0], coords[:,1], color="#E0115F", alpha=0.85)
                    
        # Plot banklines
        if legacy_lb.intersects(b_box):
            lb_sub = legacy_lb.intersection(b_box)
            lines = [lb_sub] if isinstance(lb_sub, LineString) else lb_sub.geoms
            for l in lines:
                ax1.plot(*l.xy, color="lime", linewidth=2.0, label="Annual Left Bank" if "Annual Left Bank" not in ax1.get_legend_handles_labels()[1] else "")
        if legacy_rb.intersects(b_box):
            rb_sub = legacy_rb.intersection(b_box)
            lines = [rb_sub] if isinstance(rb_sub, LineString) else rb_sub.geoms
            for l in lines:
                ax1.plot(*l.xy, color="red", linewidth=2.0, label="Annual Right Bank" if "Annual Right Bank" not in ax1.get_legend_handles_labels()[1] else "")
                
        ax1.set_xlim(cx - radius_m, cx + radius_m)
        ax1.set_ylim(cy - radius_m, cy + radius_m)
        ax1.set_aspect("equal")
        ax1.legend(loc="upper right", fontsize=9)
        ax1.grid(True, linestyle="--", alpha=0.5)
        
        # RIGHT: After (Phase 2 Scored Fluvial Classifier)
        ax2.set_title(f"AFTER: Phase 2 Scored Classifier\n(MAIN_RIVER Kept in Cyan, Recovered Fluvial Water)", fontsize=13, weight="bold", color="#005A36")
        for oid, score, g in new_kept:
            if isinstance(g, Polygon):
                coords = np.array(g.exterior.coords)
                ax2.fill(coords[:,0], coords[:,1], color="#00A877", alpha=0.75, label="MAIN_RIVER (Kept)" if "MAIN_RIVER" not in ax2.get_legend_handles_labels()[1] else "")
            elif isinstance(g, MultiPolygon):
                for part in g.geoms:
                    coords = np.array(part.exterior.coords)
                    ax2.fill(coords[:,0], coords[:,1], color="#00A877", alpha=0.75)
                    
        for oid, score, g in new_uncertain:
            if isinstance(g, Polygon):
                coords = np.array(g.exterior.coords)
                ax2.fill(coords[:,0], coords[:,1], color="#FFB81C", alpha=0.85, label="UNCERTAIN (Kept/Flagged)" if "UNCERTAIN" not in ax2.get_legend_handles_labels()[1] else "")
            elif isinstance(g, MultiPolygon):
                for part in g.geoms:
                    coords = np.array(part.exterior.coords)
                    ax2.fill(coords[:,0], coords[:,1], color="#FFB81C", alpha=0.85)
                    
        for oid, score, g in new_pruned:
            if isinstance(g, Polygon):
                coords = np.array(g.exterior.coords)
                ax2.fill(coords[:,0], coords[:,1], color="#990000", alpha=0.85, label="ARTIFICIAL (Pruned)" if "ARTIFICIAL" not in ax2.get_legend_handles_labels()[1] else "")
            elif isinstance(g, MultiPolygon):
                for part in g.geoms:
                    coords = np.array(part.exterior.coords)
                    ax2.fill(coords[:,0], coords[:,1], color="#990000", alpha=0.85)
                    
        ax2.set_xlim(cx - radius_m, cx + radius_m)
        ax2.set_ylim(cy - radius_m, cy + radius_m)
        ax2.set_aspect("equal")
        ax2.legend(loc="upper right", fontsize=9)
        ax2.grid(True, linestyle="--", alpha=0.5)
        
        plt.suptitle(title, fontsize=15, weight="bold")
        out_png = os.path.join(scratch_dir, f"{spot_key}_before_vs_after.png")
        plt.savefig(out_png, bbox_inches="tight", dpi=150)
        plt.close(fig)
        print(f"Generated comparison plot: {out_png}")
        
    print("All 5 before/after comparison plots generated successfully.")

if __name__ == "__main__":
    generate_overlays()
