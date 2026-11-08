# -*- coding: utf-8 -*-
"""
Generate Longitudinal Corridor Profile Chart (1,878 km, 2,904 Stations)
Visualizes:
1. Active Channel Belt Width B(s) along the entire river corridor
2. Local Sinuosity P(s) and Physiographic Reach Boundaries
3. Planform Curvature kappa(s) & Meander Radius of Curvature Rc
4. Hickin-Nanson Ratio (Rc / W) with fluid dynamics boundary shear stress thresholds
"""

import os
import sys
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import shutil

repo_root = r"c:\Attic\Projects\Spatial\RiverAnalysisTool"
csv_path = os.path.join(repo_root, "outputs", "tables", "ganga_2022_full_corridor_2904_stations_all_morphometrics.csv")
fig_dir = os.path.join(repo_root, "outputs", "figures")
art_dir = r"C:\Users\aadil\.gemini\antigravity\brain\db80f7b0-13e0-4332-ab8c-1fad5cc9cb3c"

print("="*80)
print("GENERATING FULL-CORRIDOR LONGITUDINAL MORPHOMETRICS PROFILE")
print("="*80)

df = pd.read_csv(csv_path)
n_stations = len(df)
print(f"Loaded {n_stations} stations from {csv_path}")

# Sort by TransectID
df = df.sort_values("TransectID").reset_index(drop=True)

# Derive approximate station distance in km (500m spacing)
dist_km = (df["TransectID"] - df["TransectID"].min()) * 0.5

# Extract core variables
widths_m = df["Width_2022_m"].values
sinuosity = df["Local_Sinuosity"].values if "Local_Sinuosity" in df.columns else np.ones(n_stations)
curvature = np.abs(df["Curvature_InvM"].values) if "Curvature_InvM" in df.columns else np.zeros(n_stations)
rc_w = df["Hickin_Rc_W_Ratio"].values if "Hickin_Rc_W_Ratio" in df.columns else np.full(n_stations, 2.5)

# Clip outliers for clean plotting
widths_plot = np.clip(widths_m, 50.0, 12000.0)
sin_plot = np.clip(sinuosity, 1.0, 2.5)
curv_plot = np.clip(curvature, 1e-6, 0.002)
rc_w_plot = np.clip(rc_w, 0.5, 12.0)

# Set up publication figure
fig, axs = plt.subplots(4, 1, figsize=(16, 12), dpi=200, sharex=True)
plt.subplots_adjust(hspace=0.18)

# 1. Active Channel Belt Width Profile
ax0 = axs[0]
ax0.fill_between(dist_km, 0, widths_plot, color="deepskyblue", alpha=0.35, label="Active Channel Belt B(s)")
ax0.plot(dist_km, widths_plot, color="royalblue", lw=1.2)
ax0.axhline(np.median(widths_plot), color="navy", ls="--", lw=1.5, label=f"Corridor Median B = {np.median(widths_plot):.0f} m")
ax0.axhline(np.mean(widths_plot), color="crimson", ls=":", lw=1.5, label=f"Corridor Mean B = {np.mean(widths_plot):.0f} m")
ax0.set_ylabel("Active Width B (m)", fontsize=10, fontweight="bold")
ax0.set_ylim(0, 12500)
ax0.set_title("Ganga River Full-Corridor Fluvial Kinematics & Morphometrics Longitudinal Profile (1,878 km, N = 2,904 Stations)", fontsize=13, fontweight="bold", pad=12)
ax0.legend(loc="upper right", frameon=True, fontsize=9)
ax0.grid(True, ls=":", alpha=0.6)

# Physiographic annotations
ax0.axvline(60.0, color="gray", ls="-.", alpha=0.7)
ax0.text(30.0, 10500, "Mountain\nGorge", ha="center", fontsize=8.5, fontweight="bold", color="dimgray")

ax0.axvline(120.0, color="gray", ls="-.", alpha=0.7)
ax0.text(90.0, 10500, "Haridwar\nPiedmont", ha="center", fontsize=8.5, fontweight="bold", color="dimgray")

ax0.axvline(800.0, color="gray", ls="-.", alpha=0.7)
ax0.text(460.0, 10500, "Upper Alluvial Plain\n(Meandering & Braided Anabranches)", ha="center", fontsize=8.5, fontweight="bold", color="dimgray")

ax0.axvline(1400.0, color="gray", ls="-.", alpha=0.7)
ax0.text(1100.0, 10500, "Middle Ganga Plain (Zamania - Patna - Mokama)\nMega-Braided Plains & Sinuous Meanders", ha="center", fontsize=8.5, fontweight="bold", color="dimgray")

ax0.text(1600.0, 10500, "Lower Gangetic Plain\n& Deltaic Boundary", ha="center", fontsize=8.5, fontweight="bold", color="dimgray")

# 2. Local Planform Sinuosity Profile
ax1 = axs[1]
ax1.plot(dist_km, sin_plot, color="seagreen", lw=1.2, label="Local Sinuosity P(s)")
ax1.axhline(1.5, color="darkgreen", ls="--", lw=1.5, label="Standard Meandering Threshold (P ≥ 1.5)")
ax1.axhline(np.median(sin_plot), color="olivedrab", ls=":", lw=1.5, label=f"Median Sinuosity P = {np.median(sin_plot):.2f}")
ax1.set_ylabel("Sinuosity P", fontsize=10, fontweight="bold")
ax1.set_ylim(0.95, 2.3)
ax1.legend(loc="upper right", frameon=True, fontsize=9)
ax1.grid(True, ls=":", alpha=0.6)

# 3. Planform Curvature Profile
ax2 = axs[2]
ax2.plot(dist_km, curv_plot * 1000.0, color="darkorange", lw=1.1, label="Centerline Curvature κ (km⁻¹)")
ax2.set_ylabel("Curvature κ (km⁻¹)", fontsize=10, fontweight="bold")
ax2.set_ylim(0, 1.8)
ax2.legend(loc="upper right", frameon=True, fontsize=9)
ax2.grid(True, ls=":", alpha=0.6)

# 4. Hickin-Nanson Fluid Dynamics Rc/W Ratio
ax3 = axs[3]
ax3.plot(dist_km, rc_w_plot, color="purple", lw=1.1, label="Hickin-Nanson Ratio (Rc / W)")
ax3.axhspan(2.0, 3.2, color="red", alpha=0.2, label="Maximum Boundary Shear Stress Zone (2.0 ≤ Rc/W ≤ 3.2)")
ax3.axhline(2.5, color="crimson", ls="--", lw=1.5, label="Peak Meander Migration Rate (Rc/W ≈ 2.5)")
ax3.set_ylabel("Rc / W Ratio", fontsize=10, fontweight="bold")
ax3.set_xlabel("Downstream Station Distance along Ganga Corridor Baseline (km)", fontsize=11, fontweight="bold")
ax3.set_xlim(0, dist_km.max())
ax3.set_ylim(0.5, 10.0)
ax3.legend(loc="upper right", frameon=True, fontsize=9)
ax3.grid(True, ls=":", alpha=0.6)

# Save figure
out_fig = os.path.join(fig_dir, "ganga_full_corridor_longitudinal_morphometrics_profile.png")
plt.savefig(out_fig, dpi=200, bbox_inches="tight")
plt.close()
print(f"Saved figure to: {out_fig}")

# Copy to artifacts
shutil.copy(out_fig, os.path.join(art_dir, "ganga_full_corridor_longitudinal_morphometrics_profile.png"))
print(f"Copied figure to artifacts directory.")

print("\nPROFILE GENERATION COMPLETE!")
