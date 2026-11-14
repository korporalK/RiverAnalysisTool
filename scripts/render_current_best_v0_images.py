import os
import math
import urllib.request
from io import BytesIO
from concurrent.futures import ThreadPoolExecutor
from PIL import Image
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.lines as mlines
import matplotlib.patheffects as pe
import arcpy
import pyproj
from shapely.geometry import LineString, Point, box

WORKSPACE_DIR = r"c:\Attic\Projects\Spatial\RiverAnalysisTool"
CACHE_DIR = os.path.join(WORKSPACE_DIR, "tile_cache")
FIG_DIR = os.path.join(WORKSPACE_DIR, "outputs", "figures")
ART_DIR = r"C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d"
GDB_CURRENT = os.path.join(WORKSPACE_DIR, "Ganga_Current_Banklines.gdb")
GDB_GANGA = os.path.join(WORKSPACE_DIR, "Ganga.gdb")

os.makedirs(CACHE_DIR, exist_ok=True)
os.makedirs(FIG_DIR, exist_ok=True)

tf_3857_to_4326 = pyproj.Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True).transform
tf_4326_to_3857 = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform

def deg2num(lat_deg, lon_deg, zoom):
    lat_rad = math.radians(lat_deg)
    n = 2.0 ** zoom
    xtile = int((lon_deg + 180.0) / 360.0 * n)
    ytile = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return (xtile, ytile)

def num2deg(xtile, ytile, zoom):
    n = 2.0 ** zoom
    lon_deg = xtile / n * 360.0 - 180.0
    lat_rad = math.atan(math.sinh(math.pi * (1.0 - 2.0 * ytile / n)))
    lat_deg = math.degrees(lat_rad)
    return (lat_deg, lon_deg)

def fetch_single_tile(args):
    zoom, x, y, xi, yi = args
    c_file = os.path.join(CACHE_DIR, f"{zoom}_{x}_{y}.jpg")
    if os.path.exists(c_file):
        try:
            with Image.open(c_file) as im:
                return xi, yi, im.copy()
        except Exception:
            pass
    url = f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{zoom}/{y}/{x}"
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = resp.read()
            im = Image.open(BytesIO(data)).convert("RGB")
            im.save(c_file)
            return xi, yi, im
    except Exception:
        return xi, yi, None

def fetch_imagery_extent(min_lon, min_lat, max_lon, max_lat, zoom=12):
    x_min, y_min = deg2num(max_lat, min_lon, zoom)
    x_max, y_max = deg2num(min_lat, max_lon, zoom)
    x_min, x_max = min(x_min, x_max), max(x_min, x_max)
    y_min, y_max = min(y_min, y_max), max(y_min, y_max)
    tw, th = (x_max - x_min + 1) * 256, (y_max - y_min + 1) * 256
    canvas = Image.new("RGB", (tw, th), (28, 32, 36))

    tasks = []
    for xi, x in enumerate(range(x_min, x_max + 1)):
        for yi, y in enumerate(range(y_min, y_max + 1)):
            tasks.append((zoom, x, y, xi, yi))

    with ThreadPoolExecutor(max_workers=12) as ex:
        for xi, yi, tile in ex.map(fetch_single_tile, tasks):
            if tile is not None:
                canvas.paste(tile, (xi * 256, yi * 256))

    top_lat, left_lon = num2deg(x_min, y_min, zoom)
    bot_lat, right_lon = num2deg(x_max + 1, y_max + 1, zoom)
    xmin_m, ymax_m = tf_4326_to_3857(left_lon, top_lat)
    xmax_m, ymin_m = tf_4326_to_3857(right_lon, bot_lat)
    return canvas, (xmin_m, xmax_m, ymin_m, ymax_m)

def load_current_best_segments(fc_name):
    fc_path = os.path.join(GDB_CURRENT, fc_name)
    segs = []
    fields = [
        "OID@", "SHAPE@", "Source", "Station_from_km", "Station_to_km",
        "Span_ground_km", "Line_Length_UTM_km", "Review", "Is_Synthetic",
        "Start_Lon", "Start_Lat", "End_Lon", "End_Lat", "Notes"
    ]
    with arcpy.da.SearchCursor(fc_path, fields) as cur:
        for row in cur:
            geom = row[1]
            line = None
            if geom is not None:
                pts = [(p.X, p.Y) for part in geom for p in part if p]
                if len(pts) >= 2:
                    line = LineString(pts)
            segs.append({
                "oid": row[0],
                "line": line,
                "Source": row[2],
                "Station_from_km": row[3],
                "Station_to_km": row[4],
                "Span_ground_km": row[5],
                "Line_Length_UTM_km": row[6],
                "Review": row[7],
                "Is_Synthetic": row[8],
                "Start_Lon": row[9],
                "Start_Lat": row[10],
                "End_Lon": row[11],
                "End_Lat": row[12],
                "Notes": row[13]
            })
    return segs

def load_fc_lines(fc_path, oid=None):
    lines = []
    with arcpy.da.SearchCursor(fc_path, ["OID@", "SHAPE@"]) as cur:
        for row in cur:
            if oid is None or row[0] == oid:
                geom = row[1]
                if geom:
                    for part in geom:
                        pts = [(p.X, p.Y) for p in part if p]
                        if len(pts) >= 2:
                            lines.append(LineString(pts))
    return lines

print("Loading CurrentBest_L_v0 and CurrentBest_R_v0...")
segs_L = load_current_best_segments("Ganga_2022_Banklines_CurrentBest_L_v0")
segs_R = load_current_best_segments("Ganga_2022_Banklines_CurrentBest_R_v0")

s3_L_lines = load_fc_lines(os.path.join(GDB_CURRENT, "Ganga_2022_Left_Bank_Stage3"))
s3_R_lines = load_fc_lines(os.path.join(GDB_CURRENT, "Ganga_2022_Right_Bank_Stage3"))

mt_L_lines = load_fc_lines(os.path.join(GDB_GANGA, "MultiTemporal_Left_Banks_Stage3"), oid=2)
mt_R_lines = load_fc_lines(os.path.join(GDB_GANGA, "MultiTemporal_Right_Banks_Stage3"), oid=2)

oct15_L_lines = load_fc_lines(os.path.join(GDB_GANGA, "Annual_Left_Banks_Backup_Original"), oid=2)
oct15_R_lines = load_fc_lines(os.path.join(GDB_GANGA, "Annual_Right_Banks_Backup_Original"), oid=2)

cl_lines = load_fc_lines(os.path.join(GDB_GANGA, "Ganga_Centerline_Simplified"))
cl_line = max(cl_lines, key=lambda g: g.length)

SOURCE_STYLE = {
    "Upstream_v1_8": {"color_L": "#00E5FF", "color_R": "#00B8D4", "ls": "-",  "lw": 2.6, "label": "Upstream_v1_8 (unreviewed)"},
    "Stage4_v1_8":   {"color_L": "#76FF03", "color_R": "#64DD17", "ls": "-",  "lw": 2.6, "label": "Stage4_v1_8 (0.00 km — NOT in GDB)"},
    "Stage3":        {"color_L": "#FFD600", "color_R": "#FFAB00", "ls": "-",  "lw": 2.6, "label": "Stage3 (OID 1)"},
    "Oct15_fill":    {"color_L": "#FF4081", "color_R": "#F50057", "ls": "--", "lw": 2.6, "label": "Oct15_fill (dashed legacy gap fill)"},
    "NONE":          {"color_L": "#FFFFFF", "color_R": "#FFFFFF", "ls": "None", "lw": 0.0, "label": "NONE (no line / no stitch)"}
}

def save_fig(fig, filename):
    p1 = os.path.join(FIG_DIR, filename)
    p2 = os.path.join(ART_DIR, filename)
    fig.savefig(p1, dpi=180, bbox_inches="tight", facecolor=fig.get_facecolor())
    fig.savefig(p2, dpi=180, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)
    print(f"Saved: {filename}")

def set_lonlat_ticks(ax, xmin_m, xmax_m, ymin_m, ymax_m, n_ticks=5):
    xs = [xmin_m + (xmax_m - xmin_m) * i / (n_ticks - 1) for i in range(n_ticks)]
    ys = [ymin_m + (ymax_m - ymin_m) * i / (n_ticks - 1) for i in range(n_ticks)]
    lons = [tf_3857_to_4326(x, (ymin_m + ymax_m) / 2.0)[0] for x in xs]
    lats = [tf_3857_to_4326((xmin_m + xmax_m) / 2.0, y)[1] for y in ys]
    ax.set_xticks(xs)
    ax.set_xticklabels([f"{lon:.3f}°E" for lon in lons], fontsize=8.5)
    ax.set_yticks(ys)
    ax.set_yticklabels([f"{lat:.3f}°N" for lat in lats], fontsize=8.5)

# ==============================================================================
# (a) WHOLE-CORRIDOR OVERVIEW COLOURED BY SOURCE
# ==============================================================================
def render_whole_corridor_overview():
    min_lon, min_lat, max_lon, max_lat = 77.80, 24.40, 88.35, 30.35
    canvas, (xmin_m, xmax_m, ymin_m, ymax_m) = fetch_imagery_extent(min_lon, min_lat, max_lon, max_lat, zoom=7)

    fig, ax = plt.subplots(figsize=(14, 9.5), facecolor="#12161A")
    ax.set_facecolor("#12161A")
    ax.imshow(canvas, extent=[xmin_m, xmax_m, ymin_m, ymax_m], origin="upper", zorder=1)

    for bank_key, segs in (("L", segs_L), ("R", segs_R)):
        for s in segs:
            src = s["Source"]
            st = SOURCE_STYLE[src]
            col = st["color_L"] if bank_key == "L" else st["color_R"]
            if s["line"] is not None:
                xs, ys = s["line"].xy
                ax.plot(
                    xs, ys,
                    color=col,
                    linestyle=st["ls"],
                    linewidth=2.8,
                    zorder=4,
                    path_effects=[pe.Stroke(linewidth=4.4, foreground="black"), pe.Normal()]
                )
            else:
                x0, y0 = tf_4326_to_3857(s["Start_Lon"], s["Start_Lat"])
                ax.scatter([x0], [y0], s=70, facecolors="none", edgecolors="white", linewidths=2.0, zorder=6)

    # Annotate key stations and gap transitions
    annotations = [
        (78.597, 30.145, "Devprayag (Stn 0 km)\nUpstream_v1_8 starts"),
        (78.162, 29.685, "Bijnor Gap Start\n(LB 118.3 / RB 118.4 km)\n-> Oct15_fill (dashed)"),
        (78.080, 29.152, "Stage3 Starts\n(LB 193.7 / RB 194.3 km)"),
        (78.977, 27.840, "Win 4: Budaun-Kasganj\n(Stn 407.8 km)"),
        (82.056, 25.256, "Case 1: Mirzapur-Sirsa\n(Stn 903.6 km)"),
        (84.850, 25.680, "Cases 2-4: Chapra / Danapur / Patna\n(Stn 1306.0-1346.2 km)"),
        (86.583, 25.335, "Stage3 Ends (Stn 1539.8/1540.4 km)\n-> Oct15_fill to Farakka"),
        (88.045, 24.652, "Farakka End\n(Stn 1770.8 km)")
    ]
    for lon, lat, txt in annotations:
        x, y = tf_4326_to_3857(lon, lat)
        ax.scatter([x], [y], s=40, color="#FFFFFF", edgecolors="black", linewidths=1.2, zorder=7)
        ax.annotate(
            txt, (x, y), xytext=(8, 8), textcoords="offset points",
            fontsize=7.8, color="white", weight="bold",
            bbox=dict(boxstyle="round,pad=0.25", fc="#000000B8", ec="#555555", lw=0.8),
            zorder=8
        )

    bx0, by0 = tf_4326_to_3857(min_lon, min_lat)
    bx1, by1 = tf_4326_to_3857(max_lon, max_lat)
    ax.set_xlim(bx0, bx1)
    ax.set_ylim(by0, by1)
    set_lonlat_ticks(ax, bx0, bx1, by0, by1, n_ticks=7)
    ax.tick_params(colors="white")
    for spine in ax.spines.values():
        spine.set_edgecolor("#555555")

    legend_handles = [
        mlines.Line2D([], [], color="#00E5FF", lw=2.8, ls="-", label="Upstream_v1_8 (LB 6.63% / RB 6.63% — Water-First + DSM)"),
        mlines.Line2D([], [], color="#76FF03", lw=2.8, ls="-", label="Stage4_v1_8 (0.00% — does NOT exist in GDB on disk)"),
        mlines.Line2D([], [], color="#FFD600", lw=2.8, ls="-", label="Stage3 OID 1 (LB 76.02% / RB 76.02% — 0 tentacles, streamlined)"),
        mlines.Line2D([], [], color="#FF4081", lw=2.8, ls="--", label="Oct15_fill (LB 17.28% / RB 17.30% — pruned legacy gap fill)"),
        mlines.Line2D([], [], color="white", marker="o", markerfacecolor="none", lw=0, markersize=7, label="NONE (LB 0.08% / RB 0.06% — null geometry, no stitch)")
    ]
    leg = ax.legend(handles=legend_handles, loc="upper right", facecolor="#12161AE0", edgecolor="#777777", fontsize=8.5, labelcolor="white")
    leg.set_zorder(10)

    ax.set_title(
        "Ganga 2022 CurrentBest_v0 Whole-Corridor Overview by Source (1,770.80 km Ground Scale)\n"
        "Read-Only Segmented Assembly: Zero Invented Chords, Zero Gap Stitching (Basemap: ArcGIS World Imagery)",
        color="white", fontsize=11, weight="bold", pad=10
    )
    save_fig(fig, "current_best_v0_overview_by_source.png")

# ==============================================================================
# (b) EIGHT ~30 KM ZOOMS COLOURED BY SOURCE
# ==============================================================================
ZOOMS_SPEC = [
    ("zoom_1_devprayag_gorge.png", "Zoom 1: Devprayag / Gorge (~Stn 0–35 km Ground)", 78.33, 30.00, 78.64, 30.18, 12,
     "Sources shown: Upstream_v1_8 (LB/RB solid cyan/teal, Water-First + Copernicus DSM Gorge-Lock) + NONE tip (0–1.01/1.00 km). Oct 15 starts ~48.2 km."),
    ("zoom_2_haridwar_bhimgoda.png", "Zoom 2: Haridwar / Bhimgoda & Chandi-Rawasan (~Stn 48–82 km Ground)", 78.06, 29.74, 78.30, 30.02, 12,
     "Sources shown: Upstream_v1_8 (solid cyan/teal, main-stem Haridwar channel preserved, 0 tentacles) + Oct 15 reference (white dashed)."),
    ("zoom_3_bijnor_gap.png", "Zoom 3: The Bijnor Coverage Gap (~Stn 110–196 km Ground)", 77.96, 29.12, 78.26, 29.76, 10,
     "Sources shown: Upstream_v1_8 ending at 118.3/118.4 km -> Oct15_fill (magenta dashed) -> Stage3 starting at 193.7/194.3 km (NO stitch chords)."),
    ("zoom_4_budaun_kasganj.png", "Zoom 4: Budaun-Kasganj (~Stn 392–424 km Ground)", 78.82, 27.73, 79.14, 27.95, 12,
     "Sources shown: Stage3 OID 1 (gold/orange solid) + Oct 15 reference (white dashed). Stage4_v1_8 absent on disk."),
    ("zoom_5_prayagraj_mirzapur.png", "Zoom 5: Prayagraj-Sirsa-Mirzapur (~Stn 888–922 km Ground)", 81.92, 25.14, 82.26, 25.34, 12,
     "Sources shown: Stage3 OID 1 (gold/orange solid, Sirsa RB & off-channel loops severed) + Oct 15 (white dashed)."),
    ("zoom_6_chapra_danapur_patna.png", "Zoom 6: Chapra-Danapur-Patna (~Stn 1295–1355 km Ground)", 84.55, 25.56, 85.16, 25.84, 11,
     "Sources shown: Stage3 OID 1 (gold/orange solid, Chapra/Danapur/Patna/Sonpur off-channel loops severed) + Oct 15 (white dashed)."),
    ("zoom_7_munger_kahalgaon.png", "Zoom 7: Munger-Kahalgaon Transition (~Stn 1525–1575 km Ground)", 86.45, 25.18, 86.82, 25.42, 12,
     "Sources shown: Stage3 OID 1 ending at Stn 1539.8/1540.4 km -> Oct15_fill (magenta dashed) continuing downstream (NO stitch chord)."),
    ("zoom_8_farakka_end.png", "Zoom 8: The Farakka End (~Stn 1740–1770.8 km Ground)", 87.82, 24.62, 88.10, 24.88, 12,
     "Sources shown: Oct15_fill (magenta dashed) to Farakka Barrage + NONE terminal LB gap (1770.36–1770.80 km, hollow circle, NO stitch).")
]

def render_eight_zooms():
    for fname, title, min_lon, min_lat, max_lon, max_lat, z_level, subtitle in ZOOMS_SPEC:
        canvas, (xmin_m, xmax_m, ymin_m, ymax_m) = fetch_imagery_extent(min_lon, min_lat, max_lon, max_lat, zoom=z_level)
        bx0, by0 = tf_4326_to_3857(min_lon, min_lat)
        bx1, by1 = tf_4326_to_3857(max_lon, max_lat)
        clip_box = box(bx0, by0, bx1, by1)

        fig, ax = plt.subplots(figsize=(12.5, 8.5), facecolor="#12161A")
        ax.set_facecolor("#12161A")
        ax.imshow(canvas, extent=[xmin_m, xmax_m, ymin_m, ymax_m], origin="upper", zorder=1)

        # Plot Oct 15 reference (dashed white/light-grey) where not already plotted as Oct15_fill
        for oct_lines in (oct15_L_lines, oct15_R_lines):
            for ln in oct_lines:
                if ln.intersects(clip_box):
                    clipped = ln.intersection(clip_box)
                    geoms = [clipped] if clipped.geom_type == "LineString" else getattr(clipped, "geoms", [])
                    for g in geoms:
                        if g.geom_type == "LineString" and len(g.coords) >= 2:
                            xs, ys = g.xy
                            ax.plot(xs, ys, color="#FFFFFF", linestyle="--", linewidth=2.0, alpha=0.75, zorder=3)

        # Plot CurrentBest_L_v0 and CurrentBest_R_v0 segments
        for bank_key, segs in (("L", segs_L), ("R", segs_R)):
            for s in segs:
                src = s["Source"]
                rev = s["Review"]
                if s["line"] is not None and s["line"].intersects(clip_box):
                    clipped = s["line"].intersection(clip_box)
                    geoms = [clipped] if clipped.geom_type == "LineString" else getattr(clipped, "geoms", [])
                    for g in geoms:
                        if g.geom_type == "LineString" and len(g.coords) >= 2:
                            xs, ys = g.xy
                            if src == "Upstream_v1_8":
                                col = "#00E5FF" if bank_key == "L" else "#00B8D4"
                                ls = "-"
                            elif src == "Stage3":
                                if rev == "user-checked":
                                    col = "#FF9100" if bank_key == "L" else "#FF6D00"
                                else:
                                    col = "#FFD600" if bank_key == "L" else "#FFAB00"
                                ls = "-"
                            elif src == "Oct15_fill":
                                col = "#FF4081" if bank_key == "L" else "#F50057"
                                ls = "--"
                            else:
                                col = "#76FF03"
                                ls = "-"
                            ax.plot(
                                xs, ys,
                                color=col,
                                linestyle=ls,
                                linewidth=2.8,
                                zorder=5,
                                path_effects=[pe.Stroke(linewidth=4.5, foreground="black"), pe.Normal()]
                            )
                # Plot segment transition endpoints if inside box
                for lon_pt, lat_pt, lbl in (
                    (s["Start_Lon"], s["Start_Lat"], f"{bank_key}:{src} start ({s['Station_from_km']:.1f} km)"),
                    (s["End_Lon"], s["End_Lat"], f"{bank_key}:{src} end ({s['Station_to_km']:.1f} km)")
                ):
                    px, py = tf_4326_to_3857(lon_pt, lat_pt)
                    if bx0 <= px <= bx1 and by0 <= py <= by1:
                        ax.scatter([px], [py], s=55, facecolors="none", edgecolors="#FFFFFF", linewidths=2.0, zorder=7)

        ax.set_xlim(bx0, bx1)
        ax.set_ylim(by0, by1)
        set_lonlat_ticks(ax, bx0, bx1, by0, by1, n_ticks=5)
        ax.tick_params(colors="white")
        for spine in ax.spines.values():
            spine.set_edgecolor("#555555")

        legend_handles = [
            mlines.Line2D([], [], color="#00E5FF", lw=2.8, ls="-", label="CurrentBest: Upstream_v1_8 (LB cyan / RB teal, solid)"),
            mlines.Line2D([], [], color="#FFD600", lw=2.8, ls="-", label="CurrentBest: Stage3 unreviewed (LB gold / RB amber, solid)"),
            mlines.Line2D([], [], color="#FF9100", lw=2.8, ls="-", label="CurrentBest: Stage3 user-checked window (orange, solid)"),
            mlines.Line2D([], [], color="#FF4081", lw=2.8, ls="--", label="CurrentBest: Oct15_fill gap fill (magenta dashed)"),
            mlines.Line2D([], [], color="#FFFFFF", lw=2.0, ls="--", label="Oct 15 (2022 Backup OID 2) reference (white dashed)"),
            mlines.Line2D([], [], color="#FFFFFF", marker="o", markerfacecolor="none", lw=0, markersize=7, label="Segment boundary / NONE endpoint (no stitch chord)")
        ]
        leg = ax.legend(handles=legend_handles, loc="upper right", facecolor="#12161AE0", edgecolor="#777777", fontsize=8.0, labelcolor="white")
        leg.set_zorder(10)

        ax.set_title(f"{title}\n{subtitle}", color="white", fontsize=10.2, weight="bold", pad=8)
        save_fig(fig, fname)

# ==============================================================================
# (c) FIVE USER-FLAGGED CASES (STAGE 3 VS CURRENTBEST, WITH OCT 15 DASHED)
# ==============================================================================
FLAGGED_CASES_SPEC = [
    ("flagged_1_mirzapur_sirsa_rb.png",
     "Flagged Case 1: Mirzapur-Sirsa Right Bank (Center 82.0561°E, 25.2562°N | Stn 903.6 km Ground)",
     81.99, 25.19, 82.13, 25.31, 13, "R",
     "CurrentBest_R_v0 == Stage3 (OID 1, remediated: 0 tentacles in global QA; south tributary/canal mouth severed).\n"
     "MultiTemporal_Right_Banks_Stage3 (OID 2, green dotted) & Oct 15 (white dashed) shown for reference."),
    ("flagged_2_chapra_revelganj_lb.png",
     "Flagged Case 2: Chapra-Revelganj Left Bank (Center 84.6335°E, 25.7799°N | Stn 1306.0 km Ground)",
     84.57, 25.73, 84.70, 25.82, 13, "L",
     "CurrentBest_L_v0 == Stage3 (OID 1, remediated: 0 tentacles in global QA; off-channel Ghaghara loop severed).\n"
     "MultiTemporal_Left_Banks_Stage3 (OID 2, green dotted) & Oct 15 (white dashed) shown for reference."),
    ("flagged_3_danapur_arrah_rb.png",
     "Flagged Case 3: Danapur-Arrah Right Bank (Center 84.7364°E, 25.6983°N | Stn 1314.0 km Ground)",
     84.68, 25.66, 84.80, 25.74, 13, "R",
     "CurrentBest_R_v0 == Stage3 (OID 1, remediated: 0 tentacles in global QA; Sone off-channel intrusion severed).\n"
     "MultiTemporal_Right_Banks_Stage3 (OID 2, green dotted) & Oct 15 (white dashed) shown for reference."),
    ("flagged_4_patna_digha_rb.png",
     "Flagged Case 4: Patna Digha Right Bank (Center 85.0261°E, 25.6392°N | Stn 1346.2 km Ground)",
     84.97, 25.60, 85.09, 25.68, 13, "R",
     "CurrentBest_R_v0 == Stage3 (OID 1, remediated: 0 tentacles in global QA; drainage/bar diversion cleaned).\n"
     "MultiTemporal_Right_Banks_Stage3 (OID 2, green dotted) and Oct 15 (white dashed) shown for reference."),
    ("flagged_5_budaun_kasganj_lb.png",
     "Flagged Case 5 / Win 4: Budaun-Kasganj Left Bank (Center 78.9770°E, 27.8400°N | Stn 407.8 km Ground)",
     78.93, 27.80, 79.03, 27.88, 13, "L",
     "CurrentBest_L_v0 == Stage3 (OID 1, remediated), cutting the streamlined Reach B inner chord\n"
     "compared against MultiTemporal OID 2 (green dotted outer arc) and Oct 15 (white dashed).")
]

def render_five_flagged_cases():
    for fname, title, min_lon, min_lat, max_lon, max_lat, z_level, focus_bank, subtitle in FLAGGED_CASES_SPEC:
        canvas, (xmin_m, xmax_m, ymin_m, ymax_m) = fetch_imagery_extent(min_lon, min_lat, max_lon, max_lat, zoom=z_level)
        bx0, by0 = tf_4326_to_3857(min_lon, min_lat)
        bx1, by1 = tf_4326_to_3857(max_lon, max_lat)
        clip_box = box(bx0, by0, bx1, by1)

        fig, ax = plt.subplots(figsize=(12.0, 8.5), facecolor="#12161A")
        ax.set_facecolor("#12161A")
        ax.imshow(canvas, extent=[xmin_m, xmax_m, ymin_m, ymax_m], origin="upper", zorder=1)

        # 1. Plot Oct 15 (dashed white)
        for ln in (oct15_L_lines + oct15_R_lines):
            if ln.intersects(clip_box):
                clipped = ln.intersection(clip_box)
                geoms = [clipped] if clipped.geom_type == "LineString" else getattr(clipped, "geoms", [])
                for g in geoms:
                    if g.geom_type == "LineString" and len(g.coords) >= 2:
                        xs, ys = g.xy
                        ax.plot(
                            xs, ys, color="#FFFFFF", linestyle="--", linewidth=2.4, zorder=3,
                            path_effects=[pe.Stroke(linewidth=3.8, foreground="black"), pe.Normal()]
                        )

        # 2. Plot MultiTemporal_Stage3 OID 2 (green dotted reference showing where cuts/arcs exist in Ganga.gdb)
        for ln in (mt_L_lines + mt_R_lines):
            if ln.intersects(clip_box):
                clipped = ln.intersection(clip_box)
                geoms = [clipped] if clipped.geom_type == "LineString" else getattr(clipped, "geoms", [])
                for g in geoms:
                    if g.geom_type == "LineString" and len(g.coords) >= 2:
                        xs, ys = g.xy
                        ax.plot(
                            xs, ys, color="#76FF03", linestyle=":", linewidth=2.6, zorder=4,
                            path_effects=[pe.Stroke(linewidth=4.0, foreground="black"), pe.Normal()]
                        )

        # 3. Plot Stage3 OID 1 as wide orange halo (lw=5.2)
        for ln in (s3_L_lines + s3_R_lines):
            if ln.intersects(clip_box):
                clipped = ln.intersection(clip_box)
                geoms = [clipped] if clipped.geom_type == "LineString" else getattr(clipped, "geoms", [])
                for g in geoms:
                    if g.geom_type == "LineString" and len(g.coords) >= 2:
                        xs, ys = g.xy
                        ax.plot(
                            xs, ys, color="#FF6D00", linestyle="-", linewidth=5.2, alpha=0.90, zorder=5,
                            path_effects=[pe.Stroke(linewidth=7.0, foreground="black"), pe.Normal()]
                        )

        # 4. Plot CurrentBest_v0 on top as cyan dashed-dot / solid (lw=2.4) so both co-located lines are clearly visible
        for segs in (segs_L, segs_R):
            for s in segs:
                if s["line"] is not None and s["line"].intersects(clip_box):
                    clipped = s["line"].intersection(clip_box)
                    geoms = [clipped] if clipped.geom_type == "LineString" else getattr(clipped, "geoms", [])
                    for g in geoms:
                        if g.geom_type == "LineString" and len(g.coords) >= 2:
                            xs, ys = g.xy
                            ax.plot(xs, ys, color="#00E5FF", linestyle="-.", linewidth=2.4, zorder=6)

        ax.set_xlim(bx0, bx1)
        ax.set_ylim(by0, by1)
        set_lonlat_ticks(ax, bx0, bx1, by0, by1, n_ticks=5)
        ax.tick_params(colors="white")
        for spine in ax.spines.values():
            spine.set_edgecolor("#555555")

        legend_handles = [
            mlines.Line2D([], [], color="#FF6D00", lw=5.0, ls="-", label="Ganga_2022_*_Bank_Stage3 (OID 1 — wide orange halo)"),
            mlines.Line2D([], [], color="#00E5FF", lw=2.4, ls="-.", label="CurrentBest_v0 (coincides 100% with Stage3 OID 1; Stage4_v1_8 absent)"),
            mlines.Line2D([], [], color="#76FF03", lw=2.6, ls=":", label="Ganga.gdb/MultiTemporal_*_Stage3 (OID 2 — green dotted reference)"),
            mlines.Line2D([], [], color="#FFFFFF", lw=2.4, ls="--", label="Oct 15 (2022 Backup OID 2 — white dashed)")
        ]
        leg = ax.legend(handles=legend_handles, loc="upper right", facecolor="#12161AE0", edgecolor="#777777", fontsize=8.2, labelcolor="white")
        leg.set_zorder(10)

        ax.set_title(f"{title}\n{subtitle}", color="white", fontsize=9.8, weight="bold", pad=8)
        save_fig(fig, fname)

if __name__ == "__main__":
    print("Rendering (a) Whole-corridor overview...")
    render_whole_corridor_overview()
    print("Rendering (b) Eight ~30 km zooms...")
    render_eight_zooms()
    print("Rendering (c) Five user-flagged cases...")
    render_five_flagged_cases()
    print("All 14 images rendered successfully.")
