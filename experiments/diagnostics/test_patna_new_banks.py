import arcpy
import matplotlib.pyplot as plt
from shapely.wkt import loads as load_wkt
from shapely.geometry import box, Polygon, MultiPolygon
from shapely.ops import unary_union

from RiverBodyExtractor import split_banks_from_polygon, close_channel_belt_envelope

# Load the solid_channel from test_patna_bridging
from test_patna_bridging import solid_channel, guide_line, step2_geoms

print("Closing envelope with reach-adaptive radius...")
# Bihar reach closing radius
closed_envelope = solid_channel.buffer(120.0).buffer(-120.0)

print(f"Closed envelope area: {closed_envelope.area/1e6:.2f} km2")

print("Splitting banks...")
# Extract banks from the main polygon
main_poly = max(closed_envelope.geoms, key=lambda g: g.area) if isinstance(closed_envelope, MultiPolygon) else closed_envelope

new_lb, new_rb = split_banks_from_polygon(main_poly, guide_line)

print(f"New LB length: {new_lb.length/1000.0:.2f} km")
print(f"New RB length: {new_rb.length/1000.0:.2f} km")

# Plot Patna reach
b_plot = box(9480000, 2935000, 9510000, 2960000)

fig, ax = plt.subplots(figsize=(16, 10))

for wg in step2_geoms:
    if wg.intersects(b_plot):
        c = wg.intersection(b_plot)
        if not c.is_empty:
            if c.geom_type == 'Polygon': ax.fill(*c.exterior.xy, color='#1E4D8C', alpha=0.45)
            elif c.geom_type == 'MultiPolygon':
                for p in c.geoms: ax.fill(*p.exterior.xy, color='#1E4D8C', alpha=0.45)

# Plot new LB & RB
c_lb = new_lb.intersection(b_plot)
c_rb = new_rb.intersection(b_plot)

if not c_lb.is_empty:
    if c_lb.geom_type == 'LineString': ax.plot(*c_lb.xy, color='#E67E22', linewidth=3.0, label='NEW Left Bank (Straight Northern Trace)')
    elif c_lb.geom_type == 'MultiLineString':
        for l in c_lb.geoms: ax.plot(*l.xy, color='#E67E22', linewidth=3.0)

if not c_rb.is_empty:
    if c_rb.geom_type == 'LineString': ax.plot(*c_rb.xy, color='#8E44AD', linewidth=3.0, label='NEW Right Bank')
    elif c_rb.geom_type == 'MultiLineString':
        for l in c_rb.geoms: ax.plot(*l.xy, color='#8E44AD', linewidth=3.0)

ax.set_xlim(9480000, 9510000)
ax.set_ylim(2935000, 2960000)
ax.set_aspect('equal')
ax.set_title("Patna Reach: Remediation Test (Left Bank Tracing Outer Water Edge)", fontsize=14, fontweight='bold')
ax.grid(True, linestyle=':', alpha=0.6)
ax.legend(loc='lower left', fontsize=12)

out_png = r'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\patna_new_banks_test.png'
plt.savefig(out_png, dpi=180)
print(f"Saved {out_png}")
