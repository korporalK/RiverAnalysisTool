# -*- coding: utf-8 -*-
import sys, os
sys.stdout.reconfigure(encoding='utf-8')
import pandas as pd
import numpy as np

# Load baseline validation CSV
df = pd.read_csv('scripts/baseline_bankline_validation.csv')

# Convert Reach_Index to numeric
df['Reach_Index_Num'] = pd.to_numeric(df['Reach_Index'], errors='coerce')

# Filter for Step 2 reference (per reach, excluding OVERALL)
df_s2 = df[(df['Reference_Water'] == 'Step2_Reach_Span_Filtered') & (df['Reach_Index_Num'].notna())].copy()
df_s2['Reach_Index'] = df_s2['Reach_Index_Num'].astype(int)

# Pivot so each row is a reach with LB and RB columns
lb_df = df_s2[df_s2['Bank'] == 'Left Bank'][['Reach_Index', 'Station_Start_km', 'Station_End_km', 'Reach_Label', 'Centerline_Length_km', 'Bank_Length_km', 'Bank_Centerline_Ratio']].copy()
lb_df.rename(columns={'Bank_Length_km': 'LB_Length_km', 'Bank_Centerline_Ratio': 'LB_to_CL_Ratio'}, inplace=True)

rb_df = df_s2[df_s2['Bank'] == 'Right Bank'][['Reach_Index', 'Bank_Length_km', 'Bank_Centerline_Ratio']].copy()
rb_df.rename(columns={'Bank_Length_km': 'RB_Length_km', 'Bank_Centerline_Ratio': 'RB_to_CL_Ratio'}, inplace=True)

merged = pd.merge(lb_df, rb_df, on='Reach_Index')
merged['Diff_LB_minus_RB_km'] = merged['LB_Length_km'] - merged['RB_Length_km']
merged['LB_to_RB_Ratio'] = merged['LB_Length_km'] / merged['RB_Length_km']

print(f"Total reaches: {len(merged)}")
print(f"Overall LB Length: {merged['LB_Length_km'].sum():.2f} km")
print(f"Overall RB Length: {merged['RB_Length_km'].sum():.2f} km")
print(f"Overall Centerline: {merged['Centerline_Length_km'].sum():.2f} km")
print(f"Overall LB/RB Ratio: {merged['LB_Length_km'].sum() / merged['RB_Length_km'].sum():.3f}")

print("\nTop 15 Reaches with largest LB - RB Difference:")
top15 = merged.sort_values(by='Diff_LB_minus_RB_km', ascending=False).head(15)
print(top15[['Reach_Index', 'Station_Start_km', 'Station_End_km', 'Centerline_Length_km', 'LB_Length_km', 'RB_Length_km', 'Diff_LB_minus_RB_km', 'LB_to_RB_Ratio']].to_string(index=False))
