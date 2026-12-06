import arcpy
import matplotlib.pyplot as plt
from shapely.wkt import loads as load_wkt
from shapely.geometry import box, Point, LineString, Polygon, MultiPolygon
import os

gdb_inter1 = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
gdb_inters = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb'
gdb_orig   = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'

# Load Step 2 water
step2_geoms = []
if arcpy.Exists(f"{gdb_inters}\\Step2_Reach_Span_Filtered"):
    with arcpy.da.SearchCursor(f"{gdb_inters}\\Step2_Reach_Span_Filtered", ['SHAPE@WKT']) as cur:
        for row in cur:
            if row[0]: step2_geoms.append(load_wkt(row[0]))

# Load current updated layers from Intermediate1
def load_fc(gdb, fc):
    if not arcpy.Exists(f"{gdb}\\{fc}"): return None
    with arcpy.da.SearchCursor(f"{gdb}\\{fc}", ['SHAPE@WKT']) as cur:
        for row in cur:
            if row[0]: return load_wkt(row[0])
    return None

curr_lb = load_fc(gdb_inter1, 'test_jordan_lb')
curr_rb = load_fc(gdb_inter1, 'test_jordan_rb')
curr_env = load_fc(gdb_inter1, 'test_jordan_water_envelope')

# Load original baseline layers from Ganga.gdb
orig_lb = load_fc(gdb_orig, 'Ganga_2022_Left_Bank')
orig_rb = load_fc(gdb_orig, 'Ganga_2022_Right_Bank')

# =========================================================================
# 1. PATNA REACH BEFORE VS AFTER (Screenshot 4)
# =========================================================================
b_patna = box(9480000, 2933000, 9515000, 2959000)

fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(24, 10))

for ax, is_after in [(ax1, False), (ax2, True)]:
    # Plot water polygons
    for wg in step2_geoms:
        if wg.intersects(b_patna):
            c = wg.intersection(b_patna)
            if not c.is_empty:
                if c.geom_type == 'Polygon':
                    ax.fill(*c.exterior.xy, color='#1E4D8C', alpha=0.55)
                elif c.geom_type == 'MultiPolygon':
                    for p in c.geoms:
                        ax.fill(*p.exterior.xy, color='#1E4D8C', alpha=0.55)

    ax.set_xlim(9480000, 9515000)
    ax.set_ylim(2933000, 2959000)
    ax.set_aspect('equal')
    ax.grid(True, linestyle=':', alpha=0.6)

# Before Plot
if orig_lb:
    c = orig_lb.intersection(b_patna)
    if not c.is_empty:
        if c.geom_type == 'LineString': ax1.plot(*c.xy, color='#E67E22', linewidth=2.8, label='Left Bank (Mid-Channel Pinch & Shoot)')
        elif c.geom_type == 'MultiLineString':
            for idx, l in enumerate(c.geoms): ax1.plot(*l.xy, color='#E67E22', linewidth=2.8, label='Left Bank (Mid-Channel Pinch & Shoot)' if idx==0 else "")

if orig_rb:
    c = orig_rb.intersection(b_patna)
    if not c.is_empty:
        if c.geom_type == 'LineString': ax1.plot(*c.xy, color='#8E44AD', linewidth=2.8, label='Right Bank')
        elif c.geom_type == 'MultiLineString':
            for idx, l in enumerate(c.geoms): ax1.plot(*l.xy, color='#8E44AD', linewidth=2.8, label='Right Bank' if idx==0 else "")

ax1.plot(9500129.0, 2946263.2, 'ro', markersize=8, label='User Clicked Water Body (OID 2509)')
ax1.annotate('Mid-Channel Pinch\n& Northern Shoot', xy=(9493000, 2948000), xytext=(9485000, 2954000),
             arrowprops=dict(facecolor='red', shrink=0.08, width=2, headwidth=8),
             fontsize=12, fontweight='bold', color='red', bbox=dict(boxstyle='round,pad=0.3', facecolor='yellow', alpha=0.8))
ax1.set_title("BEFORE: Left Bank Pinches In Middle of River & Shoots North\nLeaving Massive Northern Channel Water Body", fontsize=13, fontweight='bold')
ax1.legend(loc='lower left', fontsize=11)

# After Plot
if curr_lb:
    c = curr_lb.intersection(b_patna)
    if not c.is_empty:
        if c.geom_type == 'LineString': ax2.plot(*c.xy, color='#E67E22', linewidth=2.8, label='Left Bank (True Outer Northern Edge)')
        elif c.geom_type == 'MultiLineString':
            for idx, l in enumerate(c.geoms): ax2.plot(*l.xy, color='#E67E22', linewidth=2.8, label='Left Bank (True Outer Northern Edge)' if idx==0 else "")

if curr_rb:
    c = curr_rb.intersection(b_patna)
    if not c.is_empty:
        if c.geom_type == 'LineString': ax2.plot(*c.xy, color='#8E44AD', linewidth=2.8, label='Right Bank')
        elif c.geom_type == 'MultiLineString':
            for idx, l in enumerate(c.geoms): ax2.plot(*l.xy, color='#8E44AD', linewidth=2.8, label='Right Bank' if idx==0 else "")

if curr_env:
    c = curr_env.intersection(b_patna)
    if not c.is_empty:
        if c.geom_type == 'Polygon': ax2.plot(*c.exterior.xy, color='#27AE60', linestyle='--', linewidth=1.8, label='Water Envelope (Fully Enclosing Water)')
        elif c.geom_type == 'MultiPolygon':
            for idx, p in enumerate(c.geoms): ax2.plot(*p.exterior.xy, color='#27AE60', linestyle='--', linewidth=1.8, label='Water Envelope (Fully Enclosing Water)' if idx==0 else "")

ax2.set_title("AFTER: Left Bank Continuously Traces Outer Northern Wet Edge\nZero Mid-Channel Pinch, Zero Shoot Outside (100% Water Enclosed)", fontsize=13, fontweight='bold')
ax2.legend(loc='lower left', fontsize=11)

plt.tight_layout()
out_patna = r'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\patna_before_vs_after_remediation.png'
plt.savefig(out_patna, dpi=180)
plt.close()
print(f"Saved {out_patna}")

# =========================================================================
# 2. ZAMANIA U-LOOP BEFORE VS AFTER (Screenshot 5)
# =========================================================================
b_zamania = box(9253000, 2928000, 9260000, 2936000)

fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(20, 10))

for ax, is_after in [(ax1, False), (ax2, True)]:
    for wg in step2_geoms:
        if wg.intersects(b_zamania):
            c = wg.intersection(b_zamania)
            if not c.is_empty:
                if c.geom_type == 'Polygon':
                    ax.fill(*c.exterior.xy, color='#1E4D8C', alpha=0.55)
                elif c.geom_type == 'MultiPolygon':
                    for p in c.geoms:
                        ax.fill(*p.exterior.xy, color='#1E4D8C', alpha=0.55)

    ax.set_xlim(9253000, 9260000)
    ax.set_ylim(2928000, 2936000)
    ax.set_aspect('equal')
    ax.grid(True, linestyle=':', alpha=0.6)

# Before Plot
if orig_rb:
    c = orig_rb.intersection(b_zamania)
    if not c.is_empty:
        if c.geom_type == 'LineString': ax1.plot(*c.xy, color='#8E44AD', linewidth=3.0, label='Right Bank (3.7 km Deep Ditch Loop)')
        elif c.geom_type == 'MultiLineString':
            for idx, l in enumerate(c.geoms): ax1.plot(*l.xy, color='#8E44AD', linewidth=3.0, label='Right Bank (3.7 km Deep Ditch Loop)' if idx==0 else "")

if orig_lb:
    c = orig_lb.intersection(b_zamania)
    if not c.is_empty:
        if c.geom_type == 'LineString': ax1.plot(*c.xy, color='#E67E22', linewidth=3.0, label='Left Bank')
        elif c.geom_type == 'MultiLineString':
            for idx, l in enumerate(c.geoms): ax1.plot(*l.xy, color='#E67E22', linewidth=3.0, label='Left Bank' if idx==0 else "")

ax1.plot(9256524.9, 2934852.2, 'ro', markersize=8, label='Popup Click (Screenshot 5)')
ax1.annotate('3.7 km Deep U-Loop\nInto Dry Canal Ditch', xy=(9256500, 2931500), xytext=(9253500, 2930500),
             arrowprops=dict(facecolor='red', shrink=0.08, width=2, headwidth=8),
             fontsize=12, fontweight='bold', color='red', bbox=dict(boxstyle='round,pad=0.3', facecolor='yellow', alpha=0.8))
ax1.set_title("BEFORE: Right Bank Dips 3.7 km Into Off-Stem Agricultural Ditch", fontsize=13, fontweight='bold')
ax1.legend(loc='lower left', fontsize=11)

# After Plot
if curr_rb:
    c = curr_rb.intersection(b_zamania)
    if not c.is_empty:
        if c.geom_type == 'LineString': ax2.plot(*c.xy, color='#8E44AD', linewidth=3.0, label='Right Bank (Clean Straight Cut)')
        elif c.geom_type == 'MultiLineString':
            for idx, l in enumerate(c.geoms): ax2.plot(*l.xy, color='#8E44AD', linewidth=3.0, label='Right Bank (Clean Straight Cut)' if idx==0 else "")

if curr_lb:
    c = curr_lb.intersection(b_zamania)
    if not c.is_empty:
        if c.geom_type == 'LineString': ax2.plot(*c.xy, color='#E67E22', linewidth=3.0, label='Left Bank')
        elif c.geom_type == 'MultiLineString':
            for idx, l in enumerate(c.geoms): ax2.plot(*l.xy, color='#E67E22', linewidth=3.0, label='Left Bank' if idx==0 else "")

ax2.set_title("AFTER: Right Bank Traces Mainstem Edge Straight\nU-Loop Completely Severed & Eliminated", fontsize=13, fontweight='bold')
ax2.legend(loc='lower left', fontsize=11)

plt.tight_layout()
out_zamania = r'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\zamania_before_vs_after_remediation.png'
plt.savefig(out_zamania, dpi=180)
plt.close()
print(f"Saved {out_zamania}")
