import arcpy
import matplotlib.pyplot as plt
from shapely.wkt import loads as load_wkt
from shapely.geometry import box

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb'
arcpy.env.workspace = gdb_path

def get_geom(fc):
    with arcpy.da.SearchCursor(fc, ['SHAPE@WKT']) as cur:
        for row in cur:
            if row[0]: return load_wkt(row[0])
    return None

s4 = get_geom('Step4_Unified_Corridor_Envelope')
s5 = get_geom('Step5_Pruned_Channel_Envelope')
s6_lb = get_geom('Step6_Raw_Left_Bank')
s6_rb = get_geom('Step6_Raw_Right_Bank')
t_lb = get_geom('test_jordan_lb')
t_rb = get_geom('test_jordan_rb')

step2_geoms = []
with arcpy.da.SearchCursor('Step2_Reach_Span_Filtered', ['SHAPE@WKT']) as cur:
    for row in cur:
        if row[0]: step2_geoms.append(load_wkt(row[0]))

# Exact location of Screenshot 4:
# 85°20'28"E, 25°34'22"N -> 9500129.0, 2946263.2
# Let's plot [9480000, 2938000, 9510000, 2955000]
b = box(9480000, 2938000, 9510000, 2955000)

fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(16, 14))

# Plot 1: Step 4 and Step 5 envelopes with water
for ax in (ax1, ax2):
    for wg in step2_geoms:
        if wg.intersects(b):
            c = wg.intersection(b)
            if not c.is_empty:
                if c.geom_type == 'Polygon': ax.fill(*c.exterior.xy, color='#4682B4', alpha=0.35)
                elif c.geom_type == 'MultiPolygon':
                    for p in c.geoms: ax.fill(*p.exterior.xy, color='#4682B4', alpha=0.35)

if s4.intersects(b):
    c = s4.intersection(b)
    if c.geom_type == 'Polygon': ax1.plot(*c.exterior.xy, color='blue', linestyle='--', linewidth=1.5, label='Step 4 Envelope')
    elif c.geom_type == 'MultiPolygon':
        for p in c.geoms: ax1.plot(*p.exterior.xy, color='blue', linestyle='--', linewidth=1.5)

if s5.intersects(b):
    c = s5.intersection(b)
    if c.geom_type == 'Polygon':
        ax1.plot(*c.exterior.xy, color='green', linewidth=2.0, label='Step 5 Envelope Exterior')
        for h in c.interiors:
            ax1.plot(*h.xy, color='red', linestyle=':', linewidth=1.2, label='Step 5 Interior Hole')
    elif c.geom_type == 'MultiPolygon':
        for p in c.geoms:
            ax1.plot(*p.exterior.xy, color='green', linewidth=2.0)
            for h in p.interiors:
                ax1.plot(*h.xy, color='red', linestyle=':', linewidth=1.2)

ax1.set_xlim(9480000, 9510000)
ax1.set_ylim(2938000, 2955000)
ax1.set_aspect('equal')
ax1.set_title("Step 4 & Step 5 Envelope vs Water (Patna)", fontsize=13, fontweight='bold')
ax1.legend(loc='upper right')
ax1.grid(True, linestyle=':', alpha=0.6)

# Plot 2: test_jordan LB and RB (Current) vs Water
def draw_line(ax, g, col, lbl):
    if not g: return
    sub = g.intersection(b)
    if sub.is_empty: return
    if sub.geom_type == 'LineString': ax.plot(*sub.xy, color=col, linewidth=2.5, label=lbl)
    elif sub.geom_type == 'MultiLineString':
        for l in sub.geoms:
            ax.plot(*l.xy, color=col, linewidth=2.5, label=lbl)
            lbl = None

draw_line(ax2, t_lb, 'darkorange', 'test_jordan_lb')
draw_line(ax2, t_rb, 'purple', 'test_jordan_rb')

ax2.set_xlim(9480000, 9510000)
ax2.set_ylim(2938000, 2955000)
ax2.set_aspect('equal')
ax2.set_title("Current test_jordan LB & RB vs Water (Patna)", fontsize=13, fontweight='bold')
ax2.legend(loc='upper right')
ax2.grid(True, linestyle=':', alpha=0.6)

plt.tight_layout()
out_png = r'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\patna_step5_analysis.png'
plt.savefig(out_png, dpi=150)
print(f"Saved {out_png}")
