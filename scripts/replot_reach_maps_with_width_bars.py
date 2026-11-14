import os
import sys
import math
import csv
import numpy as np
from PIL import Image
import matplotlib.pyplot as plt
from shapely import wkt
from shapely.geometry import Point, LineString
from shapely.ops import substring
import shutil

# Set up paths
ws = r"c:\Attic\Projects\Spatial\RiverAnalysisTool"
tbl_dir = os.path.join(ws, "outputs", "tables")
fig_dir = os.path.join(ws, "outputs", "figures")
art_dir = r"C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d"
tile_cache_dir = os.path.join(ws, "tile_cache")

# Load Guide Centerline from GDB
import arcpy
from shapely.geometry import MultiLineString
gdb_ganga = os.path.join(ws, "Ganga.gdb")

def get_single_line(geom):
    if isinstance(geom, LineString): return geom
    if isinstance(geom, MultiLineString):
        coords = []
        for l in geom.geoms: coords.extend(list(l.coords))
        return LineString(coords)
    return geom

with arcpy.da.SearchCursor(f"{gdb_ganga}\\Ganga_Centerline_Simplified", ["SHAPE@WKT"]) as cur:
    guide = get_single_line(wkt.loads(next(cur)[0]))

# Scale conversion
scale_to_wm = (guide.length / 1000.0) / 1770.80
scale_to_ground = 1770.80 / (guide.length / 1000.0)

def to_wgs(x, y):
    lon = x / 20037508.34 * 180.0
    lat = math.atan(math.sinh(y / 20037508.34 * math.pi)) * 180.0 / math.pi
    return lon, lat

def deg2num(lat_deg, lon_deg, zoom):
    lat_rad = math.radians(lat_deg)
    n = 2.0 ** zoom
    xtile = int((lon_deg + 180.0) / 360.0 * n)
    ytile = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return (xtile, ytile)

def get_basemap_extent(xmin, ymin, xmax, ymax, zoom=12):
    lon_min = xmin / 20037508.34 * 180.0
    lat_min = math.atan(math.sinh(ymin / 20037508.34 * math.pi)) * 180.0 / math.pi
    lon_max = xmax / 20037508.34 * 180.0
    lat_max = math.atan(math.sinh(ymax / 20037508.34 * math.pi)) * 180.0 / math.pi

    x0, y0 = deg2num(lat_max, lon_min, zoom)
    x1, y1 = deg2num(lat_min, lon_max, zoom)
    xmin_t, xmax_t = min(x0, x1), max(x0, x1)
    ymin_t, ymax_t = min(y0, y1), max(y0, y1)

    tiles_x = xmax_t - xmin_t + 1
    tiles_y = ymax_t - ymin_t + 1
    canvas = Image.new('RGB', (tiles_x * 256, tiles_y * 256))

    for xi, x in enumerate(range(xmin_t, xmax_t + 1)):
        for yi, y in enumerate(range(ymin_t, ymax_t + 1)):
            cache_path = os.path.join(tile_cache_dir, f"{zoom}_{x}_{y}.jpg")
            if os.path.exists(cache_path):
                try:
                    tile_img = Image.open(cache_path)
                    canvas.paste(tile_img, (xi * 256, yi * 256))
                except:
                    pass
    
    # Calculate geographical coordinates of canvas extent
    def num2deg(xtile, ytile, zoom):
        n = 2.0 ** zoom
        lon_deg = xtile / n * 360.0 - 180.0
        lat_rad = math.atan(math.sinh(math.pi * (1 - 2 * ytile / n)))
        lat_deg = math.degrees(lat_rad)
        return (lat_deg, lon_deg)
        
    top_left = num2deg(xmin_t, ymin_t, zoom)
    bot_right = num2deg(xmax_t + 1, ymax_t + 1, zoom)
    
    x_min_wm = top_left[1] * 20037508.34 / 180.0
    y_max_wm = math.log(math.tan((90.0 + top_left[0]) * math.pi / 360.0)) / (math.pi / 180.0) * 20037508.34 / 180.0
    x_max_wm = bot_right[1] * 20037508.34 / 180.0
    y_min_wm = math.log(math.tan((90.0 + bot_right[0]) * math.pi / 360.0)) / (math.pi / 180.0) * 20037508.34 / 180.0
    
    return canvas, [x_min_wm, x_max_wm, y_min_wm, y_max_wm]

# Read sample 5 cross sections CSV
csv_s5 = os.path.join(tbl_dir, "corrected_sample_5_cross_sections.csv")
samples = []
with open(csv_s5, "r", encoding="utf-8") as f:
    reader = csv.DictReader(f)
    for row in reader:
        samples.append({
            "stn_range": row["stn_range"],
            "stn_g": float(row["stn_ground_km"]),
            "lon": float(row["center_lon"]),
            "lat": float(row["center_lat"]),
            "w_med": float(row["w_median_m"]),
            "w_sum": float(row["w_sum_m"]),
            "b_act": float(row["B_active_m"]),
            "bi": int(row["BI"])
        })

reach_configs = [
    {"id": "stn_5_40km", "stn_range": "Stn 5.0 - 40.0 km", "s0_g": 5.0, "s1_g": 40.0, "t_len": 2500.0, "zoom": 12},
    {"id": "stn_60_100km", "stn_range": "Stn 60.0 - 100.0 km", "s0_g": 60.0, "s1_g": 100.0, "t_len": 4500.0, "zoom": 11},
    {"id": "stn_1080_1115km", "stn_range": "Stn 1080.0 - 1115.0 km", "s0_g": 1080.0, "s1_g": 1115.0, "t_len": 5000.0, "zoom": 11},
    {"id": "stn_1335_1370km", "stn_range": "Stn 1335.0 - 1370.0 km", "s0_g": 1335.0, "s1_g": 1370.0, "t_len": 8000.0, "zoom": 10}
]

colors = ['yellow', 'magenta', 'cyan', 'lime', 'orange']

for rc in reach_configs:
    r_id = rc["id"]
    r_range = rc["stn_range"]
    r_samples = [s for s in samples if s["stn_range"] == r_range]
    
    # Calculate transects
    transect_items = []
    pts_all = []
    for s in r_samples:
        s_g = s["stn_g"]
        s_wm = s_g * 1000.0 * scale_to_wm
        pt = guide.interpolate(s_wm)
        
        # Local normal
        p_fwd = guide.interpolate(min(guide.length, s_wm + 15.0))
        p_bwd = guide.interpolate(max(0.0, s_wm - 15.0))
        dx = p_fwd.x - p_bwd.x
        dy = p_fwd.y - p_bwd.y
        n = math.hypot(dx, dy)
        if n < 1e-4: n = 1.0; dx, dy = 1.0, 0.0
        nx, ny = -dy / n, dx / n
        
        t_len = rc["t_len"]
        full_line = LineString([
            Point(pt.x - nx * t_len, pt.y - ny * t_len),
            Point(pt.x + nx * t_len, pt.y + ny * t_len)
        ])
        
        # Measured active belt width segment (half on each side along normal)
        half_b_wm = (s["b_act"] / 2.0) * scale_to_wm
        b_p1 = Point(pt.x - nx * half_b_wm, pt.y - ny * half_b_wm)
        b_p2 = Point(pt.x + nx * half_b_wm, pt.y + ny * half_b_wm)
        b_line = LineString([b_p1, b_p2])
        
        # Measured wetted channel width segment (half on each side along normal)
        half_w_wm = (s["w_sum"] / 2.0) * scale_to_wm
        w_p1 = Point(pt.x - nx * half_w_wm, pt.y - ny * half_w_wm)
        w_p2 = Point(pt.x + nx * half_w_wm, pt.y + ny * half_w_wm)
        w_line = LineString([w_p1, w_p2])
        
        # End tic segments for B_act (perpendicular to normal, i.e., parallel to centerline)
        tic_len = 150.0 * scale_to_wm
        tx, ty = dx / n, dy / n
        tic1 = LineString([Point(b_p1.x - tx * tic_len, b_p1.y - ty * tic_len), Point(b_p1.x + tx * tic_len, b_p1.y + ty * tic_len)])
        tic2 = LineString([Point(b_p2.x - tx * tic_len, b_p2.y - ty * tic_len), Point(b_p2.x + tx * tic_len, b_p2.y + ty * tic_len)])
        
        transect_items.append({
            "sample": s,
            "pt": pt,
            "full_line": full_line,
            "b_line": b_line,
            "w_line": w_line,
            "tic1": tic1,
            "tic2": tic2,
            "nx": nx, "ny": ny
        })
        
        pts_all.append((pt.x - nx * t_len, pt.y - ny * t_len))
        pts_all.append((pt.x + nx * t_len, pt.y + ny * t_len))
        
    pts_all = np.array(pts_all)
    xmin, ymin = np.min(pts_all[:, 0]), np.min(pts_all[:, 1])
    xmax, ymax = np.max(pts_all[:, 0]), np.max(pts_all[:, 1])
    xmin -= 1200.0; xmax += 1200.0
    ymin -= 1200.0; ymax += 1200.0
    
    canvas, extent = get_basemap_extent(xmin, ymin, xmax, ymax, zoom=rc["zoom"])
    
    fig, ax = plt.subplots(figsize=(13, 10), dpi=200)
    ax.imshow(canvas, extent=extent, origin='upper')
    
    # Plot Guide Centerline
    guide_sub = substring(guide, rc["s0_g"] * 1000.0 * scale_to_wm, rc["s1_g"] * 1000.0 * scale_to_wm)
    gc = np.array(guide_sub.coords)
    ax.plot(gc[:, 0], gc[:, 1], color='deepskyblue', lw=2.2, ls='-', label="Guide Centerline")
    
    # Plot Start and End Points
    p_s0 = guide.interpolate(rc["s0_g"] * 1000.0 * scale_to_wm)
    p_s1 = guide.interpolate(rc["s1_g"] * 1000.0 * scale_to_wm)
    lon0, lat0 = to_wgs(p_s0.x, p_s0.y)
    lon1, lat1 = to_wgs(p_s1.x, p_s1.y)
    ax.plot(p_s0.x, p_s0.y, marker='o', color='lime', ms=9, label=f"Start: Stn {rc['s0_g']:.1f} km ({lon0:.4f}°E, {lat0:.4f}°N)")
    ax.plot(p_s1.x, p_s1.y, marker='s', color='red', ms=9, label=f"End: Stn {rc['s1_g']:.1f} km ({lon1:.4f}°E, {lat1:.4f}°N)")
    
    for idx, item in enumerate(transect_items):
        s = item["sample"]
        col = colors[idx % len(colors)]
        
        # 1. Full search line (thin dotted)
        fl = np.array(item["full_line"].coords)
        ax.plot(fl[:, 0], fl[:, 1], color=col, lw=1.2, ls=':', alpha=0.7)
        
        # 2. Measured Active Belt Width (Thick solid bar with end-caps)
        bl = np.array(item["b_line"].coords)
        ax.plot(bl[:, 0], bl[:, 1], color=col, lw=4.5, ls='-', solid_capstyle='round',
                label=f"Measured B_act ({s['b_act']:.0f}m)" if idx == 0 else "")
        
        # End tics
        t1 = np.array(item["tic1"].coords)
        t2 = np.array(item["tic2"].coords)
        ax.plot(t1[:, 0], t1[:, 1], color=col, lw=3.0)
        ax.plot(t2[:, 0], t2[:, 1], color=col, lw=3.0)
        
        # 3. Measured Wetted Channel Width (Bright solid core)
        wl = np.array(item["w_line"].coords)
        ax.plot(wl[:, 0], wl[:, 1], color='cyan', lw=2.5, ls='-',
                label="Measured W_wet (Water)" if idx == 0 else "")
        
        # Annotation Box
        cp = item["pt"]
        c_lon, c_lat = s["lon"], s["lat"]
        label_txt = (
            f"XS {idx+1}: Stn {s['stn_g']:.1f} km\n"
            f"[{c_lon:.4f}°E, {c_lat:.4f}°N]\n"
            f"w={s['w_med']:.0f}m | W_wet={s['w_sum']:.0f}m\n"
            f"B_act={s['b_act']:.0f}m | BI={s['bi']}"
        )
        ax.annotate(
            label_txt,
            xy=(cp.x, cp.y),
            xytext=(15, 15),
            textcoords='offset points',
            fontsize=8.5, fontweight='bold', color='black',
            bbox=dict(boxstyle="round,pad=0.35", fc='white', ec=col, lw=2.0, alpha=0.9),
            arrowprops=dict(arrowstyle="->", connectionstyle="arc3,rad=0.2", color="white", lw=2.0)
        )
        
    ax.set_xlim(xmin, xmax)
    ax.set_ylim(ymin, ymax)
    ax.set_title(
        f"Orthogonal Sample Cross-Sections: {r_range} [{lon0:.4f}°E, {lat0:.4f}°N to {lon1:.4f}°E, {lat1:.4f}°N]\n"
        f"Thick Solid Bars = Measured Active Channel Belt (B_act) | Cyan Core = Wetted Channel (W_wet) | Tics = Belt Limits",
        fontsize=10.5, fontweight='bold'
    )
    ax.legend(loc='lower left', fontsize=8.5, framealpha=0.95)
    ax.axis('off')
    
    plt.tight_layout()
    map_png = os.path.join(fig_dir, f"reach_map_5xs_{r_id}.png")
    fig.savefig(map_png)
    shutil.copy(map_png, os.path.join(art_dir, f"reach_map_5xs_{r_id}.png"))
    plt.close(fig)
    print(f"Updated reach map with measured width bars: {map_png}")

print("ALL REACH MAPS UPDATED SUCCESSFULLY WITH MEASURED WIDTH BARS")
