import arcpy
import matplotlib.pyplot as plt
from shapely.wkt import loads as load_wkt
from shapely.geometry import box

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
arcpy.env.workspace = gdb_path

def get_geom(fc, gdb=gdb_path):
    with arcpy.da.SearchCursor(f"{gdb}\\{fc}", ['SHAPE@WKT']) as cur:
        for row in cur:
            if row[0]: return load_wkt(row[0])
    return None

t_lb = get_geom('test_jordan_lb')
t_rb = get_geom('test_jordan_rb')
t_env = get_geom('test_jordan_water_envelope')

step2_geoms = []
with arcpy.da.SearchCursor(r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb\Step2_Reach_Span_Filtered', ['SHAPE@WKT']) as cur:
    for row in cur:
        if row[0]: step2_geoms.append(load_wkt(row[0]))

# Exact extent matching Screenshot 4
xmin, xmax = 9485000, 9510000
ymin, ymax = 2935000, 2955000
b = box(xmin, ymin, xmax, ymax)

fig, ax = plt.subplots(figsize=(16, 12))

# 1. Water
for wg in step2_geoms:
    if wg.intersects(b):
        c = wg.intersection(b)
        if not c.is_empty:
            if c.geom_type == 'Polygon': ax.fill(*c.exterior.xy, color='#1E4D8C', alpha=0.6, label='Step 2 Water' if 'Step 2 Water' not in [l.get_label() for l in ax.lines] else "")
            elif c.geom_type == 'MultiPolygon':
                for p in c.geoms: ax.fill(*p.exterior.xy, color='#1E4D8C', alpha=0.6)

# 2. Envelope
if t_env and t_env.intersects(b):
    c = t_env.intersection(b)
    if c.geom_type == 'Polygon': ax.plot(*c.exterior.xy, color='#2E8B57', linestyle='--', linewidth=1.5, label='Water Envelope')
    elif c.geom_type == 'MultiPolygon':
        for p in c.geoms: ax.plot(*p.exterior.xy, color='#2E8B57', linestyle='--', linewidth=1.5)

# 3. Banklines
def draw_line(g, col, lbl, style='-'):
    if not g: return
    sub = g.intersection(b)
    if sub.is_empty: return
    if sub.geom_type == 'LineString': ax.plot(*sub.xy, color=col, linewidth=2.5, linestyle=style, label=lbl)
    elif sub.geom_type == 'MultiLineString':
        for idx, l in enumerate(sub.geoms):
            ax.plot(*l.xy, color=col, linewidth=2.5, linestyle=style, label=lbl if idx==0 else "")

draw_line(t_lb, '#E67E22', 'test_jordan_lb (Current)', '-')
draw_line(t_rb, '#8E44AD', 'test_jordan_rb (Current)', '-')

# Mark Screenshot 4 clicked point
ax.plot(9500129.0, 2946263.2, 'r*', markersize=15, label='Pop-up Click (85°20\'28"E, 25°34\'22"N)')

ax.set_xlim(xmin, xmax)
ax.set_ylim(ymin, ymax)
ax.set_aspect('equal')
ax.set_title("Exact Match to Screenshot 4 (Patna Raghopur)", fontsize=14, fontweight='bold')
ax.legend(loc='lower left', fontsize=11)
ax.grid(True, linestyle=':', alpha=0.5)

plt.tight_layout()
out_png = r'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\screenshot4_exact_match.png'
plt.savefig(out_png, dpi=180)
print(f"Saved {out_png}")
