import arcpy
import matplotlib.pyplot as plt
from shapely.wkt import loads as load_wkt
from shapely.geometry import box
import os

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
arcpy.env.workspace = gdb_path

def get_geom(fc):
    with arcpy.da.SearchCursor(fc, ['SHAPE@WKT']) as cur:
        for row in cur:
            if row[0]:
                return load_wkt(row[0])
    return None

t_lb = get_geom('test_jordan_lb')
t_rb = get_geom('test_jordan_rb')
t_env = get_geom('test_jordan_water_envelope')
w_lb = get_geom('walkthrough_jordan_lb')
w_rb = get_geom('walkthrough_jordan_rb')
w_env = get_geom('walkthrough_water_envelope')

step2_geoms = []
with arcpy.da.SearchCursor(r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb\Step2_Reach_Span_Filtered', ['SHAPE@WKT']) as cur:
    for row in cur:
        if row[0]:
            step2_geoms.append(load_wkt(row[0]))

spots = [
    ('Spot 1: Mirzapur RB (Screenshot 1)', 9155780.8, 2902791.0, 3000),
    ('Spot 2: Mirzapur LB (Screenshot 2)', 9163140.2, 2907577.0, 3000),
    ('Spot 3: Mirzapur Center Pinch (Screenshot 3)', 9152564.9, 2912227.7, 4500),
    ('Spot 4: Patna Raghopur (Screenshot 4)', 9500129.0, 2946263.2, 8000),
    ('Spot 5: Zamania RB U-loop (Screenshot 5)', 9256524.9, 2934852.2, 4500),
]

for idx, (title, cx, cy, buf) in enumerate(spots, 1):
    fig, axes = plt.subplots(1, 2, figsize=(18, 8))
    xmin, xmax = cx - buf, cx + buf
    ymin, ymax = cy - buf, cy + buf
    bbox = box(xmin, ymin, xmax, ymax)
    
    # Left: Walkthrough (prior run shown in user's screenshots 1 & 2)
    ax_l = axes[0]
    ax_l.set_title(f"{title}\nWalkthrough Layers (User Screenshots 1 & 2)", fontsize=12, fontweight='bold')
    
    # Right: Current test_jordan (latest run)
    ax_r = axes[1]
    ax_r.set_title(f"{title}\nCurrent test_jordan Layers", fontsize=12, fontweight='bold')

    for ax, (lb, rb, env, label_pfx) in [(ax_l, (w_lb, w_rb, w_env, 'Walkthrough')), (ax_r, (t_lb, t_rb, t_env, 'Current'))]:
        # Water
        for wg in step2_geoms:
            if wg.bounds[0] > xmax or wg.bounds[2] < xmin or wg.bounds[1] > ymax or wg.bounds[3] < ymin:
                continue
            try:
                clipped = wg.intersection(bbox)
                if not clipped.is_empty:
                    if clipped.geom_type == 'Polygon':
                        ax.fill(*clipped.exterior.xy, color='#4682B4', alpha=0.45)
                    elif clipped.geom_type == 'MultiPolygon':
                        for p in clipped.geoms:
                            ax.fill(*p.exterior.xy, color='#4682B4', alpha=0.45)
            except Exception:
                pass
        
        # Envelope
        if env:
            try:
                c_env = env.intersection(bbox)
                if not c_env.is_empty:
                    if c_env.geom_type == 'Polygon':
                        ax.plot(*c_env.exterior.xy, color='green', linestyle='--', linewidth=1.5, label='Envelope')
                    elif c_env.geom_type == 'MultiPolygon':
                        for p in c_env.geoms:
                            ax.plot(*p.exterior.xy, color='green', linestyle='--', linewidth=1.5)
            except Exception:
                pass
        
        # Banks
        def draw_lines(g, col, lbl):
            if not g: return
            sub = g.intersection(bbox)
            if sub.is_empty: return
            if sub.geom_type == 'LineString':
                ax.plot(*sub.xy, color=col, linewidth=2.5, label=lbl)
            elif sub.geom_type == 'MultiLineString':
                for l in sub.geoms:
                    ax.plot(*l.xy, color=col, linewidth=2.5, label=lbl)
                    lbl = None

        draw_lines(lb, 'darkorange', f'{label_pfx} LB')
        draw_lines(rb, 'purple', f'{label_pfx} RB')

        ax.set_xlim(xmin, xmax)
        ax.set_ylim(ymin, ymax)
        ax.set_aspect('equal')
        ax.grid(True, linestyle=':', alpha=0.6)
        ax.legend(loc='upper right')

    plt.tight_layout()
    out_file = rf'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\spot_{idx}_comparison.png'
    plt.savefig(out_file, dpi=150)
    plt.close()
    print(f"Generated comparison for {title} -> {out_file}")
