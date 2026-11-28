import arcpy
import matplotlib.pyplot as plt
from shapely.wkt import loads as load_wkt
import os

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
arcpy.env.workspace = gdb_path

# Load current test_jordan_lb and test_jordan_rb
lb_wkt, rb_wkt, env_wkt = None, None, None
with arcpy.da.SearchCursor('test_jordan_lb', ['SHAPE@WKT']) as cur:
    for row in cur:
        lb_wkt = row[0]
        break

with arcpy.da.SearchCursor('test_jordan_rb', ['SHAPE@WKT']) as cur:
    for row in cur:
        rb_wkt = row[0]
        break

with arcpy.da.SearchCursor('test_jordan_water_envelope', ['SHAPE@WKT']) as cur:
    for row in cur:
        env_wkt = row[0]
        break

lb_geom = load_wkt(lb_wkt)
rb_geom = load_wkt(rb_wkt)
env_geom = load_wkt(env_wkt)

# Also load Step2 water polygons from Intermediates
step2_geoms = []
with arcpy.da.SearchCursor(r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb\Step2_Reach_Span_Filtered', ['SHAPE@WKT']) as cur:
    for row in cur:
        if row[0]:
            step2_geoms.append(load_wkt(row[0]))

print(f"Loaded LB length: {lb_geom.length/1000.0:.2f} km, RB length: {rb_geom.length/1000.0:.2f} km")
print(f"Step2 water geometries count: {len(step2_geoms)}")

spots = [
    ('Spot 1: Mirzapur RB (Screenshot 1)', 9155780.8, 2902791.0, 4000),
    ('Spot 2: Mirzapur LB (Screenshot 2)', 9163140.2, 2907577.0, 4000),
    ('Spot 3: Mirzapur Center Pinch (Screenshot 3)', 9152564.9, 2912227.7, 5000),
    ('Spot 4: Patna Raghopur (Screenshot 4)', 9500129.0, 2946263.2, 10000),
    ('Spot 5: Zamania RB U-loop (Screenshot 5)', 9256524.9, 2934852.2, 6000),
]

fig, axes = plt.subplots(len(spots), 1, figsize=(16, 6 * len(spots)))

for i, (title, cx, cy, buf) in enumerate(spots):
    ax = axes[i]
    xmin, xmax = cx - buf, cx + buf
    ymin, ymax = cy - buf, cy + buf
    
    # Plot Step2 water polygons
    for wg in step2_geoms:
        if wg.bounds[0] > xmax or wg.bounds[2] < xmin or wg.bounds[1] > ymax or wg.bounds[3] < ymin:
            continue
        try:
            clipped = wg.intersection(lb_geom.buffer(0).envelope.from_bounds(xmin, ymin, xmax, ymax))
            if not clipped.is_empty:
                if clipped.geom_type == 'Polygon':
                    x, y = clipped.exterior.xy
                    ax.fill(x, y, color='royalblue', alpha=0.4, label='Water' if i==0 and 'Water' not in [l.get_label() for l in ax.lines] else "")
                elif clipped.geom_type == 'MultiPolygon':
                    for poly in clipped.geoms:
                        x, y = poly.exterior.xy
                        ax.fill(x, y, color='royalblue', alpha=0.4)
        except Exception:
            pass

    # Plot water envelope
    try:
        from shapely.geometry import box
        clip_env = env_geom.intersection(box(xmin, ymin, xmax, ymax))
        if not clip_env.is_empty:
            if clip_env.geom_type == 'Polygon':
                x, y = clip_env.exterior.xy
                ax.plot(x, y, color='green', linestyle='--', linewidth=1.5, label='Envelope' if i==0 else "")
            elif clip_env.geom_type == 'MultiPolygon':
                for poly in clip_env.geoms:
                    x, y = poly.exterior.xy
                    ax.plot(x, y, color='green', linestyle='--', linewidth=1.5)
    except Exception:
        pass

    # Plot LB & RB
    from shapely.geometry import box
    bbox = box(xmin, ymin, xmax, ymax)
    cl_lb = lb_geom.intersection(bbox)
    cl_rb = rb_geom.intersection(bbox)

    def plot_lines(geom, color, label):
        if geom.is_empty:
            return
        if geom.geom_type == 'LineString':
            x, y = geom.xy
            ax.plot(x, y, color=color, linewidth=2.5, label=label)
        elif geom.geom_type == 'MultiLineString':
            for line in geom.geoms:
                x, y = line.xy
                ax.plot(x, y, color=color, linewidth=2.5, label=label)
                label = ""

    plot_lines(cl_lb, 'darkorange', 'Left Bank (Current)')
    plot_lines(cl_rb, 'purple', 'Right Bank (Current)')

    ax.set_xlim(xmin, xmax)
    ax.set_ylim(ymin, ymax)
    ax.set_aspect('equal')
    ax.set_title(title, fontsize=14, fontweight='bold')
    ax.grid(True, linestyle=':', alpha=0.6)
    ax.legend(loc='upper right')

plt.tight_layout()
out_png = r'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\inspect_all_5_spots.png'
plt.savefig(out_png, dpi=150)
print(f"Saved plot to {out_png}")
