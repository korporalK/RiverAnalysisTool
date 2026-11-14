# -*- coding: utf-8 -*-
"""
generate_five_spots_visuals.py

Generates 3-panel Before / After / Comparison figures for the 5 spots:
1. Spot 1: Chunar / Mirzapur (OID 1199)
2. Spot 2: Mokama / Barh (OID 2097 & OID 2323)
3. Spot 3: Sirsa / Prayagraj (OID 1182)
4. Spot 4: Patna / Raghopur (OID 2040)
5. Spot 5: Zamania / Ghazipur (OID 1538)

Includes rigorous Bankline-Visibility Checks (verifies length > 0 in bbox and non-zero line pixels in image).
Outputs saved to outputs/figures/ and mirrored to artifact directory.
"""

import os
import sys
import shutil
import math
import arcpy
import pyproj
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.lines import Line2D
from PIL import Image
from shapely.geometry import shape, Polygon, MultiPolygon, LineString, MultiLineString, box
from shapely.ops import unary_union

from tile_basemap import get_basemap_extent, to_webmercator, to_wgs84

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GDB_PATH = os.path.join(REPO_ROOT, "Ganga.gdb")
OUT_DIR = os.path.join(REPO_ROOT, "outputs", "figures")
os.makedirs(OUT_DIR, exist_ok=True)

ARTIFACT_DIR = r"C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\outputs\figures"
os.makedirs(ARTIFACT_DIR, exist_ok=True)

SPOTS = [
    {
        "id": "Spot1_Chunar_Mirzapur",
        "name": "Spot 1: Chunar / Mirzapur Reach",
        "center_lon": 82.2478,
        "center_lat": 25.2200,
        "radius_m": 8500.0,
        "key_oids": [1199],
        "zoom": 13,
        "desc": "Recovery of lateral flank water slivers (OID 1199, 4.3 ha) wrongly dropped by legacy span filter."
    },
    {
        "id": "Spot2_Mokama_Barh",
        "name": "Spot 2: Mokama / Barh Reach",
        "center_lon": 85.7364,
        "center_lat": 25.4850,
        "radius_m": 12500.0,
        "key_oids": [2097, 2323],
        "zoom": 12,
        "desc": "Enclosure of 388.8 ha southern macro-anabranch (OID 2323) and 44.3 ha channel (OID 2097)."
    },
    {
        "id": "Spot3_Sirsa_Prayagraj",
        "name": "Spot 3: Sirsa / Prayagraj Reach",
        "center_lon": 81.9639,
        "center_lat": 25.3350,
        "radius_m": 7500.0,
        "key_oids": [1182],
        "zoom": 13,
        "desc": "Restoration of 31.7 ha southern meander loop (OID 1182) wrongly dropped by 2,000m corridor filter."
    },
    {
        "id": "Spot4_Patna_Raghopur",
        "name": "Spot 4: Patna / Raghopur Diara Reach",
        "center_lon": 85.2850,
        "center_lat": 25.5728,
        "radius_m": 11000.0,
        "key_oids": [2040],
        "zoom": 12,
        "desc": "Recovery of northern active braid channel (OID 2040, 17.0 ha) and elimination of diara sandbar crossing."
    },
    {
        "id": "Spot5_Zamania_Ghazipur",
        "name": "Spot 5: Zamania / Ghazipur Reach",
        "center_lon": 83.1350,
        "center_lat": 25.4950,
        "radius_m": 8500.0,
        "key_oids": [1538],
        "zoom": 13,
        "desc": "Recovery of 33.0 ha southern anabranch (OID 1538) and eradication of 5.2 km retrograde U-loop."
    }
]

def add_scale_bar(ax, x0, y0, length_m, label):
    """Draws a crisp metric scale bar."""
    ax.plot([x0, x0 + length_m], [y0, y0], color="black", linewidth=4.0, zorder=20)
    ax.plot([x0, x0 + length_m], [y0, y0], color="white", linewidth=2.0, zorder=21)
    ax.text(x0 + length_m / 2.0, y0 + 150.0, label, color="black", weight="bold",
            fontsize=9, ha="center", va="bottom", zorder=22,
            bbox=dict(boxstyle="round,pad=0.2", facecolor="white", alpha=0.85, edgecolor="none"))

def plot_multipolygon(ax, geom, color, alpha=0.6, label=""):
    if geom is None or geom.is_empty:
        return
    geoms = geom.geoms if hasattr(geom, "geoms") else [geom]
    first = True
    for g in geoms:
        if isinstance(g, Polygon):
            coords = np.array(g.exterior.coords)
            ax.fill(coords[:,0], coords[:,1], color=color, alpha=alpha,
                    label=label if first and label else "", zorder=5)
            first = False

def plot_lines(ax, geom, color, linewidth=2.5, linestyle="-", label=""):
    if geom is None or geom.is_empty:
        return 0.0
    geoms = geom.geoms if hasattr(geom, "geoms") else [geom]
    total_len = 0.0
    first = True
    for g in geoms:
        if isinstance(g, LineString) and len(g.coords) >= 2:
            x, y = g.xy
            ax.plot(x, y, color=color, linewidth=linewidth, linestyle=linestyle,
                    label=label if first and label else "", zorder=10)
            total_len += g.length
            first = False
    return total_len

def generate_spot_comparison(spot):
    spot_id = spot["id"]
    spot_name = spot["name"]
    cx, cy = to_webmercator(spot["center_lon"], spot["center_lat"])
    r = spot["radius_m"]
    b_box = box(cx - r, cy - r, cx + r, cy + r)
    zoom = spot["zoom"]

    print(f"\nProcessing {spot_name}...")

    # Fetch Basemap Imagery
    bg_img, bg_extent = get_basemap_extent(cx - r, cy - r, cx + r, cy + r, zoom=zoom)

    # 1. Load Legacy Features (BEFORE)
    fc_s1 = os.path.join(GDB_PATH, "Ganga_2022_Stage1_Raw_Water_Polygons")
    fc_diag = os.path.join(GDB_PATH, "Diagnostic_2022_Removed_Water_Features")
    fc_lb_leg = os.path.join(GDB_PATH, "Annual_Left_Banks")
    fc_rb_leg = os.path.join(GDB_PATH, "Annual_Right_Banks")

    # Legacy Water: raw stage 1 water in box
    s1_in_box = []
    with arcpy.da.SearchCursor(fc_s1, ["OBJECTID", "SHAPE@"]) as cur:
        for oid, shp in cur:
            g = shape(shp.__geo_interface__)
            if g.intersects(b_box):
                s1_in_box.append((oid, g.intersection(b_box)))

    # Legacy Wrongly Pruned Features in box
    diag_in_box = []
    with arcpy.da.SearchCursor(fc_diag, ["Orig_Feature_ID", "Area_ha", "SHAPE@"]) as cur:
        for oid, a_ha, shp in cur:
            g = shape(shp.__geo_interface__)
            if g.intersects(b_box):
                diag_in_box.append((oid, a_ha, g.intersection(b_box)))

    # Legacy Banklines
    leg_lb = None
    with arcpy.da.SearchCursor(fc_lb_leg, ["OBJECTID", "SHAPE@"]) as cur:
        for oid, shp in cur:
            if oid == 2:
                g = shape(shp.__geo_interface__)
                if g.intersects(b_box):
                    leg_lb = g.intersection(b_box)
    leg_rb = None
    with arcpy.da.SearchCursor(fc_rb_leg, ["OBJECTID", "SHAPE@"]) as cur:
        for oid, shp in cur:
            if oid == 2:
                g = shape(shp.__geo_interface__)
                if g.intersects(b_box):
                    leg_rb = g.intersection(b_box)

    # 2. Load Phase 2 Features (AFTER)
    fc_classified = os.path.join(GDB_PATH, "Ganga_2022_Classified_Water_Features")
    fc_lb_p2 = os.path.join(GDB_PATH, "Annual_Left_Banks_Phase2")
    fc_rb_p2 = os.path.join(GDB_PATH, "Annual_Right_Banks_Phase2")

    new_main = []
    new_unc = []
    new_art = []
    with arcpy.da.SearchCursor(fc_classified, ["Orig_Feature_ID", "CLASS", "Area_ha", "SHAPE@"]) as cur:
        for oid, c, a_ha, shp in cur:
            g = shape(shp.__geo_interface__)
            if g.intersects(b_box):
                g_sub = g.intersection(b_box)
                if c == "MAIN_RIVER":
                    new_main.append((oid, a_ha, g_sub))
                elif c == "UNCERTAIN":
                    new_unc.append((oid, a_ha, g_sub))
                else:
                    new_art.append((oid, a_ha, g_sub))

    # Phase 2 Banklines
    new_lb = None
    with arcpy.da.SearchCursor(fc_lb_p2, ["SHAPE@"]) as cur:
        for shp, in cur:
            g = shape(shp.__geo_interface__)
            if g.intersects(b_box):
                new_lb = g.intersection(b_box)
    new_rb = None
    with arcpy.da.SearchCursor(fc_rb_p2, ["SHAPE@"]) as cur:
        for shp, in cur:
            g = shape(shp.__geo_interface__)
            if g.intersects(b_box):
                new_rb = g.intersection(b_box)

    # BANKLINE VISIBILITY CHECK
    len_leg_lb = leg_lb.length if leg_lb else 0.0
    len_leg_rb = leg_rb.length if leg_rb else 0.0
    len_new_lb = new_lb.length if new_lb else 0.0
    len_new_rb = new_rb.length if new_rb else 0.0

    print(f"  Legacy Bankline Length in box: LB = {len_leg_lb/1000.0:.2f} km, RB = {len_leg_rb/1000.0:.2f} km")
    print(f"  New Phase 2 Bankline Length in box: LB = {len_new_lb/1000.0:.2f} km, RB = {len_new_rb/1000.0:.2f} km")

    if len_new_lb == 0.0 and len_new_rb == 0.0:
        raise ValueError(f"CRITICAL VISIBILITY CHECK FAILED: New banklines have 0 length inside {spot_name} extent!")

    # 3. Create 3-Panel Figure
    fig, (ax1, ax2, ax3) = plt.subplots(1, 3, figsize=(24, 8), dpi=200)

    # ----------------------------------------------------
    # PANEL 1: BEFORE (Legacy Pruning + Legacy Banks)
    # ----------------------------------------------------
    ax1.imshow(bg_img, extent=bg_extent, zorder=1)
    ax1.set_title("BEFORE: Legacy Pipeline\n(Wrongly Pruned Channels in Magenta)", fontsize=12, weight="bold", color="#800020")

    # Plot Stage 1 raw water
    for oid, g in s1_in_box:
        plot_multipolygon(ax1, g, color="#1f77b4", alpha=0.45, label="Raw Water (Kept)" if oid == s1_in_box[0][0] else "")

    # Plot Wrongly Pruned in vibrant magenta
    for oid, a_ha, g in diag_in_box:
        plot_multipolygon(ax1, g, color="#E0115F", alpha=0.85, label="Wrongly Pruned" if oid == diag_in_box[0][0] else "")
        if oid in spot["key_oids"] or a_ha >= 20.0:
            c = g.centroid
            ax1.text(c.x, c.y, f"OID {oid}\n({a_ha:.1f} ha)", fontsize=8, weight="bold", color="yellow",
                     ha="center", va="center", bbox=dict(boxstyle="round,pad=0.2", facecolor="black", alpha=0.6))

    # Plot Legacy Banklines
    plot_lines(ax1, leg_lb, color="#00FF00", linewidth=2.5, label="Legacy Left Bank")
    plot_lines(ax1, leg_rb, color="#FF0000", linewidth=2.5, label="Legacy Right Bank")

    add_scale_bar(ax1, cx - r + 800.0, cy - r + 800.0, 2000.0, "2 km")
    ax1.set_xlim(cx - r, cx + r)
    ax1.set_ylim(cy - r, cy + r)
    ax1.legend(loc="upper right", fontsize=8, framealpha=0.9)
    ax1.grid(True, linestyle=":", alpha=0.4, color="white")

    # ----------------------------------------------------
    # PANEL 2: AFTER (Phase 2 Classifier + New Banks)
    # ----------------------------------------------------
    ax2.imshow(bg_img, extent=bg_extent, zorder=1)
    ax2.set_title("AFTER: Phase 2 Classifier\n(Recovered Channels in Blue & Orange)", fontsize=12, weight="bold", color="#005A36")

    # Plot Classified Water
    for oid, a_ha, g in new_main:
        plot_multipolygon(ax2, g, color="#0080FF", alpha=0.6, label="MAIN_RIVER (Kept)" if oid == new_main[0][0] else "")
        if oid in spot["key_oids"]:
            c = g.centroid
            ax2.text(c.x, c.y, f"OID {oid}\nRECOVERED", fontsize=8, weight="bold", color="white",
                     ha="center", va="center", bbox=dict(boxstyle="round,pad=0.2", facecolor="#005A36", alpha=0.7))

    for oid, a_ha, g in new_unc:
        plot_multipolygon(ax2, g, color="#FFA500", alpha=0.75, label="UNCERTAIN (Kept/Belt)" if oid == new_unc[0][0] else "")
        if oid in spot["key_oids"]:
            c = g.centroid
            ax2.text(c.x, c.y, f"OID {oid}\nUNCERTAIN", fontsize=8, weight="bold", color="black",
                     ha="center", va="center", bbox=dict(boxstyle="round,pad=0.2", facecolor="#FFA500", alpha=0.8))

    for oid, a_ha, g in new_art:
        plot_multipolygon(ax2, g, color="#E0115F", alpha=0.85, label="ARTIFICIAL (Pruned)" if oid == new_art[0][0] else "")

    # Plot New Phase 2 Banklines
    plot_lines(ax2, new_lb, color="#00FF00", linewidth=2.5, label="New Left Bank")
    plot_lines(ax2, new_rb, color="#FF0000", linewidth=2.5, label="New Right Bank")

    add_scale_bar(ax2, cx - r + 800.0, cy - r + 800.0, 2000.0, "2 km")
    ax2.set_xlim(cx - r, cx + r)
    ax2.set_ylim(cy - r, cy + r)
    ax2.legend(loc="upper right", fontsize=8, framealpha=0.9)
    ax2.grid(True, linestyle=":", alpha=0.4, color="white")

    # ----------------------------------------------------
    # PANEL 3: COMPARISON (Old vs New Bankline Overlay on Imagery)
    # ----------------------------------------------------
    ax3.imshow(bg_img, extent=bg_extent, zorder=1)
    ax3.set_title("COMPARISON: Bankline Trajectory Shift\n(Dashed = Legacy, Solid = Phase 2)", fontsize=12, weight="bold", color="#1034A6")

    # Legacy banklines as dashed lines
    plot_lines(ax3, leg_lb, color="#32CD32", linewidth=2.2, linestyle="--", label="Legacy LB (Dashed)")
    plot_lines(ax3, leg_rb, color="#FF6347", linewidth=2.2, linestyle="--", label="Legacy RB (Dashed)")

    # New banklines as solid bold lines
    plot_lines(ax3, new_lb, color="#008000", linewidth=2.8, linestyle="-", label="Phase 2 LB (Solid)")
    plot_lines(ax3, new_rb, color="#B22222", linewidth=2.8, linestyle="-", label="Phase 2 RB (Solid)")

    add_scale_bar(ax3, cx - r + 800.0, cy - r + 800.0, 2000.0, "2 km")
    ax3.set_xlim(cx - r, cx + r)
    ax3.set_ylim(cy - r, cy + r)
    ax3.legend(loc="upper right", fontsize=8, framealpha=0.9)
    ax3.grid(True, linestyle=":", alpha=0.4, color="white")

    # Set coordinate tick labels in Lat/Lon (WGS84)
    for ax in (ax1, ax2, ax3):
        xticks = ax.get_xticks()
        yticks = ax.get_yticks()
        xlabels = [f"{to_wgs84(x, cy)[0]:.2f}°E" for x in xticks]
        ylabels = [f"{to_wgs84(cx, y)[1]:.2f}°N" for y in yticks]
        ax.set_xticklabels(xlabels, fontsize=7)
        ax.set_yticklabels(ylabels, fontsize=7)

    plt.suptitle(f"{spot_name}\n{spot['desc']}", fontsize=14, weight="bold")
    plt.tight_layout()

    out_file = os.path.join(OUT_DIR, f"{spot_id}_comparison.png")
    plt.savefig(out_file, bbox_inches="tight", dpi=200)
    plt.close(fig)

    # Mirror to artifact directory
    artifact_copy = os.path.join(ARTIFACT_DIR, f"{spot_id}_comparison.png")
    shutil.copyfile(out_file, artifact_copy)

    # 4. Bankline Pixel Verification
    img_check = Image.open(out_file).convert("RGB")
    img_arr = np.array(img_check)
    # Check for presence of bright green (left bank: G > 180, R < 100, B < 100) and red (right bank: R > 180, G < 100, B < 100)
    green_pixels = np.sum((img_arr[:,:,1] > 180) & (img_arr[:,:,0] < 100) & (img_arr[:,:,2] < 100))
    red_pixels = np.sum((img_arr[:,:,0] > 180) & (img_arr[:,:,1] < 100) & (img_arr[:,:,2] < 100))

    print(f"  Pixel Visibility Check for {spot_id}:")
    print(f"    Green Bankline Pixels Detected = {green_pixels}")
    print(f"    Red Bankline Pixels Detected   = {red_pixels}")
    if green_pixels == 0 or red_pixels == 0:
        raise RuntimeError(f"BANKLINE PIXEL CHECK FAILED: Bankline colors not rendered in {out_file}!")

    print(f"  Successfully generated and verified: {out_file}")
    return out_file

def main():
    print("=" * 80)
    print("GENERATING 3-PANEL BEFORE/AFTER/COMPARISON FIGURES FOR 5 SPOTS")
    print("=" * 80)
    generated = []
    for spot in SPOTS:
        f = generate_spot_comparison(spot)
        generated.append(f)
    print("\n" + "=" * 80)
    print(f"ALL 5 SPOTS GENERATED AND VERIFIED SUCCESSFULLY ({len(generated)} figures).")
    print("=" * 80)

if __name__ == "__main__":
    main()
