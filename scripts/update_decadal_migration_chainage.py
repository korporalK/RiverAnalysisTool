import arcpy
import os
import pandas as pd
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import shutil

repo_root = r"c:\Attic\Projects\Spatial\RiverAnalysisTool"
gdb = os.path.join(repo_root, "Ganga.gdb")
centerline = os.path.join(gdb, "Ganga_2022_Centerline")
geom_cl = [row[0] for row in arcpy.da.SearchCursor(centerline, ["SHAPE@"])][0]

transects_fc = os.path.join(gdb, "Ganga_Decadal_Transects_FullCorridor")

query_fields = [
    "TransectID", "SHAPE@",
    "EPR_L_m_yr", "EPR_R_m_yr",
    "NBM_2014_2022_L_m", "NBM_2014_2022_R_m",
    "Width_2014_m", "Width_2022_m"
]

rows_data = []
with arcpy.da.SearchCursor(transects_fc, query_fields) as cur:
    for row in cur:
        tid = row[0]
        geom = row[1]
        pt_mid = geom.positionAlongLine(0.5, True)
        proj_pt = geom_cl.queryPointAndDistance(pt_mid, False)
        ch_km = proj_pt[1] / 1000.0
        
        epr_l = row[2] if row[2] is not None else np.nan
        epr_r = row[3] if row[3] is not None else np.nan
        nbm_l = row[4] if row[4] is not None else np.nan
        nbm_r = row[5] if row[5] is not None else np.nan
        w_2014 = row[6] if row[6] is not None else np.nan
        w_2022 = row[7] if row[7] is not None else np.nan
        dw = (w_2022 - w_2014) if (not np.isnan(w_2014) and not np.isnan(w_2022)) else np.nan
        
        rows_data.append({
            "TransectID": tid,
            "Corridor_Chainage_km": ch_km,
            "Local_Transect_Index": tid,
            "X_3857": pt_mid.firstPoint.X,
            "Y_3857": pt_mid.firstPoint.Y,
            "Transect_Length_m": geom.length,
            "EPR_Left_Bank_m_yr": epr_l,
            "EPR_Right_Bank_m_yr": epr_r,
            "NBM_Left_Bank_m": nbm_l,
            "NBM_Right_Bank_m": nbm_r,
            "Width_2014_m": w_2014,
            "Width_2022_m": w_2022,
            "Delta_Width_m": dw
        })

df = pd.DataFrame(rows_data)
df = df.sort_values("Corridor_Chainage_km").reset_index(drop=True)

out_csv = os.path.join(repo_root, "outputs", "tables", "ganga_full_corridor_decadal_migration_rates_2014_2022.csv")
df.to_csv(out_csv, index=False)
min_km = df["Corridor_Chainage_km"].min()
max_km = df["Corridor_Chainage_km"].max()
print(f"Exported corrected CSV: {out_csv} ({len(df)} stations, {min_km:.2f} km to {max_km:.2f} km)")

# Summary by dynamic reach
reaches = [
    ("Piedmont Reach (Haridwar - Bijnor)", 50, 145),
    ("Upper Ganga (Bijnor - Narora)", 145, 365),
    ("Middle Ganga (Narora - Farrukhabad)", 365, 560),
    ("Middle Ganga (Farrukhabad - Kanpur)", 560, 720),
    ("Middle Ganga (Kanpur - Prayagraj)", 720, 980),
    ("Varanasi Reach (Prayagraj - Varanasi)", 980, 1190),
    ("Zamania - Buxar Reach", 1190, 1373)
]

print("\n" + "="*95)
print("DECADAL BANKLINE MIGRATION RATES BY REACH (2014-2022, 7.97 Years)")
print("="*95)
header = "%-40s | %5s | %7s | %7s | %7s | %7s | %7s | %7s" % ("Reach Name", "N_stn", "LB Mean", "LB Med", "LB P95", "RB Mean", "RB Med", "RB P95")
print(header)
print("-" * 95)

for rname, start_km, end_km in reaches:
    sub = df[(df["Corridor_Chainage_km"] >= start_km) & (df["Corridor_Chainage_km"] < end_km)]
    l_valid = sub["EPR_Left_Bank_m_yr"].dropna()
    r_valid = sub["EPR_Right_Bank_m_yr"].dropna()
    n_stn = len(sub)
    l_mean = l_valid.mean() if len(l_valid) > 0 else np.nan
    l_med = l_valid.median() if len(l_valid) > 0 else np.nan
    l_p95 = l_valid.quantile(0.95) if len(l_valid) > 0 else np.nan
    r_mean = r_valid.mean() if len(r_valid) > 0 else np.nan
    r_med = r_valid.median() if len(r_valid) > 0 else np.nan
    r_p95 = r_valid.quantile(0.95) if len(r_valid) > 0 else np.nan
    row = "%-40s | %5d | %7.2f | %7.2f | %7.2f | %7.2f | %7.2f | %7.2f" % (rname, n_stn, l_mean, l_med, l_p95, r_mean, r_med, r_p95)
    print(row)

# Width dynamics summary
print("\n" + "="*95)
print("DECADAL CHANNEL WIDTH DYNAMICS BY REACH (2014 vs. 2022)")
print("="*95)
header_w = "%-40s | %5s | %8s | %8s | %8s | %8s" % ("Reach Name", "N_stn", "W_2014 (m)", "W_2022 (m)", "Delta_W (m)", "P95 Width")
print(header_w)
print("-" * 95)
for rname, start_km, end_km in reaches:
    sub = df[(df["Corridor_Chainage_km"] >= start_km) & (df["Corridor_Chainage_km"] < end_km)]
    w14 = sub["Width_2014_m"].dropna()
    w22 = sub["Width_2022_m"].dropna()
    dw = sub["Delta_Width_m"].dropna()
    row_w = "%-40s | %5d | %8.1f | %8.1f | %+8.1f | %8.1f" % (
        rname, len(sub),
        w14.mean() if len(w14) > 0 else np.nan,
        w22.mean() if len(w22) > 0 else np.nan,
        dw.mean() if len(dw) > 0 else np.nan,
        w22.quantile(0.95) if len(w22) > 0 else np.nan
    )
    print(row_w)

# Re-generate 4-panel profile chart with correct chainage
fig, axes = plt.subplots(4, 1, figsize=(14, 13), sharex=True)
plt.subplots_adjust(hspace=0.25)
s = df["Corridor_Chainage_km"]

# Panel 1: Left Bank EPR
axes[0].plot(s, df["EPR_Left_Bank_m_yr"], color="#2b5c8f", lw=1.2, label="Left Bank Migration Rate (EPR, m/yr)")
axes[0].axhline(0, color="gray", ls="--", lw=0.8)
axes[0].set_ylabel("LB Rate (m/yr)", fontsize=11, fontweight="bold")
axes[0].set_title("Ganga River Decadal Bankline Migration Rates & Morphodynamics (2014–2022, 7.97 Years)\nMiddle-to-Lower Braided & Anabranching Corridor (km 1,238 to 1,725)", fontsize=13, fontweight="bold")
axes[0].grid(True, alpha=0.3)
axes[0].legend(loc="upper right")

# Panel 2: Right Bank EPR
axes[1].plot(s, df["EPR_Right_Bank_m_yr"], color="#c0392b", lw=1.2, label="Right Bank Migration Rate (EPR, m/yr)")
axes[1].axhline(0, color="gray", ls="--", lw=0.8)
axes[1].set_ylabel("RB Rate (m/yr)", fontsize=11, fontweight="bold")
axes[1].grid(True, alpha=0.3)
axes[1].legend(loc="upper right")

# Panel 3: Decadal Channel Width Comparison (2014 vs 2022)
axes[2].plot(s, df["Width_2014_m"] / 1000.0, color="#7f8c8d", lw=1.1, ls="--", label="2014 Active Width (km)")
axes[2].plot(s, df["Width_2022_m"] / 1000.0, color="#2980b9", lw=1.3, label="2022 Active Width (km)")
axes[2].set_ylabel("Width (km)", fontsize=11, fontweight="bold")
axes[2].grid(True, alpha=0.3)
axes[2].legend(loc="upper right")

# Panel 4: Reach Classification
reach_colors = ["#8e44ad", "#27ae60", "#d35400", "#16a085"]
for (rname, r_start, r_end), color in zip(reaches, reach_colors):
    axes[3].axvspan(r_start, r_end, alpha=0.25, color=color)
    mid = (r_start + r_end) / 2.0
    axes[3].text(mid, 0.5, rname, ha="center", va="center", fontsize=9.0, fontweight="bold")

axes[3].set_ylim(0, 1)
axes[3].set_yticks([])
axes[3].set_ylabel("Geomorphic Reach", fontsize=11, fontweight="bold")
axes[3].set_xlabel("Corridor Chainage from Rishikesh (km)", fontsize=11, fontweight="bold")
axes[3].grid(True, alpha=0.3)

out_fig = os.path.join(repo_root, "outputs", "figures", "ganga_full_corridor_decadal_migration_profile.png")
fig.savefig(out_fig, dpi=300, bbox_inches="tight")
plt.close(fig)
print(f"Generated updated profile chart: {out_fig}")

# Copy to artifacts
art_dir = r"C:\Users\aadil\.gemini\antigravity\brain\db80f7b0-13e0-4332-ab8c-1fad5cc9cb3c"
shutil.copy2(out_fig, os.path.join(art_dir, os.path.basename(out_fig)))
print("Copied figure to artifacts directory.")
